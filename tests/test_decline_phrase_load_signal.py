"""La frase "Las caídas en X no coinciden con una señal de carga marcada" del PDF profe.

Sale solo si la lectura de carga (risk_line) no marca una senal: hoy, solo la
monotonia alta ("homogénea ... por monotonía"). "En ascenso" (cambio semanal
> 10%) no es senal: se comporta como en main (la frase de caidas sale y "No
escalar densidad" no). El ACWR no la decide: es contexto, sin zonas ni umbrales (Impellizzeri et al.
2020). Antes la condicion buscaba "riesgo", "subdosificada" o "alta", que
venian de las ramas de ACWR > 1.5 y < 0.8 de risk_line; sin esas ramas la
condicion se cumplia casi siempre.

Escenario sintetico con cobertura de RPE completa y caidas en las
evaluaciones del 09/12: Ana con ACWR > 1.5 y Bruno con ACWR < 0.8.
"""

from __future__ import annotations

import importlib
import os
import re
import shutil
import unittest
import uuid
from io import BytesIO
from pathlib import Path
from unittest import mock

import pandas as pd
from pypdf import PdfReader
from streamlit.testing.v1 import AppTest

from modules import report_generator as rg
from modules.app_clock import frozen_app_now
from tests.test_closed_week_default import THURSDAY, _seed
from tests.test_hoy_daily_measures import _align_raw_dates

ROOT = Path(__file__).resolve().parent.parent
APP_PY = ROOT / "app.py"
TMP_ROOT = Path(__file__).resolve().parent / ".tmp_decline_phrase"
SNAPSHOT_KEYS = (
    "rpe_df", "wellness_df", "completion_df", "rep_load_df", "raw_df", "prepared_raw_df", "session_notes_df",
    "maxes_df", "jump_df", "athlete_profile_df",
)
HIGH, LOW = "Ana Lopez", "Bruno Alvarez"
NO_SIGNAL_PHRASE = "no coinciden con una señal de carga marcada; conviene recontrolarlas antes de sobrerreaccionar."
NO_ESCALAR = "No escalar densidad ni volumen mientras"


def _extreme_store(store: Path) -> None:
    """Cobertura completa; Ana con ACWR alto, Bruno con ACWR bajo; ambos con caidas el 09/12."""
    _seed(store, THURSDAY)
    _align_raw_dates(store)
    # 4.a sesion (martes 01/12): la semana analizada (30/11-06/12) llega a 4
    # sesiones, la monotonia es calculable y risk_line pasa por las lecturas de carga.
    raw = pd.read_csv(store / "raw_workouts_history.csv")
    dates = [c for c in ("Assigned Date", "Completed Date", "Fecha_sesion", "Date") if c in raw.columns]
    monday = raw["Athlete"].isin([HIGH, LOW]) & (pd.to_datetime(raw["Assigned Date"]) == pd.Timestamp("2026-11-30"))
    extra = raw[monday].copy()
    for column in dates:
        extra[column] = "2026-12-01"
    if "WorkoutId" in extra.columns:
        extra["WorkoutId"] = extra["WorkoutId"].astype(str) + "-mar"
    pd.concat([raw, extra], ignore_index=True).to_csv(store / "raw_workouts_history.csv", index=False)
    rpe = pd.read_csv(store / "rpe_history.csv")
    extra_rpe = rpe[rpe["Athlete"].isin([HIGH, LOW]) & (pd.to_datetime(rpe["Date"]) == pd.Timestamp("2026-11-30"))].copy()
    extra_rpe["Date"] = "2026-12-01"
    rpe = pd.concat([rpe, extra_rpe], ignore_index=True)
    # Ultimos 7 dias: x3 para Ana (ACWR > 1.5), x0.15 para Bruno (ACWR < 0.8).
    last7 = pd.to_datetime(rpe["Date"]) >= pd.Timestamp("2026-12-04")
    for athlete, factor in ((HIGH, 3.0), (LOW, 0.15)):
        rows = last7 & (rpe["Athlete"] == athlete)
        rpe.loc[rows, "sRPE"] = (rpe.loc[rows, "sRPE"] * factor).round(0)
    rpe.to_csv(store / "rpe_history.csv", index=False)
    # Caidas: la evaluacion del 09/12 un 12% por debajo.
    evaluations = pd.read_csv(store / "evaluations_history.csv")
    rows = evaluations["Athlete"].isin([HIGH, LOW]) & (evaluations["Date"] == "2026-12-09")
    for column in ("CMJ_cm", "SJ_cm", "DJ_cm", "IMTP_N"):
        evaluations.loc[rows, column] = (evaluations.loc[rows, column] * 0.88).round(2)
    evaluations.to_csv(store / "evaluations_history.csv", index=False)


def _pdf_text(pdf: bytes | None) -> str:
    text = " ".join(page.extract_text() or "" for page in PdfReader(BytesIO(pdf or b"")).pages)
    return re.sub(r"\s+", " ", text)


