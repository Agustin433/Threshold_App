"""Hoy: panel navy de alertas + sRPE semanal (Streamlit Custom Components v2).

Mismo patron que `journey_component`: corre en el DOM de la app, no en un
iframe. Elegir una alerta cambia el panel en el cliente y NO vuelve a Python
(no hay `setStateValue`), asi que no dispara reruns.

No calcula nada: recibe las alertas ejecutivas ya elegidas por
`select_executive_alerts` y las filas de sRPE de la tabla de carga semanal
(`compare_weekly_load`), con los textos ya formateados.
"""

from __future__ import annotations

import streamlit as st

COMPONENT_NAME = "threshold_hoy_panel"

# Rotulos de producto para las alertas (los codigos internos no se muestran).
ALERT_CATEGORY_LABELS = {
    "evaluations": "Evaluaciones",
    "data_quality": "Calidad de datos",
    "load_risk": "Carga",
    "adherence": "Adherencia",
}
ALERT_SEVERITY_LABELS = {"danger": "Alta", "warning": "Media", "info": "Baja"}


def short_athlete_name(name: str) -> str:
    parts = str(name).split()
    return f"{parts[0][0]}. {' '.join(parts[1:])}" if len(parts) > 1 and parts[0] else str(name)


def panel_alerts(executive_alerts: list[dict[str, object]] | None) -> list[dict[str, str]]:
    """Las alertas ejecutivas tal como las muestra el panel (mismo orden, solo formato)."""
    items = []
    for alert in executive_alerts or []:
        severity = str(alert.get("severity", "info"))
        severity = severity if severity in ALERT_SEVERITY_LABELS else "info"
        raw_category = str(alert.get("category", "alert"))
        athlete = str(alert.get("athlete") or "Equipo")
        priority = ALERT_SEVERITY_LABELS[severity]
        items.append({
            "athlete": athlete,
            "short": short_athlete_name(athlete),
            "severity": severity,
            "priority_short": priority,
            "priority": f"Prioridad {priority}",
            "category": ALERT_CATEGORY_LABELS.get(raw_category, raw_category.replace("_", " ").capitalize()),
            "title": str(alert.get("title", "")),
            "message": str(alert.get("message", "")),
            "action": str(alert.get("action", "")),
        })
    return items


def hoy_title(executive_alerts: list[dict[str, object]] | None) -> tuple[str, str]:
    """Titulo en dos tonos de Hoy, contado sobre la MISMA lista que muestra el panel.

    Primer tono sin punto final (lo pone el CSS de .module-title).
    """
    alerts = list(executive_alerts or [])
    if not alerts:
        return "Sin alertas altas", "Antes de entrenar."
    high = [alert for alert in alerts if alert.get("severity") == "danger"]
    athletes = {str(alert.get("athlete")).strip() for alert in high if str(alert.get("athlete") or "").strip()}
    if athletes:
        noun = "atleta" if len(athletes) == 1 else "atletas"
        return f"{len(athletes)} {noun} para mirar", "Antes de entrenar."
    count = len(alerts)
    to_review = f"{count} {'alerta' if count == 1 else 'alertas'} para revisar."
    if high:
        # Altas solo de equipo (sin atleta): no se puede decir "Sin alertas altas".
        return "Alertas altas del equipo", to_review
    return "Sin alertas altas", to_review

_HTML = """
<section class="hp-root" aria-label="Alertas priorizadas y sRPE semanal">
  <div class="hp-split">
    <div class="hp-alert" aria-live="polite">
      <div class="hp-eyebrow"></div>
      <h2 class="hp-name"></h2>
      <p class="hp-title"></p>
      <p class="hp-desc"></p>
      <div class="hp-todo">
        <div class="hp-todo-label">QUÉ HACER</div>
        <p class="hp-action"></p>
      </div>
    </div>
    <div class="hp-bars">
      <div class="hp-legend"></div>
      <ul class="hp-rows"></ul>
      <p class="hp-empty"></p>
    </div>
  </div>
  <div class="hp-rail" role="tablist" aria-label="Alertas ejecutivas"></div>
</section>
"""

