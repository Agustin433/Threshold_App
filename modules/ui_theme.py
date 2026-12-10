"""Tema visual del dashboard (solo pantalla; el PDF y el Excel no lo usan).

Colores, bordes, radios y fuentes van primero en `.streamlit/config.toml`
(opciones nativas de Streamlit). Aca queda lo que el tema nativo no cubre:
las clases propias del markup de la app y unos pocos ajustes a widgets.

Selectores: se prefieren las clases estables de Streamlit (`.stMetric`,
`.stTabs`, `.st-key-<key>`) y atributos ARIA (`role`, `aria-selected`).
Cada `data-testid` que queda lleva un comentario con el motivo.
"""

from __future__ import annotations

import streamlit as st

# ── Tokens ────────────────────────────────────────────────────────────
NAVY_900 = "#001843"
NAVY_800 = "#0a2452"
NAVY_700 = "#114165"
NAVY_100 = "#dfe9f0"
ACCENT = "#123f61"
SURFACE_PAGE = "#f7f7f7"
SURFACE_CARD = "#ffffff"
SURFACE_SUNKEN = "#efece9"
BORDER_SUBTLE = "#e0dbd6"
BORDER_DEFAULT = "#c4bdb6"
TEXT_PRIMARY = "#161314"
TEXT_SECONDARY = "#544e4a"
TEXT_TERTIARY = "#716a65"
OK = "#2f6b52"
WARN = "#9c6f22"
DANGER = "#8f2c2c"
OK_TINT = "#e2f0ea"
WARN_TINT = "#f6ecda"
DANGER_TINT = "#f6e2e2"
ACCENT_TINT = "#dbe6ee"
RADIUS_SM = "4px"
RADIUS_MD = "8px"
RADIUS_LG = "16px"

FONT_DISPLAY = "'Archivo Black', Impact, sans-serif"
FONT_SANS = "'Public Sans', 'Helvetica Neue', Arial, sans-serif"
FONT_MONO = "'IBM Plex Mono', 'SF Mono', monospace"

