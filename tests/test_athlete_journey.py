"""Recorrido del atleta (Atleta > Recorrido): mismas lecturas que el PDF profe.

PR #54 prometia "no contradice al PDF" y en main lo contradecia en dos
pasos: Perfil NM leia el `jump_df` de sesion (preparado sin `profile_df`,
sin cohorte: "sin senal dominante" donde el PDF daba z ~ +2) y Carga mostraba
el ACWR sin la cobertura de sRPE de PR S.

PR V: el recorrido sale de `report_generator.professional_summary_readings`,
la funcion que arma las paginas 1 y 2 del PDF profe. El test central es de
CONTRATO y usa los frames como en produccion: los saltos pasan por
`local_store.save_dataset` / `read_full_dataset` (que preparan SIN perfil, como
la sesion de la app) y los perfiles por el mismo store. Nada de fixtures
pre-preparados con cohorte.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest import mock

import pandas as pd

from modules import athlete_journey as aj
from modules import professional_summary as psum
from modules import report_generator as rg
from modules.app_clock import frozen_app_now
from modules.evaluation_sources import SOURCE_PLATFORM
from modules.jump_analysis import filter_by_source as filter_jump_by_source
from modules.measurement_eras import ERA_INVOLUTION_STRAPS, ERA_VALKYRIA_STRAPS

# Domingo: la ventana de 28 dias son 4 semanas calendario completas.
TODAY = pd.Timestamp("2026-11-22")
STEP_IDS = ["perfil", "bienestar", "evaluacion", "perfil_nm", "carga", "hoy"]

COHORT = "Ignacio De La Vega"  # perfil completo, cohorte de varones >= 8, RPE 100%
NO_SEX = "Bruno Sin Sexo"  # mismos datos, sin sexo en el perfil
LOW = "Lucas Baja Cobertura"  # perfil completo, RPE en 30% de las sesiones
PARTNERS = [f"Par {index:02d}" for index in range(9)]

# 5 sesiones por semana (lunes a viernes) durante 10 semanas.
SESSIONS = pd.DatetimeIndex([day for day in pd.date_range(TODAY - pd.Timedelta(days=69), TODAY) if day.weekday() < 5])
WINDOW = SESSIONS[SESSIONS > TODAY - pd.Timedelta(days=28)]  # 20 sesiones


def _thirty_percent() -> list[pd.Timestamp]:
    """6 de 20 en la ventana de 28 dias (2, 2, 1, 1 por semana); antes, todo registrado."""
    before = list(SESSIONS[SESSIONS <= TODAY - pd.Timedelta(days=28)])
    weeks = sorted({day - pd.Timedelta(days=day.weekday()) for day in WINDOW})
    logged = []
    for week, count in zip(weeks, (2, 2, 1, 1)):
        logged += [day for day in WINDOW if week <= day < week + pd.Timedelta(days=7)][:count]
    return before + logged


RPE_DAYS = {COHORT: list(SESSIONS), NO_SEX: list(SESSIONS), LOW: _thirty_percent()}


def _take(name: str, date: str, device: str, *, flight_ms: float, dj_cm: float, tc_ms: float, imtp_n: float,
          bw: float = 80.0) -> dict:
    height = round(9.81 * (flight_ms / 1000) ** 2 / 8 * 100, 2)
    return {
        "Athlete": name, "Date": date, "Source": SOURCE_PLATFORM, "Device": device, "BW_kg": bw,
        "CMJ_cm": height, "CMJ_flight_ms": flight_ms, "DJ_cm": dj_cm, "DJ_tc_ms": tc_ms,
        "DJ_drop_height_cm": 30.0, "IMTP_N": imtp_n,
    }


def _raw_takes() -> pd.DataFrame:
    takes = [
        _take(name, "2026-10-10", ERA_INVOLUTION_STRAPS, flight_ms=520.0 + 8 * index,
              dj_cm=26.0 + index, tc_ms=230.0 - 4 * index, imtp_n=3000.0 + 60 * index)
        for index, name in enumerate(PARTNERS)
    ]
    for name in (COHORT, NO_SEX, LOW):
        takes += [
            _take(name, "2026-05-20", ERA_VALKYRIA_STRAPS, flight_ms=570.0, dj_cm=33.0, tc_ms=206.0, imtp_n=3235.0, bw=86.9),
            _take(name, "2026-10-08", ERA_INVOLUTION_STRAPS, flight_ms=614.0, dj_cm=36.0, tc_ms=178.0, imtp_n=3491.0, bw=87.5),
        ]
    return pd.DataFrame(takes)


def _profiles() -> pd.DataFrame:
    rows = []
    for name in PARTNERS + [COHORT, NO_SEX, LOW]:
        rows.append({
            "Athlete": name,
            "Sexo": "" if name == NO_SEX else "Masculino",
            "Deporte": "Fútbol",
            "Nivel": "Recreativo",
            "Objetivo_primario": "Potencia",
        })
    return pd.DataFrame(rows)


def _raw() -> pd.DataFrame:
    return pd.DataFrame([
        {"Athlete": name, "Assigned Date": day, "Completed Date": day, "Exercise Name": "Sentadilla", "Set Number": 1}
        for name in RPE_DAYS
        for day in SESSIONS
    ])


def _rpe() -> pd.DataFrame:
    return pd.DataFrame([
        {"Athlete": name, "Date": day, "RPE": 6, "Duration_min": 60 + 5 * (day.dayofyear % 4),
         "sRPE": 6.0 * (60 + 5 * (day.dayofyear % 4))}
        for name, days in RPE_DAYS.items()
        for day in days
    ])


def _wellness() -> pd.DataFrame:
    days = pd.date_range(TODAY - pd.Timedelta(days=90), TODAY - pd.Timedelta(days=1), freq="3D")
    return pd.DataFrame([
        {"Athlete": COHORT, "Date": day, "Sueno_hs": 7.5 + (day.day % 3) * 0.3, "Estres": 4, "Dolor": 2,
         "Wellness_Score": 21.0 + (day.day % 4)}
        for day in days
    ])


def production_state(store_dir: Path) -> dict[str, object]:
    """El snapshot que arma Atleta > Recorrido en la app, con los frames de produccion.

    Saltos y perfiles pasan por el store local (`save_dataset` +
    `read_full_dataset`, que prepara los saltos SIN perfil, como la sesion).
    Despues, lo mismo que `_render_athlete_journey_tab`: `jump_df` recortado a
    la fuente elegida en Resumen (plataforma) y los modelos de carga.
    """
    import local_store
    from local_store import build_load_models

    with mock.patch.object(local_store, "STORE_DIR", store_dir), \
            mock.patch.object(local_store, "ATHLETE_REGISTRY_PATH", store_dir / "athletes.csv"), \
            mock.patch.object(local_store, "LEGACY_STORE_DIR", store_dir / "legacy"):
        local_store.save_dataset("jump_df", _raw_takes())
        local_store.save_dataset("athlete_profile_df", _profiles())
        session_jump_df = local_store.read_full_dataset("jump_df")
        session_profile_df = local_store.read_full_dataset("athlete_profile_df")
    raw, rpe = _raw(), _rpe()
    acwr_dict, mono_dict = build_load_models(rpe, weeks=None, raw_df=raw)
    return {
        "jump_df": filter_jump_by_source(session_jump_df, SOURCE_PLATFORM),
        "athlete_profile_df": session_profile_df,
        "rpe_df": rpe,
        "raw_df": raw,
        "wellness_df": _wellness(),
        "acwr_dict": acwr_dict,
        "mono_dict": mono_dict,
    }


def _step(journey: dict, step_id: str) -> dict:
    return next(step for step in journey["steps"] if step["id"] == step_id)


def _nodes(step: dict) -> dict[str, object]:
    return {node["label"]: node["value"] for node in step["nodes"]}


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class _StoreCase(unittest.TestCase):
    """Un store temporal y el estado de produccion, armados una vez por clase."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = Path(tempfile.mkdtemp(prefix="journey_store_"))
        cls.state = production_state(cls._tmp / "store")
        cls.journeys: dict[str, dict] = {}
        with frozen_app_now(TODAY + pd.Timedelta(hours=12)):
            for name in (COHORT, NO_SEX, LOW):
                cls.journeys[name] = aj.build_athlete_journey_from_state(dict(cls.state), name, today=TODAY)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def _fresh_state(self) -> dict[str, object]:
        # `_professional_jump_history` memoiza en el dict: cada lectura con uno nuevo.
        return dict(self.state)


