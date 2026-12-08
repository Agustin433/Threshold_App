"""Recorrido del atleta (Atleta > Recorrido): datos puros, sin Streamlit.

Seis pasos en orden fijo (perfil, bienestar, evaluacion, perfil
neuromuscular, carga, hoy) para el grafo por pasos. No hay calculo propio:
cada paso sale de las funciones del resumen profe y del analisis de saltos
(`wellness_summary`, `weekly_load_summary`, `compute_evaluation_changes`,
`build_jump_flag_rows`...), asi el recorrido no puede contradecir al resto de
la app.

Regla de la app: sin dato, el paso queda INSUFFICIENT con el motivo escrito y
sus nodos sin valor. Nunca un numero de relleno.
"""

from __future__ import annotations

from collections.abc import Mapping

import pandas as pd

from modules import professional_summary as psum
from modules.jump_analysis import (
    build_jump_feedback_lines,
    build_jump_flag_rows,
    build_profile_radar_row,
    compute_evaluation_changes,
)

STATUS_OK = "ok"
STATUS_INSUFFICIENT = "insufficient"

# (columna, etiqueta, unidad, decimales) de la ultima toma que se muestran como nodos.
EVALUATION_NODES: tuple[tuple[str, str, str, int], ...] = (
    ("CMJ_cm", "CMJ", "cm", 1),
    ("DJ_RSI", "RSI", "m/s", 2),
    ("EUR", "EUR", "", 2),
    ("IMTP_relPF", "IMTP rel.", "N/kg", 1),
)
PROFILE_NODES: tuple[tuple[str, str], ...] = (
    ("Deporte", "Deporte"),
    ("Nivel", "Nivel"),
    ("Objetivo_primario", "Objetivo"),
)
WELLNESS_BAND_TEXT = {
    "within": "dentro de su banda",
    "below": "por debajo de su banda",
    "above": "por encima de su banda",
}
MAX_CHANGE_LINES = 4
MAX_PROFILE_FLAGS = 3


def _number(value: object) -> float | None:
    number = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    return None if pd.isna(number) else float(number)


def _text(value: object) -> str | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    return text or None


def _step(step_id: str, label: str, eyebrow: str, title: str, status: str,
          lines: list[str], nodes: list[dict[str, object]]) -> dict[str, object]:
    return {
        "id": step_id,
        "label": label,
        "eyebrow": eyebrow,
        "title": title,
        "status": status,
        "lines": [str(line) for line in lines if line],
        "nodes": nodes,
    }


def _empty_nodes(labels: list[str]) -> list[dict[str, object]]:
    return [{"label": label, "value": None} for label in labels]


def _profile_step(profile_row: Mapping[str, object] | pd.Series | None) -> dict[str, object]:
    labels = [label for _, label in PROFILE_NODES]
    if profile_row is None:
        return _step("perfil", "Atleta", "01 / ATLETA", "Quién es y qué busca.", STATUS_INSUFFICIENT,
                     ["Sin perfil cargado: completalo en el panel lateral."], _empty_nodes(labels))
    nodes = [{"label": label, "value": _text(profile_row.get(field))} for field, label in PROFILE_NODES]
    missing = [node["label"] for node in nodes if node["value"] is None]
    lines = []
    if missing:
        lines.append(f"Perfil sin {', '.join(m.lower() for m in missing)}.")
    status = STATUS_INSUFFICIENT if len(missing) == len(nodes) else STATUS_OK
    return _step("perfil", "Atleta", "01 / ATLETA", "Quién es y qué busca.", status, lines, nodes)


