"""Hoy: el titulo cuenta lo mismo que muestra el panel navy.

El titulo ("N atletas para mirar") se cuenta sobre las alertas ejecutivas,
la misma lista que recibe el panel, y no sobre todo el feed. Cada pestana del
riel lleva su prioridad como texto ("Alta"/"Media").

Feed sintetico: 3 alertas altas de 2 atletas y 2 medias. Se prueba con las
funciones del panel y con la app entera (AppTest) inyectando el feed.
"""

from __future__ import annotations

import importlib
import os
import re
import shutil
import sys
import unittest
import uuid
from pathlib import Path
from unittest import mock

from modules.alerts import select_executive_alerts
from modules.hoy_component import hoy_title, panel_alerts

ROOT = Path(__file__).resolve().parent.parent
APP_PY = ROOT / "app.py"
TMP_ROOT = Path(__file__).resolve().parent / ".tmp_hoy_title"


def _alert(athlete, severity, priority, key):
    return {
        "category": "evaluations",
        "severity": severity,
        "priority": priority,
        "title": "Caida relevante en evaluacion",
        "message": f"Mensaje sintetico {key}",
        "athlete": athlete,
        "source": "jump_df",
        "action": "Revisar evaluaciones.",
        "scope": "team",
        "surface": "overview",
        "key": key,
    }


FEED = [
    _alert("Atleta Uno", "danger", 90, "a1"),
    _alert("Atleta Uno", "danger", 88, "a2"),
    _alert("Atleta Dos", "danger", 86, "b1"),
    _alert("Atleta Tres", "warning", 70, "c1"),
    _alert("Atleta Cuatro", "warning", 68, "d1"),
]


class HoyTitleTest(unittest.TestCase):
    def test_counts_distinct_high_athletes_in_executive_alerts(self):
        executive = select_executive_alerts(FEED, limit=5)
        self.assertEqual(hoy_title(executive), ("2 atletas para mirar", "Antes de entrenar."))

    def test_counts_only_what_the_panel_shows(self):
        # Una alta que queda fuera de las 5 ejecutivas no entra en el titulo.
        feed = FEED + [_alert("Atleta Cinco", "danger", 10, "e1")]
        executive = select_executive_alerts(feed, limit=5)
        shown = {item["athlete"] for item in panel_alerts(executive)}
        title, _ = hoy_title(executive)
        count = int(title.split()[0])
        high_shown = {a["athlete"] for a in executive if a["severity"] == "danger"}
        self.assertEqual(count, len(high_shown))
        self.assertTrue(high_shown <= shown)

    def test_alerts_but_none_high(self):
        executive = select_executive_alerts(FEED[3:], limit=5)
        self.assertEqual(hoy_title(executive), ("Sin alertas altas", "2 alertas para revisar."))
        self.assertEqual(hoy_title(executive[:1]), ("Sin alertas altas", "1 alerta para revisar."))

    def test_no_alerts(self):
        self.assertEqual(hoy_title([]), ("Sin alertas altas", "Antes de entrenar."))

    def test_high_alerts_only_from_the_team(self):
        team = [_alert(None, "danger", 80, "t1"), _alert("Atleta Tres", "warning", 70, "c1")]
        self.assertEqual(hoy_title(team), ("Alertas altas del equipo", "2 alertas para revisar."))

    def test_one_high_athlete_is_singular(self):
        self.assertEqual(hoy_title(FEED[:2])[0], "1 atleta para mirar")


class PanelAlertsTest(unittest.TestCase):
    def test_panel_gets_the_five_alerts_with_their_priority(self):
        executive = select_executive_alerts(FEED, limit=5)
        items = panel_alerts(executive)
        self.assertEqual(len(items), 5)
        self.assertEqual([item["athlete"] for item in items], [a["athlete"] for a in executive])
        self.assertEqual([item["priority_short"] for item in items], ["Alta", "Alta", "Alta", "Media", "Media"])
        self.assertEqual([item["severity"] for item in items], ["danger"] * 3 + ["warning"] * 2)

    def test_rail_shows_priority_as_text(self):
        source = (ROOT / "modules" / "hoy_component.py").read_text(encoding="utf-8")
        self.assertIn('el("span", "pr pr--" + (a.severity || "info"), a.priority_short)', source)


class AppWiringStaticTest(unittest.TestCase):
    def test_title_and_panel_use_the_same_list(self):
        app = APP_PY.read_text(encoding="utf-8")
        self.assertIn("title, title_2 = hoy_title(overview_executive_alerts)", app)
        self.assertIn("_render_hoy_alert_panel(overview_executive_alerts, overview_eval_source)", app)
        self.assertIn("alerts = panel_alerts(executive_alerts)", app)
        self.assertNotIn("_hoy_high_priority_athletes", app)


class HoyTitleAppTest(unittest.TestCase):
    """La app entera con el feed sintetico inyectado: titulo y payload del panel."""

    def test_title_and_panel_payload(self):
        from streamlit.testing.v1 import AppTest

        import modules.alerts as alerts_module
        import modules.hoy_component as hoy_component

        original = os.environ.get("THRESHOLD_STORE_DIR")
        tmp = TMP_ROOT / uuid.uuid4().hex[:8]
        store = tmp / "store"
        store.mkdir(parents=True)
        captured: list[dict] = []
        try:
            os.environ["THRESHOLD_STORE_DIR"] = str(store)
            sys.path.insert(0, str(ROOT / "scripts"))
            try:
                import benchmark_views
            finally:
                sys.path.pop(0)
            benchmark_views.seed_store(store, n_athletes=6, days_back=60, raw_rows=None, maxes_rows=60)
            import local_store

            importlib.reload(local_store)
            with mock.patch.object(alerts_module, "build_alert_feed", lambda **kwargs: list(FEED)), mock.patch.object(
                hoy_component, "render_hoy_panel", lambda payload, key="hoy_panel": captured.append(payload)
            ):
                at = AppTest.from_file(str(APP_PY), default_timeout=300).run()
            self.assertFalse(at.exception, at.exception)
            hero = [str(m.value) for m in at.markdown if 'class="module-header module-header--hero"' in str(m.value)]
            self.assertEqual(len(hero), 1)
            self.assertEqual(re.findall(r'class="module-title">([^<]+)<', hero[0]), ["2 atletas para mirar"])
            self.assertIn("Antes de entrenar.", hero[0])
            payload = captured[-1]
            self.assertEqual(len(payload["alerts"]), 5)
            self.assertEqual(
                [(a["athlete"], a["priority_short"]) for a in payload["alerts"]],
                [("Atleta Uno", "Alta"), ("Atleta Uno", "Alta"), ("Atleta Dos", "Alta"),
                 ("Atleta Tres", "Media"), ("Atleta Cuatro", "Media")],
            )
        finally:
            if original is None:
                os.environ.pop("THRESHOLD_STORE_DIR", None)
            else:
                os.environ["THRESHOLD_STORE_DIR"] = original
            shutil.rmtree(tmp, ignore_errors=True)
            if TMP_ROOT.exists() and not any(TMP_ROOT.iterdir()):
                TMP_ROOT.rmdir()


if __name__ == "__main__":
    unittest.main()
