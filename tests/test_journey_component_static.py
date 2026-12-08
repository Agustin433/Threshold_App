"""Componente del recorrido (CCv2): contrato estatico.

Streamlit Custom Components v2 corre en el DOM de la app (shadow root), no en
un iframe: las APIs v1 no existen ahi y dejan el componente en blanco. Estos
tests fijan que el componente use solo v2 y que la pestana exista en Atleta.
"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = (ROOT / "modules" / "journey_component.py").read_text(encoding="utf-8")
APP = (ROOT / "app.py").read_text(encoding="utf-8")

V1_PATTERNS = (
    "components.v1",
    "declare_component",
    "setComponentValue",
    "setFrameHeight",
    "setComponentReady",
    "window.Streamlit",
    "postMessage",
)


class JourneyComponentStaticTests(unittest.TestCase):
    def test_uses_components_v2(self) -> None:
        self.assertIn("st.components.v2.component(", COMPONENT)
        self.assertIn("export default function", COMPONENT)
        self.assertIn('setStateValue("step"', COMPONENT)

    def test_no_v1_patterns(self) -> None:
        for pattern in V1_PATTERNS:
            self.assertNotIn(pattern, COMPONENT, pattern)

    def test_renders_under_parent_element_only(self) -> None:
        self.assertNotIn("document.querySelector", COMPONENT)
        self.assertNotIn("document.getElementById", COMPONENT)

    def test_respects_reduced_motion(self) -> None:
        self.assertIn("prefers-reduced-motion", COMPONENT)

    def test_atleta_has_recorrido_tab(self) -> None:
        self.assertIn('"Recorrido"', APP.split("ATLETA_TABS = ", 1)[1].split("\n", 1)[0])
        self.assertIn("_render_athlete_journey_tab", APP)


if __name__ == "__main__":
    unittest.main()