def _wellness_step(wellness_df: pd.DataFrame | None, athlete: str, today: pd.Timestamp) -> tuple[dict, list[str]]:
    labels = ["Promedio", "Banda", "Registros"]
    title = "Cómo viene aguantando."
    reading = psum.wellness_summary(wellness_df, athlete, today=today)
    if reading is None:
        line = "Sin banda personal: " + psum.no_wellness_line(wellness_df, athlete, today=today)
        return _step("bienestar", "Bienestar", "02 / BIENESTAR", title, STATUS_INSUFFICIENT, [line],
                     _empty_nodes(labels)), ["Sin registros de bienestar suficientes."]
    signal = str(reading.get("signal") or "unknown")
    mean = _number(reading.get("window_mean"))
    nodes = [
        {"label": "Promedio", "value": None if mean is None else f"{mean:.1f}/30"},
        {"label": "Banda", "value": WELLNESS_BAND_TEXT.get(signal)},
        {"label": "Registros", "value": str(int(reading.get("n_records") or 0))},
    ]
    alerts = ["Bienestar por debajo de su banda personal."] if signal == "below" else []
    return _step("bienestar", "Bienestar", "02 / BIENESTAR", title, STATUS_OK, psum.wellness_lines(reading),
                 nodes), alerts


def _change_lines(delta_df: pd.DataFrame | None) -> list[str]:
    lines = []
    for row in psum.summary_change_rows(delta_df)[:MAX_CHANGE_LINES]:
        lines.append(f"{row['Variable']}: {row['Anterior']} → {row['Actual']} ({row['Lectura']}).")
    return lines


def _evaluation_step(history: pd.DataFrame | None, today: pd.Timestamp) -> tuple[dict, list[str], pd.DataFrame | None]:
    labels = [label for _, label, _, _ in EVALUATION_NODES]
    title = "Lo que midió la plataforma."
    latest = psum.latest_evaluation(history)
    if latest is None:
        return _step("evaluacion", "Evaluación", "03 / EVALUACIÓN", title, STATUS_INSUFFICIENT,
                     ["Sin evaluaciones cargadas para este atleta."], _empty_nodes(labels)), \
            ["Sin evaluación: no hay perfil ni cambios para leer."], None
    row = latest["row"]
    nodes = []
    for column, label, unit, decimals in EVALUATION_NODES:
        value = _number(row.get(column))
        nodes.append({"label": label, "value": None if value is None else f"{value:.{decimals}f} {unit}".strip()})
    delta_df = compute_evaluation_changes(history)
    lines = [f"Última evaluación: {latest['date']:%d/%m/%Y} ({latest['era_label']})."]
    lines += _change_lines(delta_df)
    alerts = psum.data_quality_alerts(history, delta_df, today=today)
    banner = psum.cross_era_banner(delta_df)
    if banner:
        alerts.append(banner)
    return _step("evaluacion", "Evaluación", "03 / EVALUACIÓN", title, STATUS_OK, lines, nodes), alerts, delta_df


def _neuromuscular_step(history: pd.DataFrame | None) -> dict[str, object]:
    title = "Qué dice el perfil."
    if history is None or history.empty:
        return _step("perfil_nm", "Perfil NM", "04 / PERFIL NM", title, STATUS_INSUFFICIENT,
                     ["Sin evaluación: no hay perfil neuromuscular."], _empty_nodes(["Perfil"]))
    last = history.sort_values("Date").iloc[-1]
    radar_row = build_profile_radar_row(history)
    reading_row = radar_row if radar_row is not None else last
    profile_label = _text(last.get("EUR_Profile")) or _text(last.get("NM_Profile"))
    nodes: list[dict[str, object]] = [{"label": "Perfil", "value": profile_label}]
    for flag in build_jump_flag_rows(reading_row)[:MAX_PROFILE_FLAGS]:
        text = str(flag.get("text") or "")
        head, _, tail = text.partition(":")
        nodes.append({"label": head.strip(), "value": tail.strip() or None})
    lines = build_jump_feedback_lines(reading_row)
    if profile_label is None and not lines:
        return _step("perfil_nm", "Perfil NM", "04 / PERFIL NM", title, STATUS_INSUFFICIENT,
                     ["Sin datos suficientes para clasificar el perfil."], nodes)
    return _step("perfil_nm", "Perfil NM", "04 / PERFIL NM", title, STATUS_OK, lines, nodes)


