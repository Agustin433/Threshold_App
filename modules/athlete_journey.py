"""Recorrido del atleta (Atleta > Recorrido): datos puros, sin Streamlit.

Seis pasos en orden fijo (perfil, bienestar, evaluacion, perfil
neuromuscular, carga, hoy) para el grafo por pasos. No hay calculo propio ni
ruta de datos propia: todo sale de `report_generator.professional_summary_readings`,
la misma funcion que arma las paginas 1 y 2 del PDF profe, sobre el mismo
`state` que usa Atleta > Resumen ("Lo que lograste"). Asi el recorrido no
puede contradecir al PDF:

- historial de saltos preparado con `profile_df` (cohorte de referencia);
- Perfil NM = la tabla de z / percentiles del PDF (perfil compuesto);
- carga con la cobertura de sRPE de PR S y el ACWR del gate unico
  (`professional_acwr_reading`: cobertura de los 28 dias hasta la fecha del
  valor, fecha y leyenda de cronica en formacion).

Regla de la app: sin dato, el paso queda INSUFFICIENT con el motivo escrito y
sus nodos sin valor. Nunca un numero de relleno ni una frase generica con
estado ok. Lo que va a "Hoy" se elige por codigo de alerta, no leyendo texto.
"""

from __future__ import annotations

from collections.abc import Mapping

import pandas as pd

from modules import professional_summary as psum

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
# Ejes del perfil que entran como nodos del grafo (el texto los lista todos).
MAX_PROFILE_AXES = 4

# Lineas de carga que van a "Hoy" (por codigo). La de cobertura solo con
# < 70% (registrar RPE); la del ACWR solo bloqueado o con cronica en formacion.
TODAY_LOAD_CODES = frozenset({psum.LOAD_NO_SRPE, psum.LOAD_WEEKS_WITHOUT_RPE, psum.LOAD_ACWR_NO_DATA})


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


def _wellness_step(readings: Mapping[str, object]) -> tuple[dict, list[str]]:
    labels = ["Promedio", "Banda", "Registros"]
    title = "Cómo viene aguantando."
    reading = readings.get("wellness")
    if reading is None:
        line = "Sin banda personal: " + psum.no_wellness_line(
            readings.get("wellness_history"), str(readings["athlete"]), today=readings["today"]
        )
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


def _evaluation_step(readings: Mapping[str, object]) -> tuple[dict, list[str]]:
    labels = [label for _, label, _, _ in EVALUATION_NODES]
    title = "Lo que midió la plataforma."
    latest = readings.get("latest")
    if latest is None:
        return _step("evaluacion", "Evaluación", "03 / EVALUACIÓN", title, STATUS_INSUFFICIENT,
                     ["Sin evaluaciones de plataforma cargadas para este atleta."], _empty_nodes(labels)), \
            ["Sin evaluación: no hay perfil ni cambios para leer."]
    row = latest["row"]
    nodes = []
    for column, label, unit, decimals in EVALUATION_NODES:
        value = _number(row.get(column))
        nodes.append({"label": label, "value": None if value is None else f"{value:.{decimals}f} {unit}".strip()})
    lines = [f"Última evaluación: {latest['date']:%d/%m/%Y} ({latest['era_label']})."]
    for change in list(readings.get("change_rows") or [])[:MAX_CHANGE_LINES]:
        lines.append(f"{change['Variable']}: {change['Anterior']} → {change['Actual']} ({change['Lectura']}).")
    alerts = [item.text for item in readings.get("alert_items") or []]
    cross_era = readings.get("cross_era_item")
    if cross_era is not None:
        alerts.append(cross_era.text)
    return _step("evaluacion", "Evaluación", "03 / EVALUACIÓN", title, STATUS_OK, lines, nodes), alerts


def _neuromuscular_step(readings: Mapping[str, object]) -> tuple[dict, list[str]]:
    """La tabla de z (o percentiles) de la pagina 1 del PDF, como nodos.

    Sale de `psum.neuromuscular_profile_view`, la misma vista que el radar de
    Atleta > Resumen. Sin referencia (sin sexo en el perfil, grupo chico):
    INSUFFICIENT con el motivo que da el motor de referencia.
    """
    title = "Qué dice el perfil."
    view = psum.neuromuscular_profile_view(readings)
    if view["status"] == psum.PROFILE_VIEW_MISSING:
        return _step("perfil_nm", "Perfil NM", "04 / PERFIL NM", title, STATUS_INSUFFICIENT,
                     [str(view["reason"])], _empty_nodes(["Perfil"])), []
    if view["status"] == psum.PROFILE_VIEW_NO_REFERENCE:
        reason = str(view["reason"])
        return _step("perfil_nm", "Perfil NM", "04 / PERFIL NM", title, STATUS_INSUFFICIENT,
                     [reason, psum.PROFILE_NO_READING_TEXT], _empty_nodes(["Perfil"])), [reason]
    z_rows = list(view["z_rows"])
    nodes: list[dict[str, object]] = [{"label": "Perfil", "value": _text(view["label"])}]
    for row in z_rows[:MAX_PROFILE_AXES]:
        nodes.append({"label": str(row["Variable"]), "value": str(row["Comparación"])})
    lines = [_text(view["label"]), _text(view["summary_line"])]
    lines += [f"{row['Variable']}: {row['Valor']} · {row['Comparación']}." for row in z_rows]
    lines.append(_text(view["caption"]))
    return _step("perfil_nm", "Perfil NM", "04 / PERFIL NM", title, STATUS_OK, [line for line in lines if line],
                 nodes), []


