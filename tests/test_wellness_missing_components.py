"""Un export de bienestar sin Dolor o sin Estres no debe tirar los PDF.

Antes `_professional_wellness_context` agregaba Estres/Dolor por semana sin
mirar si la columna existia: KeyError y el PDF profe/atleta no se armaba.
"""

from __future__ import annotations

import unittest

from modules import report_generator as rg
from modules.app_clock import frozen_app_now
from tests.test_acwr_single_gate import COHORT, NOW, _GateCase


class WellnessMissingComponentsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        _GateCase.setUpClass()
        cls.state = dict(_GateCase.state)

    @classmethod
    def tearDownClass(cls) -> None:
        _GateCase.tearDownClass()

    def test_pdfs_without_pain_or_stress(self) -> None:
        wellness = self.state["wellness_df"]
        for dropped in (["Dolor"], ["Estres"], ["Dolor", "Estres"]):
            state = dict(self.state)
            state["wellness_df"] = wellness.drop(columns=dropped)
            for audience in ("profe", "atleta"):
                with self.subTest(dropped=dropped, audience=audience), frozen_app_now(NOW):
                    pdf = rg.generate_visual_report_pdf(dict(state), COHORT, audience)
                    self.assertTrue(pdf.startswith(b"%PDF"))
                    context = rg._professional_wellness_context(dict(state), COHORT)
                    for point in context.get("weekly_points") or []:
                        for key in ({"Dolor": "pain", "Estres": "stress"}[c] for c in dropped):
                            self.assertIsNone(point.get(key))


if __name__ == "__main__":
    unittest.main()