class ProductionFramesTest(_StoreCase):
    def test_session_jump_df_has_no_cohort_z(self) -> None:
        """Precondicion del bug: el frame de sesion (sin perfil) no trae z de cohorte."""
        frame = self.state["jump_df"]
        row = frame[frame["Athlete"] == COHORT].sort_values("Date").iloc[-1]
        self.assertTrue(pd.isna(pd.to_numeric(pd.Series([row.get("CMJ_Z")]), errors="coerce").iloc[0]))


class ContractWithPdfTest(_StoreCase):
    """El recorrido dice lo mismo que el PDF profe para el mismo atleta y estado."""

    def _pdf_reference(self, athlete: str) -> dict[str, object]:
        state = self._fresh_state()
        with frozen_app_now(TODAY + pd.Timedelta(hours=12)):
            composite = rg._build_professional_composite_profile_payload(state, athlete)
            load_rows = dict(rg._build_professional_load_tolerance_payload(state, athlete, {})["rows"])
            coverage = rg.athlete_registration_coverage(state, athlete, TODAY)
        profile_row = composite.get("profile_row") if composite.get("state") != "missing" else None
        return {
            "z_rows": rg.radar_fallback_rows(profile_row) if profile_row is not None else [],
            "acwr_row": load_rows["ACWR EWMA"],
            "coverage": coverage,
        }

    def test_neuromuscular_profile_matches_pdf_z_table(self) -> None:
        pdf = self._pdf_reference(COHORT)
        step = _step(self.journeys[COHORT], "perfil_nm")
        self.assertTrue(pdf["z_rows"], "el atleta con cohorte tiene tabla de z en el PDF")
        self.assertEqual(step["status"], aj.STATUS_OK)
        nodes = _nodes(step)
        for row in pdf["z_rows"][: aj.MAX_PROFILE_AXES]:
            self.assertEqual(nodes[row["Variable"]], row["Comparación"])
        joined = " ".join(step["lines"])
        for row in pdf["z_rows"]:
            self.assertIn(f"{row['Variable']}: {row['Valor']} · {row['Comparación']}.", joined)
        self.assertNotIn("sin variables > 0.5", joined)

    def test_cohort_z_is_real_not_the_old_no_signal_reading(self) -> None:
        pdf = self._pdf_reference(COHORT)
        comparisons = " ".join(row["Comparación"] for row in pdf["z_rows"])
        # Ignacio esta por encima de sus 10 pares varones: z > +1 con su intervalo y n=11,
        # no la lectura "sin senal dominante" del frame sin cohorte.
        self.assertRegex(comparisons, r"\+1\.\d \(1\.\d a 2\.\d\), n=11")

    def test_acwr_matches_pdf_row(self) -> None:
        for athlete in (COHORT, NO_SEX, LOW):
            with self.subTest(athlete=athlete):
                pdf = self._pdf_reference(athlete)
                node = _nodes(_step(self.journeys[athlete], "carga"))["ACWR"]
                self.assertIsNotNone(node)
                # Gate: el PDF dice "No calculable (<motivo>)"; el nodo, el motivo.
                # Valor: el mismo texto con fecha y leyenda.
                self.assertIn(node, pdf["acwr_row"])

    def test_coverage_line_matches_pdf(self) -> None:
        for athlete in (COHORT, LOW):
            with self.subTest(athlete=athlete):
                coverage = self._pdf_reference(athlete)["coverage"]
                carga = " ".join(_step(self.journeys[athlete], "carga")["lines"])
                self.assertIn(f"RPE registrado en {coverage.pct:.0f}% de las sesiones de 28 días", carga)

    def test_same_lines_as_pdf_summary_pages(self) -> None:
        """Contra el PDF de verdad: las lineas de Perfil NM y Carga estan en sus paginas."""
        from pypdf import PdfReader

        for athlete in (COHORT, LOW):
            with self.subTest(athlete=athlete):
                with frozen_app_now(TODAY + pd.Timedelta(hours=12)):
                    pdf = rg.generate_visual_report_pdf(self._fresh_state(), athlete, "profe")
                text = _squash(" ".join(page.extract_text() or "" for page in PdfReader(BytesIO(pdf)).pages[:6]))
                for line in _step(self.journeys[athlete], "carga")["lines"]:
                    self.assertIn(_squash(line)[:60], text)
                for row in self._pdf_reference(athlete)["z_rows"]:
                    self.assertIn(row["Comparación"].split(" ")[0], text)