def _acwr_node_value(readings: Mapping[str, object]) -> str | None:
    """ACWR del gate unico (`professional_acwr_reading`): valor con fecha y leyenda, o el motivo."""
    acwr = readings.get("acwr") or {}
    if not acwr.get("has_reading"):
        return None
    return _text(acwr.get("display"))


def _load_step(readings: Mapping[str, object]) -> tuple[dict, list[str]]:
    labels = ["sRPE", "Sesiones", "ACWR"]
    title = "Cuánto entrenó."
    eyebrow = f"05 / CARGA · {psum.SUMMARY_LOAD_WEEKS} SEMANAS"
    weekly = readings["weekly"]
    srpe = pd.to_numeric(weekly["srpe"], errors="coerce")
    sessions = int(pd.to_numeric(weekly["sessions"], errors="coerce").fillna(0).sum())
    items = list(readings.get("load_items") or [])
    coverage = readings.get("coverage")
    acwr = readings.get("acwr") or {}
    today_lines = [item.text for item in items if item.code in TODAY_LOAD_CODES]
    # A "Hoy": el ACWR si pide algo (bloqueado o con cronica en formacion) y
    # la cobertura si esta por debajo del 70% (el habito de registro).
    acwr_item = next((item for item in items if item.code == psum.LOAD_ACWR), None)
    if acwr_item is not None and (acwr.get("gated") or acwr.get("forming")):
        today_lines.insert(0, acwr_item.text)
    coverage_item = next((item for item in items if item.code == psum.LOAD_RPE_COVERAGE), None)
    if coverage_item is not None and coverage is not None and coverage.pct is not None and not coverage.meets:
        today_lines.insert(0, coverage_item.text)
    # Dejo de entrenar (14+ dias): a Hoy va la lectura de carga ("Sin
    # entrenamientos desde dd/mm"), no un pedido de registro.
    reading_item = next((item for item in items if item.code == psum.LOAD_READING), None)
    if reading_item is not None and coverage is not None and coverage.inactive_text:
        today_lines = [line for line in today_lines if line != (coverage_item.text if coverage_item else None)]
        today_lines.insert(0, reading_item.text)
    if srpe.isna().all() and sessions == 0:
        return _step("carga", "Carga", eyebrow, title, STATUS_INSUFFICIENT,
                     [f"Sin sRPE ni sesiones registradas en las últimas {psum.SUMMARY_LOAD_WEEKS} semanas."],
                     _empty_nodes(labels)), ["Sin carga registrada."]
    nodes = [
        {"label": "sRPE", "value": None if srpe.isna().all() else f"{srpe.sum(skipna=True):.0f} UA"},
        {"label": "Sesiones", "value": str(sessions)},
        {"label": "ACWR", "value": _acwr_node_value(readings)},
    ]
    return _step("carga", "Carga", eyebrow, title, STATUS_OK, [item.text for item in items], nodes), today_lines


def build_athlete_journey(readings: Mapping[str, object]) -> dict[str, object]:
    """Payload JSON del recorrido: `{"athlete", "today", "steps": [6 pasos]}`.

    `readings` es `report_generator.professional_summary_readings(state,
    athlete)`. Cada paso: id, label, eyebrow, title, status (ok |
    insufficient), lines (texto) y nodes (label + value o None).
    """
    today_ts = pd.Timestamp(readings["today"]).normalize()
    profile = _profile_step(readings.get("athlete_profile"))
    wellness, wellness_alerts = _wellness_step(readings)
    evaluation, evaluation_alerts = _evaluation_step(readings)
    neuromuscular, neuromuscular_alerts = _neuromuscular_step(readings)
    load, load_alerts = _load_step(readings)

    today_lines = evaluation_alerts + neuromuscular_alerts + wellness_alerts + load_alerts
    if profile["status"] == STATUS_INSUFFICIENT:
        today_lines.append("Sin perfil completo: la comparación con su cohorte queda limitada.")
    if not today_lines:
        today_lines.append("Sin alertas: los datos cargados no marcan nada para revisar.")
    today_step = _step("hoy", "Hoy", "06 / HOY", "Qué mirar hoy.", STATUS_OK, today_lines, [])

    return {
        "athlete": str(readings["athlete"]),
        "today": f"{today_ts:%d/%m/%Y}",
        "steps": [profile, wellness, evaluation, neuromuscular, load, today_step],
    }


def build_athlete_journey_from_state(
    state: dict[str, object],
    athlete: str,
    *,
    today: object | None = None,
) -> dict[str, object]:
    """Recorrido desde el snapshot de la app: las mismas lecturas que el PDF profe."""
    from modules.report_generator import professional_summary_readings

    return build_athlete_journey(professional_summary_readings(state, athlete, today=today))
