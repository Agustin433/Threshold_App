"""El motor importa sin Streamlit (fase 0, PR 1).

Se importa cada modulo del motor en un proceso aparte con
`sys.modules["streamlit"] = None`: cualquier `import streamlit` (directo o
transitivo, al importar) falla con ImportError.

Que se importa:
* REQUIRED_MODULES: `local_store`, `charts/` y los modulos de `modules/` que
  ya importaban sin Streamlit (docs/fase0-plan.md, seccion 1). Es el minimo
  obligatorio: si alguno deja de importar, el test falla.
* Todos los .py de `threshold_engine/` (recursivo), descubiertos solos: un
  archivo nuevo del motor entra al chequeo sin tocar este test. Si el
  descubrimiento no encuentra ningun modulo, el test falla (no pasa en vacio).

Unica modificacion de este test (PR 3 de la fase 0, aprobada el 19/12/2026):
la lista fija de threshold_engine/ paso a descubrimiento automatico.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ENGINE_PACKAGE = ROOT / "threshold_engine"

REQUIRED_MODULES = (
    "local_store",
    "charts",
    "charts.athlete_charts",
    "charts.dashboard_charts",
    "charts.load_charts",
    "charts.professional_summary_charts",
    "charts.quadrant_charts",
    "charts.report_charts",
    "modules",
    "modules.alerts",
    "modules.app_clock",
    "modules.app_version",
    "modules.athlete_journey",
    "modules.athlete_names",
    "modules.athlete_profile",
    "modules.athlete_report",
    "modules.data_loader",
    "modules.data_quality",
    "modules.derived_cache",
    "modules.evaluation_registry",
    "modules.evaluation_rules",
    "modules.evaluation_sources",
    "modules.force_time_analysis",
    "modules.involution_parser",
    "modules.jump_analysis",
    "modules.load_monitoring",
    "modules.measurement_eras",
    "modules.metrics",
    "modules.myjump",
    "modules.plyo_catalog",
    "modules.professional_summary",
    "modules.reference_engine",
    "modules.report_force_time",
    "modules.report_generator",
    "modules.report_messages",
    "modules.rpe_coverage",
    "modules.strength_estimates",
    "modules.strength_quadrant",
    "modules.study_references",
    "modules.text_keys",
    "modules.week_scope",
    "modules.wellness_scales",
    "modules.zscore_sources",
)

_PROBE = textwrap.dedent(
    """
    import importlib, json, sys
    sys.modules["streamlit"] = None
    failures = {}
    for name in sys.argv[1:]:
        try:
            importlib.import_module(name)
        except Exception as exc:
            failures[name] = f"{type(exc).__name__}: {exc}"
    loaded = sorted(m for m in sys.modules if m == "streamlit" or m.startswith("streamlit."))
    print(json.dumps({"failures": failures, "streamlit_loaded": [m for m in loaded if sys.modules[m] is not None]}))
    """
)


def discover_engine_modules(package_dir: Path = ENGINE_PACKAGE) -> tuple[str, ...]:
    """Nombres importables de todos los .py de threshold_engine/ (recursivo)."""
    names = set()
    for path in package_dir.rglob("*.py"):
        parts = path.relative_to(package_dir.parent).with_suffix("").parts
        names.add(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return tuple(sorted(names))


def _probe(modules: tuple[str, ...]) -> dict:
    import json

    with tempfile.TemporaryDirectory() as store:
        env = dict(os.environ, THRESHOLD_STORE_DIR=store)
        result = subprocess.run(
            [sys.executable, "-c", _PROBE, *modules],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
        )
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


class EngineImportsWithoutStreamlitTest(unittest.TestCase):
    def test_engine_modules_import_without_streamlit(self):
        discovered = discover_engine_modules()
        self.assertTrue(discovered, "No se encontro ningun modulo en threshold_engine/")
        outcome = _probe(REQUIRED_MODULES + discovered)
        self.assertEqual(outcome["failures"], {}, "Un modulo del motor necesita Streamlit para importarse")
        self.assertEqual(outcome["streamlit_loaded"], [])

    def test_discovery_finds_the_engine_package(self):
        discovered = discover_engine_modules()
        self.assertIn("threshold_engine", discovered)
        self.assertTrue(all(name.startswith("threshold_engine") for name in discovered), discovered)

    def test_engine_package_has_no_streamlit_text(self):
        for path in ENGINE_PACKAGE.rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("import streamlit", source, str(path))
            self.assertNotIn("from streamlit", source, str(path))


if __name__ == "__main__":
    unittest.main()
