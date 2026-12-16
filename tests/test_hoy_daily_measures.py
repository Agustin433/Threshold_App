"""Hoy: el ACWR EWMA y la lectura de carga son medidas DIARIAS, a hoy por defecto.

Con la semana de referencia nueva (ultima cerrada), la tabla de carga de Hoy
mostraba por defecto el ACWR del domingo pasado y perdia la columna
"Lectura de carga (PDF)". El ACWR no es una suma semanal: no tiene sesgo de
semana parcial. Regla:
- semana en curso o semana por defecto: ACWR a hoy (`present=True`) y lectura
  de carga (la linea "Carga:" del PDF profe);
- cualquier otra semana cerrada elegida a mano: ACWR al domingo de esa semana
  (`present=False`) y sin la columna de lectura (como en main).

Los esperados salen de las mismas funciones que envuelve app.py
(`_acwr_reading_for` -> `professional_acwr_reading`, `_load_readout_for` ->
`athlete_load_readout`) con el mismo snapshot de sesion.
"""

from __future__ import annotations

import importlib
import os
import shutil
import unittest
import uuid
from contextlib import ExitStack
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from modules import report_generator as rg
from modules.app_clock import app_today, frozen_app_now
from tests.test_closed_week_default import CLOSED_WEEK, CURRENT_WEEK, MONDAY, THURSDAY, _seed
from tests.test_dashboard_load_contract import _hoy_table

ROOT = Path(__file__).resolve().parent.parent
APP_PY = ROOT / "app.py"
TMP_ROOT = Path(__file__).resolve().parent / ".tmp_hoy_daily"
ACWR = "ACWR EWMA (contexto)"
READING = "Lectura de carga (PDF)"
OLDER_CLOSED_WEEK = CLOSED_WEEK - pd.Timedelta(days=7)
SNAPSHOT_KEYS = (
    "rpe_df", "wellness_df", "completion_df", "rep_load_df", "raw_df", "prepared_raw_df", "session_notes_df",
    "maxes_df", "jump_df", "athlete_profile_df",
)


def row_monotony(case, name: str) -> str:
    """Texto de monotonia de la semana de referencia (el del anexo del PDF)."""
    weekly = case.at.session_state["weekly_summaries"]["weekly_load"].copy()
    weekly["week_start"] = pd.to_datetime(weekly["week_start"]).dt.normalize()
    sessions = weekly.loc[weekly["week_start"].eq(CLOSED_WEEK) & weekly["Athlete"].eq(name), "sessions_count"]
    return rg.week_monotony_strain(case._state(), name, CLOSED_WEEK, sessions.iloc[0] if len(sessions) else None)[0]


def _span(row: pd.Series) -> str | None:
    """Mensaje unico de una fila bloqueada (el parser deja NaN si no hay)."""
    value = row["_span"]
    return None if value is None or pd.isna(value) else str(value)


def _align_raw_dates(store: Path) -> None:
    """Completado = dia asignado: cobertura de RPE completa (filas sin bloquear)."""
    path = store / "raw_workouts_history.csv"
    raw = pd.read_csv(path)
    for column in ("Completed Date", "Fecha_sesion", "Date"):
        if column in raw.columns:
            raw[column] = raw["Assigned Date"]
    raw.to_csv(path, index=False)


class _DailyMeasuresCase(unittest.TestCase):
    NOW = THURSDAY
    ALIGN_RAW = False

    @classmethod
    def setUpClass(cls) -> None:
        cls._stack = ExitStack()
        cls._original = os.environ.get("THRESHOLD_STORE_DIR")
        cls.tmp = TMP_ROOT / uuid.uuid4().hex[:8]
        store = cls.tmp / "store"
        store.mkdir(parents=True)
        os.environ["THRESHOLD_STORE_DIR"] = str(store)
        _seed(store, cls.NOW)
        if cls.ALIGN_RAW:
            _align_raw_dates(store)
        import local_store

        importlib.reload(local_store)
        cls._stack.enter_context(frozen_app_now(cls.NOW))
        cls.at = AppTest.from_file(str(APP_PY), default_timeout=300).run()
        assert not cls.at.exception, cls.at.exception

    @classmethod
    def tearDownClass(cls) -> None:
        cls._stack.close()
        if cls._original is None:
            os.environ.pop("THRESHOLD_STORE_DIR", None)
        else:
            os.environ["THRESHOLD_STORE_DIR"] = cls._original
        shutil.rmtree(cls.tmp, ignore_errors=True)
        if TMP_ROOT.exists() and not any(TMP_ROOT.iterdir()):
            TMP_ROOT.rmdir()

    def _state(self) -> dict[str, object]:
        """El snapshot de `_current_report_state_snapshot` (lo que usan los envoltorios de app.py)."""
        session = self.at.session_state
        state = {key: session[key] if key in session else None for key in SNAPSHOT_KEYS}
        state["acwr_dict"] = (session["acwr_dict"] if "acwr_dict" in session else None) or {}
        state["mono_dict"] = (session["mono_dict"] if "mono_dict" in session else None) or {}
        state["weekly_summaries"] = (session["weekly_summaries"] if "weekly_summaries" in session else None) or {}
        return state

    def _select(self, week: pd.Timestamp) -> None:
        box = self.at.selectbox(key="decision_week")
        index = next(i for i, label in enumerate(box.options) if label.startswith(f"{week:%d/%m}"))
        box.select_index(index).run()
        self.assertFalse(self.at.exception, self.at.exception)
        self.assertEqual(pd.Timestamp(self.at.selectbox(key="decision_week").value).normalize(), week)

    def _assert_daily_measures_today(self, *, current_week: bool) -> None:
        table = _hoy_table(self.at)
        self.assertIn(READING, table.columns)
        state = self._state()
        checked = 0
        for _, row in table.iterrows():
            name = str(row["Atleta"]).split("  ")[0]
            acwr = rg.professional_acwr_reading(dict(state), name, reference_date=app_today(), present=True)
            load_line = rg.athlete_load_readout(dict(state), name)["load_line"]
            with self.subTest(athlete=name):
                if _span(row):
                    # Fila bloqueada: un solo mensaje (la linea "Carga:"), como en main.
                    # En la semana de referencia solo si monotonia y strain no tienen numero.
                    if current_week:
                        self.assertEqual(_span(row), load_line or acwr["display"])
                    else:
                        # Semana cerrada: la linea "Carga:" y el motivo de su monotonia.
                        self.assertTrue(_span(row).startswith(load_line or acwr["display"]), _span(row))
                        self.assertIn(row_monotony(self, name), _span(row))
                    if not current_week:
                        self.assertTrue(acwr["gated"] or rg.athlete_load_readout(dict(state), name)["block"].code)
                else:
                    self.assertEqual(row[ACWR], acwr["display"])
                    self.assertEqual(row[READING], load_line or "—")
                checked += 1
        self.assertGreater(checked, 0)
        captions = " ".join(str(c.value) for c in self.at.caption)
        self.assertIn(f"ACWR EWMA al {app_today():%d/%m} (hoy)", captions)


