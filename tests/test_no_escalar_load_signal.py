"""'No escalar densidad ni volumen mientras ...' sale solo si la lectura de carga marca una senal.

Senal = monotonia alta (`_load_reading_marks_signal`, la misma regla que la
frase de caidas en sentido contrario). "En ascenso" no es senal (ver
test_decline_phrase_load_signal). Antes buscaba
"riesgo", "precaucion" o "alto" en risk_line: textos de las zonas y de las
ramas de ACWR que se quitaron.

Escenario sintetico con cobertura de RPE completa: Carla entrena los 7 dias de
la semana analizada con cargas parecidas (monotonia alta, risk_line de
monotonia) y Elena tiene la semana tipica (sin senal). La lectura de carga y
los demas argumentos son los reales del PDF profe; la frase vive en la rama de
"variable rezagada clara", que se fuerza con una variable rezagada.
"""

from __future__ import annotations

import importlib
import os
import shutil
import unittest
import uuid
from pathlib import Path
from unittest import mock

import pandas as pd
from streamlit.testing.v1 import AppTest

from modules import report_generator as rg
from modules.app_clock import frozen_app_now
from tests.test_closed_week_default import THURSDAY, _seed
from tests.test_hoy_daily_measures import _align_raw_dates

ROOT = Path(__file__).resolve().parent.parent
APP_PY = ROOT / "app.py"
TMP_ROOT = Path(__file__).resolve().parent / ".tmp_no_escalar"
SNAPSHOT_KEYS = (
    "rpe_df", "wellness_df", "completion_df", "rep_load_df", "raw_df", "prepared_raw_df", "session_notes_df",
    "maxes_df", "jump_df", "athlete_profile_df",
)
MONOTONY, NO_SIGNAL = "Carla Romero", "Elena Ruiz"
PHRASE = "No escalar densidad ni volumen mientras"
PHRASE_END = "siga marcando una señal en la lectura de carga."


def _monotony_store(store: Path) -> None:
    """Cobertura completa; Carla entrena todos los dias de la semana 30/11-06/12 con cargas parecidas."""
    _seed(store, THURSDAY)
    _align_raw_dates(store)
    raw = pd.read_csv(store / "raw_workouts_history.csv")
    dates = [c for c in ("Assigned Date", "Completed Date", "Fecha_sesion", "Date") if c in raw.columns]
    monday = (raw["Athlete"] == MONOTONY) & (pd.to_datetime(raw["Assigned Date"]) == pd.Timestamp("2026-11-30"))
    rpe = pd.read_csv(store / "rpe_history.csv")
    monday_rpe = (rpe["Athlete"] == MONOTONY) & (pd.to_datetime(rpe["Date"]) == pd.Timestamp("2026-11-30"))
    raw_parts, rpe_parts = [raw], [rpe]
    for index, day in enumerate(pd.date_range("2026-12-01", "2026-12-06")):
        if day.weekday() in (2, 4):
            continue  # miercoles y viernes ya tienen sesion
        extra = raw[monday].copy()
        for column in dates:
            extra[column] = day.strftime("%Y-%m-%d")
        if "WorkoutId" in extra.columns:
            extra["WorkoutId"] = extra["WorkoutId"].astype(str) + f"-{index}"
        raw_parts.append(extra)
        extra_rpe = rpe[monday_rpe].copy()
        extra_rpe["Date"] = day.strftime("%Y-%m-%d")
        rpe_parts.append(extra_rpe)
    pd.concat(raw_parts, ignore_index=True).to_csv(store / "raw_workouts_history.csv", index=False)
    rpe = pd.concat(rpe_parts, ignore_index=True)
    week = (
        (rpe["Athlete"] == MONOTONY)
        & (pd.to_datetime(rpe["Date"]) >= pd.Timestamp("2026-11-30"))
        & (pd.to_datetime(rpe["Date"]) <= pd.Timestamp("2026-12-06"))
    )
    rpe.loc[week, "sRPE"] = [400.0, 420.0, 410.0, 400.0, 415.0, 405.0, 410.0][: int(week.sum())]
    rpe.to_csv(store / "rpe_history.csv", index=False)


class NoEscalarPhraseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._original = os.environ.get("THRESHOLD_STORE_DIR")
        cls.tmp = TMP_ROOT / uuid.uuid4().hex[:8]
        store = cls.tmp / "store"
        store.mkdir(parents=True)
        os.environ["THRESHOLD_STORE_DIR"] = str(store)
        _monotony_store(store)
        import local_store

        importlib.reload(local_store)
        cls.readout: dict[str, dict] = {}
        cls.lines: dict[str, list[str]] = {}
        original = rg._professional_decision_practical_lines
        with frozen_app_now(THURSDAY):
            at = AppTest.from_file(str(APP_PY), default_timeout=300).run()
            assert not at.exception, at.exception
            state = {key: at.session_state[key] for key in SNAPSHOT_KEYS if key in at.session_state}
            for key in ("acwr_dict", "mono_dict", "weekly_summaries"):
                state[key] = at.session_state[key] or {}
            for athlete in (MONOTONY, NO_SIGNAL):
                cls.readout[athlete] = rg.athlete_load_readout(dict(state), athlete)
                captured: list[tuple[tuple, dict]] = []

                def spy(*args, **kwargs):
                    captured.append((args, kwargs))
                    return original(*args, **kwargs)

                with mock.patch.object(rg, "_professional_decision_practical_lines", spy):
                    rg.generate_visual_report_pdf(dict(state), athlete, "profe")
                assert captured, f"el PDF profe de {athlete} no armo las lineas practicas"
                args, kwargs = captured[-1]
                # La rama de la frase: una variable rezagada clara (IMTP).
                kwargs = {**kwargs, "has_clear_lagging": True, "feedback": {**kwargs["feedback"], "low": "IMTP."}}
                cls.lines[athlete] = original(*args, **kwargs)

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
        for athlete in (MONOTONY, NO_SIGNAL):
            with self.subTest(atleta=athlete):
                self.assertGreaterEqual(self.readout[athlete]["rpe_pct"], 70.0)
                self.assertFalse(self.readout[athlete]["acwr"]["gated"])
        self.assertEqual(self.readout[MONOTONY]["final_reading"], rg.LOAD_SIGNAL_MONOTONY_TEXT)
        self.assertFalse(rg._load_reading_marks_signal(self.readout[NO_SIGNAL]["final_reading"]))

    def test_high_monotony_gets_the_phrase(self):
        lines = [line for line in self.lines[MONOTONY] if line.startswith(PHRASE)]
        self.assertEqual(len(lines), 1, self.lines[MONOTONY])
        self.assertTrue(lines[0].endswith(PHRASE_END), lines[0])

    def test_no_signal_has_no_phrase(self):
        self.assertFalse(any(line.startswith(PHRASE) for line in self.lines[NO_SIGNAL]), self.lines[NO_SIGNAL])


if __name__ == "__main__":
    unittest.main()
