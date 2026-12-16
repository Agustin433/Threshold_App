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
  /* Deja libre la franja del header de Streamlit (toolbar). */
  padding-top: 4rem;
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

/* ── Barra superior: marca + navegacion + fecha ───────────────────── */
.st-key-th_topbar {{
  background: var(--th-card);
  border-bottom: 2px solid var(--th-accent);
  border-radius: var(--th-r-md) var(--th-r-md) 0 0;
  padding: 0.6rem 1rem;
  margin-bottom: 0.25rem;
}}
.th-brand {{ display: flex; align-items: center; gap: 0.75rem; }}
.th-brand-icon {{ width: 36px; height: 36px; border-radius: 50%; display: block; object-fit: contain; }}
.th-brand-icon--fallback {{
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--th-navy-900); color: #ffffff; font-family: var(--th-display);
}}
.th-brand-name {{ font-family: var(--th-display); font-size: 1.125rem; letter-spacing: 0.02em; color: var(--th-navy-900); }}
.th-topbar-date {{ font-family: var(--th-mono); font-size: 0.75rem; color: var(--th-ink-2); white-space: nowrap; }}
/* Marca y fecha centradas con la nav: sin el margen inferior del markdown.
   data-testid="stMarkdownContainer": el contenedor interno no tiene clase
   estable y es el que lleva ese margen. */
.st-key-th_topbar .stMarkdown [data-testid="stMarkdownContainer"] {{ margin-bottom: 0; }}
@media (max-width: 640px) {{
  .st-key-th_topbar {{ padding: 0.5rem 0.6rem; }}
  .st-key-th_topbar .stElementContainer:has(.th-topbar-date) {{ display: none; }}
  .st-key-main_surface_view button[role="radio"] {{ padding: 0 0.6rem; }}
}}

/* Navegacion principal: el segmented control "main_surface_view" con
   aspecto de barra de vistas. role/aria-checked los pone Streamlit. */
.st-key-main_surface_view [role="radiogroup"] {{ gap: 0.25rem; flex-wrap: wrap; }}
.st-key-main_surface_view button[role="radio"] {{
  border: none;
  background: transparent;
  color: var(--th-ink);
  border-radius: var(--th-r-sm);
  min-height: 44px;
  padding: 0 0.9rem;
  font-size: 0.875rem;
}}
.st-key-main_surface_view button[role="radio"]:not([disabled]):hover {{ background: var(--th-sunken); color: var(--th-ink); }}
/* :not([disabled]) sube la especificidad por encima de la regla nativa
   del boton seleccionado ([data-selected]:not([data-disabled])). */
.st-key-main_surface_view button[role="radio"][aria-checked="true"]:not([disabled]),
.st-key-main_surface_view button[role="radio"][aria-checked="true"]:not([disabled]):hover {{
  background: var(--th-navy-900);
  color: #ffffff;
}}
/* Fondo navy => texto claro tambien en los hijos del boton (el rotulo es un
   <p> con color propio de Streamlit). Mismo selector estable que el fondo. */
