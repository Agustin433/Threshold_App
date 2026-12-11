"""Tema: todo fondo oscuro lleva su color de texto en un selector estable.

El bloque navy de Atleta (`.st-key-atleta_numbers`) colgaba el color claro
del valor y de la fecha de `data-testid`. Si una version de Streamlit cambia
esos testid, el texto queda oscuro sobre navy. Estos tests fijan que el color
claro vaya bajo la key del contenedor, sin `data-testid`, y que ningun fondo
oscuro dependa de un testid.
"""

from __future__ import annotations

import re
import unittest

from modules.ui_theme import THEME_CSS

DARK_BACKGROUNDS = ("var(--th-navy-900)", "var(--th-navy-800)", "var(--th-navy-700)")
LIGHT_TEXT = ("#ffffff", "var(--th-navy-100)")


def _rules(css: str) -> list[tuple[list[str], dict[str, str]]]:
    """Reglas (selectores, declaraciones) del CSS, incluidas las de @media."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules = []
    for selector_text, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        selectors = [part.strip() for part in selector_text.split(",") if part.strip()]
        declarations = {}
        for declaration in body.split(";"):
            if ":" in declaration:
                prop, value = declaration.split(":", 1)
                declarations[prop.strip()] = value.strip()
        rules.append((selectors, declarations))
    return rules


RULES = _rules(THEME_CSS)


def _color_rules_for(base: str) -> list[tuple[list[str], dict[str, str]]]:
    return [
        (selectors, decls)
        for selectors, decls in RULES
        if "color" in decls and any(base in selector for selector in selectors)
    ]


class AtletaNumbersContrastTest(unittest.TestCase):
    BASE = ".st-key-atleta_numbers"

    def test_block_background_is_navy(self) -> None:
        backgrounds = [decls.get("background") for selectors, decls in RULES if selectors == [self.BASE]]
        self.assertIn("var(--th-navy-900)", backgrounds)

    def test_light_color_covers_all_text_without_testid(self) -> None:
        matches = [
            selectors
            for selectors, decls in _color_rules_for(self.BASE)
            if decls["color"] == "#ffffff"
            and any(selector.endswith(f"{self.BASE} *") for selector in selectors)
            and not any("data-testid" in selector for selector in selectors)
        ]
        self.assertTrue(matches, "Falta `<...> .st-key-atleta_numbers *` con color #ffffff sin data-testid")

    def test_labels_and_dates_use_navy_100_without_testid(self) -> None:
        selectors = [
            selector
            for selectors, decls in _color_rules_for(self.BASE)
            if decls["color"] == "var(--th-navy-100)"
            for selector in selectors
        ]
        self.assertTrue(any(selector.endswith(f"{self.BASE} label *") for selector in selectors), selectors)
        self.assertTrue(any(selector.endswith(f"{self.BASE} .stMarkdown *") for selector in selectors), selectors)
        self.assertFalse([selector for selector in selectors if "data-testid" in selector])

    def test_testid_rules_in_block_do_not_set_color(self) -> None:
        offending = [
            selectors
            for selectors, decls in RULES
            if "color" in decls and any(self.BASE in s and "data-testid" in s for s in selectors)
        ]
        self.assertEqual(offending, [])

    def test_generic_metric_value_rule_does_not_set_color(self) -> None:
        """La regla general del valor (con testid) no puede pisar el blanco del bloque."""
        generic = [
            decls for selectors, decls in RULES if any("stMetricValue" in s and self.BASE not in s for s in selectors)
        ]
        self.assertTrue(generic)
        for decls in generic:
            self.assertNotIn("color", decls)


class DarkBackgroundsCarryTheirTextColorTest(unittest.TestCase):
    def test_every_dark_background_has_light_text_on_a_stable_selector(self) -> None:
        dark_rules = [
            (selectors, decls) for selectors, decls in RULES if decls.get("background") in DARK_BACKGROUNDS
        ]
        self.assertTrue(dark_rules)
        for selectors, decls in dark_rules:
            with self.subTest(selectors=selectors):
                self.assertFalse([s for s in selectors if "data-testid" in s], "fondo oscuro colgado de un testid")
                if decls.get("color") in LIGHT_TEXT:
                    continue
                # Si la regla del fondo no trae el color, otra regla sin testid
                # sobre el mismo contenedor (o sus hijos) tiene que traerlo.
                base = selectors[0].split(" ")[0]
                light = [
                    sels
                    for sels, other in _color_rules_for(base)
                    if other["color"] in LIGHT_TEXT and not any("data-testid" in s for s in sels)
                ]
                self.assertTrue(light, f"{selectors} no tiene color claro en un selector estable")


if __name__ == "__main__":
    unittest.main()
