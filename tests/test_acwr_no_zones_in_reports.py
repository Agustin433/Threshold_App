"""El ACWR EWMA es contexto: ningun reporte lo clasifica en zonas ni rangos.

Lolli et al. 2019 (BJSM); Impellizzeri et al. 2020 (IJSPP) y 2021 (Sports Med):
el ACWR no tiene zonas "optimas" ni umbrales de riesgo validos. Donde antes
habia una zona, el reporte muestra el valor con su fecha ("ACWR al dd/mm: x.xx",
el mismo texto del dashboard) o el motivo del bloqueo, sin color por zona.

Las zonas solo aparecian con cobertura de RPE >= 70% (con menos, el gate
bloquea el ACWR y no hay zona que mostrar): este test arma ese escenario con
datos sinteticos (fecha de completado = fecha de la sesion) y revisa el texto
completo del PDF profe (individual y equipo), del PDF atleta, del PDF cliente,
del PDF del generador legacy (el que se usa si reportlab falla), del Excel (con
y sin anexo tecnico) y de la vista previa de Reportes.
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

from openpyxl import load_workbook
from pypdf import PdfReader
from streamlit.testing.v1 import AppTest

from modules import report_generator as rg
from modules.app_clock import frozen_app_now
from modules.load_monitoring import ACWR_ZONE_DISPLAY_LABELS
from tests.test_closed_week_default import THURSDAY, _seed
from tests.test_hoy_daily_measures import _align_raw_dates

ROOT = Path(__file__).resolve().parent.parent
APP_PY = ROOT / "app.py"
TMP_ROOT = Path(__file__).resolve().parent / ".tmp_acwr_no_zones"
SNAPSHOT_KEYS = (
    "rpe_df", "wellness_df", "completion_df", "rep_load_df", "raw_df", "prepared_raw_df", "session_notes_df",
    "maxes_df", "jump_df", "athlete_profile_df",
)
ANNEX_OPTIONS = (
    "include_acwr", "include_mono", "include_wellness", "include_jumps", "include_maxes", "include_volume",
    "include_completion",
)

# Frases y rangos que clasifican el ACWR.
FORBIDDEN_PHRASES = (
    "zona actual",
    "zona de carga",
    "rango operativo",
    "en zona",
    "zona útil",
    "zona util",
    "zona operativa",
    "zona de trabajo",
    "zona alta",
    "distribución actual del equipo",
    "estado de carga:",
    "cómo venís hoy",
    "luce alta",
    "subdosificada",
    "fuera de rango",
)
# "fuera de rango" tambien es el aviso de validacion de altura/peso del perfil:
# eso no es una lectura de carga y se saca antes de buscar.
BODY_RANGE_WARNING = re.compile(r"(altura|peso)[^\n]{0,60}fuera de rango")
FORBIDDEN_PATTERNS = (
    re.compile(r"0[.,]80?\s*[–-]\s*1[.,]30?"),  # "0.80–1.30"
    re.compile(r"[<>≤≥]\s*=?\s*(0[.,]80?|1[.,]30?|1[.,]50?)\b"),  # ">1.50", "< 0.8"
)
# Etiquetas de zona del ACWR. "Óptimo" tambien es una etiqueta de bienestar
# ("25.0 /30 (Óptimo)") y "Sin datos" es generica: se revisan aparte.
ZONE_LABELS = {
    label
    for key, label in ACWR_ZONE_DISPLAY_LABELS.items()
    if key not in {"Optimo", "Sin datos"}
} | {key for key in ACWR_ZONE_DISPLAY_LABELS if key not in {"Optimo", "Sin datos"}} | {"Optimo"}
WELLNESS_OPTIMO = re.compile(r"/30 \(Óptimo\)|Bienestar[^\n]{0,40}Óptimo")


def _pdf_text(pdf: bytes | None) -> str:
    if not pdf:
        return ""
    return "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(pdf)).pages)


def _xlsx_text(data: bytes) -> str:
    workbook = load_workbook(BytesIO(data), read_only=True)
    cells = []
    for sheet in workbook.worksheets:
        cells.append(f"## {sheet.title}")
        for row in sheet.iter_rows(values_only=True):
            cells.extend(str(value) for value in row if value is not None)
    return "\n".join(cells)


class AcwrNoZonesInReportsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._original = os.environ.get("THRESHOLD_STORE_DIR")
        cls.tmp = TMP_ROOT / uuid.uuid4().hex[:8]
        store = cls.tmp / "store"
        store.mkdir(parents=True)
        os.environ["THRESHOLD_STORE_DIR"] = str(store)
        _seed(store, THURSDAY)
        _align_raw_dates(store)  # completado = dia de la sesion: cobertura de RPE completa
        import local_store

        importlib.reload(local_store)
        cls.outputs: dict[str, str] = {}
        with frozen_app_now(THURSDAY):
            at = AppTest.from_file(str(APP_PY), default_timeout=300).run()
            assert not at.exception, at.exception
            state = {key: at.session_state[key] for key in SNAPSHOT_KEYS if key in at.session_state}
            for key in ("acwr_dict", "mono_dict", "weekly_summaries"):
                state[key] = at.session_state[key] or {}
            cls.state = state
            cls.athlete = sorted(state["acwr_dict"])[0]
            cls.readout = rg.athlete_load_readout(dict(state), cls.athlete)
            for audience, athlete in (("profe", cls.athlete), ("profe", "Todos"), ("atleta", cls.athlete), ("cliente", cls.athlete)):
                cls.outputs[f"PDF {audience} {athlete}"] = _pdf_text(rg.generate_visual_report_pdf(dict(state), athlete, audience))
                for annex in (False, True) if audience == "profe" else (False,):
                    options = {option: annex for option in ANNEX_OPTIONS}
                    sheets = rg.build_report_sheets(
                        dict(state), athlete, report_audience=audience, include_technical_annex=annex, **options
                    )
                    cls.outputs[f"Excel {audience} {athlete} anexo={annex}"] = _xlsx_text(rg.export_excel(sheets))
                # Vista previa de Reportes (notas "Reporte" y "Focos").
                insights = rg.generate_module_insights(dict(state), athlete, audience)
                # Generador legacy: el que se usa si reportlab falla. Tambien es visible.
                with mock.patch.object(rg, "_generate_visual_report_pdf_reportlab", return_value=None):
                    cls.outputs[f"PDF legacy {audience} {athlete}"] = _pdf_text(
                        rg.generate_visual_report_pdf(dict(state), athlete, audience)
                    )
                cls.outputs[f"Reportes {audience} {athlete}"] = "\n".join(
                    f"{note.get('title')}\n{note.get('summary')}\n" + "\n".join(map(str, note.get("focuses") or []))
                    for note in insights.values()
                    if isinstance(note, dict)
                )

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

    def test_scenario_has_coverage_and_an_open_acwr(self):
        # Sin esto el test pasaria sin revisar nada: con el ACWR bloqueado no hay zona.
        self.assertGreaterEqual(self.readout["rpe_pct"], 70.0)
        self.assertFalse(self.readout["acwr"]["gated"], self.readout["acwr"])
        for name, text in self.outputs.items():
            with self.subTest(salida=name):
                self.assertTrue(text.strip(), "salida vacia")

    def test_no_zone_phrase_range_or_label(self):
        for name, text in self.outputs.items():
            lowered = BODY_RANGE_WARNING.sub("", text.lower())
            with self.subTest(salida=name):
                for phrase in FORBIDDEN_PHRASES:
                    self.assertNotIn(phrase, lowered)
                for pattern in FORBIDDEN_PATTERNS:
                    self.assertIsNone(pattern.search(text), pattern.pattern)
                for label in ZONE_LABELS:
                    self.assertNotIn(label.lower(), lowered, label)
                without_wellness = WELLNESS_OPTIMO.sub("", text)
                self.assertNotIn("Óptimo", without_wellness)

    def test_excel_annex_has_no_zone_columns(self):
        text = self.outputs[f"Excel profe {self.athlete} anexo=True"]
        self.assertIn("ACWR_EWMA", text)  # el anexo de carga esta
        self.assertNotIn("Zona_Color", text)
        self.assertNotRegex(text, r"(?m)^Zona$")

    def test_zone_is_replaced_by_the_dashboard_value_with_its_date(self):
        # La nota de carga del profe dice lo mismo que el dashboard, el mismo dia.
        with frozen_app_now(THURSDAY):
            line = rg.professional_acwr_context_line(self.state, self.athlete)
        self.assertTrue(line.startswith("ACWR"), line)
        self.assertIn(str(self.readout["acwr"]["display"]), line)
        self.assertIn(line, self.outputs[f"Excel profe {self.athlete} anexo=False"])
        self.assertIn(line, self.outputs[f"Reportes profe {self.athlete}"])


if __name__ == "__main__":
    unittest.main()
