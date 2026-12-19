"""Aviso de remote_store cuando hay secrets.toml pero no se registro el proveedor.

Con el proveedor por defecto (solo entorno), si falta una clave de Supabase y
existe .streamlit/secrets.toml en el directorio de trabajo, remote_store deja
un logger.warning una sola vez por proceso. El valor devuelto no cambia.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import remote_store, streamlit_secrets  # noqa: E402

SUPABASE_NAMES = (
    "SUPABASE_URL",
    "THRESHOLD_SUPABASE_URL",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_KEY",
    "THRESHOLD_SUPABASE_KEY",
    "SUPABASE_DATASETS_TABLE",
    "SUPABASE_EVALUATIONS_TABLE",
)
LOGGER = "modules.remote_store"


class SecretsTomlWarningTests(unittest.TestCase):
    def setUp(self):
        self._previous_provider = remote_store.set_secret_provider(None)
        self._previous_flag = remote_store._secrets_toml_warning_emitted
        remote_store._secrets_toml_warning_emitted = False
        self._cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        self.workdir = Path(self._tmp.name)
        env = {k: v for k, v in os.environ.items() if k not in SUPABASE_NAMES}
        self._env = patch.dict(os.environ, env, clear=True)
        self._env.start()
        os.chdir(self.workdir)

    def tearDown(self):
        os.chdir(self._cwd)
        self._env.stop()
        self._tmp.cleanup()
        remote_store._secrets_toml_warning_emitted = self._previous_flag
        remote_store.set_secret_provider(self._previous_provider)

    def _write_secrets_toml(self):
        (self.workdir / ".streamlit").mkdir()
        (self.workdir / ".streamlit" / "secrets.toml").write_text('SUPABASE_URL = "https://toml.example"\n')

    def test_warns_once_per_process_and_value_is_unchanged(self):
        self._write_secrets_toml()
        with self.assertLogs(LOGGER, level="WARNING") as captured:
            first = remote_store._supabase_dataset_store_config()
            second = remote_store._supabase_evaluations_config()
            third = remote_store._supabase_dataset_store_config()
        self.assertEqual(len(captured.records), 1)
        message = captured.records[0].getMessage()
        self.assertIn("secrets.toml", message)
        self.assertIn("register_streamlit_secret_provider", message)
        self.assertEqual(first, (None, None, remote_store.SUPABASE_DATASETS_TABLE))
        self.assertEqual(third, first)
        self.assertEqual(second[:2], (None, None))
        self.assertTrue(remote_store._secrets_toml_warning_emitted)

    def test_no_warning_with_streamlit_provider_registered(self):
        self._write_secrets_toml()
        streamlit_secrets.register_streamlit_secret_provider()
        with patch.object(streamlit_secrets.st, "secrets", {}), self.assertNoLogs(LOGGER, level="WARNING"):
            remote_store._supabase_dataset_store_config()
            remote_store._supabase_evaluations_config()
        self.assertFalse(remote_store._secrets_toml_warning_emitted)

    def test_no_warning_without_secrets_toml(self):
        with self.assertNoLogs(LOGGER, level="WARNING"):
            remote_store._supabase_dataset_store_config()
            remote_store._supabase_evaluations_config()
        self.assertFalse(remote_store._secrets_toml_warning_emitted)

    def test_no_warning_when_keys_are_in_environment(self):
        self._write_secrets_toml()
        os.environ.update(
            SUPABASE_URL="https://env.example",
            SUPABASE_SERVICE_ROLE_KEY="k",
            SUPABASE_DATASETS_TABLE="rows",
            SUPABASE_EVALUATIONS_TABLE="evals",
        )
        with self.assertNoLogs(LOGGER, level="WARNING"):
            self.assertEqual(
                remote_store._supabase_dataset_store_config(), ("https://env.example", "k", "rows")
            )
            self.assertEqual(
                remote_store._supabase_evaluations_config(), ("https://env.example", "k", "evals")
            )


if __name__ == "__main__":
    unittest.main()
