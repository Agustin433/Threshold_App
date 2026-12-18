"""Sin generador PDF de respaldo: si reportlab falla, error claro y la app sigue.

Antes, si reportlab no armaba el PDF (falla de import, error al construir el
documento), `generate_visual_report_pdf` caia en silencio a un generador PDF
crudo "legacy" (otro diseno, otra metodologia duplicada). Ahora no hay
respaldo: `generate_visual_report_pdf` lanza `ReportBuildError` con un mensaje
para el usuario y el detalle queda en el log. En la vista Reportes se ve
"No se pudo generar el PDF. El error quedó registrado.", la app no se cae y
el Excel se puede descargar igual. El aviso final nombra solo las hojas del
Excel ("Reporte generado con N hojas. El PDF no se pudo generar.").
"""

from __future__ import annotations

import importlib
import os
import shutil
import unittest
import uuid
import re
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

from modules import report_generator as rg
from modules.app_clock import frozen_app_now
from tests.test_closed_week_default import THURSDAY, _seed

ROOT = Path(__file__).resolve().parent.parent
APP_PY = ROOT / "app.py"
TMP_ROOT = Path(__file__).resolve().parent / ".tmp_pdf_failure"
SNAPSHOT_KEYS = (
    "rpe_df", "wellness_df", "completion_df", "rep_load_df", "raw_df", "prepared_raw_df", "session_notes_df",
    "maxes_df", "jump_df", "athlete_profile_df",
)


def _download_labels(at: AppTest) -> list[str]:
    return [str(element.proto.label) for element in at.get("download_button")]


class PdfFailureWithoutLegacyTest(unittest.TestCase):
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

    def _export_with(self, **patch_kwargs) -> AppTest:
        with frozen_app_now(THURSDAY), mock.patch.object(rg, "_generate_visual_report_pdf_reportlab", **patch_kwargs):
            at = AppTest.from_file(str(APP_PY), default_timeout=300).run()
            next(bg for bg in at.button_group if bg.label == "Vista principal").set_value("Reportes").run()
            next(button for button in at.button if button.label == "Preparar exportables").click().run()
        return at

    def _assert_clear_error_and_excel(self, at: AppTest) -> None:
        self.assertFalse(at.exception, at.exception)
        self.assertIn(rg.PDF_BUILD_FAILED_TEXT, [str(element.value) for element in at.error])
        labels = _download_labels(at)
        self.assertIn("Descargar reporte Excel", labels)
        self.assertNotIn("Descargar reporte visual PDF", labels)
        # El aviso final nombra solo las hojas del Excel, no un PDF que no existe.
        markdown = "\n".join(str(element.value) for element in at.markdown)
        self.assertRegex(markdown, r"Reporte generado con \d+ hojas\. El PDF no se pudo generar\.")
        self.assertIsNone(re.search(r"Reporte generado con \d+ hojas y un PDF", markdown))

    def test_reportlab_exception_shows_error_and_keeps_excel(self):
        at = self._export_with(side_effect=RuntimeError("reportlab roto (sintetico)"))
        self._assert_clear_error_and_excel(at)

    def test_reportlab_without_pdf_shows_error_and_keeps_excel(self):
        # reportlab devuelve None (falla de import o de doc.build, ya logueada):
        # ya no hay PDF legacy en su lugar.
        at = self._export_with(return_value=None)
        self._assert_clear_error_and_excel(at)

    def test_generate_visual_report_pdf_raises_instead_of_legacy_pdf(self):
        with frozen_app_now(THURSDAY):
            at = AppTest.from_file(str(APP_PY), default_timeout=300).run()
            state = {key: at.session_state[key] for key in SNAPSHOT_KEYS if key in at.session_state}
            for key in ("acwr_dict", "mono_dict", "weekly_summaries"):
                state[key] = at.session_state[key] or {}
            athlete = sorted(state["acwr_dict"])[0]
            with mock.patch.object(rg, "_generate_visual_report_pdf_reportlab", return_value=None):
                for audience, scope in (("profe", "Todos"), ("atleta", athlete), ("cliente", athlete)):
                    with self.subTest(audiencia=audience), self.assertLogs(rg.logger, level="ERROR"):
                        with self.assertRaises(rg.ReportBuildError) as raised:
                            rg.generate_visual_report_pdf(dict(state), scope, audience)
                        self.assertEqual(str(raised.exception), rg.PDF_BUILD_FAILED_TEXT)
        self.assertFalse(hasattr(rg, "_build_pdf_document"))


if __name__ == "__main__":
    unittest.main()