class LowCoverageTest(_StoreCase):
    def test_no_acwr_number_with_thirty_percent(self) -> None:
        step = _step(self.journeys[LOW], "carga")
        node = _nodes(step)["ACWR"]
        # PR X: el motivo del gate a su fecha (no el pedido de registro de hoy).
        self.assertEqual(node, "RPE en 30% de las sesiones al 20/11 (6/20), mínimo 70%")
        self.assertIsNone(re.search(r"\b\d\.\d\d\b", node), node)
        self.assertIn("RPE registrado en 30% de las sesiones de 28 días (6 de 20)", " ".join(step["lines"]))

    def test_coverage_line_reaches_today(self) -> None:
        hoy = " ".join(_step(self.journeys[LOW], "hoy")["lines"])
        self.assertIn("RPE registrado en 30%", hoy)
        self.assertIn("Registrá tu RPE en cada sesión", hoy)

    def test_full_coverage_is_not_noise_in_today(self) -> None:
        hoy = " ".join(_step(self.journeys[COHORT], "hoy")["lines"])
        self.assertNotIn("RPE registrado en 100%", hoy)

    def test_full_coverage_shows_dated_value(self) -> None:
        node = _nodes(_step(self.journeys[COHORT], "carga"))["ACWR"]
        # Ultima sesion el viernes 20/11, hoy domingo 22/11: el valor lleva su fecha.
        self.assertRegex(node, r"^ACWR al 20/11: \d\.\d\d")


