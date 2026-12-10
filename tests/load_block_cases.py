"""Casos reales anonimizados del motivo de bloqueo de la carga (PR X).

Reloj: 10/12/2026 (jueves). Fechas exactas de los casos verificados con datos
reales (Supabase + PDF profe + dashboard, v78b2694):

- A (`HISTORY`): registra RPE desde el 13/11, todas sus sesiones (7/7 en 28
  dias). Ultima sesion 07/12: historial de 25 de 28 dias -> ACWR bloqueado
  por historial corto. Nunca "cobertura insuficiente".
- B (`STOPPED`): 10 sesiones entre el 15/10 y el 11/11 sin RPE; despues
  13/11, 17/11 y 19/11 con RPE. Al 19/11 (ultimo dia entrenado) RPE en 3 de
  9 sesiones de 28 dias (33%) -> ACWR bloqueado por cobertura; a hoy 3/3
  (100%) y 21 dias sin entrenar -> "Sin entrenamientos desde 19/11".
"""

from __future__ import annotations

import pandas as pd

NOW = pd.Timestamp("2026-12-10 12:00")
TODAY = NOW.normalize()

HISTORY = "Alma Historial Corto"
STOPPED = "Beto Sin Entrenar"
# Control: registra todo, lunes a viernes, desde el 12/10 hasta ayer (09/12).
CONTROL = "Ciro Registro Completo"
ATHLETES = (HISTORY, STOPPED, CONTROL)

HISTORY_DAYS = pd.to_datetime(
    ["2026-11-13", "2026-11-17", "2026-11-20", "2026-11-24", "2026-11-27", "2026-12-01", "2026-12-07"]
)
STOPPED_NO_RPE = pd.to_datetime(
    ["2026-10-15", "2026-10-17", "2026-10-20", "2026-10-22", "2026-10-27",
     "2026-10-29", "2026-11-03", "2026-11-05", "2026-11-09", "2026-11-11"]
)
STOPPED_RPE = pd.to_datetime(["2026-11-13", "2026-11-17", "2026-11-19"])
CONTROL_DAYS = pd.DatetimeIndex([day for day in pd.date_range("2026-10-12", "2026-12-09") if day.weekday() < 5])


def _srpe(day: pd.Timestamp) -> float:
    return 6.0 * (60 + 5 * (day.day_of_year % 4))


def raw_frame() -> pd.DataFrame:
    days = [(HISTORY, day) for day in HISTORY_DAYS]
    days += [(STOPPED, day) for day in STOPPED_NO_RPE.append(STOPPED_RPE)]
    days += [(CONTROL, day) for day in CONTROL_DAYS]
    return pd.DataFrame([
        {"Athlete": name, "Assigned Date": day, "Completed Date": day, "Exercise Name": "Sentadilla", "Set Number": 1}
        for name, day in days
    ])


def rpe_frame() -> pd.DataFrame:
    days = [(HISTORY, day) for day in HISTORY_DAYS] + [(STOPPED, day) for day in STOPPED_RPE]
    days += [(CONTROL, day) for day in CONTROL_DAYS]
    return pd.DataFrame([
        {"Athlete": name, "Date": day, "RPE": 6, "Duration_min": _srpe(day) / 6.0, "sRPE": _srpe(day)}
        for name, day in days
    ])


def state() -> dict[str, object]:
    """Snapshot con los modelos de carga de produccion (`local_store.build_load_models`)."""
    from local_store import build_load_models

    raw, rpe = raw_frame(), rpe_frame()
    acwr_dict, mono_dict = build_load_models(rpe, weeks=None, raw_df=raw)
    return {
        "jump_df": pd.DataFrame(),
        "athlete_profile_df": pd.DataFrame(),
        "rpe_df": rpe,
        "raw_df": raw,
        "wellness_df": pd.DataFrame(columns=["Athlete", "Date", "Sueno_hs", "Estres", "Dolor", "Wellness_Score"]),
        "acwr_dict": acwr_dict,
        "mono_dict": mono_dict,
    }