.st-key-main_surface_view button[role="radio"][aria-checked="true"]:not([disabled]) * {{ color: #ffffff; }}
.st-key-main_surface_view button[role="radio"]:focus-visible {{ outline: 2px solid var(--th-accent); outline-offset: 2px; }}

/* Aviso de persistencia: visible siempre, en una franja compacta. */
.st-key-persistence_banners .stAlert {{ margin: 0; }}
.st-key-persistence_banners .stAlert p {{ font-size: 0.8rem; line-height: 1.4; }}
.st-key-persistence_banners [role="alert"] {{ padding: 0.45rem 0.75rem; }}

/* Sidebar: encabezado simple (la marca vive en la barra superior). */
.th-sidebar-title {{ font-family: var(--th-sans); font-weight: 700; font-size: 1.1rem; color: var(--th-ink); margin: 0.15rem 0 0.75rem 0; }}

/* ── Encabezado de modulo: antetitulo mono + titulo en dos tonos ──── */
.module-header {{ margin: 0.25rem 0 1.25rem 0; }}
.module-kicker {{ margin-bottom: 0.5rem; }}
.module-title {{
  font-family: var(--th-display);
  font-weight: 400;
  font-size: clamp(1.6rem, 2.6vw, 2.25rem);
  line-height: 1.05;
  color: var(--th-navy-900);
}}
/* El punto va por CSS: el texto de .module-title queda igual al titulo. */
.module-title::after {{ content: "."; }}
.module-title-2 {{
  font-family: var(--th-sans);
  font-weight: 600;
  font-size: 1.05rem;
  line-height: 1.4;
  color: var(--th-ink-3);
  margin-top: 0.35rem;
}}
.module-header--hero .module-title,
.module-header--hero .module-title-2 {{
  font-family: var(--th-display);
  font-weight: 400;
  font-size: clamp(2rem, 4.4vw, 3.5rem);
  line-height: 1.02;
  margin-top: 0;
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
/* Dentro de un expander el titulo ya esta en el rotulo: se oculta solo a la
   vista (sigue en el markup para lectores de pantalla). */
.subsection-shell--in-expander {{ margin-top: 0; }}
.subsection-shell--in-expander .subsection-title {{
  position: absolute; width: 1px; height: 1px; overflow: hidden;
  clip: rect(0 0 0 0); clip-path: inset(50%); white-space: nowrap;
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

.th-card-grid {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin-bottom: 0.75rem; }}
.th-card-grid .th-card {{ margin-bottom: 0; }}
@media (max-width: 900px) {{ .th-card-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
@media (max-width: 560px) {{ .th-card-grid {{ grid-template-columns: 1fr; }} }}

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
/* Destacado (Lectura integrada): tinta de acento, ancho de lectura. */
.th-note--highlight {{
  background: var(--th-accent-tint);
  border-color: transparent;
  max-width: 820px;
  padding: 1.1rem 1.3rem;
}}
.th-note--highlight .th-note-body {{ font-size: 1rem; }}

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
/* Fecha de la medida en el encabezado ("ACWR EWMA (contexto), al 06/12"):
   va en data-asof para que el texto del <th> no cambie. */
table.hoy-load th[data-asof]::after {{ content: ", " attr(data-asof); }}
table.hoy-load td {{ padding: 0.5rem 0.6rem; border-bottom: 1px solid var(--th-border); vertical-align: top; overflow-wrap: anywhere; }}
table.hoy-load td:not(:first-child) {{ font-family: var(--th-mono); font-size: 0.82rem; }}
table.hoy-load td.span {{ font-family: var(--th-sans); color: var(--th-ink-2); background: var(--th-sunken); }}
table.hoy-load td.pos {{ color: var(--th-ok); font-weight: 600; }}
table.hoy-load td.neg {{ color: var(--th-danger); font-weight: 600; }}

/* ── Atleta: bloque navy con "Tus numeros hoy" + riel de pestanas ─── */
.st-key-atleta_numbers {{
  background: var(--th-navy-900);
  border-radius: var(--th-r-lg) var(--th-r-lg) 0 0;
  padding: 32px;
  gap: 0;
}}
.st-key-atleta_numbers .stMetric {{ background: transparent; border: none; padding: 0; }}
/* Color del texto sobre el navy: solo con la key del contenedor, clases
   estables (.stApp, .stMarkdown) y etiquetas (label). Ningun data-testid:
   si Streamlit cambia sus testid, el texto sigue claro sobre el fondo.
   .stApp sube la especificidad por encima de las reglas propias de Streamlit. */
.stApp .st-key-atleta_numbers,
.stApp .st-key-atleta_numbers * {{ color: #ffffff; }}
/* Rotulos (label del metric) y fechas (el st.caption vive en .stMarkdown). */
.stApp .st-key-atleta_numbers label,
.stApp .st-key-atleta_numbers label *,
.stApp .st-key-atleta_numbers .stMarkdown,
.stApp .st-key-atleta_numbers .stMarkdown * {{ color: var(--th-navy-100); }}
.st-key-atleta_numbers .stMetric label p {{
  font-family: var(--th-mono); font-size: 11px; letter-spacing: 0.08em; text-transform: uppercase;
}}
/* Solo tamano y peso: data-testid="stMetricValue" y "stCaptionContainer" son
   los unicos anclas del valor y del caption. Si cambian, se pierde el tamano,
   no la legibilidad (el color va arriba, sin testid). */
.st-key-atleta_numbers .stMetric [data-testid="stMetricValue"] {{
  font-family: var(--th-display); font-weight: 400; font-size: 44px; line-height: 1.05;
}}
.st-key-atleta_numbers [data-testid="stCaptionContainer"],
.st-key-atleta_numbers [data-testid="stCaptionContainer"] p {{ font-size: 13px; }}
@media (max-width: 640px) {{
  .st-key-atleta_numbers {{ padding: 20px; }}
  .st-key-atleta_numbers .stMetric [data-testid="stMetricValue"] {{ font-size: 34px; }}
}}

/* Pestanas de Atleta pegadas al bloque navy, como riel numerado 01-05.
   El numero sale de un contador CSS (el rotulo de la pestana no cambia). */
.st-key-atleta_tab {{ margin-top: -1rem; }}
.st-key-atleta_tab [role="tablist"] {{
  background: var(--th-navy-900);
  border-top: 1px solid var(--th-navy-700);
  border-radius: 0 0 var(--th-r-lg) var(--th-r-lg);
  counter-reset: th-tab;
  overflow-x: auto;
  gap: 0;
  margin-bottom: 1.5rem;
}}
.st-key-atleta_tab [role="tab"] {{
  flex: 1 0 auto;
  justify-content: center;
  min-height: 48px;
  padding: 0 16px;
  margin: 0;
  color: var(--th-navy-100);
  background: transparent;
  border-bottom: 2px solid transparent;
}}
.st-key-atleta_tab [role="tab"]::before {{
  counter-increment: th-tab;
  content: counter(th-tab, decimal-leading-zero);
  font-family: var(--th-mono);
  font-size: 11px;
  margin-right: 6px;
}}
/* El riel es navy: el texto de cada pestana (y de sus hijos) toma el color
   de la pestana, nunca el de Streamlit. */
.st-key-atleta_tab [role="tab"] * {{ color: inherit; }}
.st-key-atleta_tab [role="tab"] p {{ font-size: 14px; }}
.st-key-atleta_tab [role="tab"]:hover {{ color: #ffffff; }}
.st-key-atleta_tab [role="tab"][aria-selected="true"] {{
  background: var(--th-navy-800);
  color: #ffffff;
  border-bottom-color: #ffffff;
}}
.st-key-atleta_tab [role="tab"]:focus-visible {{ outline: 2px solid #ffffff; outline-offset: -4px; }}

/* ── Widgets nativos: lo que config.toml no cubre ─────────────────── */
/* Valor de st.metric en mono. Streamlit no expone una clase para el valor:
   data-testid="stMetricValue" es el unico ancla estable. */
.stMetric [data-testid="stMetricValue"] {{
  font-family: var(--th-mono);
  font-weight: 500;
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

/* Expanders: filas de detalle plegadas, como la maqueta (titulo + signo). */
.stExpander details {{ background: var(--th-card); border-radius: var(--th-r-md); }}
.stExpander summary {{ font-weight: 600; min-height: 44px; }}
.stExpander summary p {{ font-size: 1rem; }}
"""


@st.cache_resource(show_spinner=False)
def brand_icon_src(path: str, size_px: int = 96) -> str | None:
    """Isotipo como data URI chico (PNG de `size_px`), calculado una vez.

    El archivo original pesa ~560 KB: mandarlo en base64 en cada corrida
    agrega ~750 KB por rerun. La barra lo muestra a 36 px, asi que alcanza
    con una miniatura de 96 px (nitida en pantallas 2x).
    """
    import base64
    from io import BytesIO

    try:
        from PIL import Image

        with Image.open(path) as image:
            image = image.convert("RGBA")
            image.thumbnail((size_px, size_px))
            buffer = BytesIO()
            image.save(buffer, format="PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    except Exception:
        return None


@st.cache_resource(show_spinner=False)
def brand_page_icon(path: str, size_px: int = 64):
    """Favicon: el isotipo reducido a `size_px`, abierto una sola vez.

    `st.set_page_config` re-codifica la imagen en cada corrida; con el PNG
    original (900 px) eso costaba ~0,1 s por rerun.
    """
    try:
        from PIL import Image

        with Image.open(path) as image:
            icon = image.convert("RGBA")
            icon.thumbnail((size_px, size_px))
            return icon
    except Exception:
        return None


def inject_theme() -> None:
    """Pinta la hoja de estilos de la app (una vez por corrida)."""
    st.markdown(f"<style>{THEME_CSS}</style>", unsafe_allow_html=True)
