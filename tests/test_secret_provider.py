"""Fase 0, PR 3: remote_store sin Streamlit y precedencia de secretos.

Antes de la fase 0, remote_store._get_secret_or_env miraba st.secrets y, si la
clave no estaba (o st.secrets fallaba), el entorno. Ahora el motor solo lee el
entorno y la app registra un proveedor que reproduce esa precedencia. Estos
tests fijan que:
- el proveedor de Streamlit da exactamente lo mismo que la funcion vieja;
- sin proveedor registrado se lee solo el entorno;
- app.py y la pagina de evaluaciones registran el proveedor;
- remote_store y los modulos que lo importan con try/except (riesgo R5) ya
  importan con streamlit bloqueado;
- EngineConfig lee lo mismo que remote_store y no expone la key en repr().
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import remote_store, streamlit_secrets  # noqa: E402
from threshold_engine.config import EngineConfig  # noqa: E402

SUPABASE_NAMES = (
    "SUPABASE_URL",
    "THRESHOLD_SUPABASE_URL",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_KEY",
    "THRESHOLD_SUPABASE_KEY",
    "SUPABASE_DATASETS_TABLE",
    "SUPABASE_EVALUATIONS_TABLE",
)


class _Secrets(dict):
    """Imita st.secrets: soporta `in` y [] como un dict."""


class _BrokenSecrets:
    """Imita st.secrets sin secrets.toml: cualquier acceso falla."""

    def __contains__(self, name):
        raise FileNotFoundError("No secrets files found")

    def __getitem__(self, name):
        raise FileNotFoundError("No secrets files found")


def _legacy_get_secret_or_env(secrets, name, default=None):
    """Copia literal de la funcion de antes de la fase 0 (con st.secrets inyectado)."""
    try:
        if name in secrets:
            return secrets[name]
    except Exception:
        pass
    return os.getenv(name, default)


def _clean_env(**values):
    env = {k: v for k, v in os.environ.items() if k not in SUPABASE_NAMES}
    env.update(values)
    return patch.dict(os.environ, env, clear=True)


class SecretProviderTests(unittest.TestCase):
    def setUp(self):
        self._previous = remote_store.set_secret_provider(None)

    def tearDown(self):
        remote_store.set_secret_provider(self._previous)

    def test_default_provider_reads_only_environment(self):
        with _clean_env(SUPABASE_URL="https://env.example"):
            self.assertEqual(remote_store._get_secret_or_env("SUPABASE_URL"), "https://env.example")
            self.assertIsNone(remote_store._get_secret_or_env("SUPABASE_KEY"))
            self.assertEqual(remote_store._get_secret_or_env("SUPABASE_KEY", "dflt"), "dflt")

    def test_set_secret_provider_returns_previous_and_none_restores_default(self):
        def custom(name, default=None):
            return f"custom:{name}"

        before = remote_store.set_secret_provider(custom)
        self.assertIs(before, remote_store._env_secret_provider)
        self.assertEqual(remote_store._get_secret_or_env("X"), "custom:X")
        self.assertIs(remote_store.set_secret_provider(None), custom)
        with _clean_env():
            self.assertIsNone(remote_store._get_secret_or_env("X"))

    def test_streamlit_provider_matches_legacy_function(self):
        secrets_cases = {
            "secrets_with_values": _Secrets(
                SUPABASE_URL="https://secrets.example",
                SUPABASE_SERVICE_ROLE_KEY="secret-key",
                SUPABASE_KEY="",
            ),
            "empty_secrets": _Secrets(),
            "no_secrets_file": _BrokenSecrets(),
        }
        env_cases = {
            "env_empty": {},
            "env_full": {
                "SUPABASE_URL": "https://env.example",
                "SUPABASE_SERVICE_ROLE_KEY": "env-key",
                "SUPABASE_KEY": "env-legacy",
                "THRESHOLD_SUPABASE_KEY": "env-threshold",
                "SUPABASE_DATASETS_TABLE": "env_rows",
            },
        }
        for s_label, secrets in secrets_cases.items():
            for e_label, env in env_cases.items():
                with self.subTest(secrets=s_label, env=e_label), _clean_env(**env), patch.object(
                    streamlit_secrets.st, "secrets", secrets
                ):
                    for name in SUPABASE_NAMES + ("MISSING",):
                        for default in (None, "dflt"):
                            self.assertEqual(
                                streamlit_secrets.streamlit_secret_or_env(name, default),
                                _legacy_get_secret_or_env(secrets, name, default),
                                name,
                            )

    def test_secrets_win_over_environment_once_registered(self):
        secrets = _Secrets(SUPABASE_URL="https://secrets.example", SUPABASE_SERVICE_ROLE_KEY="secret-key")
        env = {"SUPABASE_URL": "https://env.example", "SUPABASE_SERVICE_ROLE_KEY": "env-key"}
        with _clean_env(**env), patch.object(streamlit_secrets.st, "secrets", secrets):
            self.assertEqual(remote_store._supabase_dataset_store_config()[:2], ("https://env.example", "env-key"))
            streamlit_secrets.register_streamlit_secret_provider()
            self.assertEqual(
                remote_store._supabase_dataset_store_config()[:2], ("https://secrets.example", "secret-key")
            )

    def test_alias_precedence_is_unchanged(self):
        with _clean_env(
            THRESHOLD_SUPABASE_URL="https://alias.example",
            SUPABASE_KEY="legacy",
            THRESHOLD_SUPABASE_KEY="threshold",
        ):
            url, key, table = remote_store._supabase_dataset_store_config()
            self.assertEqual((url, key, table), ("https://alias.example", "legacy", remote_store.SUPABASE_DATASETS_TABLE))
        with _clean_env(SUPABASE_URL="https://a", THRESHOLD_SUPABASE_URL="https://b", THRESHOLD_SUPABASE_KEY="t"):
            self.assertEqual(remote_store._supabase_evaluations_config()[:2], ("https://a", "t"))


class EntryPointRegistrationTests(unittest.TestCase):
    def _module_level_calls(self, path: Path) -> list[str]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = []
        for node in tree.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                func = node.value.func
                if isinstance(func, ast.Name):
                    names.append(func.id)
        return names

    def test_app_registers_streamlit_provider_at_module_level(self):
        self.assertIn("register_streamlit_secret_provider", self._module_level_calls(ROOT / "app.py"))

    def test_jump_page_registers_streamlit_provider_at_module_level(self):
        page = ROOT / "pages" / "02_jump_evaluation.py"
        self.assertIn("register_streamlit_secret_provider", self._module_level_calls(page))

    def test_remote_store_source_does_not_import_streamlit(self):
        source = (ROOT / "modules" / "remote_store.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertNotIn("streamlit", imported)


_PROBE = textwrap.dedent(
    """
    import json, sys
    sys.path.insert(0, sys.argv[1])
    sys.modules["streamlit"] = None
    out = {}
    try:
        from modules.remote_store import (
            load_remote_dataset_rows, save_remote_dataset_row, delete_remote_dataset_row,
            load_remote_quadrant_goals, save_remote_quadrant_goal, set_secret_provider,
        )
        import modules.myjump, modules.plyo_catalog, modules.strength_quadrant
        from threshold_engine.config import EngineConfig
        cfg = EngineConfig.from_env()
        out["config"] = [cfg.supabase_url, cfg.datasets_table, cfg.evaluations_table, cfg.supabase_configured]
        out["error"] = None
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
    out["streamlit_loaded"] = sorted(m for m in sys.modules if m.split(".")[0] == "streamlit" and sys.modules[m] is not None)
    print(json.dumps(out))
    """
)


class RemoteStoreWithoutStreamlitTests(unittest.TestCase):
    def test_remote_imports_of_r5_modules_work_without_streamlit(self):
        with tempfile.TemporaryDirectory() as store_dir:
            env = {k: v for k, v in os.environ.items() if k not in SUPABASE_NAMES}
            env.update(
                THRESHOLD_STORE_DIR=store_dir,
                SUPABASE_URL="https://env.example",
                SUPABASE_SERVICE_ROLE_KEY="env-key",
                SUPABASE_EVALUATIONS_TABLE="evals_env",
            )
            result = subprocess.run(
                [sys.executable, "-c", _PROBE, str(ROOT)],
                capture_output=True,
                text=True,
                env=env,
                cwd=store_dir,
                timeout=300,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        outcome = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertIsNone(outcome["error"])
        self.assertEqual(outcome["streamlit_loaded"], [])
        self.assertEqual(
            outcome["config"],
            ["https://env.example", remote_store.SUPABASE_DATASETS_TABLE, "evals_env", True],
        )


class EngineConfigTests(unittest.TestCase):
    def setUp(self):
        self._previous = remote_store.set_secret_provider(None)

    def tearDown(self):
        remote_store.set_secret_provider(self._previous)

    def test_from_env_matches_remote_store(self):
        with _clean_env(
            THRESHOLD_SUPABASE_URL="https://alias.example",
            THRESHOLD_SUPABASE_KEY="k",
            SUPABASE_DATASETS_TABLE="rows_x",
        ):
            cfg = EngineConfig.from_env()
            url, key, datasets = remote_store._supabase_dataset_store_config()
            _, _, evaluations = remote_store._supabase_evaluations_config()
            self.assertEqual(
                (cfg.supabase_url, cfg.supabase_key, cfg.datasets_table, cfg.evaluations_table),
                (url, key, datasets, evaluations),
            )
            self.assertTrue(cfg.supabase_configured)

    def test_unconfigured(self):
        with _clean_env():
            cfg = EngineConfig.from_env()
            self.assertFalse(cfg.supabase_configured)
            self.assertIsNone(cfg.supabase_url)

    def test_key_is_not_in_repr(self):
        with _clean_env(SUPABASE_URL="https://a", SUPABASE_SERVICE_ROLE_KEY="super-secret-value"):
            cfg = EngineConfig.from_env()
        self.assertNotIn("super-secret-value", repr(cfg))
        self.assertIn("https://a", repr(cfg))

    def test_config_is_immutable(self):
        with _clean_env():
            cfg = EngineConfig.from_env()
        with self.assertRaises(Exception):
            cfg.supabase_url = "x"  # type: ignore[misc]


if __name__ == "__main__":
    unittest.main()
