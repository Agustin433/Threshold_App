"""Reusable load monitoring charts."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from modules.wellness_scales import PAIN_LABEL, SLEEP_LABEL, STRESS_LABEL, WELLNESS_EXPORT_HEADERS
from modules.data_loader import (
    STRENGTH_PATTERN_LABELS,
    add_strength_detail_columns,
    is_prepared_raw_workouts_df,
    prepare_raw_workouts_df,
    raw_session_date_column,
)


def _theme_parts(theme: dict) -> tuple[dict, dict, str, str, dict]:
    colors = theme["colors"]
    layout = theme["layout"]
    grid = theme["grid"]
    grid_soft = theme["grid_soft"]
    legend = theme["legend"]
    return colors, layout, grid, grid_soft, legend


SESSION_WITHOUT_RPE_LABEL = "Sesión sin RPE"


def chart_acwr(
    acwr_df: pd.DataFrame,
    athlete: str,
    missing_sessions: object = None,
    *,
    theme: dict,
) -> go.Figure:
    """sRPE diario y ACWR EWMA.

    `missing_sessions`: dias con sesion en TeamBuildr y sin sRPE. Se marcan en
    gris ("Sesión sin RPE"), como el anexo del PDF marca "Estimada (sin
    sRPE)": no son dias de descanso.

    El ACWR va como linea de contexto, sin bandas de "riesgo" en ninguna
    superficie (dashboard ni PDF): el cociente acopla carga aguda y cronica y
    no predice lesion (Impellizzeri et al. 2020, IJSPP 15:907). Mismo
    criterio que la fila "Zona" que ya se quito del anexo.
    """
    colors, layout, _, grid_soft, legend = _theme_parts(theme)
    fig = go.Figure()

    fig.add_trace(
        go.Bar(
            x=acwr_df["Date"],
            y=acwr_df["sRPE_diario"],
            name="sRPE diario",
            marker_color="rgba(112,140,159,0.35)",
            yaxis="y2",
            hovertemplate="%{x|%d/%m}<br>sRPE: %{y:.0f} UA<extra></extra>",
        )
    )

    missing = pd.DatetimeIndex(
        pd.to_datetime(pd.Series(list(missing_sessions) if missing_sessions is not None else []), errors="coerce").dropna()
    )
    if len(missing):
        fig.add_trace(
            go.Scatter(
                x=missing,
                y=[0] * len(missing),
                name=SESSION_WITHOUT_RPE_LABEL,
                mode="markers",
                yaxis="y2",
                cliponaxis=False,
                marker=dict(symbol="x", size=9, color=colors.get("gray", "#5A595B")),
                hovertemplate="%{x|%d/%m}<br>Sesión en TeamBuildr sin RPE<extra></extra>",
            )
        )

    fig.add_trace(
        go.Scatter(
            x=acwr_df["Date"],
            y=acwr_df["ACWR_EWMA"],
            name="ACWR EWMA (contexto)",
            mode="lines",
            line=dict(color=colors.get("gray", "#5A595B"), width=2, dash="dot"),
            hovertemplate="%{x|%d/%m}<br>ACWR EWMA: %{y:.2f}<extra></extra>",
        )
    )

    srpe_max = acwr_df["sRPE_diario"].max() if not acwr_df.empty else 0
    fig.update_layout(
        **layout,
        title=dict(text=f"<b>ACWR EWMA + sRPE Diario - {athlete}</b>", font=dict(size=14, color=colors["navy"])),
        xaxis=dict(title="Fecha", gridcolor=grid_soft, zeroline=False),
        yaxis=dict(title="ACWR EWMA", range=[0, 2.5], gridcolor=grid_soft, zeroline=False),
        yaxis2=dict(
            title="sRPE (UA)",
            overlaying="y",
            side="right",
            range=[0, srpe_max * 4 if srpe_max > 0 else 10],
            showgrid=False,
            color=colors["muted"],
        ),
        legend=legend,
        height=420,
    )
    return fig


def chart_monotony_strain(w_df: pd.DataFrame, *, theme: dict) -> go.Figure:
    colors, layout, _, grid_soft, _ = _theme_parts(theme)
    monotony_high = theme["monotony_high"]
    required_cols = {"Semana", "Monotonia", "Strain", "Alerta"}
    if not required_cols.issubset(w_df.columns):
        w_df = pd.DataFrame(columns=["Semana", "Monotonia", "Strain", "Alerta"])

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        subplot_titles=["Monotonía (semanas cerradas)", "Strain semanal"],
        vertical_spacing=0.12,
    )

    bar_colors = [colors["red"] if value else colors["green"] for value in w_df["Alerta"]]
    fig.add_trace(
        go.Bar(
            x=w_df["Semana"],
            y=w_df["Monotonia"],
            marker_color=bar_colors,
            name="Monotonia",
            hovertemplate="%{x|Sem %d/%m}<br>Monotonia: %{y:.2f}<extra></extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_hline(
        y=monotony_high,
        line_dash="dash",
        line_color=colors["yellow"],
        annotation_text="referencia Foster 1998 (2.0)",
        row=1,
        col=1,
        annotation_font_color=colors["yellow"],
    )
    fig.add_trace(
        go.Bar(
            x=w_df["Semana"],
            y=w_df["Strain"],
            marker_color=colors["blue"],
            name="Strain",
            hovertemplate="%{x|Sem %d/%m}<br>Strain: %{y:.0f}<extra></extra>",
        ),
        row=2,
        col=1,
    )
    fig.update_layout(
        **layout,
        height=400,
        title=dict(text="<b>Monotonía & Strain - Foster 1998</b>", font=dict(color=colors["navy"], size=13)),
        showlegend=False,
    )
    fig.update_annotations(font=dict(color=colors["gray"], size=11))
    fig.update_yaxes(gridcolor=grid_soft, zeroline=False)
    fig.update_xaxes(showgrid=False)
    return fig


def chart_wellness(w_df: pd.DataFrame, athlete: str, *, theme: dict) -> go.Figure:
    colors, layout, _, grid_soft, legend = _theme_parts(theme)
    if "Date" not in w_df.columns:
        w_df = pd.DataFrame(columns=["Date"])

    fig = go.Figure()
    config = [
        ("Sueno_hs", SLEEP_LABEL, colors["blue"]),
        ("Estres", STRESS_LABEL, colors["yellow"]),
        ("Dolor", PAIN_LABEL, colors["red"]),
        ("Wellness_Score", "Score Total", colors["green"]),
    ]
    for column, label, color in config:
        if column in w_df.columns:
            fig.add_trace(
                go.Scatter(
                    x=w_df["Date"],
                    y=w_df[column],
                    name=label,
                    mode="lines+markers",
                    line=dict(color=color, width=2),
                    marker=dict(size=5),
                )
            )
    fig.update_layout(
        **layout,
        height=380,
        title=dict(text=f"<b>Wellness - {athlete}</b>", font=dict(color=colors["navy"], size=13)),
        xaxis=dict(title="Fecha", gridcolor=grid_soft, zeroline=False),
        yaxis=dict(title="Score / Horas", gridcolor=grid_soft, zeroline=False),
        legend=legend,
    )
    return fig


def chart_volume_by_tag(
    raw_df: pd.DataFrame,
    athlete: str,
    *,
    theme: dict,
    mode: str = "screen",
    only_section: str | None = None,
) -> go.Figure | None:
    colors, layout, _, grid_soft, legend = _theme_parts(theme)
    prepared = raw_df if is_prepared_raw_workouts_df(raw_df) else prepare_raw_workouts_df(raw_df)
    required_cols = {"Assigned Date", "Category", "stimulus_category", "Volume_Load_kg", "Contacts", "Exposures"}
    if prepared is None or not required_cols.issubset(prepared.columns):
        fig = go.Figure()
        fig.update_layout(
            **layout,
            height=360,
            title=dict(text="<b>Carga externa por tipo de estimulo</b>", font=dict(color=colors["navy"], size=13)),
            annotations=[
                dict(
                    text="Faltan columnas para graficar la distribucion externa.",
                    x=0.5,
                    y=0.5,
                    xref="paper",
                    yref="paper",
                    showarrow=False,
                    font=dict(color=colors["muted"], size=13),
                )
            ],
        )
        return fig

    athlete_col = "Athlete" if "Athlete" in prepared.columns else "Name"
    athlete_df = prepared[prepared[athlete_col] == athlete] if athlete_col in prepared.columns else prepared
    athlete_df = athlete_df[
        ~athlete_df["is_invalid"].fillna(False)
        & ~athlete_df["is_untagged"].fillna(False)
    ].copy()

    if athlete_df.empty:
        fig = go.Figure()
        fig.update_layout(
            **layout,
            height=360,
            title=dict(text=f"<b>Carga externa por tipo de estimulo - {athlete}</b>", font=dict(color=colors["navy"], size=13)),
            annotations=[
                dict(
                    text="No hay datos clasificados para el periodo seleccionado.",
                    x=0.5,
                    y=0.5,
                    xref="paper",
                    yref="paper",
                    showarrow=False,
                    font=dict(color=colors["muted"], size=13),
                )
            ],
        )
        return fig

    session_dates = pd.to_datetime(athlete_df[raw_session_date_column(athlete_df) or "Assigned Date"], errors="coerce")
    athlete_df["Week_Start"] = session_dates.dt.normalize() - pd.to_timedelta(
        session_dates.dt.weekday,
        unit="D",
    )

    # Fuerza en series por patron de movimiento: el tonelaje sobrepondera los
    # patrones que mueven mas kilos (un press de banca "gana" a un split
    # squat con el mismo trabajo), asi que no sirve para comparar patrones.
    athlete_df = add_strength_detail_columns(athlete_df)
    if "strength_pattern" in athlete_df.columns:
        strength_rows = athlete_df["stimulus_category"].eq("strength_loaded")
        athlete_df.loc[strength_rows, "Category"] = (
            athlete_df.loc[strength_rows, "strength_pattern"].fillna("sin_patron").map(
                lambda pattern: STRENGTH_PATTERN_LABELS.get(str(pattern), str(pattern))
            )
        )
    # PR U: contactos apilados por clase del catalogo pliometrico (reactivo
    # extensivo / intensivo / balistico / sin clasificar + aterrizajes) y los
    # lanzamientos de miembro superior aparte. Sin umbrales ni semaforos.
    from modules.plyo_catalog import CONTACT_STACK_ORDER, THROWS_MMSS_LABEL, stack_label

    if "plyo_class" not in athlete_df.columns:
        athlete_df["plyo_class"] = pd.NA
    if "Throws" not in athlete_df.columns:
        athlete_df["Throws"] = float("nan")
    stacked = athlete_df["stimulus_category"].isin(["plyo_jump", "landing_mechanics", "lanzamientos_mmss"])
    athlete_df.loc[stacked, "Category"] = [
        stack_label(category, plyo_class)
        for category, plyo_class in zip(athlete_df.loc[stacked, "stimulus_category"], athlete_df.loc[stacked, "plyo_class"])
    ]
    sections = [
        {
            "title": "Fuerza con carga",
            "question": "Cuantas series por patron de movimiento",
            "categories": ["strength_loaded"],
            "value_col": "Series",
            "yaxis": "Series",
        },
        {
            "title": "Pliometria y aterrizajes",
            "question": "Cuantos contactos por intensidad",
            "categories": ["plyo_jump", "landing_mechanics"],
            "value_col": "Contacts",
            "yaxis": "Contactos",
        },
        {
            "title": "Lanzamientos MMSS",
            "question": "Cuantos lanzamientos de miembro superior",
            "categories": ["lanzamientos_mmss", "plyo_jump"],
            "value_col": "Throws",
            "yaxis": "Lanzamientos",
        },
        {
            "title": "Derivados olimpicos",
            "question": "Cuantas exposiciones a DLO",
            "categories": ["olympic_derivatives"],
            "value_col": "Exposures",
            "yaxis": "Exposiciones",
        },
        {
            "title": "Isometricos",
            "question": "Cuanto trabajo isometrico de fuerza",
            "categories": ["iso"],
            "value_col": "Exposures",
            "yaxis": "Exposiciones",
        },
        {
            "title": "Core / anti-rotacion",
            "question": "Cuanto trabajo de core y anti-rotacion",
            "categories": ["core_stability"],
            "value_col": "Exposures",
            "yaxis": "Exposiciones",
        },
        {
            "title": "Prehab y movilidad",
            "question": "Cuanta exposicion a prehab y movilidad",
            "categories": ["mobility_prehab"],
            "value_col": "Exposures",
            "yaxis": "Exposiciones",
        },
        {
            "title": "Sprint / COD",
            "question": "Cuantos esfuerzos de sprint y COD",
            "categories": ["sprint_cod"],
            "value_col": "Exposures",
            "yaxis": "Esfuerzos",
        },
    ]

    palette = [
        colors["navy"],
        colors["steel"],
        colors["blue"],
        colors["green"],
        colors["yellow"],
        colors["orange"],
        colors["gray"],
        "#8AA0AE",
        "#B8C2C9",
        "#59758A",
        "#A7B4BC",
        "#C6D0D6",
        "#7F96A6",
    ]

    active_sections: list[dict[str, object]] = []
    for section in sections:
        section_df = athlete_df[
            athlete_df["stimulus_category"].isin(section["categories"])
            & athlete_df[section["value_col"]].notna()
            & athlete_df[section["value_col"]].gt(0)
        ].copy()
        if section_df.empty:
            continue
        grouped = (
            section_df.groupby(["Week_Start", "Category"])[section["value_col"]]
            .sum()
            .reset_index()
        )
        active_sections.append({**section, "grouped": grouped})
    if only_section is not None:
        # Una sola seccion (PDF): None si esa seccion no tiene datos.
        active_sections = [section for section in active_sections if section["title"] == only_section]
        if not active_sections:
            return None

    if not active_sections:
        fig = go.Figure()
        fig.update_layout(
            **layout,
            height=360,
            title=dict(text=f"<b>Carga externa por tipo de estimulo - {athlete}</b>", font=dict(color=colors["navy"], size=13)),
            annotations=[
                dict(
                    text="No hay categorias con carga externa util para mostrar.",
                    x=0.5,
                    y=0.5,
                    xref="paper",
                    yref="paper",
                    showarrow=False,
                    font=dict(color=colors["muted"], size=13),
                )
            ],
        )
        return fig

    fig = make_subplots(
        rows=len(active_sections),
        cols=1,
        shared_xaxes=False,
        vertical_spacing=0.08,
        subplot_titles=[
            f"{section['title']} - {section['question']}"
            for section in active_sections
        ],
    )

    # Misma paleta neutra y mismo color por clase en todos los graficos.
    color_lookup: dict[str, str] = {
        label: palette[index % len(palette)] for index, label in enumerate((*CONTACT_STACK_ORDER, THROWS_MMSS_LABEL))
    }
    palette_index = len(color_lookup)
    for row_index, section in enumerate(active_sections, start=1):
        grouped = section["grouped"]
        category_names = grouped["Category"].dropna().astype(str).unique().tolist()
        for category_name in category_names:
            if category_name not in color_lookup:
                color_lookup[category_name] = palette[palette_index % len(palette)]
                palette_index += 1
            category_df = grouped[grouped["Category"] == category_name]
            fig.add_trace(
                go.Bar(
                    # Barra de una semana completa (lunes a domingo), centrada.
                    x=category_df["Week_Start"] + WEEK_BAR_CENTER_OFFSET,
                    width=WEEK_BAR_WIDTH_MS,
                    y=category_df[section["value_col"]],
                    name=category_name,
                    legendgroup=category_name,
                    marker_color=color_lookup[category_name],
                    hovertemplate=f"<b>{category_name}</b><br>Semana: %{{x|%d/%m}}<br>Valor: %{{y:.1f}}<extra></extra>",
                    showlegend=row_index == 1,
                ),
                row=row_index,
                col=1,
            )
        fig.update_yaxes(
            title_text=section["yaxis"],
            gridcolor=grid_soft,
            zeroline=False,
            row=row_index,
            col=1,
        )

    fig.update_layout(
        **layout,
        barmode="stack",
        height=max(340, 240 * len(active_sections)),
        title=dict(text=f"<b>Carga externa por tipo de estimulo - {athlete}</b>", font=dict(color=colors["navy"], size=13)),
        legend=legend,
    )
    # Mismo eje X en todas las secciones: todas las semanas (lunes a lunes)
    # con actividad del atleta en la ventana, aunque la seccion no tenga
    # datos esa semana. Antes cada seccion autoescalaba su eje y las fechas no
    # coincidian entre graficos.
    window_weeks = pd.date_range(athlete_df["Week_Start"].min(), athlete_df["Week_Start"].max(), freq="W-MON")
    step = max(1, -(-len(window_weeks) // 9))
    shown = list(window_weeks[::step])
    for row_index in range(1, len(active_sections) + 1):
        fig.update_xaxes(
            title="Semana",
            gridcolor=grid_soft,
            zeroline=False,
            range=[window_weeks.min(), window_weeks.max() + pd.Timedelta(days=7)],
            tickvals=[week + WEEK_BAR_CENTER_OFFSET for week in shown],
            ticktext=[week.strftime("%d/%m") for week in shown],
            row=row_index,
            col=1,
        )
    if mode == "print":
        # Misma figura que el dashboard, en modo impresion: ancho completo de
        # pagina y fuente >= 11 pt (antes iba en media columna y no se leia).
        from charts.report_charts import apply_chart_mode

        fig.update_xaxes(title_text="")
        categories = sum(int(section["grouped"]["Category"].nunique()) for section in active_sections)
        legend_rows = -(-categories // 2)
        return apply_chart_mode(
            fig,
            "print",
            theme=theme,
            title=None,
            print_height_mm=VOLUME_PRINT_BASE_MM * len(active_sections) + VOLUME_PRINT_LEGEND_ROW_MM * legend_rows,
        )
    return fig


WEEK_BAR_CENTER_OFFSET = pd.Timedelta(days=3.5)
WEEK_BAR_WIDTH_MS = 7 * 86_400_000 * 0.85

# Modo impresion: alto por seccion + alto por renglon de leyenda (2 columnas).
VOLUME_PRINT_BASE_MM = 58.0
VOLUME_PRINT_LEGEND_ROW_MM = 7.0
VOLUME_SECTION_TITLES = (
    "Fuerza con carga",
    "Pliometria y aterrizajes",
    "Lanzamientos MMSS",
    "Derivados olimpicos",
    "Isometricos",
    "Core / anti-rotacion",
    "Prehab y movilidad",
    "Sprint / COD",
)


def chart_volume_by_tag_sections(raw_df: pd.DataFrame, athlete: str, *, theme: dict) -> list[go.Figure]:
    """Distribucion del bloque para el PDF: UNA figura por seccion con datos.

    La figura completa crece en alto con la cantidad de secciones y de
    categorias; en una sola imagen no entra en la pagina (LayoutError de
    reportlab). Partida por seccion, cada imagen mantiene ancho completo y
    fuente >= 11 pt impresa.
    """
    figures: list[go.Figure] = []
    for title in VOLUME_SECTION_TITLES:
        figure = chart_volume_by_tag(raw_df, athlete, theme=theme, mode="print", only_section=title)
        if figure is not None and any(getattr(trace, "type", "") == "bar" for trace in figure.data):
            figures.append(figure)
    return figures


def chart_weekly_load(weekly_load_df: pd.DataFrame, athlete: str, *, theme: dict) -> go.Figure:
    colors, layout, _, grid_soft, legend = _theme_parts(theme)
    required_cols = {"week_start", "weekly_sRPE", "monotony"}
    athlete_df = weekly_load_df.copy() if weekly_load_df is not None else pd.DataFrame()
    if athlete_df.empty or not required_cols.issubset(athlete_df.columns):
        fig = go.Figure()
        fig.update_layout(
            **layout,
            height=360,
            title=dict(text=f"<b>Carga interna semanal - {athlete}</b>", font=dict(color=colors["navy"], size=13)),
            annotations=[
                dict(
                    text="No hay datos semanales para este atleta.",
                    x=0.5,
                    y=0.5,
                    xref="paper",
                    yref="paper",
                    showarrow=False,
                    font=dict(color=colors["muted"], size=13),
                )
            ],
        )
        return fig

    athlete_df = athlete_df.sort_values("week_start")
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=athlete_df["week_start"],
            y=athlete_df["weekly_sRPE"],
            name="sRPE semanal",
            marker_color=colors["steel"],
            hovertemplate="%{x|Sem %d/%m}<br>sRPE semanal: %{y:.0f} UA<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=athlete_df["week_start"],
            y=athlete_df["monotony"],
            name="Monotonia",
            mode="lines+markers",
            line=dict(color=colors["yellow"], width=2.5),
            marker=dict(size=7),
            yaxis="y2",
            hovertemplate="%{x|Sem %d/%m}<br>Monotonia: %{y:.2f}<extra></extra>",
        )
    )
    fig.add_hline(
        y=theme["monotony_high"],
        line_dash="dash",
        line_color=colors["yellow"],
        annotation_text="referencia Foster 1998 (2.0)",
        annotation_font_color=colors["yellow"],
    )
    fig.update_layout(
        **layout,
        height=380,
        title=dict(text=f"<b>Carga interna semanal - {athlete}</b>", font=dict(color=colors["navy"], size=13)),
        xaxis=dict(title="Semana", gridcolor=grid_soft, zeroline=False),
        yaxis=dict(title="sRPE semanal", gridcolor=grid_soft, zeroline=False),
        yaxis2=dict(
            title="Monotonia",
            overlaying="y",
            side="right",
            showgrid=False,
            color=colors["muted"],
        ),
        legend=legend,
    )
    return fig


def chart_weekly_strain(weekly_load_df: pd.DataFrame, athlete: str, *, theme: dict) -> go.Figure:
    colors, layout, _, grid_soft, _ = _theme_parts(theme)
    required_cols = {"week_start", "strain"}
    athlete_df = weekly_load_df.copy() if weekly_load_df is not None else pd.DataFrame()
    if athlete_df.empty or not required_cols.issubset(athlete_df.columns):
        fig = go.Figure()
        fig.update_layout(
            **layout,
            height=320,
            title=dict(text=f"<b>Strain semanal - {athlete}</b>", font=dict(color=colors["navy"], size=13)),
            annotations=[
                dict(
                    text="No hay strain semanal disponible.",
                    x=0.5,
                    y=0.5,
                    xref="paper",
                    yref="paper",
                    showarrow=False,
                    font=dict(color=colors["muted"], size=13),
                )
            ],
        )
        return fig

    athlete_df = athlete_df.sort_values("week_start")
    strain_colors = [
        colors["green"] if value < 2000 else colors["yellow"] if value <= 5000 else colors["red"]
        for value in athlete_df["strain"].fillna(0)
    ]
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=athlete_df["week_start"],
            y=athlete_df["strain"],
            marker_color=strain_colors,
            name="Strain",
            hovertemplate="%{x|Sem %d/%m}<br>Strain: %{y:.0f}<extra></extra>",
        )
    )
    fig.update_layout(
        **layout,
        height=320,
        title=dict(text=f"<b>Strain semanal - {athlete}</b>", font=dict(color=colors["navy"], size=13)),
        xaxis=dict(title="Semana", gridcolor=grid_soft, zeroline=False),
        yaxis=dict(title="Strain", gridcolor=grid_soft, zeroline=False),
        showlegend=False,
    )
    return fig


def chart_weekly_wellness(weekly_wellness_df: pd.DataFrame, athlete: str, *, theme: dict) -> go.Figure:
    colors, layout, _, grid_soft, legend = _theme_parts(theme)
    required_cols = {"week_start", "Sueno_mean", "Estres_mean", "Dolor_mean"}
    athlete_df = weekly_wellness_df.copy() if weekly_wellness_df is not None else pd.DataFrame()
    if athlete_df.empty or not required_cols.issubset(athlete_df.columns):
        fig = go.Figure()
        fig.update_layout(
            **layout,
            height=340,
            title=dict(text=f"<b>Wellness semanal - {athlete}</b>", font=dict(color=colors["navy"], size=13)),
            annotations=[
                dict(
                    text="Sin datos de wellness.",
                    x=0.5,
                    y=0.5,
                    xref="paper",
                    yref="paper",
                    showarrow=False,
                    font=dict(color=colors["muted"], size=13),
                )
            ],
        )
        return fig

    athlete_df = athlete_df.sort_values("week_start")
    fig = go.Figure()
    for column, label, color in [
        ("Sueno_mean", WELLNESS_EXPORT_HEADERS["Sueno_mean"], colors["blue"]),
        ("Estres_mean", WELLNESS_EXPORT_HEADERS["Estres_mean"], colors["yellow"]),
        ("Dolor_mean", WELLNESS_EXPORT_HEADERS["Dolor_mean"], colors["red"]),
    ]:
        fig.add_trace(
            go.Scatter(
                x=athlete_df["week_start"],
                y=athlete_df[column],
                name=label,
                mode="lines+markers",
                line=dict(color=color, width=2.5),
                marker=dict(size=7),
                hovertemplate=f"%{{x|Sem %d/%m}}<br>{label}: %{{y:.2f}}<extra></extra>",
            )
        )
    fig.update_layout(
        **layout,
        height=340,
        title=dict(text=f"<b>Wellness semanal - {athlete}</b>", font=dict(color=colors["navy"], size=13)),
        xaxis=dict(title="Semana", gridcolor=grid_soft, zeroline=False),
        yaxis=dict(title="Promedio semanal", gridcolor=grid_soft, zeroline=False),
        legend=legend,
    )
    return fig


def chart_weekly_external(weekly_external_df: pd.DataFrame, athlete: str, *, theme: dict) -> go.Figure:
    colors, layout, _, grid_soft, legend = _theme_parts(theme)
    athlete_df = weekly_external_df.copy() if weekly_external_df is not None else pd.DataFrame()
    required_cols = {"week_start"}
    if athlete_df.empty or not required_cols.issubset(athlete_df.columns):
        fig = go.Figure()
        fig.update_layout(
            **layout,
            height=360,
            title=dict(text=f"<b>Carga externa semanal - {athlete}</b>", font=dict(color=colors["navy"], size=13)),
            annotations=[
                dict(
                    text="No hay datos de carga externa semanal.",
                    x=0.5,
                    y=0.5,
                    xref="paper",
                    yref="paper",
                    showarrow=False,
                    font=dict(color=colors["muted"], size=13),
                )
            ],
        )
        return fig

    athlete_df = athlete_df.sort_values("week_start")
    category_config = [
        ("strength_kg", "Strength kg", colors["navy"]),
        ("plyo_contacts", "Plyo contacts", colors["steel"]),
        ("landing_contacts", "Landing contacts", colors["orange"]),
        ("throws_mmss", "Lanzamientos MMSS", "#8AA0AE"),
        ("iso_exposures", "Iso exposures", colors["green"]),
        ("core_exposures", "Core exposures", colors["yellow"]),
        ("mobility_exposures", "Mobility exposures", colors["gray"]),
        ("olympic_exposures", "Olympic exposures", colors["blue"]),
        ("sprint_exposures", "Sprint exposures", colors["red"]),
    ]

    active_config = [
        (column, label, color)
        for column, label, color in category_config
        if column in athlete_df.columns and athlete_df[column].fillna(0).gt(0).any()
    ]
    if not active_config and not (
        "sprint_distance_m" in athlete_df.columns and athlete_df["sprint_distance_m"].fillna(0).gt(0).any()
    ):
        fig = go.Figure()
        fig.update_layout(
            **layout,
            height=360,
            title=dict(text=f"<b>Carga externa semanal - {athlete}</b>", font=dict(color=colors["navy"], size=13)),
            annotations=[
                dict(
                    text="No hay categorias externas con datos para mostrar.",
                    x=0.5,
                    y=0.5,
                    xref="paper",
                    yref="paper",
                    showarrow=False,
                    font=dict(color=colors["muted"], size=13),
                )
            ],
        )
        return fig

    fig = go.Figure()
    for column, label, color in active_config:
        fig.add_trace(
            go.Bar(
                x=athlete_df["week_start"],
                y=athlete_df[column],
                name=label,
                marker_color=color,
                hovertemplate=f"%{{x|Sem %d/%m}}<br>{label}: %{{y:.1f}}<extra></extra>",
            )
        )

    if "sprint_distance_m" in athlete_df.columns and athlete_df["sprint_distance_m"].fillna(0).gt(0).any():
        fig.add_trace(
            go.Scatter(
                x=athlete_df["week_start"],
                y=athlete_df["sprint_distance_m"],
                name="Sprint distance (m)",
                mode="lines+markers",
                line=dict(color=colors["muted"], width=2.5, dash="dash"),
                marker=dict(size=7),
                yaxis="y2",
                hovertemplate="%{x|Sem %d/%m}<br>Distance: %{y:.1f} m<extra></extra>",
            )
        )

    fig.update_layout(
        **layout,
        barmode="stack",
        height=380,
        title=dict(text=f"<b>Carga externa semanal - {athlete}</b>", font=dict(color=colors["navy"], size=13)),
        xaxis=dict(title="Semana", gridcolor=grid_soft, zeroline=False),
        yaxis=dict(title="Unidades operativas", gridcolor=grid_soft, zeroline=False),
        yaxis2=dict(
            title="Distancia sprint (m)",
            overlaying="y",
            side="right",
            showgrid=False,
            color=colors["muted"],
        ),
        legend=legend,
    )
    return fig


def daily_best_maxes(maxes_df: pd.DataFrame) -> pd.DataFrame:
    """Un punto por atleta-ejercicio-dia: el MAYOR Max Value del dia.

    Desde que maxes_df se deduplica por Max ID, dos tests del mismo dia son
    dos filas (en el export real hay 13 dias asi con valores distintos). La
    progresion de maximos muestra el mejor de cada dia, no un zigzag.
    """
    if maxes_df is None or maxes_df.empty or "Max Value" not in maxes_df.columns:
        return maxes_df
    data = maxes_df.copy()
    data["Added Date"] = pd.to_datetime(data["Added Date"], errors="coerce").dt.normalize()
    data["Max Value"] = pd.to_numeric(data["Max Value"], errors="coerce")
    data = data.dropna(subset=["Added Date", "Max Value"])
    keys = [col for col in ("Athlete", "Exercise Name", "Added Date") if col in data.columns]
    best_idx = data.groupby(keys, dropna=False)["Max Value"].idxmax()
    return data.loc[best_idx].sort_values("Added Date").reset_index(drop=True)


def chart_maxes_trend(maxes_df: pd.DataFrame, exercise: str, *, theme: dict) -> go.Figure:
    colors, layout, _, grid_soft, legend = _theme_parts(theme)
    data = daily_best_maxes(maxes_df[maxes_df["Exercise Name"] == exercise])
    fig = go.Figure()
    if data.empty:
        fig.update_layout(**layout, height=320, title=dict(text=f"<b>Progresion MAX - {exercise}</b>"))
        return fig

    if "Athlete" in data.columns and data["Athlete"].nunique() > 1:
        for athlete_name, athlete_df in data.groupby("Athlete"):
            fig.add_trace(
                go.Scatter(
                    x=athlete_df["Added Date"],
                    y=athlete_df["Max Value"],
                    mode="lines+markers",
                    name=athlete_name,
                    hovertemplate=f"<b>{athlete_name}</b><br>%{{x|%d/%m/%Y}}<br>%{{y}} kg<extra></extra>",
                )
            )
    else:
        fig.add_trace(
            go.Scatter(
                x=data["Added Date"],
                y=data["Max Value"],
                mode="lines+markers",
                line=dict(color=colors["steel"], width=2.5),
                marker=dict(size=8, color=colors["steel"], line=dict(color=colors["card"], width=1)),
                hovertemplate="%{x|%d/%m/%Y}<br>%{y} kg<extra></extra>",
                name=exercise,
            )
        )

    if len(data) == 1:
        last = data.iloc[-1]
        fig.add_annotation(
            x=last["Added Date"],
            y=last["Max Value"],
            text=f"<b>{last['Max Value']:.0f} kg</b>",
            showarrow=True,
            arrowhead=2,
            font=dict(color=colors["yellow"], size=12),
            arrowcolor=colors["yellow"],
        )

    fig.update_layout(
        **layout,
        height=320,
        title=dict(text=f"<b>Progresion MAX - {exercise}</b>", font=dict(color=colors["navy"], size=13)),
        xaxis=dict(title="Fecha", gridcolor=grid_soft, zeroline=False),
        yaxis=dict(title="kg", gridcolor=grid_soft, zeroline=False),
        legend=legend,
    )
    return fig


ESTIMATED_STRENGTH_PRINT_TITLE = "Fuerza estimada (kg, mejor de 14 días)"


def chart_estimated_strength(
    strength_df: pd.DataFrame,
    *,
    theme: dict,
    mode: str = "screen",
    print_height_mm: float = 64.0,
) -> go.Figure | None:
    """Fuerza estimada (Epley) por dia en los levantamientos principales.

    `strength_df` sale de `modules.strength_estimates.estimated_strength_by_day`
    (mejor valor por dia). None si no hay datos: el reporte no muestra un
    grafico vacio.
    """
    from modules.strength_estimates import ESTIMATED_STRENGTH_LABEL

    if strength_df is None or strength_df.empty or not {"Date", "Lift", "e1RM_kg"}.issubset(strength_df.columns):
        return None
    colors, layout, _, grid_soft, legend = _theme_parts(theme)
    palette = [colors.get(key) for key in ("navy", "steel", "yellow", "green", "red") if colors.get(key)]
    fig = go.Figure()
    for index, (lift, lift_df) in enumerate(strength_df.sort_values("Date").groupby("Lift", sort=True)):
        color = palette[index % len(palette)] if palette else None
        fig.add_trace(
            go.Scatter(
                x=lift_df["Date"],
                y=lift_df["e1RM_kg"],
                mode="lines+markers",
                name=str(lift),
                line=dict(color=color, width=2.5) if color else dict(width=2.5),
                marker=dict(size=7),
                hovertemplate=f"<b>{lift}</b><br>%{{x|%d/%m/%Y}}<br>%{{y:.0f}} kg<extra></extra>",
            )
        )
    if mode == "print":
        from charts.report_charts import apply_chart_mode, spanish_date_ticks

        # Fechas del eje en español ("26 jul"): plotly rotula los meses en ingles.
        tickvals, ticktext = spanish_date_ticks(strength_df["Date"], max_labels=6)
        fig.update_xaxes(gridcolor=grid_soft, zeroline=False, tickmode="array", tickvals=tickvals, ticktext=ticktext)
        # Rotulo corto en el eje: uno largo vertical no entra en un grafico
        # bajo y se monta sobre el titulo. La ventana va en el titulo.
        fig.update_yaxes(title_text="kg", gridcolor=grid_soft, zeroline=False)
        return apply_chart_mode(
            fig, "print", theme=theme, title=ESTIMATED_STRENGTH_PRINT_TITLE, print_height_mm=print_height_mm
        )
    fig.update_layout(
        **layout,
        height=360,
        title=dict(
            text=f"<b>{ESTIMATED_STRENGTH_PRINT_TITLE}</b><br><sup>{ESTIMATED_STRENGTH_LABEL}</sup>",
            font=dict(color=colors.get("navy"), size=13),
        ),
        xaxis=dict(title="Fecha", gridcolor=grid_soft, zeroline=False),
        yaxis=dict(title="kg", gridcolor=grid_soft, zeroline=False),
        legend=legend,
    )
    return fig


def chart_completion(comp_df: pd.DataFrame, *, theme: dict, athlete_label: str = "Todos") -> go.Figure:
    colors, layout, _, grid_soft, _ = _theme_parts(theme)
    if comp_df is None or comp_df.empty or not {"Date", "Pct"}.issubset(comp_df.columns):
        fig = go.Figure()
        fig.update_layout(
            **layout,
            height=300,
            title=dict(text="<b>Completion Rate por Sesion</b>", font=dict(color=colors["navy"], size=13)),
            annotations=[
                dict(
                    text="No hay datos de completion para la seleccion actual.",
                    x=0.5,
                    y=0.5,
                    xref="paper",
                    yref="paper",
                    showarrow=False,
                    font=dict(color=colors["muted"], size=13),
                )
            ],
        )
        return fig

    fig = go.Figure()
    bar_colors = [
        colors["green"] if pct >= 90 else colors["yellow"] if pct >= 70 else colors["red"]
        for pct in comp_df["Pct"]
    ]
    fig.add_trace(
        go.Bar(
            x=comp_df["Date"],
            y=comp_df["Pct"],
            marker_color=bar_colors,
            hovertemplate="%{x|%d/%m}<br>%{y:.0f}%<extra></extra>",
        )
    )
    fig.add_hline(y=90, line_dash="dash", line_color=colors["green"], annotation_text="90%", annotation_font_color=colors["green"])
    fig.update_layout(
        **layout,
        height=300,
        title=dict(
            text=f"<b>Completion Rate por Sesion - {'Equipo' if athlete_label == 'Todos' else athlete_label}</b>",
            font=dict(color=colors["navy"], size=13),
        ),
        xaxis=dict(title="Fecha", gridcolor=grid_soft, zeroline=False),
        yaxis=dict(title="% Completado", range=[0, 105], gridcolor=grid_soft, zeroline=False),
    )
    return fig
