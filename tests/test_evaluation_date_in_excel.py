"""Excel individual y de equipo: la fecha real de la ultima evaluacion, no "Pendiente".

El resumen ejecutivo guardaba la fecha bajo una clave con mojibake
("Fecha evaluaciÃ³n") y los lectores buscaban "Fecha evaluación": "Último
test" (individual) y "Última evaluación visible" (equipo) decian siempre
"Pendiente" aunque hubiera evaluaciones. La clave se corrige en su origen.
"""

from __future__ import annotations

import importlib
import os
import shutil
import unittest
import uuid
from io import BytesIO
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

from modules import report_generator as rg
from modules.app_clock import frozen_app_now
from tests.test_closed_week_default import THURSDAY, _seed

ROOT = Path(__file__).resolve().parent.parent
APP_PY = ROOT / "app.py"
TMP_ROOT = Path(__file__).resolve().parent / ".tmp_eval_date_excel"
SNAPSHOT_KEYS = (
    "rpe_df", "wellness_df", "completion_df", "rep_load_df", "raw_df", "prepared_raw_df", "session_notes_df",
    "maxes_df", "jump_df", "athlete_profile_df",
)


def _summary_sheet_rows(data: bytes) -> list[tuple]:
    workbook = load_workbook(BytesIO(data), read_only=True)
    sheet = next(ws for ws in workbook.worksheets if "Resumen" in ws.title)
    return [tuple(row) for row in sheet.iter_rows(values_only=True)]


class EvaluationDateInExcelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._original = os.environ.get("THRESHOLD_STORE_DIR")
        cls.tmp = TMP_ROOT / uuid.uuid4().hex[:8]
        store = cls.tmp / "store"
        store.mkdir(parents=True)
        os.environ["THRESHOLD_STORE_DIR"] = str(store)
        _seed(store, THURSDAY)
        import local_store

        importlib.reload(local_store)
        evaluations = pd.read_csv(store / "evaluations_history.csv")
        cls.last_eval = pd.to_datetime(evaluations["Date"]).max().strftime("%d/%m/%Y")
        with frozen_app_now(THURSDAY):
            at = AppTest.from_file(str(APP_PY), default_timeout=300).run()
            assert not at.exception, at.exception
            state = {key: at.session_state[key] for key in SNAPSHOT_KEYS if key in at.session_state}
            for key in ("acwr_dict", "mono_dict", "weekly_summaries"):
                state[key] = at.session_state[key] or {}
            cls.athlete = sorted(state["acwr_dict"])[0]
            cls.summary = rg.build_executive_summary_df(dict(state), cls.athlete, "profe")
            cls.rows = {
                scope: _summary_sheet_rows(rg.export_excel(rg.build_report_sheets(dict(state), scope, report_audience="profe")))
                for scope in (cls.athlete, "Todos")
            }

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

    def _value(self, scope: str, indicator: str) -> str:
        row = next((row for row in self.rows[scope] if indicator in row), None)
        self.assertIsNotNone(row, f"{indicator} no esta en el Resumen de {scope}")
        return str(row[list(row).index(indicator) + 1])

    def test_summary_row_uses_the_readable_key(self):
        self.assertIn("Fecha evaluación", self.summary.columns)
        self.assertFalse([c for c in self.summary.columns if "Ã" in str(c) or "Â" in str(c)])
        self.assertEqual(self.summary.iloc[0]["Fecha evaluación"], self.last_eval)

    def test_individual_excel_shows_the_real_date(self):
        self.assertEqual(self._value(self.athlete, "Último test"), self.last_eval)

    def test_team_excel_shows_the_real_date(self):
        self.assertEqual(self._value("Todos", "Última evaluación visible"), self.last_eval)


if __name__ == "__main__":
    unittest.main()