THEME_CSS = f"""
:root {{
  --th-navy-900: {NAVY_900};
  --th-navy-800: {NAVY_800};
  --th-navy-700: {NAVY_700};
  --th-navy-100: {NAVY_100};
  --th-accent: {ACCENT};
  --th-page: {SURFACE_PAGE};
  --th-card: {SURFACE_CARD};
  --th-sunken: {SURFACE_SUNKEN};
  --th-border: {BORDER_SUBTLE};
  --th-border-strong: {BORDER_DEFAULT};
  --th-ink: {TEXT_PRIMARY};
  --th-ink-2: {TEXT_SECONDARY};
  --th-ink-3: {TEXT_TERTIARY};
  --th-ok: {OK};
  --th-warn: {WARN};
  --th-danger: {DANGER};
  --th-ok-tint: {OK_TINT};
  --th-warn-tint: {WARN_TINT};
  --th-danger-tint: {DANGER_TINT};
  --th-accent-tint: {ACCENT_TINT};
  --th-r-sm: {RADIUS_SM};
  --th-r-md: {RADIUS_MD};
  --th-r-lg: {RADIUS_LG};
  --th-display: {FONT_DISPLAY};
  --th-sans: {FONT_SANS};
  --th-mono: {FONT_MONO};
}}

/* Ancho de lectura y aire arriba/abajo del contenido principal. */
.stMainBlockContainer {{
  max-width: 1320px;
  padding-top: 1.5rem;
  padding-bottom: 4rem;
}}

/* Rotulo en mono (antetitulos y etiquetas de datos). */
.th-eyebrow,
.module-kicker,
.subsection-kicker {{
  font-family: var(--th-mono);
  font-size: 0.75rem;
  font-weight: 500;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--th-ink-2);
}}

/* ── Encabezado de modulo ─────────────────────────────────────────── */
.module-header {{
  margin: 0.25rem 0 1.25rem 0;
}}
.module-kicker {{ margin-bottom: 0.5rem; }}
.module-title {{
  font-family: var(--th-display);
  font-weight: 400;
  font-size: clamp(2rem, 4.2vw, 3.5rem);
  line-height: 1;
  color: var(--th-navy-900);
  letter-spacing: 0;
}}
.module-title-2 {{
  font-family: var(--th-display);
  font-weight: 400;
  font-size: clamp(2rem, 4.2vw, 3.5rem);
  line-height: 1.05;
  color: var(--th-ink-3);
}}
.module-subtitle {{
  margin-top: 0.6rem;
  color: var(--th-ink-2);
  font-size: 0.95rem;
  line-height: 1.5;
}}

/* ── Encabezado de seccion ────────────────────────────────────────── */
.subsection-shell {{ margin: 0.5rem 0 0.75rem 0; }}
.subsection-kicker {{ margin-bottom: 0.25rem; }}
.subsection-title {{
  font-family: var(--th-sans);
  font-weight: 700;
  font-size: 1.25rem;
  line-height: 1.3;
  color: var(--th-ink);
}}
.subsection-detail {{
  margin-top: 0.15rem;
  color: var(--th-ink-2);
  font-size: 0.875rem;
  line-height: 1.5;
}}

/* ── Badges de estado (Fuentes cargadas) ──────────────────────────── */
.ui-badge-row {{ display: flex; flex-wrap: wrap; gap: 0.5rem; margin: 0.25rem 0 1rem 0; }}
.ui-badge {{
  display: inline-flex; align-items: center; gap: 0.5rem;
  padding: 0.4rem 0.7rem;
  border-radius: var(--th-r-sm);
  background: var(--th-card);
  border: 1px solid var(--th-border);
  font-size: 0.8rem;
  color: var(--th-ink-2);
}}
.ui-badge strong {{ font-family: var(--th-mono); font-weight: 500; font-size: 0.75rem; }}
.ui-badge-dot {{ width: 8px; height: 8px; border-radius: 999px; background: var(--th-border-strong); }}
.ui-badge--ok {{ color: var(--th-ink); }}
.ui-badge--ok .ui-badge-dot {{ background: var(--th-ok); }}

/* ── Panel de datos activos del sidebar ───────────────────────────── */
.sidebar-panel {{
  background: var(--th-page);
  border: 1px solid var(--th-border);
  border-radius: var(--th-r-md);
  padding: 0.8rem 0.9rem;
  margin: 0.5rem 0 1rem 0;
}}
.sidebar-panel-title {{ margin-bottom: 0.5rem; }}
.sidebar-status-list {{ list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 0.4rem; }}
.sidebar-status-item {{ display: flex; align-items: baseline; gap: 0.5rem; font-size: 0.8rem; line-height: 1.4; color: var(--th-ink-2); }}
.sidebar-status-dot {{ flex: 0 0 8px; height: 8px; border-radius: 999px; background: var(--th-border-strong); }}
.sidebar-status-dot.is-on {{ background: var(--th-ok); }}
.sidebar-status-dot.is-partial {{ background: var(--th-warn); }}

/* ── Avisos propios (_alert) ──────────────────────────────────────── */
.alert-r, .alert-y, .alert-g, .alert-b {{
  padding: 0.8rem 1rem;
  border-radius: var(--th-r-md);
  margin: 0.5rem 0;
  font-size: 0.9rem;
  line-height: 1.55;
  color: var(--th-ink);
}}
.alert-r {{ background: var(--th-danger-tint); }}
.alert-y {{ background: var(--th-warn-tint); }}
.alert-g {{ background: var(--th-ok-tint); }}
.alert-b {{ background: var(--th-accent-tint); }}

/* ── Tarjetas de señal (Hoy) ──────────────────────────────────────── */
.th-card {{
  background: var(--th-card);
  border: 1px solid var(--th-border);
  border-radius: var(--th-r-md);
  padding: 1rem 1.1rem;
  min-height: 128px;
  margin-bottom: 0.75rem;
  box-sizing: border-box;
}}
.th-card-value {{
  font-family: var(--th-mono);
  font-size: 1.75rem;
  line-height: 1.1;
  color: var(--th-navy-900);
  margin: 0.45rem 0 0.4rem 0;
  overflow-wrap: anywhere;
}}
.th-card-detail {{ font-size: 0.85rem; line-height: 1.45; color: var(--th-ink-2); }}
/* El tono se marca con una franja superior, no con el color del numero. */
.th-card--success {{ box-shadow: inset 0 3px 0 var(--th-ok); }}
.th-card--warning {{ box-shadow: inset 0 3px 0 var(--th-warn); }}
.th-card--danger {{ box-shadow: inset 0 3px 0 var(--th-danger); }}
.th-card--info {{ box-shadow: inset 0 3px 0 var(--th-accent); }}

/* ── Tarjetas y notas propias ─────────────────────────────────────── */
.th-note {{
  background: var(--th-card);
  border: 1px solid var(--th-border);
  border-radius: var(--th-r-md);
  padding: 1rem 1.15rem;
  margin: 0.25rem 0 0.8rem 0;
}}
.th-note-title {{ font-weight: 700; font-size: 1rem; color: var(--th-ink); margin: 0.3rem 0 0.4rem 0; }}
.th-note-body {{ font-size: 0.92rem; line-height: 1.6; color: var(--th-ink); }}
.th-note ul {{ margin: 0.6rem 0 0; padding: 0 0 0 1rem; color: var(--th-ink-2); }}
.th-note-line {{ margin: 0 0 0.35rem; color: var(--th-ink); }}

.th-alert {{
  background: var(--th-card);
  border: 1px solid var(--th-border);
  border-radius: var(--th-r-md);
  padding: 0.8rem 1rem;
  margin: 0 0 0.5rem 0;
}}
.th-alert-meta {{ font-family: var(--th-mono); font-size: 0.72rem; letter-spacing: 0.06em; text-transform: uppercase; }}
.th-alert--danger .th-alert-meta {{ color: var(--th-danger); }}
.th-alert--warning .th-alert-meta {{ color: #7a5618; }}
.th-alert--info .th-alert-meta {{ color: var(--th-accent); }}
.th-alert--danger {{ border-left: 3px solid var(--th-danger); }}
.th-alert--warning {{ border-left: 3px solid var(--th-warn); }}
.th-alert--info {{ border-left: 3px solid var(--th-accent); }}
.th-alert-title {{ font-weight: 700; font-size: 0.98rem; color: var(--th-ink); margin-top: 0.25rem; }}
.th-alert-message {{ font-size: 0.9rem; line-height: 1.5; color: var(--th-ink-2); margin-top: 0.15rem; }}
.th-alert-action {{ font-size: 0.9rem; font-weight: 600; color: var(--th-ink); margin-top: 0.35rem; }}

.th-chip-row {{ display: flex; gap: 0.45rem; flex-wrap: wrap; margin: 0.2rem 0 0.9rem; }}
.th-chip {{
  display: inline-flex; align-items: center;
  padding: 0.3rem 0.65rem;
  border-radius: var(--th-r-sm);
  font-size: 0.85rem; font-weight: 600;
  border: 1px solid var(--th-border);
}}
.th-chip--green {{ background: var(--th-ok-tint); color: var(--th-ok); }}
.th-chip--yellow {{ background: var(--th-warn-tint); color: #7a5618; }}
.th-chip--red {{ background: var(--th-danger-tint); color: var(--th-danger); }}
.th-chip--gray {{ background: var(--th-sunken); color: var(--th-ink-2); }}

.th-quality {{
  width: 100%; box-sizing: border-box;
  margin: 0 0 8px 0; padding: 8px 12px;
  border-radius: var(--th-r-sm);
  font-size: 0.88rem;
}}
.th-quality--warning {{ background: var(--th-warn-tint); color: #7a5618; }}
.th-quality--danger {{ background: var(--th-danger-tint); color: var(--th-danger); }}
.th-quality--info {{ background: var(--th-accent-tint); color: #0d2f49; }}

/* ── Tabla HTML de carga semanal (Hoy, Bloque 1) ─────────────────── */
table.hoy-load {{ width: 100%; border-collapse: collapse; font-size: 0.86rem; table-layout: auto; background: var(--th-card); }}
table.hoy-load th {{
  text-align: left; padding: 0.55rem 0.6rem;
  font-family: var(--th-mono); font-size: 0.72rem; font-weight: 500; letter-spacing: 0.04em;
  color: var(--th-ink-2); border-bottom: 2px solid var(--th-navy-800);
}}
table.hoy-load td {{ padding: 0.5rem 0.6rem; border-bottom: 1px solid var(--th-border); vertical-align: top; overflow-wrap: anywhere; }}
table.hoy-load td:not(:first-child) {{ font-family: var(--th-mono); font-size: 0.82rem; }}
table.hoy-load td.span {{ font-family: var(--th-sans); color: var(--th-ink-2); background: var(--th-sunken); }}
table.hoy-load td.pos {{ color: var(--th-ok); font-weight: 600; }}
table.hoy-load td.neg {{ color: var(--th-danger); font-weight: 600; }}

/* ── Widgets nativos: lo que config.toml no cubre ─────────────────── */
/* Valor de st.metric en mono. Streamlit no expone una clase para el valor:
   data-testid="stMetricValue" es el unico ancla estable. */
.stMetric [data-testid="stMetricValue"] {{
  font-family: var(--th-mono);
  font-weight: 500;
  color: var(--th-ink);
}}
.stMetric {{
  background: var(--th-card);
  border: 1px solid var(--th-border);
  border-radius: var(--th-r-md);
  padding: 0.85rem 1rem;
}}

/* Pestanas: rotulo en sans, subrayado en navy. */
.stTabs [role="tab"] {{ font-weight: 600; }}

/* Graficos sobre tarjeta blanca, como en la maqueta. */
.stPlotlyChart {{
  background: var(--th-card);
  border: 1px solid var(--th-border);
  border-radius: var(--th-r-md);
  padding: 0.35rem 0.25rem 0.1rem;
}}

/* Expander: titulo con peso de seccion. */
.stExpander summary {{ font-weight: 600; }}
"""


def inject_theme() -> None:
    """Pinta la hoja de estilos de la app (una vez por corrida)."""
    st.markdown(f"<style>{THEME_CSS}</style>", unsafe_allow_html=True)
