"""Reloj unico de la app: "ahora" y "hoy" en hora de Argentina.

El servidor (Streamlit Cloud) corre en UTC. datetime.now()/Timestamp.now()
devolvian la hora UTC: el PDF decia "Generado el 18:37" cuando eran las
15:37, y despues de las 21:00 locales "hoy" ya era mañana (semana actual,
dias desde la ultima evaluacion, edad, alertas).

Todo "ahora"/"hoy" de la app sale de aca. Devuelve valores SIN zona horaria
(naive), en hora local, igual que el resto de las fechas de la app.

Dos formas de fijar la hora (fase 0, PR 2; docs/fase0-plan.md seccion 3.3):

* `frozen_app_now`: congela la hora para TODO el proceso (variable global).
  Es la de siempre: la usan los tests y AppTest, que corre el script en otro
  hilo, asi que tiene que verse desde cualquier hilo.
* `request_app_now`: fija la hora solo para el contexto actual (ContextVar):
  un request de un servicio puede pedir "ahora = X" sin cambiar la hora de
  otro request concurrente. Tiene prioridad sobre `frozen_app_now`. Los hilos
  nuevos NO heredan el ContextVar: nada que corra en un hilo propio (p. ej. el
  render de kaleido) debe leer `app_now()`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timezone

import pandas as pd

APP_TIMEZONE = "America/Argentina/Buenos_Aires"


_frozen_utc: datetime | None = None
_request_utc: ContextVar[datetime | None] = ContextVar("threshold_request_utc", default=None)


def _to_utc(local_moment: object) -> datetime:
    """`local_moment` (sin zona = hora de Argentina) como datetime en UTC."""
    moment = pd.Timestamp(local_moment)
    if moment.tzinfo is None:
        moment = moment.tz_localize(APP_TIMEZONE)
    return moment.tz_convert("UTC").to_pydatetime()


def _utc_now() -> datetime:
    """Unico punto que lee el reloj del sistema."""
    request_moment = _request_utc.get()
    if request_moment is not None:
        return request_moment
    if _frozen_utc is not None:
        return _frozen_utc
    return datetime.now(timezone.utc)


@contextmanager
def frozen_app_now(local_moment: object) -> Iterator[None]:
    """Congela app_now() en `local_moment`, hora de Argentina (para tests).

    Un valor sin zona horaria se interpreta como hora local argentina.
    """
    global _frozen_utc
    previous = _frozen_utc
    _frozen_utc = _to_utc(local_moment)
    try:
        yield
    finally:
        _frozen_utc = previous


@contextmanager
def request_app_now(local_moment: object) -> Iterator[None]:
    """Fija app_now() en `local_moment` solo para el contexto actual.

    Para un servicio con requests concurrentes (cada uno con su "ahora"). Un
    valor sin zona horaria se interpreta como hora local argentina. No afecta
    a otros hilos ni a otros contextos.
    """
    token = _request_utc.set(_to_utc(local_moment))
    try:
        yield
    finally:
        _request_utc.reset(token)


def app_now() -> pd.Timestamp:
    """Fecha y hora actual en Argentina, sin zona horaria."""
    return pd.Timestamp(_utc_now()).tz_convert(APP_TIMEZONE).tz_localize(None)


def app_today() -> pd.Timestamp:
    """Hoy en Argentina, a las 00:00 (Timestamp sin zona horaria)."""
    return app_now().normalize()


def app_today_date() -> date:
    """Hoy en Argentina como datetime.date."""
    return app_now().date()