def _load_step(rpe_df: pd.DataFrame | None, raw_df: pd.DataFrame | None, acwr_df: pd.DataFrame | None,
               athlete: str, today: pd.Timestamp) -> tuple[dict, list[str]]:
    labels = ["sRPE", "Sesiones", "ACWR"]
    title = "Cuánto entrenó."
    eyebrow = f"05 / CARGA · {psum.SUMMARY_LOAD_WEEKS} SEMANAS"
    weekly = psum.weekly_load_summary(rpe_df, raw_df, acwr_df, athlete, today=today)
    srpe = pd.to_numeric(weekly["srpe"], errors="coerce")
    sessions = int(pd.to_numeric(weekly["sessions"], errors="coerce").fillna(0).sum())
    acwr = pd.to_numeric(weekly["acwr"], errors="coerce").dropna()
    if srpe.isna().all() and sessions == 0:
        return _step("carga", "Carga", eyebrow, title, STATUS_INSUFFICIENT,
                     [f"Sin sRPE ni sesiones registradas en las últimas {psum.SUMMARY_LOAD_WEEKS} semanas."],
                     _empty_nodes(labels)), ["Sin carga registrada."]
    lines = psum.weekly_load_lines(weekly, rpe_df, athlete)
    nodes = [
        {"label": "sRPE", "value": None if srpe.isna().all() else f"{srpe.sum(skipna=True):.0f} UA"},
        {"label": "Sesiones", "value": str(sessions)},
        {"label": "ACWR", "value": None if acwr.empty else f"{acwr.iloc[-1]:.2f} (contexto)"},
    ]
    alerts = [line for line in lines if line.startswith(("Sin ", "Semanas con"))]
    return _step("carga", "Carga", eyebrow, title, STATUS_OK, lines, nodes), alerts


def build_athlete_journey(
    athlete: str,
    *,
    today: object,
    profile_row: Mapping[str, object] | pd.Series | None = None,
    jump_history: pd.DataFrame | None = None,
    wellness_df: pd.DataFrame | None = None,
    rpe_df: pd.DataFrame | None = None,
    raw_df: pd.DataFrame | None = None,
    acwr_df: pd.DataFrame | None = None,
) -> dict[str, object]:
    """Payload JSON del recorrido: `{"athlete", "steps": [6 pasos]}`.

    `jump_history` es el historial preparado del atleta (el mismo frame que
    usa Atleta > Resumen). Cada paso: id, label, eyebrow, title, status
    (ok | insufficient), lines (texto) y nodes (label + value o None).
    """
    today_ts = pd.Timestamp(today).normalize()
    history = jump_history
    if history is not None and not history.empty and "Athlete" in history.columns:
        history = history[history["Athlete"] == athlete]
    if history is not None and history.empty:
        history = None

    profile = _profile_step(profile_row)
    wellness, wellness_alerts = _wellness_step(wellness_df, athlete, today_ts)
    evaluation, evaluation_alerts, _ = _evaluation_step(history, today_ts)
    neuromuscular = _neuromuscular_step(history)
    load, load_alerts = _load_step(rpe_df, raw_df, acwr_df, athlete, today_ts)

    today_lines = evaluation_alerts + wellness_alerts + load_alerts
    if profile["status"] == STATUS_INSUFFICIENT:
        today_lines.append("Sin perfil completo: la comparación con su cohorte queda limitada.")
    if not today_lines:
        today_lines.append("Sin alertas: los datos cargados no marcan nada para revisar.")
    today_step = _step("hoy", "Hoy", "06 / HOY", "Qué mirar hoy.", STATUS_OK, today_lines, [])

    return {
        "athlete": str(athlete),
        "today": f"{today_ts:%d/%m/%Y}",
        "steps": [profile, wellness, evaluation, neuromuscular, load, today_step],
    }
