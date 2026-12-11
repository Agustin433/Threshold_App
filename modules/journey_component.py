"""Atleta > Recorrido: grafo por pasos (Streamlit Custom Components v2).

Recibe el payload de `modules.athlete_journey.build_athlete_journey` y lo
dibuja: panel de texto a la izquierda, grafo en canvas a la derecha y una
barra de 6 pasos abajo. El paso activo vuelve a Python con
`setStateValue("step", ...)`, asi sobrevive a los reruns.

No calcula nada: si un paso viene INSUFFICIENT se dibuja hueco y con su
motivo; un nodo sin valor se dibuja sin numero.
"""

from __future__ import annotations

import streamlit as st

COMPONENT_NAME = "threshold_athlete_journey"
STATE_KEY_PREFIX = "athlete_journey"

_HTML = """
<div class="tj-root" tabindex="0" aria-roledescription="recorrido por pasos">
  <div class="tj-panel">
    <div class="tj-text">
      <div class="tj-kicker">ATLETA → EVALUACIÓN → HOY</div>
      <div class="tj-eyebrow"></div>
      <h3 class="tj-title"></h3>
      <div class="tj-status"></div>
      <ul class="tj-lines"></ul>
      <div class="tj-nodes"></div>
      <div class="tj-nav">
        <button type="button" class="tj-prev" aria-label="Paso anterior">←</button>
        <span class="tj-count"></span>
        <button type="button" class="tj-next" aria-label="Paso siguiente">→</button>
      </div>
    </div>
    <div class="tj-stage"><canvas class="tj-canvas" role="img"></canvas></div>
  </div>
  <div class="tj-rail" role="tablist" aria-label="Pasos del recorrido"></div>
</div>
"""

_CSS = """
.tj-root { font-family: 'Public Sans', var(--st-font, sans-serif); color: #ffffff; outline: none; }
.tj-root:focus-visible { box-shadow: 0 0 0 2px #ffffff, 0 0 0 4px #123f61; border-radius: 16px; }
.tj-panel { display: flex; flex-wrap: wrap; background: #001843; border-radius: 16px 16px 0 0; min-height: 520px; }
.tj-text { flex: 0 1 380px; min-width: 260px; box-sizing: border-box; padding: 32px; display: flex; flex-direction: column; gap: 12px; }
.tj-kicker { font-family: 'IBM Plex Mono', var(--st-code-font, monospace); font-size: 11px; letter-spacing: 0.08em; color: #dfe9f0; }
.tj-eyebrow { font-family: 'IBM Plex Mono', var(--st-code-font, monospace); font-size: 13px; letter-spacing: 0.08em; }
.tj-title { margin: 0; font-family: 'Archivo Black', Impact, sans-serif; font-size: 30px; line-height: 1.1; font-weight: 400; color: #ffffff; }
.tj-status { font-size: 12px; color: #dfe9f0; }
.tj-status:empty { display: none; }
.tj-lines { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 6px; font-size: 14px; line-height: 1.45; color: #dfe9f0; }
.tj-nodes { display: flex; flex-wrap: wrap; gap: 8px; }
.tj-chip { background: transparent; color: #ffffff; border: 1px solid #dfe9f0; border-radius: 4px; padding: 8px 10px; min-height: 40px; font-size: 13px; cursor: pointer; font-family: inherit; }
.tj-chip[aria-pressed="true"] { background: #ffffff; color: #001843; }
.tj-chip .v { font-family: 'IBM Plex Mono', var(--st-code-font, monospace); margin-left: 6px; }
.tj-chip.empty { border-style: dashed; color: #dfe9f0; }
.tj-nav { margin-top: auto; display: flex; align-items: center; gap: 12px; }
.tj-nav button { background: transparent; color: #ffffff; border: 1px solid #dfe9f0; border-radius: 999px; width: 44px; height: 44px; font-size: 18px; cursor: pointer; }
.tj-nav button:disabled { opacity: 0.35; cursor: default; }
.tj-count { font-family: 'IBM Plex Mono', var(--st-code-font, monospace); font-size: 12px; color: #dfe9f0; }
.tj-stage { flex: 1 1 360px; min-width: 0; position: relative; min-height: 400px; touch-action: pan-y; }
.tj-canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
.tj-rail { display: flex; overflow-x: auto; background: #001843; border-top: 1px solid #114165; border-radius: 0 0 16px 16px; }
.tj-tab { flex: 1 0 auto; background: transparent; color: #dfe9f0; border: none; border-bottom: 2px solid transparent; padding: 12px 14px; min-height: 48px; cursor: pointer; font-size: 14px; white-space: nowrap; font-family: inherit; }
.tj-tab .n { font-family: 'IBM Plex Mono', var(--st-code-font, monospace); font-size: 11px; margin-right: 6px; }
.tj-tab[aria-selected="true"] { background: #0a2452; color: #ffffff; border-bottom-color: #ffffff; }
.tj-tab.insufficient { color: #8fa3b8; }
.tj-tab:focus-visible, .tj-chip:focus-visible, .tj-nav button:focus-visible { outline: 2px solid #ffffff; outline-offset: 2px; }
"""