_CSS = """
.hp-root { font-family: 'Public Sans', var(--st-font, sans-serif); background: #001843; color: #ffffff; border-radius: 16px; overflow: hidden; }
.hp-split { display: flex; flex-wrap: wrap; }
.hp-alert { flex: 0 1 380px; min-width: 260px; box-sizing: border-box; padding: 32px; display: flex; flex-direction: column; gap: 12px; }
.hp-eyebrow, .hp-legend, .hp-todo-label { font-family: 'IBM Plex Mono', var(--st-code-font, monospace); font-size: 11px; letter-spacing: 0.08em; color: #dfe9f0; }
.hp-eyebrow, .hp-todo-label { text-transform: uppercase; }
.hp-name { margin: 0; font-family: 'Archivo Black', Impact, sans-serif; font-weight: 400; font-size: 34px; line-height: 1.05; color: #ffffff; overflow-wrap: anywhere; }
.hp-title { margin: 0; font-size: 15px; font-weight: 600; color: #ffffff; }
.hp-title:empty, .hp-desc:empty, .hp-empty:empty { display: none; }
.hp-desc { margin: 0; font-size: 15px; line-height: 1.5; color: #dfe9f0; }
.hp-todo { margin-top: auto; border-top: 1px solid #114165; padding-top: 14px; display: flex; flex-direction: column; gap: 8px; }
.hp-todo[hidden] { display: none; }
.hp-action { margin: 0; font-size: 15px; line-height: 1.5; color: #ffffff; }
.hp-bars { flex: 1 1 400px; min-width: 0; box-sizing: border-box; padding: 32px; display: flex; flex-direction: column; gap: 6px; }
.hp-legend { margin-bottom: 8px; line-height: 1.6; }
.hp-rows { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.hp-row { display: flex; align-items: center; gap: 12px; font-size: 12px; }
.hp-row-name { flex: 0 0 120px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: #dfe9f0; }
.hp-row.on .hp-row-name { color: #ffffff; font-weight: 700; }
.hp-track { flex: 1; min-width: 0; position: relative; height: 14px; }
.hp-prev { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 2px; background: rgba(223, 233, 240, 0.22); }
.hp-cur { position: absolute; left: 0; top: 3px; bottom: 3px; border-radius: 2px; background: #4a86b0; }
.hp-row.on .hp-cur { background: #ffffff; }
.hp-val { flex: 0 0 auto; min-width: 44px; text-align: right; font-family: 'IBM Plex Mono', var(--st-code-font, monospace); color: #dfe9f0; }
.hp-row.on .hp-val { color: #ffffff; }
.hp-empty { margin: 0; font-size: 14px; color: #dfe9f0; }
.hp-rail { display: flex; overflow-x: auto; border-top: 1px solid #114165; }
.hp-rail:empty { display: none; }
.hp-tab { flex: 1 0 auto; background: transparent; color: #dfe9f0; border: none; border-bottom: 2px solid transparent; padding: 14px 16px; min-height: 48px; cursor: pointer; font-size: 14px; white-space: nowrap; font-family: inherit; }
.hp-tab .n { font-family: 'IBM Plex Mono', var(--st-code-font, monospace); font-size: 11px; margin-right: 6px; }
.hp-tab .pr { font-family: 'IBM Plex Mono', var(--st-code-font, monospace); font-size: 10px; letter-spacing: 0.06em; text-transform: uppercase; margin-left: 8px; padding: 2px 6px; border-radius: 4px; border: 1px solid rgba(223, 233, 240, 0.45); color: #dfe9f0; }
.hp-tab .pr--danger { background: #f6e2e2; border-color: #f6e2e2; color: #8f2c2c; }
.hp-tab[aria-selected="true"] { background: #0a2452; color: #ffffff; border-bottom-color: #ffffff; }
.hp-tab:focus-visible { outline: 2px solid #ffffff; outline-offset: -4px; }
@media (max-width: 640px) {
  .hp-alert, .hp-bars { padding: 20px; }
  .hp-name { font-size: 26px; }
  .hp-row-name { flex-basis: 92px; }
}
"""

