"""PR W (ajustes): la lectura de CARGA la deciden solo el RPE de 28 dias y el gate unico.

Antes, el semaforo de data_quality (verde/amarillo/rojo) decidia la lectura
de carga del PDF profe: rojo si el bienestar era < 50% de los dias con RPE
(mezclaba bienestar con carga), verde solo con RPE >= 80% (el gate usa 70%) y
sobre la ventana del reporte (~6 meses), no 28 dias. Un atleta con RPE 100% y
bienestar bajo veia "ACWR al 20/11: 1.14" en la pag. 2 y "No evaluable:
cobertura roja" en las pags. 4 y 13.

Ahora:
- `rpe_coverage.registration_by_athlete` es la unica fuente del % de RPE y
  del % de bienestar (sesiones con registro ese dia / sesiones, 28 d, tope
  100%): ejecutivo, pag. 2, anexo, Hoy, Recorrido y la vista Datos.
- La carga es "No evaluable" solo si el RPE de 28 dias < 70% o si ACWR,
  monotonia y strain son todos no calculables. El bienestar nunca la bloquea.
- El anexo no tiene fila "Zona ACWR" (Impellizzeri et al. 2020, IJSPP 15:907).
- Gate de 7 dias: el motivo dice "falta RPE en la ultima semana".
- Sin sesiones en los ultimos 14 dias: "Sin entrenamientos desde dd/mm" en
  lugar de "carga cronica en formacion (estable desde ~dd/mm)".

Casos reales (Supabase, 28 d al 08/12) anonimizados como Caso A-D.
"""

from __future__ import annotations

import re
import unicodedata
import unittest
from io import BytesIO

import pandas as pd

from modules import athlete_journey as aj
from modules import professional_summary as psum
from modules import report_generator as rg
from modules.app_clock import frozen_app_now
from modules.load_monitoring import (
    ACUTE_INCOMPLETE_TEXT,
    ACWR_STATUS_ACUTE_INCOMPLETE,
    athlete_match_key,
    acwr_unavailable_reason,
)
from modules.rpe_coverage import inactive_text, registration_by_athlete, team_registration_table
from tests.test_acwr_single_gate import CUT, NOW, _GateCase
from tests.test_athlete_journey import COHORT, LOW, TODAY

FORBIDDEN_LOAD = ("cobertura roja", "cobertura amarilla", "no evaluable")


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", text).strip().lower()


def _pdf_pages(state: dict, athlete: str) -> list[str]:
    from pypdf import PdfReader

    with frozen_app_now(NOW):
        pdf = rg.generate_visual_report_pdf(dict(state), athlete, "profe")
    return [_plain(page.extract_text() or "") for page in PdfReader(BytesIO(pdf)).pages]


def _annex_page(pages: list[str]) -> str:
    return next(page for page in pages if "tolerancia de carga" in page)


def _executive_page(pages: list[str]) -> str:
    return next(page for page in pages if "cobertura / calidad" in page)


def _registration(state: dict, athlete: str):
    return registration_by_athlete(state["raw_df"], state["rpe_df"], state.get("wellness_df"), TODAY)[
        athlete_match_key(athlete)
    ]


# ── Casos reales anonimizados ────────────────────────────────────────────
HISTORY = pd.date_range("2026-07-27", TODAY, freq="D")
WINDOW_START = TODAY - pd.Timedelta(days=27)  # 26/10


def _case(name: str, sessions: list[pd.Timestamp], skipped: set[pd.Timestamp], *, wellness: bool) -> dict:
    raw = pd.DataFrame([
        {"Athlete": name, "Assigned Date": day, "Completed Date": day, "Exercise Name": "Sentadilla", "Set Number": 1}
        for day in sessions
    ])
    rpe = pd.DataFrame([
        {"Athlete": name, "Date": day, "RPE": 6, "Duration_min": 60, "sRPE": 360.0}
        for day in sessions
        if day not in skipped
    ])
    frames = {"raw_df": raw, "rpe_df": rpe}
    if wellness:
        frames["wellness_df"] = pd.DataFrame([
            {"Athlete": name, "Date": day, "Sueno_hs": 7.5, "Estres": 4, "Dolor": 2, "Wellness_Score": 21.0}
            for day in sessions
        ])
    return frames


def _tue_fri() -> list[pd.Timestamp]:
    # 7 sesiones en los 28 dias al 22/11 (sin el martes 27/10).
    return [day for day in HISTORY if day.weekday() in (1, 4) and day != pd.Timestamp("2026-10-27")]


def _mondays() -> list[pd.Timestamp]:
    # 4 sesiones en los 28 dias al 22/11 (26/10, 02/11, 09/11, 16/11).
    return [day for day in HISTORY if day.weekday() == 0]


