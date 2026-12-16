"""Que semana usa el dashboard por defecto: la ultima semana CERRADA.

La carga semanal (sRPE) y las sesiones son sumas. Una semana en curso
(lunes a hoy) comparada contra una semana completa siempre "cae": es
calendario, no fisiologia. Por eso la referencia por defecto es la ultima
semana lunes-domingo ya terminada segun `app_today()`, igual que el PDF
profe (`analysis_scope == "last_complete_week"`).

Solo decide QUE semana se mira y si esta cerrada; no calcula cargas.
"""

from __future__ import annotations

from collections.abc import Iterable

import pandas as pd

from modules.app_clock import app_today

OPEN_WEEK_COMPARISON_TEXT = "En curso: se compara al cerrar"
NO_CLOSED_WEEK_NOTICE = (
    "Todavía no hay una semana cerrada con datos: se muestra la semana en curso "
    "con sus valores y sin comparar contra la anterior."
)


def week_start_of(value: object) -> pd.Timestamp:
    """Lunes de la semana de `value` (00:00)."""
    date = pd.Timestamp(value).normalize()
    return date - pd.Timedelta(days=int(date.weekday()))


def is_closed_week(week_start: object, today: object | None = None) -> bool:
    """La semana lunes-domingo que empieza en `week_start` ya termino.

    Un domingo la semana todavia esta en curso: termina al pasar el domingo.
    """
    reference = pd.Timestamp(app_today() if today is None else today).normalize()
    return week_start_of(week_start) + pd.Timedelta(days=7) <= reference


def last_closed_week_start(today: object | None = None) -> pd.Timestamp:
    """Lunes de la ultima semana cerrada segun el calendario."""
    reference = pd.Timestamp(app_today() if today is None else today).normalize()
    return week_start_of(reference) - pd.Timedelta(days=7)


def default_week(weeks: Iterable[object], today: object | None = None) -> tuple[pd.Timestamp | None, bool]:
    """(semana por defecto, hay semana cerrada) entre las semanas con datos.

    La ultima semana cerrada con datos; si no hay ninguna cerrada, la mas
    reciente (en curso) con `False` para que se muestre sin comparacion.
    """
    normalized = sorted({week_start_of(week) for week in weeks if week is not None and not pd.isna(week)})
    if not normalized:
        return None, False
    closed = [week for week in normalized if is_closed_week(week, today)]
    if closed:
        return closed[-1], True
    return normalized[-1], False