class NoCohortTest(_StoreCase):
    def test_profile_nm_insufficient_with_reason(self) -> None:
        step = _step(self.journeys[NO_SEX], "perfil_nm")
        self.assertEqual(step["status"], aj.STATUS_INSUFFICIENT)
        self.assertIn("Sin cohorte de referencia: falta sexo en el perfil.", step["lines"])
        self.assertTrue(all(node["value"] is None for node in step["nodes"]))

    def test_no_generic_feedback_without_reading(self) -> None:
        joined = " ".join(_step(self.journeys[NO_SEX], "perfil_nm")["lines"])
        self.assertNotIn("Alto:", joined)
        self.assertNotIn("Fisiologico", joined)

    def test_pdf_has_no_z_table_either(self) -> None:
        state = self._fresh_state()
        readings = rg.professional_summary_readings(state, NO_SEX, today=TODAY)
        self.assertEqual(readings["profile_z_rows"], [])
        self.assertEqual(readings["profile_gap"], "falta sexo en el perfil")

    def test_reason_reaches_today(self) -> None:
        self.assertIn("Sin cohorte de referencia: falta sexo en el perfil.", _step(self.journeys[NO_SEX], "hoy")["lines"])


class SmallGroupTest(unittest.TestCase):
    def test_group_under_five_says_its_size(self) -> None:
        from modules.jump_analysis import _prepare_jump_df
        from modules.reference_engine import comparison_group_gap

        takes = _raw_takes()
        keep = set(PARTNERS[:2]) | {COHORT}
        takes = takes[takes["Athlete"].isin(keep)]
        profiles = _profiles()
        profiles = profiles[profiles["Athlete"].isin(keep)]
        prepared = _prepare_jump_df(takes, profiles)
        gap = comparison_group_gap(prepared, profiles, COHORT)
        self.assertEqual(gap, "grupo de varones con 3 atleta(s) evaluados (mínimo 5 para percentil, 8 para z)")


