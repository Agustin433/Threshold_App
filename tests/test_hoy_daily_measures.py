"""Hoy: ACWR EWMA y "Lectura de carga (PDF)" en la tabla de carga semanal.

La semana de referencia (por defecto, la ultima cerrada) ES la semana que
analiza el PDF profe. Regla:
- semana en curso: como en main (ACWR a hoy con `present=True` y lectura de
  carga del PDF);
- semana de referencia: ACWR al domingo de esa semana con `present=False`
  (como cualquier semana cerrada en main, sin proyecciones) y la columna
  "Lectura de carga (PDF)" con la linea "Carga:" del PDF profe de esa misma
  semana; si para un atleta el PDF analiza otra semana, "—";
- semana cerrada mas vieja elegida a mano: como en main (ACWR a su domingo,
  `present=False`, sin la columna de lectura).
El encabezado de la columna ACWR dice a que fecha esta (data-asof).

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
PROJECTIONS = ("ACWR desde ~", "estable desde", "Registrá tu RPE")
SNAPSHOT_KEYS = (
    "rpe_df", "wellness_df", "completion_df", "rep_load_df", "raw_df", "prepared_raw_df", "session_notes_df",
    "maxes_df", "jump_df", "athlete_profile_df",
)


def _align_raw_dates(store: Path) -> None:
    """Completado = dia asignado: cobertura de RPE completa (filas sin bloquear)."""
    path = store / "raw_workouts_history.csv"
    raw = pd.read_csv(path)
    for column in ("Completed Date", "Fecha_sesion", "Date"):
        if column in raw.columns:
            raw[column] = raw["Assigned Date"]
    raw.to_csv(path, index=False)


def _span(row: pd.Series) -> str | None:
    """Mensaje unico de una fila bloqueada (el parser deja NaN si no hay)."""
    value = row["_span"]
    return None if value is None or pd.isna(value) else str(value)


def _cells(row: pd.Series) -> str:
    return " ".join(str(value) for value in row.values if value is not None and not pd.isna(value))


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

    def _table_html(self) -> str:
        return next(str(m.value) for m in self.at.markdown if 'data-table="hoy-carga-semanal"' in str(m.value))

    def _assert_closed_week(self, week: pd.Timestamp, *, with_reading: bool) -> int:
        """Semana cerrada: ACWR a su domingo sin proyecciones; lectura solo si `with_reading`."""
        sunday = week + pd.Timedelta(days=6)
        table = _hoy_table(self.at)
        self.assertEqual(READING in table.columns, with_reading)
        self.assertIn(f'data-asof="al {sunday:%d/%m}"', self._table_html())
        state = self._state()
        readings = 0
        for _, row in table.iterrows():
            name = str(row["Atleta"]).split("  ")[0]
            acwr = rg.professional_acwr_reading(dict(state), name, reference_date=sunday, present=False)
            with self.subTest(athlete=name):
                for projection in PROJECTIONS:
                    self.assertNotIn(projection, _cells(row))
                if _span(row):
                    # Como en main para semanas cerradas: el motivo del ACWR una sola vez.
                    self.assertTrue(_span(row).startswith(str(acwr["text"])), _span(row))
                    continue
                self.assertEqual(row[ACWR], acwr["display"])
                if with_reading:
                    readout = rg.athlete_load_readout(dict(state), name)
                    pdf_week = pd.to_datetime(str(readout["week_label"]).split(" - ")[0], dayfirst=True, errors="coerce")
                    if pd.notna(pdf_week) and pd.Timestamp(pdf_week).normalize() == week:
                        self.assertEqual(row[READING], readout["load_line"] or "—")
                        readings += 1
                    else:
                        self.assertEqual(row[READING], "—")
        return readings


class ThursdayDefaultWeekTest(_DailyMeasuresCase):
    """Jueves 10/12, vista por defecto (semana de referencia 30/11): ACWR al 06/12 y lectura del PDF."""

    def test_default_is_the_reference_week(self):
        self.assertEqual(pd.Timestamp(self.at.selectbox(key="decision_week").value).normalize(), CLOSED_WEEK)

    def test_acwr_at_sunday_and_pdf_reading(self):
        self._assert_closed_week(CLOSED_WEEK, with_reading=True)
        captions = " ".join(str(c.value) for c in self.at.caption)
        self.assertIn("ACWR EWMA al 06/12 (domingo de la semana elegida)", captions)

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
                    self.assertIn(expected[0], _span(row))
                else:
                    self.assertEqual((row["Monotonía"], row["Strain"]), expected)


class ThursdayDefaultWeekCoveredTest(_DailyMeasuresCase):
    """Jueves por defecto con cobertura de RPE completa: filas sin bloquear, ACWR y lectura en su celda."""

    ALIGN_RAW = True

    def test_rows_are_not_blocked_and_reading_is_the_pdf_line(self):
        table = _hoy_table(self.at)
        self.assertTrue(table["_span"].isna().all(), table["_span"].tolist())
        readings = self._assert_closed_week(CLOSED_WEEK, with_reading=True)
        self.assertGreater(readings, 0, "ninguna fila con la lectura del PDF de esa semana")
        self.assertTrue(table[ACWR].str.contains(r"\d", regex=True).all(), table[ACWR].tolist())


class ThursdayCurrentWeekTest(_DailyMeasuresCase):
    """Jueves 10/12 eligiendo la semana en curso: igual que en main."""

    def test_acwr_today_and_reading(self):
        self._select(CURRENT_WEEK)
        table = _hoy_table(self.at)
        self.assertIn(READING, table.columns)
        self.assertIn(f'data-asof="al {app_today():%d/%m}"', self._table_html())
        state = self._state()
        for _, row in table.iterrows():
            name = str(row["Atleta"]).split("  ")[0]
            acwr = rg.professional_acwr_reading(dict(state), name, reference_date=app_today(), present=True)
            load_line = rg.athlete_load_readout(dict(state), name)["load_line"]
            with self.subTest(athlete=name):
                if _span(row):
                    self.assertEqual(_span(row), load_line or acwr["display"])
                else:
                    self.assertEqual(row[ACWR], acwr["display"])
                    self.assertEqual(row[READING], load_line or "—")


class ThursdayOlderClosedWeekTest(_DailyMeasuresCase):
    """Jueves 10/12 eligiendo una semana cerrada mas vieja (23/11): igual que en main, sin lectura."""

    def test_acwr_at_that_sunday_without_reading(self):
        self._select(OLDER_CLOSED_WEEK)
        self._assert_closed_week(OLDER_CLOSED_WEEK, with_reading=False)


class MondayDefaultWeekTest(_DailyMeasuresCase):
    """Lunes 07/12, vista por defecto: lo mismo que el jueves, con su semana de referencia (30/11)."""

    NOW = MONDAY

    def test_acwr_at_sunday_and_pdf_reading(self):
        self.assertEqual(pd.Timestamp(self.at.selectbox(key="decision_week").value).normalize(), CLOSED_WEEK)
        self._assert_closed_week(CLOSED_WEEK, with_reading=True)


if __name__ == "__main__":
    unittest.main()
