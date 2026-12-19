"""Configuracion del motor, sin Streamlit.

EngineConfig no tiene logica propia de alias: lee lo mismo que remote_store
(_supabase_dataset_store_config / _supabase_evaluations_config) a traves del
proveedor de secretos registrado. En un servicio no se registra nada, asi que
from_env() lee variables de entorno. En la app de Streamlit, app.py registra
st.secrets primero y despues el entorno.

La key de Supabase (service_role) no aparece en repr(): no debe terminar en
logs ni viajar nunca a un cliente.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import local_store
from modules import remote_store


@dataclass(frozen=True)
class EngineConfig:
    supabase_url: str | None
    supabase_key: str | None = field(repr=False)
    datasets_table: str
    evaluations_table: str
    store_dir: Path

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_key)

    @classmethod
    def from_env(cls) -> "EngineConfig":
        url, key, datasets_table = remote_store._supabase_dataset_store_config()
        _, _, evaluations_table = remote_store._supabase_evaluations_config()
        return cls(
            supabase_url=url,
            supabase_key=key,
            datasets_table=datasets_table,
            evaluations_table=evaluations_table,
            store_dir=local_store.STORE_DIR,
        )
