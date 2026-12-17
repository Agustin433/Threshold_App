"""Excel y PDF de equipo: la misma semana de referencia que el dashboard Hoy.

La fila de equipo (carga del equipo, atletas activos, monotonia y strain
medios) tomaba la semana EN CURSO (`is_current_week`), parcial. El dashboard
usa la ultima semana CERRADA (`week_scope.reference_week_from_summaries`, la
regla de `default_week`). Ahora los dos usan la misma semana y el mismo rotulo.
El wellness promedio sigue en la semana actual, igual que la tarjeta Wellness
de Hoy.

Jueves 10/12/2026 con datos sinteticos: la semana de referencia es 30/11-06/12.
"""

from __future__ import annotations

import html
import importlib
import os
import re
import shutil
import unittest
import uuid
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader
from streamlit.testing.v1 import AppTest

from modules import report_generator as rg
from modules.app_clock import frozen_app_now
from tests.test_closed_week_default import THURSDAY, _seed

ROOT = Path(__file__).resolve().parent.parent
APP_PY = ROOT / "app.py"
TMP_ROOT = Path(__file__).resolve().parent / ".tmp_team_reference_week"
SNAPSHOT_KEYS = (
    "rpe_df", "wellness_df", "completion_df", "rep_load_df", "raw_df", "prepared_raw_df", "session_notes_df",
    "maxes_df", "jump_df", "athlete_profile_df",
)
REFERENCE_LABEL = "30/11 - 06/12"
CARD = re.compile(
    r'th-eyebrow">Carga semanal</div><div class="th-card-value">([^<]+)</div>'
    r'<div class="th-card-detail">([^<]+)</div>'
)


def _number(text: object) -> float:
    return float(re.sub(r"[^0-9.]", "", str(text).replace(",", "")))


class TeamReferenceWeekTest(unittest.TestCase):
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
        with frozen_app_now(THURSDAY):
            at = AppTest.from_file(str(APP_PY), default_timeout=300).run()
            assert not at.exception, at.exception
            page = "".join(html.unescape(str(element.value)) for element in at.markdown)
            match = CARD.search(page)
            assert match, "no aparecio la tarjeta Carga semanal de Hoy"
            cls.card_value, cls.card_detail = match.group(1), match.group(2)
            state = {key: at.session_state[key] for key in SNAPSHOT_KEYS if key in at.session_state}
            for key in ("acwr_dict", "mono_dict", "weekly_summaries"):
                state[key] = at.session_state[key] or {}
            cls.executive = rg.build_report_executive_sheet(dict(state), "Todos", "profe")
            pdf = rg.generate_visual_report_pdf(dict(state), "Todos", "profe")
            cls.pdf_text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(pdf)).pages)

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

    def _row(self, indicator: str):
        rows = self.executive[self.executive["Indicador"] == indicator]
        self.assertFalse(rows.empty, indicator)
        return rows.iloc[0]

    def test_dashboard_uses_the_closed_reference_week(self):
        self.assertIn(f"Semana {REFERENCE_LABEL}", self.card_detail)

    def test_excel_team_load_equals_the_dashboard_card(self):
        row = self._row("Carga del equipo")
        self.assertEqual(_number(row["Valor"]), _number(self.card_value))
        self.assertIn(f"Semana {REFERENCE_LABEL}", str(row["Detalle"]))
        active = re.search(r"(\d+) atleta\(s\) activos", self.card_detail).group(1)
        self.assertIn(f"{active} atleta(s) activos", str(row["Detalle"]))

    def test_pdf_team_uses_the_same_week_and_active_athletes(self):
        active = re.search(r"(\d+) atleta\(s\) activos", self.card_detail).group(1)
        self.assertRegex(self.pdf_text, rf"Semana {re.escape(REFERENCE_LABEL)}\s*\n?\s*{active} activos")
        self.assertNotRegex(self.pdf_text, r"Semana actual\s*\n\s*\d+ activos")

    def test_wellness_stays_on_the_current_week(self):
        # Igual que la tarjeta Wellness de Hoy (promedio de la semana en curso).
        self.assertEqual(self._row("Wellness promedio")["Bloque"], "Semana actual")


if __name__ == "__main__":
    unittest.main()