class ThursdayDefaultWeekTest(_DailyMeasuresCase):
    """Jueves 10/12, vista por defecto (semana de referencia 30/11): ACWR a hoy y lectura."""

    def test_default_is_the_reference_week(self):
        self.assertEqual(pd.Timestamp(self.at.selectbox(key="decision_week").value).normalize(), CLOSED_WEEK)

    def test_acwr_and_reading_are_today(self):
        self._assert_daily_measures_today(current_week=False)

    def test_monotony_and_strain_stay_of_the_selected_week(self):
        state = self._state()
        table = _hoy_table(self.at)
        weekly = self.at.session_state["weekly_summaries"]["weekly_load"].copy()
        weekly["week_start"] = pd.to_datetime(weekly["week_start"]).dt.normalize()
        for _, row in table.iterrows():
            name = str(row["Atleta"]).split("  ")[0]
            sessions = weekly.loc[weekly["week_start"].eq(CLOSED_WEEK) & weekly["Athlete"].eq(name), "sessions_count"]
            expected = rg.week_monotony_strain(dict(state), name, CLOSED_WEEK, sessions.iloc[0] if len(sessions) else None)
            with self.subTest(athlete=name):
                if _span(row):
                    # Mensaje unico solo si la semana no tiene monotonia/strain con numero.
                    self.assertFalse(any(text.replace(".", "", 1).isdigit() for text in expected), expected)
                else:
                    self.assertEqual((row["Monotonía"], row["Strain"]), expected)


class ThursdayDefaultWeekCoveredTest(ThursdayDefaultWeekTest):
    """Igual que el anterior con cobertura de RPE completa: ACWR y lectura en su celda."""

    ALIGN_RAW = True

    def test_rows_are_not_blocked(self):
        table = _hoy_table(self.at)
        self.assertTrue(table["_span"].isna().all(), table["_span"].tolist())
        self.assertTrue(table[ACWR].str.contains(r"\d", regex=True).all(), table[ACWR].tolist())


class ThursdayCurrentWeekTest(_DailyMeasuresCase):
    """Jueves 10/12 eligiendo la semana en curso: igual que en main."""

    def test_acwr_and_reading_are_today(self):
        self._select(CURRENT_WEEK)
        self._assert_daily_measures_today(current_week=True)


class ThursdayOlderClosedWeekTest(_DailyMeasuresCase):
    """Jueves 10/12 eligiendo una semana cerrada mas vieja (23/11): igual que en main."""

    def test_acwr_at_that_sunday_without_reading(self):
        self._select(OLDER_CLOSED_WEEK)
        table = _hoy_table(self.at)
        self.assertNotIn(READING, table.columns)
        state = self._state()
        sunday = OLDER_CLOSED_WEEK + pd.Timedelta(days=6)
        checked = 0
        for _, row in table.iterrows():
            name = str(row["Atleta"]).split("  ")[0]
            acwr = rg.professional_acwr_reading(dict(state), name, reference_date=sunday, present=False)
            with self.subTest(athlete=name):
                if _span(row):
                    self.assertTrue(_span(row).startswith(str(acwr["text"])), _span(row))
                else:
                    self.assertEqual(row[ACWR], acwr["display"])
                checked += 1
        self.assertGreater(checked, 0)
        captions = " ".join(str(c.value) for c in self.at.caption)
        self.assertIn(f"ACWR EWMA al {sunday:%d/%m} (domingo de la semana elegida)", captions)


class MondayDefaultWeekTest(_DailyMeasuresCase):
    """Lunes 07/12, vista por defecto: ACWR a hoy y lectura."""

    NOW = MONDAY

    def test_acwr_and_reading_are_today(self):
        self.assertEqual(pd.Timestamp(self.at.selectbox(key="decision_week").value).normalize(), CLOSED_WEEK)
        self._assert_daily_measures_today(current_week=False)


if __name__ == "__main__":
    unittest.main()