REAL_CASES = {
    # RPE 100% (7/7) y 0 dias de bienestar: el semaforo viejo daba Rojo.
    "Caso A": (_tue_fri(), set(), False, (7, 7)),
    # RPE 75% (3/4) y 0 dias de bienestar: Rojo.
    "Caso B": (_mondays(), {pd.Timestamp("2026-10-26")}, False, (3, 4)),
    # RPE 75% (3/4) con bienestar: Amarillo (el verde viejo exigia 80%).
    "Caso C": (_mondays(), {pd.Timestamp("2026-10-26")}, True, (3, 4)),
    # RPE 71% (5/7) con bienestar: Amarillo.
    "Caso D": (_tue_fri(), {pd.Timestamp("2026-10-30"), pd.Timestamp("2026-11-03")}, True, (5, 7)),
}


def _real_state() -> dict:
    from local_store import build_load_models, build_weekly_summaries

    parts = [_case(name, sessions, skipped, wellness=wellness) for name, (sessions, skipped, wellness, _) in REAL_CASES.items()]
    state = {
        key: pd.concat([part[key] for part in parts if key in part], ignore_index=True)
        for key in ("raw_df", "rpe_df", "wellness_df")
    }
    state["acwr_dict"], state["mono_dict"] = build_load_models(state["rpe_df"], weeks=None, raw_df=state["raw_df"])
    state["weekly_summaries"] = build_weekly_summaries(
        state["rpe_df"], state["wellness_df"], state["raw_df"], acwr_dict=state["acwr_dict"], today=TODAY
    )
    return state


class RealCasesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.state = _real_state()
        cls.pages = {name: _pdf_pages(cls.state, name) for name in REAL_CASES}

    def test_fixture_counts(self) -> None:
        for name, (_, _, wellness, (logged, sessions)) in REAL_CASES.items():
            with self.subTest(case=name):
                registration = _registration(self.state, name)
                self.assertEqual((registration.rpe.logged, registration.rpe.sessions), (logged, sessions))
                self.assertTrue(registration.rpe.meets)
                self.assertEqual(registration.wellness_pct, 100.0 if wellness else 0.0)

    def test_acwr_visible_when_the_single_gate_allows_it(self) -> None:
        with frozen_app_now(NOW):
            for name in REAL_CASES:
                with self.subTest(case=name):
                    acwr = rg.professional_acwr_reading(dict(self.state), name)
                    self.assertFalse(acwr["gated"], acwr["reason"])
                    self.assertIsNotNone(acwr["value"])
                    self.assertTrue(rg._load_evaluability(dict(self.state), name)[0])

    def test_no_load_reading_is_not_evaluable(self) -> None:
        for name, pages in self.pages.items():
            with self.subTest(case=name):
                text = " ".join(pages)
                for phrase in FORBIDDEN_LOAD:
                    self.assertNotIn(phrase, text)
                self.assertNotIn("carga: no evaluable", _executive_page(pages))
                self.assertNotIn("lectura final no evaluable", _annex_page(pages))


