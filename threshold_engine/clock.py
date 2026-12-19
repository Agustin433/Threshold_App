"""Reloj del motor: reexporta modules.app_clock sin cambiar nada.

request_app_now fija la hora por contexto (ContextVar) para un pedido;
frozen_app_now sigue siendo global (tests y scripts).
"""

from modules.app_clock import (
    app_now,
    app_today,
    app_today_date,
    frozen_app_now,
    request_app_now,
)

__all__ = [
    "app_now",
    "app_today",
    "app_today_date",
    "frozen_app_now",
    "request_app_now",
]