_JS = """
const instances = new WeakMap();
const HUB_STEPS = ["bienestar", "evaluacion", "perfil_nm", "carga"];
const ANGLES = [-150, -30, 30, 150];

function clamp(value, low, high) { return Math.max(low, Math.min(high, value)); }

function label(ctx, x, y, ux, uy, gap, lines) {
  // Texto en la direccion (ux, uy) desde el punto: a la derecha, izquierda o arriba/abajo, sin pisar el nodo.
  ctx.textAlign = ux > 0.35 ? "left" : (ux < -0.35 ? "right" : "center");
  let ty = y + uy * gap + 4;
  if (ctx.textAlign === "center") ty = uy >= 0 ? y + gap + 8 : y - gap - 4 - 14 * (lines.length - 1);
  const tx = x + ux * gap;
  lines.forEach((line, i) => { ctx.font = line.font; ctx.fillStyle = line.color; ctx.fillText(line.text, tx, ty + i * 14); });
}

function unit(x0, y0, x1, y1) { const dx = x1 - x0, dy = y1 - y0, d = Math.hypot(dx, dy) || 1; return [dx / d, dy / d]; }

function curve(ctx, x0, y0, x1, y1, t) {
  const mx = (x0 + x1) / 2 + (y1 - y0) * 0.18, my = (y0 + y1) / 2 - (x1 - x0) * 0.18;
  const point = (u) => { const v = 1 - u; return [v * v * x0 + 2 * v * u * mx + u * u * x1, v * v * y0 + 2 * v * u * my + u * u * y1]; };
  ctx.beginPath(); ctx.moveTo(x0, y0);
  const n = Math.max(1, Math.round(24 * t));
  for (let k = 1; k <= n; k++) { const p = point(k / 24); ctx.lineTo(p[0], p[1]); }
  ctx.stroke();
  return point;
}

function draw(inst, time) {
  const cv = inst.canvas; const journey = inst.journey;
  if (!cv || !journey) return;
  const dpr = window.devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
  if (!w || !h) return;
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
  const ctx = cv.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
  const steps = journey.steps, st = inst.step, k = inst.reduce ? 1 : 0.08;
  const activeId = steps[st] ? steps[st].id : null;
  HUB_STEPS.forEach((id, i) => {
    const index = steps.findIndex((s) => s.id === id);
    const target = st >= index ? 1 : 0;
    inst.grow[i] += (target - inst.grow[i]) * k;
  });
  inst.conv += ((activeId === "hoy" ? 1 : 0) - inst.conv) * k;
  const cx = w / 2, cy = h / 2, R = Math.min(w, h) * 0.34, conv = inst.conv, tt = inst.reduce ? 0 : time / 1000;
  if (conv > 0.01) {
    const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * 0.9);
    glow.addColorStop(0, "rgba(223,233,240," + (0.2 * conv) + ")"); glow.addColorStop(1, "rgba(223,233,240,0)");
    ctx.fillStyle = glow; ctx.fillRect(0, 0, w, h);
  }
  ctx.textAlign = "center";
  const profile = steps.find((s) => s.id === "perfil");
  if (profile && activeId === "perfil") {
    profile.nodes.forEach((node, j) => {
      const b = (-90 + j * 120) * Math.PI / 180, x = cx + Math.cos(b) * R * 0.5, y = cy + Math.sin(b) * R * 0.5;
      ctx.strokeStyle = "rgba(223,233,240,0.35)"; ctx.lineWidth = 1.2; curve(ctx, cx, cy, x, y, 1);
      ctx.fillStyle = node.value ? "#dfe9f0" : "#001843"; ctx.strokeStyle = "#dfe9f0";
      ctx.beginPath(); ctx.arc(x, y, 4, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      const u = unit(cx, cy, x, y);
      label(ctx, x, y, u[0], u[1], 10, [
        { text: node.label, font: "12px 'Public Sans', sans-serif", color: "#dfe9f0" },
        { text: node.value || "sin dato", font: "11px 'IBM Plex Mono', monospace", color: "#ffffff" },
      ]);
    });
  }
  HUB_STEPS.forEach((id, i) => {
    const step = steps.find((s) => s.id === id); const g = inst.grow[i];
    if (!step || g < 0.01) return;
    const a = ANGLES[i] * Math.PI / 180, rr = R * (1 - 0.3 * conv);
    const x = cx + Math.cos(a) * rr, y = cy + Math.sin(a) * rr * 0.9;
    const active = id === activeId, empty = step.status !== "ok";
    ctx.setLineDash(empty ? [4, 4] : []);
    ctx.strokeStyle = active ? "rgba(255,255,255,0.9)" : "rgba(223,233,240," + (0.3 + 0.3 * conv) + ")";
    ctx.lineWidth = active ? 2 : 1.2;
    const point = curve(ctx, cx, cy, x, y, g);
    ctx.setLineDash([]);
    if (!inst.reduce && !empty && g > 0.95) {
      for (let p = 0; p < 2; p++) {
        const q = point((tt * 0.35 + p * 0.5 + i * 0.13) % 1);
        ctx.fillStyle = "rgba(255,255,255,0.85)"; ctx.beginPath(); ctx.arc(q[0], q[1], 2, 0, Math.PI * 2); ctx.fill();
      }
    }
    const sub = clamp((g - 0.4) / 0.6, 0, 1);
    step.nodes.forEach((node, j) => {
      if (sub <= 0) return;
      const n = step.nodes.length, b = a + (j - (n - 1) / 2) * 0.62;
      const sx = x + Math.cos(b) * R * 0.44, sy = y + Math.sin(b) * R * 0.44;
      ctx.globalAlpha = sub; ctx.lineWidth = 1; ctx.strokeStyle = "rgba(223,233,240,0.3)"; curve(ctx, x, y, sx, sy, sub);
      const hl = active && inst.chip === j;
      ctx.fillStyle = node.value ? (hl ? "#ffffff" : "#dfe9f0") : "#001843"; ctx.strokeStyle = "#dfe9f0";
      ctx.beginPath(); ctx.arc(sx, sy, hl ? 6 : 3.5, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      if (active || conv < 0.5) {
        const u = unit(x, y, sx, sy), lines = [{ text: node.label, font: (hl ? "600 " : "") + "12px 'Public Sans', sans-serif", color: "#dfe9f0" }];
        if (active) lines.push({ text: node.value || "sin dato", font: "11px 'IBM Plex Mono', monospace", color: "#ffffff" });
        label(ctx, sx, sy, u[0], u[1], 9, lines);
      }
      ctx.globalAlpha = 1;
    });
    const rad = 9 + 6 * g + (active ? 4 : 0);
    ctx.globalAlpha = g; ctx.lineWidth = 1.5; ctx.strokeStyle = "#dfe9f0";
    ctx.setLineDash(empty ? [3, 3] : []);
    ctx.fillStyle = empty ? "#001843" : (active ? "#ffffff" : "#1d5a82");
    ctx.beginPath(); ctx.arc(x, y, rad, 0, Math.PI * 2); ctx.fill(); ctx.stroke(); ctx.setLineDash([]);
    const toCenter = unit(x, y, cx, cy);
    label(ctx, x, y, toCenter[0] * 0.2, toCenter[1] >= 0 ? 1 : -1, rad + 6, [
      { text: step.label.toUpperCase(), font: "600 12px 'IBM Plex Mono', monospace", color: "#ffffff" },
      ...(empty ? [{ text: "SIN DATO", font: "11px 'IBM Plex Mono', monospace", color: "#8fa3b8" }] : []),
    ]);
    ctx.globalAlpha = 1;
  });
  ctx.textAlign = "center";
  const cr = 38 + 8 * conv, name = String(journey.athlete || "").split(" ")[0] || "Atleta";
  ctx.fillStyle = "#f7f7f7"; ctx.beginPath(); ctx.arc(cx, cy, cr, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = "#001843"; ctx.textBaseline = "middle";
  const size = Math.min(cr * 0.5, (cr * 1.7) / Math.max(4, name.length) * 1.6);
  ctx.font = Math.round(size) + "px 'Archivo Black', sans-serif"; ctx.fillText(name, cx, cy + 1);
  ctx.textBaseline = "alphabetic";
}

function renderText(inst) {
  const root = inst.root, journey = inst.journey, steps = journey.steps, st = inst.step, step = steps[st];
  root.querySelector(".tj-eyebrow").textContent = step.eyebrow;
  root.querySelector(".tj-title").textContent = step.title;
  root.querySelector(".tj-status").textContent = step.status === "ok" ? "" : "Dato insuficiente";
  const lines = root.querySelector(".tj-lines"); lines.replaceChildren();
  step.lines.forEach((text) => { const li = document.createElement("li"); li.textContent = text; lines.appendChild(li); });
  const nodes = root.querySelector(".tj-nodes"); nodes.replaceChildren();
  step.nodes.forEach((node, j) => {
    const b = document.createElement("button"); b.type = "button"; b.className = "tj-chip" + (node.value ? "" : " empty");
    b.setAttribute("aria-pressed", String(inst.chip === j));
    b.append(node.label);
    const v = document.createElement("span"); v.className = "v"; v.textContent = node.value || "—"; b.appendChild(v);
    b.onclick = () => { inst.chip = inst.chip === j ? -1 : j; renderText(inst); };
    nodes.appendChild(b);
  });
  root.querySelector(".tj-count").textContent = (st + 1) + " / " + steps.length;
  root.querySelector(".tj-prev").disabled = st === 0;
  root.querySelector(".tj-next").disabled = st === steps.length - 1;
  const rail = root.querySelector(".tj-rail"); rail.replaceChildren();
  steps.forEach((s, i) => {
    const b = document.createElement("button"); b.type = "button"; b.setAttribute("role", "tab");
    b.className = "tj-tab" + (s.status === "ok" ? "" : " insufficient");
    b.setAttribute("aria-selected", String(i === st));
    const n = document.createElement("span"); n.className = "n"; n.textContent = "0" + (i + 1); b.appendChild(n);
    b.append(s.label);
    b.onclick = () => inst.go(i);
    rail.appendChild(b);
  });
  root.querySelector(".tj-canvas").setAttribute("aria-label", "Grafo del recorrido: " + step.eyebrow + ". " + step.title);
}

export default function (component) {
  const { data, parentElement, setStateValue } = component;
  const root = parentElement.querySelector(".tj-root");
  if (!root || !data || !data.journey || !data.journey.steps || !data.journey.steps.length) return;
  let inst = instances.get(parentElement);
  if (!inst) {
    inst = { root, canvas: root.querySelector(".tj-canvas"), grow: [0, 0, 0, 0], conv: 0, chip: -1, step: 0, raf: 0 };
    inst.reduce = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    const loop = (time) => { inst.raf = requestAnimationFrame(loop); draw(inst, time); };
    inst.raf = requestAnimationFrame(loop);
    instances.set(parentElement, inst);
  }
  inst.journey = data.journey;
  inst.setStateValue = setStateValue;
  const last = data.journey.steps.length - 1;
  if (inst.athlete !== data.journey.athlete) { inst.athlete = data.journey.athlete; inst.grow = [0, 0, 0, 0]; inst.conv = 0; }
  inst.go = (i) => {
    const next = clamp(i, 0, last);
    if (next === inst.step) return;
    inst.step = next; inst.chip = -1; renderText(inst);
    inst.setStateValue("step", next);
  };
  inst.step = clamp(Number(data.step) || 0, 0, last);
  root.querySelector(".tj-prev").onclick = () => inst.go(inst.step - 1);
  root.querySelector(".tj-next").onclick = () => inst.go(inst.step + 1);
  root.onkeydown = (e) => {
    if (e.key === "ArrowRight") { inst.go(inst.step + 1); e.preventDefault(); }
    else if (e.key === "ArrowLeft") { inst.go(inst.step - 1); e.preventDefault(); }
  };
  const stage = root.querySelector(".tj-stage");
  stage.onpointerdown = (e) => { inst.swipeX = e.clientX; };
  stage.onpointerup = (e) => {
    if (inst.swipeX == null) return;
    const dx = e.clientX - inst.swipeX; inst.swipeX = null;
    if (Math.abs(dx) > 40) inst.go(inst.step + (dx < 0 ? 1 : -1));
  };
  renderText(inst);
  return () => { cancelAnimationFrame(inst.raf); instances.delete(parentElement); };
}
"""

_JOURNEY = st.components.v2.component(COMPONENT_NAME, html=_HTML, css=_CSS, js=_JS)


def render_athlete_journey(journey: dict, *, athlete_key: str) -> int:
    """Dibuja el recorrido y devuelve el paso activo (0..5).

    `athlete_key` separa el estado por atleta: cambiar de atleta arranca en el
    paso 1, volver a uno ya visto retoma donde quedo.
    """
    key = f"{STATE_KEY_PREFIX}_{athlete_key}"
    steps = journey.get("steps") or []
    stored = st.session_state.get(key)
    step = 0
    if stored is not None:
        try:
            step = int(stored.get("step", 0) or 0)
        except (AttributeError, TypeError, ValueError):
            step = 0
    step = max(0, min(step, max(len(steps) - 1, 0)))
    result = _JOURNEY(
        data={"journey": journey, "step": step},
        key=key,
        default={"step": step},
        on_step_change=lambda: None,
    )
    try:
        return int(getattr(result, "step", step) or 0)
    except (TypeError, ValueError):
        return step
