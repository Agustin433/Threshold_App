"""Vistas de MyJump (PR T): carga de sesion en el gimnasio y fiabilidad propia.

Mobile-first: inputs numericos grandes (teclado numerico en el celular), un
atleta por vez, sin data_editor ni tablas anchas. Los calculos viven en
modules.myjump; aca solo hay widgets.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from modules import myjump as mj

_CSS = """
<style>
.st-key-myjump_form input, .st-key-myjump_header input { font-size: 1.3rem !important; min-height: 2.8rem; }
.st-key-myjump_form label p, .st-key-myjump_header label p { font-size: 1rem; }
.st-key-myjump_save button { min-height: 3.2rem; font-size: 1.15rem; }
.st-key-myjump_today [data-testid="stVerticalBlockBorderWrapper"] p { margin-bottom: 0.15rem; }
</style>
"""


def _state_defaults() -> None:
    from modules.app_clock import app_today

    defaults = {
        "myjump_session_id": mj.new_session_id(),
        "myjump_date": pd.Timestamp(app_today()).date(),
        "myjump_drop": mj.DEFAULT_DROP_HEIGHT_CM,
        "myjump_filmer": "",
        "myjump_form_v": 0,
        "myjump_notice": None,
        "myjump_focus": False,
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def _takes() -> pd.DataFrame:
    """Tomas guardadas, cacheadas en la sesion (se refrescan al guardar o borrar)."""
    if "myjump_takes_cache" not in st.session_state:
        st.session_state.myjump_takes_cache = mj.load_takes()
    return st.session_state.myjump_takes_cache


def _refresh_after_write() -> None:
    st.session_state.myjump_takes_cache = mj.load_takes()
    try:
        from local_store import read_full_dataset
        from modules.derived_cache import invalidate_derived_cache

        full = read_full_dataset("jump_df")
        st.session_state.jump_df = full if not full.empty else None
        invalidate_derived_cache()
    except Exception:
        pass


def _key(name: str) -> str:
    return f"mj_{name}_{st.session_state.myjump_form_v}"


def _value(name: str) -> float | None:
    value = st.session_state.get(_key(name))
    return None if value in (None, "") else float(value)


def _num(label: str, name: str, *, container=st) -> None:
    container.number_input(label, min_value=0.0, max_value=2000.0, step=1.0, format="%.0f", value=None,
                           key=_key(name), placeholder="ms")


def _third_take_rule(test: str) -> bool:
    """Muestra el aviso de 3.a toma si las 2 tomas difieren > 10% (altura CMJ o RSI DJ)."""
    if test == mj.TEST_CMJ:
        values = [mj.flight_height_cm(_value(f"cmj_f{i}")) for i in (1, 2)]
    else:
        values = [mj.dj_rsi(_value(f"dj_f{i}"), _value(f"dj_c{i}")) for i in (1, 2)]
    if any(value is None for value in values):
        return False
    return mj.summarize_takes(values).needs_third


def _form_takes() -> dict[str, list[dict[str, object]]]:
    takes: dict[str, list[dict[str, object]]] = {mj.TEST_CMJ: [], mj.TEST_DJ: []}
    for i in (1, 2, 3):
        takes[mj.TEST_CMJ].append({"Flight_ms": _value(f"cmj_f{i}")})
        takes[mj.TEST_DJ].append({"Flight_ms": _value(f"dj_f{i}"), "Contact_ms": _value(f"dj_c{i}")})
    return takes


def _preview(takes: dict[str, list[dict[str, object]]]) -> tuple[str, list[str]]:
    frame = pd.DataFrame(
        [{"Test": test, "Take": i + 1, "Flight_ms": t.get("Flight_ms"), "Contact_ms": t.get("Contact_ms"),
          "Drop_height_cm": st.session_state.myjump_drop}
         for test, entries in takes.items() for i, t in enumerate(entries) if t.get("Flight_ms")]
    )
    warnings: list[str] = []
    for test, entries in takes.items():
        for entry in entries:
            warnings += mj.plausibility_warnings(test, entry.get("Flight_ms"), entry.get("Contact_ms"))
    if frame.empty:
        return "", warnings
    summary = mj.summarize_athlete_day(frame)
    parts = []
    if summary.get("CMJ_cm") is not None:
        parts.append(f"CMJ {summary['CMJ_cm']:.1f} cm (mejor {summary['CMJ_best_cm']:.1f})")
    if summary.get("DJ_RSI") is not None:
        parts.append(f"{mj.MYJUMP_RSI_LABEL} {summary['DJ_RSI']:.2f} (mejor {summary['DJ_best_RSI']:.2f})")
    return " · ".join(parts), warnings


def _load_into_form(athlete: str, day: pd.Timestamp) -> None:
    """Editar: precarga el formulario con las tomas guardadas de ese atleta y fecha."""
    st.session_state.myjump_form_v += 1
    takes = _takes()
    rows = takes[(takes["Athlete"].map(mj.athlete_key) == mj.athlete_key(athlete)) & (takes["Date"] == day)]
    st.session_state[_key("ath")] = athlete
    for row in rows.itertuples(index=False):
        take = int(row.Take)
        if row.Test == mj.TEST_CMJ:
            st.session_state[_key(f"cmj_f{take}")] = float(row.Flight_ms)
        else:
            st.session_state[_key(f"dj_f{take}")] = float(row.Flight_ms)
            if pd.notna(row.Contact_ms):
                st.session_state[_key(f"dj_c{take}")] = float(row.Contact_ms)


def _save_current() -> None:
    athlete = st.session_state.get(_key("ath"))
    takes = _form_takes()
    has_take = any(entry.get("Flight_ms") for entries in takes.values() for entry in entries)
    if not athlete:
        st.session_state.myjump_notice = ("warn", "Elegí un atleta.")
        return
    if not has_take:
        st.session_state.myjump_notice = ("warn", "Cargá al menos una toma de CMJ o de DJ.")
        return
    result = mj.save_athlete_takes(
        athlete,
        st.session_state.myjump_date,
        takes,
        drop_height_cm=float(st.session_state.myjump_drop or mj.DEFAULT_DROP_HEIGHT_CM),
        filmed_by=st.session_state.myjump_filmer,
        session_id=st.session_state.myjump_session_id,
    )
    _refresh_after_write()
    text = f"{athlete}: guardado ({result.takes_saved} tomas)."
    if result.remote_errors:
        st.session_state.myjump_notice = (
            "warn", text + " No se pudo subir a Supabase: " + "; ".join(result.remote_errors[:2])
            + ". Quedó guardado en este equipo.",
        )
    else:
        st.session_state.myjump_notice = ("ok", text)
    st.session_state.myjump_form_v += 1
    st.session_state.myjump_focus = True


def _delete_day(athlete: str, day: pd.Timestamp) -> None:
    mj.delete_athlete_day(athlete, day)
    _refresh_after_write()
    st.session_state.myjump_notice = ("ok", f"{athlete}: borrado.")


def _focus_selector() -> None:
    """Deja el foco en el selector de atleta (mejor esfuerzo: JS en el documento padre)."""
    # El selector es una clave nuestra (no texto de usuario): el HTML es fijo.
    selector = f".st-key-{_key('ath')} input"
    st.iframe(
        f"<script>setTimeout(function(){{var el=window.parent.document.querySelector('{selector}');"
        f"if(el){{el.focus();}}}},150);</script>",
        height=1,
    )


@st.fragment
def render_myjump_session(athletes: list[str]) -> None:
    """No-Plataforma > Cargar sesion MyJump."""
    _state_defaults()
    st.markdown(_CSS, unsafe_allow_html=True)
    st.markdown("### Cargar sesión MyJump")
    st.caption("CMJ y Drop Jump, 2 tomas por atleta. Tiempos en milisegundos, tal como los da MyJump 2.")

    with st.container(key="myjump_header", border=True):
        st.date_input("Fecha", key="myjump_date", format="DD/MM/YYYY")
        st.number_input("Cajón del DJ (cm)", min_value=0.0, max_value=120.0, step=5.0, format="%.0f",
                        key="myjump_drop")
        st.text_input("Quién filma (opcional)", key="myjump_filmer")

    notice = st.session_state.myjump_notice
    if notice:
        kind, text = notice
        (st.success if kind == "ok" else st.warning)(text)
        st.session_state.myjump_notice = None

    with st.container(key="myjump_form", border=True):
        st.selectbox("Atleta", athletes, index=None, placeholder="Buscá un atleta", key=_key("ath"))
        st.markdown("**CMJ** · tiempo de vuelo (ms)")
        _num("CMJ toma 1", "cmj_f1")
        _num("CMJ toma 2", "cmj_f2")
        if _third_take_rule(mj.TEST_CMJ) or _value("cmj_f3") is not None:
            st.warning(mj.THIRD_TAKE_TEXT)
            _num("CMJ toma 3", "cmj_f3")
        st.markdown("**Drop Jump** · vuelo y contacto (ms)")
        for i in (1, 2):
            _num(f"DJ toma {i} · vuelo", f"dj_f{i}")
            _num(f"DJ toma {i} · contacto", f"dj_c{i}")
        if _third_take_rule(mj.TEST_DJ) or _value("dj_f3") is not None:
            st.warning(mj.THIRD_TAKE_TEXT)
            _num("DJ toma 3 · vuelo", "dj_f3")
            _num("DJ toma 3 · contacto", "dj_c3")

        takes = _form_takes()
        preview, warnings = _preview(takes)
        for warning in warnings:
            st.caption(f"⚠️ {warning}")
        if preview:
            st.caption(preview)
        # Callback: corre antes del render, asi el formulario ya aparece limpio.
        st.button("Guardar y siguiente", type="primary", use_container_width=True, key="myjump_save",
                  on_click=_save_current)

    if st.session_state.myjump_focus:
        st.session_state.myjump_focus = False
        _focus_selector()

    _render_today_list()


def _render_today_list() -> None:
    day = pd.Timestamp(st.session_state.myjump_date).normalize()
    takes = _takes()
    today = takes[takes["Date"] == day] if not takes.empty else takes
    st.markdown(f"#### Cargados el {day:%d/%m/%Y}")
    if today.empty:
        st.caption("Todavía no hay atletas cargados en esta fecha.")
        return
    summaries = mj.summaries_from_takes(today)
    session = st.session_state.myjump_session_id
    with st.container(key="myjump_today"):
        for index, row in summaries.iterrows():
            athlete = str(row["Athlete"])
            athlete_takes = today[today["Athlete"] == athlete]
            mine = bool((athlete_takes["Session_id"].astype(str) == session).any())
            cmj = f"CMJ {row['CMJ_cm']:.1f} cm" if pd.notna(row.get("CMJ_cm")) else "CMJ —"
            rsi = f"RSI {row['DJ_RSI']:.2f}" if pd.notna(row.get("DJ_RSI")) else "RSI —"
            with st.container(border=True):
                st.markdown(f"**{athlete}**  \n{cmj} · {rsi}")
                if mine:
                    left, right = st.columns(2)
                    left.button("Editar", key=f"mj_edit_{index}", use_container_width=True,
                                on_click=_load_into_form, args=(athlete, day))
                    right.button("Borrar", key=f"mj_del_{index}", use_container_width=True,
                                 on_click=_delete_day, args=(athlete, day))
    st.caption(f"Promedio de 2 tomas (o de las 2 más cercanas si hubo 3). {mj.MYJUMP_RSI_LABEL}: no se compara "
               "con el RSI de la plataforma.")


def render_myjump_reliability() -> None:
    """Datos > Fiabilidad MyJump: test-retest propio y CV intra-sesion."""
    st.markdown("### Fiabilidad MyJump")
    st.caption(
        "Test-retest con tus propios atletas: TE = SD(diferencias)/√2, CV% = TE/media·100 e ICC(3,1) con "
        "IC 95% (Hopkins 2000, Sports Med 30:1; Koo & Li 2016, J Chiropr Med 15:155). "
        f"Con n < {mj.MIN_RELIABILITY_N} el TE no se usa y los cambios con MyJump quedan como "
        f"\"{mj.PROVISIONAL_TEXT}\"."
    )
    summaries = mj.load_summaries()
    if summaries.empty:
        st.info("Todavía no hay sesiones MyJump cargadas.")
        return
    dates = sorted(pd.to_datetime(summaries["Date"]).dt.normalize().unique(), reverse=True)
    labels = [pd.Timestamp(d).strftime("%d/%m/%Y") for d in dates]
    if len(dates) >= 2:
        col_1, col_2 = st.columns(2)
        first = col_1.selectbox("Test", labels, index=1, key="mj_rel_d1")
        second = col_2.selectbox("Retest", labels, index=0, key="mj_rel_d2")
        date_1, date_2 = dates[labels.index(first)], dates[labels.index(second)]
        table, athletes = mj.reliability_table(summaries, date_1, date_2)
        if date_1 == date_2:
            st.warning("Elegí dos fechas distintas.")
        else:
            st.caption(f"{len(athletes)} atleta(s) con las dos fechas.")
            st.dataframe(table.drop(columns=["_variable", "_result"]), hide_index=True, width="stretch")
            for _, row in table.iterrows():
                result = row["_result"]
                if result.te is None:
                    continue
                current = mj.current_te(row["_variable"])
                label = f"Usar este TE · {row['Variable']}"
                if result.n < mj.MIN_RELIABILITY_N:
                    label += f" (n={result.n} < {mj.MIN_RELIABILITY_N}: queda provisorio)"
                if st.button(label, key=f"mj_te_{row['_variable']}"):
                    mj.save_te(result, date_1=date_1, date_2=date_2)
                    st.success(f"TE guardado para {row['Variable']}: {result.te:.3g} (n={result.n}).")
                if current:
                    st.caption(
                        f"Vigente {row['Variable']}: TE {float(current['TE']):.3g} · n={int(float(current['n']))} · "
                        f"{current['Date_1']} vs {current['Date_2']}"
                    )
    else:
        st.caption("Hace falta una segunda fecha para el test-retest.")
    st.markdown("#### CV intra-sesión (entre las 2 tomas)")
    st.caption("Control de calidad del día: promedio del CV entre las tomas promediadas de cada atleta.")
    st.dataframe(mj.session_cv_table(summaries), hide_index=True, width="stretch")
