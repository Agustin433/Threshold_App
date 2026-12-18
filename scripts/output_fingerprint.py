"""Huella de salida del dashboard y del PDF para un PR de rendimiento.

Uso: cd <repo> && THRESHOLD_STORE_DIR=<copia de un store sintetico> python scripts/output_fingerprint.py "<fecha-hora>" <salida.json>

Todo lo que se ve (tablas, metricas, textos, payloads de componentes), el texto
completo de los PDF y athlete_load_readout(...) de cada atleta. Unica
normalizacion: el hash de version del codigo (cambia con cada commit).

Desde la fase 0 (PR 1) tambien guarda, sin cambiar las entradas anteriores:
* `PDF/...` de equipo ("Todos", profe) y de cliente de los mismos atletas;
* `PDF_figuras/...`: hash del JSON de cada figura plotly que el PDF manda a
  renderizar, ANTES del render (no depende de que haya Chromium);
* `Excel/...`: valores de cada hoja del Excel exportable (sin estilos), por
  atleta (profe, atleta, cliente) y de equipo ("Todos", profe);
* `No-Plataforma/...`: la vista No-Plataforma (analisis por atleta y carga MyJump);
* `kaleido`: si kaleido estaba activo. Dos huellas solo se comparan si su
  estado de kaleido coincide (con y sin Chromium el PDF sale distinto).

Para correrla sobre otro checkout (p. ej. main) con este script:
cd <checkout> && THRESHOLD_STORE_DIR=... python <ruta a este script> "<fecha-hora>" <salida.json>
Los escenarios de cobertura de RPE 50% y 100% los arma scripts/fingerprint_scenarios.py.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import sys
from io import BytesIO
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path.cwd()))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

from modules.app_clock import frozen_app_now  # noqa: E402

NOW, OUT = sys.argv[1], sys.argv[2]
VERSION = re.compile(r"\b(v|Versión del código: )([0-9a-f]{7,40}|desconocida)\b")
DATA_URI = re.compile(r"data:image/[a-z+]+;base64,[A-Za-z0-9+/=]+")


def norm(text: object) -> str:
    text = DATA_URI.sub(lambda m: "data-uri:" + hashlib.sha1(m.group(0).encode()).hexdigest()[:12], str(text))
    return VERSION.sub(lambda m: m.group(1) + "<VERSION>", text)


def jsonable(value):
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, pd.DataFrame):
        return {"columns": [str(c) for c in value.columns], "csv": value.to_csv(index=True)}
    if isinstance(value, pd.Series):
        return {"series": value.to_csv()}
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if isinstance(value, (np.floating, float)):
        return None if pd.isna(value) else repr(float(value))
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    return norm(repr(value))


def frames(at):
    out = []
    for element in at.dataframe:
        value = element.value
        value = value.data if hasattr(value, "data") else value
        out.append(norm(value.to_csv(index=False)))
    return out


def snapshot(at, captured):
    return {
        "exceptions": [str(e.value) for e in at.exception],
        "markdown": [norm(e.value) for e in at.markdown],
        "caption": [norm(e.value) for e in at.caption],
        "info": [norm(e.value) for e in at.info],
        "warning": [norm(e.value) for e in at.warning],
        "success": [norm(e.value) for e in at.success],
        "error": [norm(e.value) for e in at.error],
        "metric": [[str(m.label), str(m.value), str(m.delta)] for m in at.metric],
        "dataframe": frames(at),
        "expander": [str(e.label) for e in at.expander],
        "plotly_specs": [hashlib.sha1(norm(getattr(e.proto, "spec", "")).encode()).hexdigest() for e in at.get("plotly_chart")],
        "components": jsonable(captured[-1]) if captured else None,
    }


def nav(at, view):
    next(bg for bg in at.button_group if bg.label == "Vista principal").set_value(view).run()


result: dict[str, object] = {"now": NOW}
hoy_payloads: list = []
journeys: list = []
import modules.hoy_component as hoy_component  # noqa: E402
import modules.journey_component as journey_component  # noqa: E402

with frozen_app_now(NOW), \
        mock.patch.object(hoy_component, "render_hoy_panel", lambda payload, key="hoy_panel": hoy_payloads.append(payload)), \
        mock.patch.object(journey_component, "render_athlete_journey", lambda journey, *a, **k: journeys.append(journey)):
    at = AppTest.from_file(str(Path.cwd() / "app.py"), default_timeout=900).run()
    result["Hoy/default"] = snapshot(at, hoy_payloads)
    options = [str(o) for o in at.selectbox(key="decision_week").options]
    current = next((i for i, label in enumerate(options) if "en curso" in label), None)
    if current is not None:
        at.selectbox(key="decision_week").select_index(current).run()
        result["Hoy/en_curso"] = snapshot(at, hoy_payloads)
    closed = [i for i, label in enumerate(options) if "en curso" not in label]
    if len(closed) >= 2:
        at.selectbox(key="decision_week").select_index(closed[1]).run()
        result[f"Hoy/cerrada_vieja {options[closed[1]]}"] = snapshot(at, hoy_payloads)

    nav(at, "Atleta")
    athletes = [str(o) for o in at.selectbox(key="atleta_sel").options][:3]
    for athlete in athletes:
        at.selectbox(key="atleta_sel").set_value(athlete).run()
        for tab in ("Resumen", "Evaluación", "Carga y bienestar", "Fuerza", "Recorrido"):
            at.session_state["atleta_tab"] = tab
            at.run()
            result[f"Atleta/{athlete}/{tab}"] = snapshot(at, journeys if tab == "Recorrido" else [])
    nav(at, "Equipo")
    for tab in ("Mapa y cuadrantes", "Carga del grupo", "Rankings"):
        at.session_state["equipo_tab"] = tab
        at.run()
        result[f"Equipo/{tab}"] = snapshot(at, [])
    nav(at, "Reportes")
    result["Reportes"] = snapshot(at, [])

    from pypdf import PdfReader

    from modules import report_generator as rg

    keys = ("jump_df", "rpe_df", "wellness_df", "completion_df", "raw_df", "maxes_df", "acwr_dict", "mono_dict",
            "weekly_summaries", "athlete_profile_df", "rep_load_df", "prepared_raw_df", "session_notes_df")
    state = {k: at.session_state[k] for k in keys if k in at.session_state}
    figure_log: list[dict[str, object]] = []
    real_figure_to_png = rg._plotly_figure_to_png_bytes

    def _spy_figure_to_png(pio_module, figure, **kwargs):
        if hasattr(figure, "to_json"):
            spec = figure.to_json()
        else:
            spec = json.dumps(jsonable(figure), sort_keys=True)
        png = real_figure_to_png(pio_module, figure, **kwargs)
        figure_log.append({
            "spec": hashlib.sha1(norm(spec).encode()).hexdigest(),
            "size": [kwargs.get("width"), kwargs.get("height"), kwargs.get("scale")],
            "png": png is not None,
        })
        return png

    def _pdf_entries(athlete: str, audience: str) -> None:
        figure_log.clear()
        with mock.patch.object(rg, "_plotly_figure_to_png_bytes", _spy_figure_to_png):
            pdf = rg.generate_visual_report_pdf(dict(state), athlete, audience)
        result[f"PDF_figuras/{audience}/{athlete}"] = list(figure_log)
        reader = PdfReader(BytesIO(pdf))
        result[f"PDF/{audience}/{athlete}"] = {
            "pages": len(reader.pages),
            "text": [norm(page.extract_text() or "") for page in reader.pages],
            "images": [sorted(hashlib.sha1(img.data).hexdigest() for img in page.images) for page in reader.pages],
        }

    for athlete in athletes:
        for audience in ("profe", "atleta"):
            _pdf_entries(athlete, audience)
    all_athletes = sorted(set(state["rpe_df"]["Athlete"].astype(str)))
    snapshot_state = {k: at.session_state[k] for k in (
        "rpe_df", "wellness_df", "completion_df", "rep_load_df", "raw_df", "prepared_raw_df", "session_notes_df",
        "maxes_df", "jump_df", "athlete_profile_df") if k in at.session_state}
    snapshot_state["acwr_dict"] = at.session_state["acwr_dict"] or {}
    snapshot_state["mono_dict"] = at.session_state["mono_dict"] or {}
    snapshot_state["weekly_summaries"] = at.session_state["weekly_summaries"] or {}
    for athlete in all_athletes:
        result[f"readout/{athlete}"] = jsonable(rg.athlete_load_readout(dict(snapshot_state), athlete))

    # ── Fase 0 (PR 1): Excel, No-Plataforma y estado de kaleido ──────────
    # Van despues de todo lo anterior para no alterar el orden de las vistas
    # que ya se comparaban.
    from openpyxl import load_workbook

    # PDF de equipo ("Todos", profe) y PDF de cliente de los mismos atletas.
    for athlete, audience in [("Todos", "profe"), *((athlete, "cliente") for athlete in athletes)]:
        _pdf_entries(athlete, audience)

    excel_scopes = [(athlete, audience) for athlete in athletes for audience in ("profe", "atleta", "cliente")]
    excel_scopes.append(("Todos", "profe"))
    for athlete, audience in excel_scopes:
        sheets = rg.build_report_sheets(dict(state), athlete, report_audience=audience)
        workbook = load_workbook(BytesIO(rg.export_excel(sheets)), read_only=True, data_only=True)
        result[f"Excel/{audience}/{athlete}"] = {
            sheet.title: [[norm(cell) if isinstance(cell, str) else jsonable(cell) for cell in row]
                          for row in sheet.iter_rows(values_only=True)]
            for sheet in workbook.worksheets
        }
        workbook.close()

    nav(at, "No-Plataforma")
    at.session_state["noplat_tab"] = "Análisis No-Plataforma"
    at.run()
    result["No-Plataforma/default"] = snapshot(at, [])
    nonplatform_box = next((box for box in at.selectbox if box.key == "ev_jugador"), None)
    for athlete in ([str(o) for o in nonplatform_box.options][:3] if nonplatform_box is not None else []):
        at.selectbox(key="ev_jugador").set_value(athlete).run()
        result[f"No-Plataforma/{athlete}"] = snapshot(at, [])
    at.session_state["noplat_tab"] = "Cargar sesión MyJump"
    at.run()
    result["No-Plataforma/Cargar sesión MyJump"] = snapshot(at, [])

    rendered = [entry["png"] for key, entries in result.items() if key.startswith("PDF_figuras/") for entry in entries]
    result["kaleido"] = {
        "importable": rg._import_kaleido_backend() is not None,
        "disabled_reason": rg.kaleido_disabled_reason(),
        "browser_path": os.environ.get("BROWSER_PATH"),
        "figures": len(rendered),
        "figures_rendered_png": sum(bool(x) for x in rendered),
    }

Path(OUT).write_text(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
print("ok", OUT, len(result), "entradas")