class StructuredAlertsTest(_StoreCase):
    def test_today_uses_codes_not_text(self) -> None:
        readings = rg.professional_summary_readings(self._fresh_state(), LOW, today=TODAY)
        codes = {item.code for item in readings["load_items"]}
        self.assertIn(psum.LOAD_RPE_COVERAGE, codes)
        self.assertIn(psum.LOAD_SESSIONS, codes)
        hoy = _step(self.journeys[LOW], "hoy")["lines"]
        sessions_text = next(item.text for item in readings["load_items"] if item.code == psum.LOAD_SESSIONS)
        self.assertNotIn(sessions_text, hoy)

    def test_text_api_unchanged_for_the_pdf(self) -> None:
        # `today` es la fecha del reporte: la lectura de carga (anexo) usa el reloj de la app.
        with frozen_app_now(TODAY + pd.Timedelta(hours=12)):
            readings = rg.professional_summary_readings(self._fresh_state(), COHORT, today=TODAY)
        self.assertEqual(
            psum.data_quality_alerts(readings["history"], readings["delta_df"], today=TODAY),
            [item.text for item in readings["alert_items"]],
        )
        self.assertEqual(
            psum.weekly_load_lines(readings["weekly"], readings["rpe_history"], COHORT,
                                   coverage=readings["coverage"], acwr=readings["acwr"],
                                   load_line=readings["load_readout"]["load_line"]),
            [item.text for item in readings["load_items"]],
        )

    def test_cross_era_alert_reaches_today(self) -> None:
        hoy = " ".join(_step(self.journeys[COHORT], "hoy")["lines"])
        self.assertIn("Valkyria con straps → Involution con straps", hoy)


class JourneyShapeTests(_StoreCase):
    def test_six_steps_in_fixed_order(self) -> None:
        for journey in self.journeys.values():
            self.assertEqual([step["id"] for step in journey["steps"]], STEP_IDS)
            for step in journey["steps"]:
                self.assertIn(step["status"], {aj.STATUS_OK, aj.STATUS_INSUFFICIENT})
                self.assertTrue(step["title"])
                self.assertIsInstance(step["lines"], list)
                self.assertIsInstance(step["nodes"], list)

    def test_payload_is_json_serializable(self) -> None:
        for journey in self.journeys.values():
            json.dumps(journey)

    def test_profile_and_evaluation_steps(self) -> None:
        journey = self.journeys[COHORT]
        self.assertEqual(_nodes(_step(journey, "perfil"))["Objetivo"], "Potencia")
        evaluation = _step(journey, "evaluacion")
        self.assertRegex(_nodes(evaluation)["CMJ"], r"^\d+\.\d cm$")
        self.assertIn("08/10/2026", " ".join(evaluation["lines"]))
        self.assertTrue(any("CMJ" in line and "→" in line for line in evaluation["lines"]))

    def test_wellness_step_uses_personal_band(self) -> None:
        step = _step(self.journeys[COHORT], "bienestar")
        self.assertEqual(step["status"], aj.STATUS_OK)
        self.assertIn("/30", " ".join(step["lines"]))


class JourneyWithoutDataTests(unittest.TestCase):
    def setUp(self) -> None:
        with frozen_app_now(TODAY + pd.Timedelta(hours=12)):
            self.journey = aj.build_athlete_journey_from_state({}, "Sin Datos", today=TODAY)

    def test_every_data_step_is_insufficient(self) -> None:
        for step_id in STEP_IDS[:-1]:
            self.assertEqual(_step(self.journey, step_id)["status"], aj.STATUS_INSUFFICIENT, step_id)

    def test_no_value_is_invented(self) -> None:
        for step in self.journey["steps"]:
            for node in step["nodes"]:
                self.assertIsNone(node["value"], (step["id"], node))

    def test_insufficient_steps_say_why(self) -> None:
        for step_id in STEP_IDS[:-1]:
            lines = " ".join(_step(self.journey, step_id)["lines"])
            self.assertRegex(lines, re.compile(r"\bSin\b|\bsin\b"), step_id)

    def test_today_step_lists_what_is_missing(self) -> None:
        lines = " ".join(_step(self.journey, "hoy")["lines"])
        self.assertIn("evaluación", lines.lower())


if __name__ == "__main__":
    unittest.main()