# ── Sintetico: RPE 100% + bienestar bajo, Mateo y el contrato ──────────────
class SyntheticTest(_GateCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.pages = {name: _pdf_pages(cls.state, name) for name in (COHORT, LOW, CUT)}

    def test_cohort_fixture_full_rpe_low_wellness(self) -> None:
        registration = _registration(self.state, COHORT)
        self.assertEqual((registration.rpe.logged, registration.rpe.sessions), (20, 20))
        self.assertLess(registration.wellness_pct, 50.0)  # el semaforo viejo ponia Rojo

    def test_full_rpe_low_wellness_is_never_not_evaluable(self) -> None:
        text = " ".join(self.pages[COHORT])
        for phrase in FORBIDDEN_LOAD:
            self.assertNotIn(phrase, text)

    def test_executive_coverage_is_two_labelled_figures(self) -> None:
        registration = _registration(self.state, COHORT)
        expected = _plain(
            f"Cobertura / calidad RPE: 100% de las sesiones (28 d, 20/20) · "
            f"Bienestar: {registration.wellness_pct:.0f}% de las sesiones (28 d)"
        )
        self.assertIn(expected, _executive_page(self.pages[COHORT]))
        self.assertIn("rpe registrado en 100% de las sesiones de 28 dias (20 de 20)", self.pages[COHORT][1])

    def test_annex_has_no_acwr_zone_row(self) -> None:
        for athlete, pages in self.pages.items():
            with self.subTest(athlete=athlete):
                self.assertNotIn("zona acwr", " ".join(pages))
                with frozen_app_now(NOW):
                    rows = dict(rg._build_professional_load_tolerance_payload(dict(self.state), athlete, {})["rows"])
                self.assertNotIn("Zona ACWR", rows)

    def test_stopped_athlete_says_no_training_since(self) -> None:
        legend = "sin entrenamientos desde 06/11"
        acwr = self.readings[CUT]["acwr"]
        self.assertFalse(acwr["forming"])
        self.assertIn(legend, _plain(str(acwr["display"])))
        self.assertTrue(_plain(str(acwr["display"])).startswith("acwr al 06/11: "))
        node = next(n for s in self.journeys[CUT]["steps"] if s["id"] == "carga" for n in s["nodes"] if n["label"] == "ACWR")
        self.assertIn(legend, _plain(str(node["value"])))
        pages = self.pages[CUT]
        self.assertIn(legend, pages[1])
        self.assertIn(legend, _annex_page(pages))
        self.assertNotIn("estable desde", " ".join(pages))

    def test_rpe_percent_contract(self) -> None:
        """Ejecutivo, pag. 2, pag. 13 (anexo), Hoy y Recorrido: la misma funcion y el mismo %."""
        team, _ = team_registration_table(
            raw_df=self.state["raw_df"], rpe_df=self.state["rpe_df"], wellness_df=self.state["wellness_df"],
            reference_date=TODAY,
        )
        for athlete in (COHORT, LOW, CUT):
            with self.subTest(athlete=athlete):
                registration = _registration(self.state, athlete)
                pct = f"{registration.rpe.pct:.0f}%"
                with frozen_app_now(NOW):
                    self.assertEqual(rg.athlete_registration(dict(self.state), athlete), registration)
                    self.assertEqual(rg.athlete_registration_coverage(dict(self.state), athlete), registration.rpe)
                    annex_rows = dict(rg._build_professional_load_tolerance_payload(dict(self.state), athlete, {})["rows"])
                pages = self.pages[athlete]
                # Ejecutivo (pag. 4)
                self.assertIn(_plain(registration.text), _executive_page(pages))
                # Pag. 2 y Recorrido: la misma linea
                line = next(item.text for item in self.readings[athlete]["load_items"] if item.code == psum.LOAD_RPE_COVERAGE)
                self.assertIn(f"RPE registrado en {pct} de las sesiones de 28 días", line)
                self.assertIn(_plain(line)[:60], pages[1])
                load_step = next(step for step in self.journeys[athlete]["steps"] if step["id"] == "carga")
                self.assertIn(line, load_step["lines"])
                # Pag. 13 (anexo)
                self.assertTrue(annex_rows["RPE registrado (28 d)"].startswith(f"{pct} de las sesiones"))
                self.assertIn(_plain(annex_rows["RPE registrado (28 d)"]), _annex_page(pages))
                # Hoy (KPI de registro)
                row = team[team["Atleta"] == athlete].iloc[0]
                self.assertEqual(row["RPE %"], round(registration.rpe.pct, 0))
                self.assertEqual(row["Bienestar %"], round(registration.wellness_pct, 0))


class GateTextsTest(unittest.TestCase):
    def test_acute_gate_says_rpe_is_missing_last_week(self) -> None:
        row = pd.Series({"ACWR_Estado": ACWR_STATUS_ACUTE_INCOMPLETE, "Faltantes_7d": 2, "Sesiones_7d": 4})
        self.assertTrue(acwr_unavailable_reason(row).startswith(ACUTE_INCOMPLETE_TEXT))
        self.assertEqual(ACUTE_INCOMPLETE_TEXT, "falta RPE en la última semana")
        self.assertEqual(acwr_unavailable_reason(pd.Series({"ACWR_Estado": ACWR_STATUS_ACUTE_INCOMPLETE})), ACUTE_INCOMPLETE_TEXT)

    def test_inactive_only_after_fourteen_days(self) -> None:
        self.assertEqual(inactive_text("2026-11-09", TODAY), "")  # 13 dias
        self.assertEqual(inactive_text("2026-11-08", TODAY), "Sin entrenamientos desde 08/11")  # 14 dias

    def test_wellness_percent_is_capped(self) -> None:
        # 12 dias de bienestar sobre 1 dia con RPE: el viejo "% bienestar" daba 1200%.
        days = pd.date_range("2026-11-09", "2026-11-20")
        raw = pd.DataFrame([{"Athlete": "Caso E", "Assigned Date": day, "Exercise Name": "Sentadilla"} for day in days])
        rpe = pd.DataFrame([{"Athlete": "Caso E", "Date": days[-1], "sRPE": 300.0}])
        wellness = pd.DataFrame([{"Athlete": "Caso E", "Date": day, "Wellness_Score": 18.0} for day in days])
        registration = registration_by_athlete(raw, rpe, wellness, TODAY)["caso e"]
        self.assertEqual(registration.wellness_pct, 100.0)
        self.assertLessEqual(registration.wellness_pct, 100.0)


if __name__ == "__main__":
    unittest.main()
