"""Datos > Catalogo pliometrico y series con reps imposibles (PR U)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from modules import plyo_catalog as pc

FILTER_PENDING = "A confirmar / sin clasificar"
FILTER_ALL = "Todos"


def _prepared_raw() -> pd.DataFrame | None:
    from modules.page_state import ensure_prepared_raw_workouts

    try:
        return ensure_prepared_raw_workouts(ensure_base_state=False)
    except Exception:
        return None


def _catalog_frame(prepared: pd.DataFrame) -> pd.DataFrame:
    """Catalogo de los ejercicios pliometricos y de lanzamiento del historial, con su contador de series."""
    # Los lanzamientos_mmss por categoria no suman contactos: no se listan.
    rows = prepared[prepared["stimulus_category"].isin(pc.PLYO_CATEGORIES)]
    exercises = rows[["Exercise Name"] + (["Tags"] if "Tags" in rows.columns else [])].dropna(subset=["Exercise Name"])
    catalog = pc.effective_catalog(exercises)
    series = pc.series_per_exercise(prepared)
    catalog["Series"] = catalog["Exercise Name"].map(lambda name: int(series.get(pc.catalog_row_key(name), 0)))
    catalog["por_pierna"] = catalog["por_pierna"].map(
        lambda value: "sí" if value is True else "no" if value is False else "a confirmar"
    )
    return catalog.sort_values(["a_confirmar", "Series"], ascending=[False, False]).reset_index(drop=True)


def render_plyo_catalog() -> None:
    st.markdown("### Catálogo pliométrico")
    st.caption(
        "Clase de cada ejercicio de salto (reactivo extensivo / intensivo / balístico / lanzamiento / sin "
        "clasificar), contactos por rep y si cuenta por pierna. Contactos = reps × contactos por rep × (2 si "
        "es por pierna). Sin umbrales de contactos: no hay evidencia para fijarlos en esta población."
    )
    prepared = _prepared_raw()
    if prepared is None or prepared.empty or "stimulus_category" not in prepared.columns:
        st.info("Cargá Raw Workouts para armar el catálogo.")
        return
    catalog = _catalog_frame(prepared)
    if catalog.empty:
        st.info("No hay ejercicios de salto en el historial.")
        return
    saved = pc.load_saved_catalog(remote=False)
    if saved.empty:
        st.caption("Pre-llenado automático (sin confirmar): revisalo y guardá.")
    pending = int(catalog["a_confirmar"].sum())
    choice = st.radio(
        "Mostrar", [FILTER_PENDING, FILTER_ALL], horizontal=True, key="plyo_catalog_filter",
        captions=[f"{pending} ejercicio(s)", f"{len(catalog)} ejercicio(s)"],
    )
    shown = catalog[catalog["a_confirmar"]] if choice == FILTER_PENDING else catalog
    edited = st.data_editor(
        shown[["Exercise Name", "Series", "clase", "contactos_por_rep", "por_pierna", "confirmado", "nota"]],
        hide_index=True,
        width="stretch",
        key=f"plyo_catalog_editor_{choice}",
        disabled=["Exercise Name", "Series", "nota"],
        column_config={
            "Exercise Name": st.column_config.TextColumn("Ejercicio"),
            "Series": st.column_config.NumberColumn("Series", help="Series afectadas en el historial cargado."),
            "clase": st.column_config.SelectboxColumn("Clase", options=list(pc.CLASSES), required=True),
            "contactos_por_rep": st.column_config.NumberColumn("Contactos por rep", min_value=1, step=1, format="%d"),
            "por_pierna": st.column_config.SelectboxColumn("Por pierna", options=["sí", "no", "a confirmar"]),
            "confirmado": st.column_config.CheckboxColumn("Confirmado"),
            "nota": st.column_config.TextColumn("Nota"),
        },
    )
    if st.button("Guardar catálogo", key="plyo_catalog_save", type="primary"):
        merged = catalog.set_index("Exercise Name")
        updates = edited.set_index("Exercise Name")
        for column in ("clase", "contactos_por_rep", "por_pierna", "confirmado"):
            merged.loc[updates.index, column] = updates[column]
        merged = merged.reset_index()
        merged["por_pierna"] = merged["por_pierna"].map({"sí": True, "no": False}).astype(object)
        result = pc.save_catalog(merged)
        from modules.page_state import invalidate_load_state_cache

        invalidate_load_state_cache()
        st.success(f"Catálogo guardado: {result['rows']} ejercicio(s). Contactos y gráficos se recalculan.")

    st.markdown("#### Series con reps imposibles")
    implausible = pc.implausible_reps_rows(prepared)
    if implausible.empty:
        st.caption(
            f"Ninguna serie supera el tope ({pc.REPS_CAP_JUMP_DLO} reps en saltos y DLO, "
            f"{pc.REPS_CAP_DEFAULT} en el resto)."
        )
    else:
        st.caption(
            f"{len(implausible)} serie(s) excluida(s) de contactos, tonelaje y exposiciones. "
            "La fila no se borra: corregila en TeamBuildr y volvé a cargar el export."
        )
        st.dataframe(implausible, hide_index=True, width="stretch")