class LoadSignalTextsTest(unittest.TestCase):
    """Todos los textos que puede tomar risk_line con la carga evaluable."""

    def test_only_high_monotony_marks_a_signal(self):
        self.assertTrue(rg._load_reading_marks_signal(rg.LOAD_SIGNAL_MONOTONY_TEXT))
        # Con un prefijo de "no evaluable" la senal sigue reconociendose.
        self.assertTrue(rg._load_reading_marks_signal(f"No evaluable: motivo. {rg.LOAD_SIGNAL_MONOTONY_TEXT}"))
        for text in (
            rg.LOAD_SIGNAL_RISING_TEXT,  # la regla del 10% semanal no gana alcance
            "ACWR, monotonía y strain disponibles: lectura conservadora compatible con control de carga si el wellness y la calidad de sesión acompañan.",
            "La carga reciente parece estable y compatible con seguimiento normal del bloque.",
            "Faltan datos para valorar la tolerancia de carga.",
            "La semana actual sigue abierta; usar el acumulado parcial solo como señal operativa.",
            "Solo 3 sesión(es) con sRPE en la semana analizada: la monotonía y el strain no son interpretables con tan pocos días (la SD queda fija por aritmética, no refleja homogeneidad real).",
            "",
            None,
        ):
            with self.subTest(texto=text):
                self.assertFalse(rg._load_reading_marks_signal(text))


class DeclinePhraseWithExtremeAcwrTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._original = os.environ.get("THRESHOLD_STORE_DIR")
        cls.tmp = TMP_ROOT / uuid.uuid4().hex[:8]
        store = cls.tmp / "store"
        store.mkdir(parents=True)
        os.environ["THRESHOLD_STORE_DIR"] = str(store)
        _extreme_store(store)
        import local_store

        importlib.reload(local_store)
        cls.readout: dict[str, dict] = {}
        cls.pdf: dict[str, str] = {}
        cls.practical: dict[str, list[str]] = {}
        original = rg._professional_decision_practical_lines
        with frozen_app_now(THURSDAY):
            at = AppTest.from_file(str(APP_PY), default_timeout=300).run()
            assert not at.exception, at.exception
            state = {key: at.session_state[key] for key in SNAPSHOT_KEYS if key in at.session_state}
            for key in ("acwr_dict", "mono_dict", "weekly_summaries"):
                state[key] = at.session_state[key] or {}
            for athlete in (HIGH, LOW):
                cls.readout[athlete] = rg.athlete_load_readout(dict(state), athlete)
                captured: list[tuple[tuple, dict]] = []

                def spy(*args, **kwargs):
                    captured.append((args, kwargs))
                    return original(*args, **kwargs)

                with mock.patch.object(rg, "_professional_decision_practical_lines", spy):
                    cls.pdf[athlete] = _pdf_text(rg.generate_visual_report_pdf(dict(state), athlete, "profe"))
                # "No escalar densidad" vive en la rama de variable rezagada clara:
                # mismos argumentos reales, con esa rama forzada.
                args, kwargs = captured[-1]
                kwargs = {**kwargs, "has_clear_lagging": True, "feedback": {**kwargs["feedback"], "low": "IMTP."}}
                cls.practical[athlete] = original(*args, **kwargs)

    @classmethod
    def tearDownClass(cls) -> None:
        if cls._original is None:
            os.environ.pop("THRESHOLD_STORE_DIR", None)
        else:
            os.environ["THRESHOLD_STORE_DIR"] = cls._original
        import local_store

        importlib.reload(local_store)
        shutil.rmtree(cls.tmp, ignore_errors=True)
        if TMP_ROOT.exists() and not any(TMP_ROOT.iterdir()):
            TMP_ROOT.rmdir()

    def test_scenario(self):
        # Cobertura >= 70%, ACWR abierto y extremo, y caidas visibles en el PDF.
        for athlete, check in ((HIGH, lambda v: v > 1.5), (LOW, lambda v: v < 0.8)):
            with self.subTest(atleta=athlete):
                readout = self.readout[athlete]
                self.assertGreaterEqual(readout["rpe_pct"], 70.0)
                self.assertFalse(readout["acwr"]["gated"])
                self.assertTrue(check(float(readout["acwr"]["value"])), readout["acwr"])
                self.assertIn("Las caídas en", self.pdf[athlete])

    def test_rising_load_behaves_like_main(self):
        # Ana: carga en ascenso (y ACWR > 1.5). No es senal: la frase de caidas
        # sale y "No escalar densidad" no, como en main con "en ascenso".
        self.assertEqual(self.readout[HIGH]["final_reading"], rg.LOAD_SIGNAL_RISING_TEXT)
        self.assertIn(NO_SIGNAL_PHRASE, self.pdf[HIGH])
        self.assertFalse(any(line.startswith(NO_ESCALAR) for line in self.practical[HIGH]), self.practical[HIGH])

    def test_low_acwr_without_signal_has_the_phrase(self):
        # Bruno: lectura conservadora, sin senal: la frase sale aunque el ACWR sea bajo.
        self.assertFalse(rg._load_reading_marks_signal(self.readout[LOW]["final_reading"]))
        self.assertIn(NO_SIGNAL_PHRASE, self.pdf[LOW])
        self.assertFalse(any(line.startswith(NO_ESCALAR) for line in self.practical[LOW]), self.practical[LOW])

    def test_no_out_of_range_wording(self):
        for athlete in (HIGH, LOW):
            with self.subTest(atleta=athlete):
                self.assertNotIn("fuera de rango", self.pdf[athlete])


if __name__ == "__main__":
    unittest.main()
