"""PDF profe de equipo ("Todos"): cada tarjeta del resumen es del equipo o no se muestra.

Antes las tarjetas salian de la PRIMERA fila del resumen (un atleta) y se
leian como si fueran del equipo ("ACWR EWMA 1.21" de Ana Lopez). Ahora solo
quedan agregados de equipo que ya calcula el resumen ejecutivo de equipo
(misma funcion, mismo numero):

- "Wellness promedio": `team_wellness_mean` de `weekly_team` (semana actual).
- "Monotonía media": `team_monotony_mean` de `weekly_team` (si existe).
- "Adherencia": `_team_completion_mean`.

Sin ACWR (no hay ACWR del equipo; la tabla por atleta lo muestra con su
fecha), sin CMJ ni IMTP (no hay agregado de equipo).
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

from pypdf import PdfReader
from streamlit.testing.v1 import AppTest

from modules import report_generator as rg
from modules.app_clock import frozen_app_now
from tests.test_closed_week_default import THURSDAY, _seed
from tests.test_hoy_daily_measures import _align_raw_dates

ROOT = Path(__file__).resolve().parent.parent
APP_PY = ROOT / "app.py"
TMP_ROOT = Path(__file__).resolve().parent / ".tmp_team_cards"
SNAPSHOT_KEYS = (
    "rpe_df", "wellness_df", "completion_df", "rep_load_df", "raw_df", "prepared_raw_df", "session_notes_df",
    "maxes_df", "jump_df", "athlete_profile_df",
)
# Agregados de equipo documentados: etiqueta de tarjeta -> como se lee en el resumen ejecutivo de equipo.
TEAM_AGGREGATES = {"Wellness promedio", "Monotonía media", "Adherencia"}
INDIVIDUAL_LABELS = ("ACWR EWMA", "CMJ", "IMTP", "Monotonía", "Wellness (últimos")


class TeamPdfCardsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._original = os.environ.get("THRESHOLD_STORE_DIR")
        cls.tmp = TMP_ROOT / uuid.uuid4().hex[:8]
        store = cls.tmp / "store"
        store.mkdir(parents=True)
        os.environ["THRESHOLD_STORE_DIR"] = str(store)
        _seed(store, THURSDAY)
        _align_raw_dates(store)  # cobertura completa: el primer atleta tiene ACWR abierto
        import local_store

        importlib.reload(local_store)
        with frozen_app_now(THURSDAY):
            at = AppTest.from_file(str(APP_PY), default_timeout=300).run()
            assert not at.exception, at.exception
            state = {key: at.session_state[key] for key in SNAPSHOT_KEYS if key in at.session_state}
            for key in ("acwr_dict", "mono_dict", "weekly_summaries"):
                state[key] = at.session_state[key] or {}
            cls.summary = rg.build_executive_summary_df(dict(state), "Todos", "profe")
            cls.cards = rg._audience_dashboard_cards(dict(state), cls.summary.iloc[0], "Todos", "profe")
            cls.executive = rg.build_report_executive_sheet(dict(state), "Todos", "profe")
            pdf = rg.generate_visual_report_pdf(dict(state), "Todos", "profe")
            cls.pages = [page.extract_text() or "" for page in PdfReader(BytesIO(pdf)).pages]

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

    def _executive(self, indicator: str) -> str:
        rows = self.executive[self.executive["Indicador"] == indicator]
        self.assertFalse(rows.empty, indicator)
        return str(rows.iloc[0]["Valor"])

    def test_scenario_first_athlete_has_individual_values(self):
        # Sin esto el test pasaria sin revisar nada: el primer atleta tiene ACWR, CMJ e IMTP.
        first = self.summary.iloc[0]
        for column in ("ACWR EWMA", "CMJ cm", "IMTP N"):
            self.assertIsNotNone(rg._coerce_float(first.get(column)), column)
        self.assertTrue(self.cards)

    def test_every_card_is_a_documented_team_aggregate(self):
        for label, value, _ in self.cards:
            with self.subTest(tarjeta=label):
                self.assertIn(label, TEAM_AGGREGATES)

    def test_cards_match_the_team_executive_summary(self):
        cards = {label: value for label, value, _ in self.cards}
        if "Wellness promedio" in cards:
            self.assertEqual(cards["Wellness promedio"], self._executive("Wellness promedio"))
        if "Adherencia" in cards:
            self.assertEqual(cards["Adherencia"], self._executive("Completion equipo"))
        if "Monotonía media" in cards:
            detail = str(self.executive[self.executive["Indicador"] == "Carga del equipo"].iloc[0]["Detalle"])
            self.assertIn(f"Monotonía media {cards['Monotonía media']}", detail)

    def test_no_card_shows_a_single_athlete_value(self):
        # Ningun valor de tarjeta coincide con el de un solo atleta (salvo agregados documentados).
        per_athlete = {
            column: {rg._display_metric(value, digits=digits, suffix=suffix) for value in self.summary[column].dropna()}
            for column, digits, suffix in (("ACWR EWMA", 2, ""), ("CMJ cm", 1, " cm"), ("IMTP N", 0, " N"))
            if column in self.summary.columns
        }
        for label, value, _ in self.cards:
            if label in TEAM_AGGREGATES:
                continue
            for column, values in per_athlete.items():
                with self.subTest(tarjeta=label, columna=column):
                    self.assertNotIn(value, values)

    def test_pdf_card_page_has_no_individual_cards(self):
        page = next(text for text in self.pages if "Resumen ejecutivo" in text)
        cards_text = page.split("Resumen ejecutivo", 1)[1].split("Calidad de datos", 1)[0]
        for label in INDIVIDUAL_LABELS:
            with self.subTest(etiqueta=label):
                self.assertIsNone(re.search(rf"(?m)^{re.escape(label)}", cards_text), cards_text)
        for label, value, _ in self.cards:
            with self.subTest(tarjeta=label):
                self.assertIn(label, cards_text)
                self.assertIn(value, cards_text)


if __name__ == "__main__":
    unittest.main()