_JS = """
const instances = new WeakMap();

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}

function render(inst) {
  const root = inst.root, data = inst.data, alerts = data.alerts || [], i = inst.index;
  const alert = alerts[i];
  root.querySelector(".hp-eyebrow").textContent = alert
    ? ["ALERTA " + (i + 1) + " DE " + alerts.length, alert.priority, alert.category].filter(Boolean).join(" · ")
    : "ALERTAS";
  root.querySelector(".hp-name").textContent = alert ? alert.athlete : (data.empty_title || "Sin alertas");
  root.querySelector(".hp-title").textContent = alert ? alert.title : "";
  root.querySelector(".hp-desc").textContent = alert ? alert.message : (data.empty_text || "");
  root.querySelector(".hp-action").textContent = alert ? alert.action : "";
  root.querySelector(".hp-todo").hidden = !(alert && alert.action);

  const bars = data.bars || {}, rows = bars.rows || [];
  root.querySelector(".hp-legend").textContent = bars.legend || "";
  const list = root.querySelector(".hp-rows"); list.replaceChildren();
  const max = Math.max(1, ...rows.map((r) => Math.max(r.cur || 0, r.prev || 0)));
  const selected = alert ? alert.athlete : null;
  rows.forEach((row) => {
    const li = el("li", "hp-row" + (row.name === selected ? " on" : ""));
    li.setAttribute("aria-label", row.aria);
    const name = el("span", "hp-row-name", row.name); name.title = row.name;
    const track = el("span", "hp-track"); track.setAttribute("aria-hidden", "true");
    const cur = el("span", "hp-cur"); cur.style.width = (100 * (row.cur || 0) / max) + "%";
    // Semana en curso: sin barra de la semana anterior (prev viene null).
    if (row.prev != null) {
      const prev = el("span", "hp-prev"); prev.style.width = (100 * row.prev / max) + "%";
      track.append(prev);
    }
    track.append(cur);
    li.append(name, track, el("span", "hp-val", row.cur_text));
    list.appendChild(li);
  });
  root.querySelector(".hp-empty").textContent = rows.length ? "" : (bars.empty_text || "");

  const rail = root.querySelector(".hp-rail"); rail.replaceChildren();
  alerts.forEach((a, k) => {
    const b = el("button", "hp-tab"); b.type = "button"; b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", String(k === i)); b.tabIndex = k === i ? 0 : -1;
    b.appendChild(el("span", "n", (k < 9 ? "0" : "") + (k + 1)));
    b.append(a.short || a.athlete);
    if (a.priority_short) b.appendChild(el("span", "pr pr--" + (a.severity || "info"), a.priority_short));
    b.setAttribute("aria-label", "Alerta " + (k + 1) + ": " + a.athlete + ", prioridad " + (a.priority_short || ""));
    b.onclick = () => { inst.index = k; render(inst); };
    b.onkeydown = (e) => {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      e.preventDefault();
      inst.index = (k + (e.key === "ArrowRight" ? 1 : alerts.length - 1)) % alerts.length;
      render(inst);
      const tabs = root.querySelectorAll(".hp-tab"); if (tabs[inst.index]) tabs[inst.index].focus();
    };
    rail.appendChild(b);
  });
}

export default function (component) {
  const { data, parentElement } = component;
  const root = parentElement.querySelector(".hp-root");
  if (!root || !data) return;
  let inst = instances.get(parentElement);
  if (!inst) { inst = { root, index: 0 }; instances.set(parentElement, inst); }
  inst.data = data;
  const count = (data.alerts || []).length;
  if (inst.index >= count) inst.index = 0;
  render(inst);
  return () => { instances.delete(parentElement); };
}
"""

_HOY_PANEL = st.components.v2.component(COMPONENT_NAME, html=_HTML, css=_CSS, js=_JS)


def render_hoy_panel(payload: dict, *, key: str = "hoy_panel") -> None:
    """Dibuja el panel. El estado (alerta elegida) vive solo en el cliente."""
    _HOY_PANEL(data=payload, key=key)
