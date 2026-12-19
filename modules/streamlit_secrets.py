"""Adaptador de secretos para la capa Streamlit (pantalla, no motor).

Es el cuerpo exacto que tenia modules.remote_store._get_secret_or_env antes de
la fase 0: primero st.secrets (si la clave existe, se devuelve aunque sea
vacia), y si no esta o st.secrets falla (por ejemplo, sin secrets.toml), el
entorno. app.py lo registra con remote_store.set_secret_provider al arrancar.
"""

from __future__ import annotations

import os

import streamlit as st


def streamlit_secret_or_env(name: str, default=None):
    try:
        if name in st.secrets:
            return st.secrets[name]
    except Exception:
        pass
    return os.getenv(name, default)


def register_streamlit_secret_provider() -> None:
    from modules.remote_store import set_secret_provider

    set_secret_provider(streamlit_secret_or_env)
