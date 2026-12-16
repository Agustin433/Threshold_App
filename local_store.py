from __future__ import annotations

import os
import shutil
from difflib import SequenceMatcher
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from modules.app_clock import app_now, app_today
from modules.athlete_profile import ATHLETE_PROFILE_COLUMNS
from modules.data_loader import (
    RAW_FECHA_REF_COL,
    RAW_SESSION_DATE_COL,
    ensure_raw_fecha_sesion,
    prepare_raw_workouts_df,
    raw_session_date_column,
)
from modules.evaluation_sources import DEFAULT_SOURCE, normalize_source
from modules.jump_analysis import (
    _prepare_jump_df,
    build_dj_drop_height_backfill_candidates,
    dj_drop_height_backfill_mask,
    resolve_dj_drop_height_series,
)
from modules.load_monitoring import (
    DAY_STATUS_MISSING,
    MONOTONY_MAX_MISSING_FRAC,
    athlete_match_key,
    calc_acwr,
    calc_monotony_strain,
    training_dates_by_athlete,
    weekly_acwr_gate,
)
from modules.rpe_coverage import COVERAGE_MIN, acwr_frame_week_coverage
from modules.metrics import calculate_monotony

RECENT_WEEKS = 6
RECENT_DAYS = RECENT_WEEKS * 7
MONOTONY_HIGH = 2.0
HISTORY_MODE_RECENT = "recent_6_weeks"
HISTORY_MODE_FULL = "full_history"

APP_ROOT = Path(__file__).resolve().parent
STORE_DIR_ENV_VAR = "THRESHOLD_STORE_DIR"
LEGACY_STORE_DIR = APP_ROOT / "data" / "store"


def _resolve_store_dir() -> Path:
    configured = os.environ.get(STORE_DIR_ENV_VAR, "").strip()
    if not configured:
        return APP_ROOT / ".local" / "store"
    candidate = Path(configured).expanduser()
    if not candidate.is_absolute():
        candidate = APP_ROOT / candidate
    return candidate.resolve()


STORE_DIR = _resolve_store_dir()
ATHLETE_REGISTRY_PATH = STORE_DIR / "athletes.csv"

DATASET_SPECS: dict[str, dict[str, object]] = {
    "rpe_df": {
        "filename": "rpe_history.csv",
        "date_col": "Date",
        "athlete_col": "Athlete",
        "dedupe_cols": ["Athlete", "Date"],
    },
    "wellness_df": {
        "filename": "wellness_history.csv",
        "date_col": "Date",
        "athlete_col": "Athlete",
        "dedupe_cols": ["Athlete", "Date"],
    },
    "completion_df": {
        "filename": "completion_history.csv",
        "date_col": "Date",
        "athlete_col": "Athlete",
        "dedupe_cols": ["Athlete", "Date"],
        "allow_missing_date": True,
        "include_undated_in_recent": True,
    },
    "rep_load_df": {
        "filename": "rep_load_history.csv",
        "date_col": "Date",
        "athlete_col": "Athlete",
        "dedupe_cols": ["Athlete", "Date", "Exercise"],
    },
    "raw_df": {
        "filename": "raw_workouts_history.csv",
        # date_col = Fecha_sesion (Completed Date valida, si no Fecha_ref): el
        # dia en que se hizo la serie. Define ventanas y el event_date remoto.
        # Nunca es nula si hay Fecha_ref, asi que _normalize_frame no descarta
        # los ejercicios auto-registrados (Assigned Date="0").
        "date_col": RAW_SESSION_DATE_COL,
        "athlete_col": "Athlete",
        # WorkoutId es el slot de un ejercicio y se reusa cuando la plantilla
        # se reasigna otro dia: solo junto con Fecha_ref identifica la serie.
        # Sin el, 822 filas reales chocaban (dos veces el mismo ejercicio el
        # mismo dia) y el upsert fallaba con 21000. 0 colisiones en las
        # 82.791 filas del export real con esta clave.
        "dedupe_cols": ["Athlete", RAW_FECHA_REF_COL, "WorkoutId", "Exercise Name", "Set Number"],
    },
    "session_notes_df": {
        "filename": "session_notes_history.csv",
        "date_col": "Date",
        "athlete_col": "Athlete",
        "dedupe_cols": ["Athlete", "Date", "Date_Assigned", "Assigned_Exercise", "Opt_Out_Type", "Explanation_Text"],
    },
    "maxes_df": {
        "filename": "maxes_history.csv",
        "date_col": "Added Date",
        "athlete_col": "Athlete",
        # Max ID es unico por test en el export real (12.482 filas, sin
        # nulos). Con [Athlete, Added Date, Exercise Name] dos tests del mismo
        # dia se pisaban (132 filas, 13 grupos con valores distintos).
        "dedupe_cols": ["Max ID"],
    },
    "jump_df": {
        "filename": "evaluations_history.csv",
        "date_col": "Date",
        "athlete_col": "Athlete",
        # Source particiona el dataset: sin el, una medicion de plataforma y
        # una de MyJump2/alfombra del mismo dia colapsan en una sola fila y una
        # pisa a la otra en silencio.
        "source_col": "Source",
        "dedupe_cols": ["Athlete", "Date", "Source"],
    },
    "athlete_profile_df": {
        "filename": "athlete_profiles.csv",
        "date_col": "Fecha_actualizacion",
        "athlete_col": "Athlete",
        "dedupe_cols": ["Athlete"],
        "allow_missing_date": True,
    },
}

DATASET_LABELS: dict[str, str] = {
    "rpe_df": "RPE + Tiempo",
    "wellness_df": "Wellness",
    "completion_df": "Completion",
    "rep_load_df": "Rep/Load (legacy opcional)",
    "raw_df": "Raw Workouts",
    "session_notes_df": "Opt-outs / Notes",
    "maxes_df": "Maxes",
    "jump_df": "Evaluaciones",
    "athlete_profile_df": "Perfil de atleta",
}

_JUMP_DJ_CONTEXT_FIELDS = ("DJ_cm", "DJ_tc_ms", "DJ_RSI", "DJ_drop_height_cm")
_JUMP_DRI_DEPENDENT_FIELDS = ("DJ_drop_height_cm", "DRI")

ACWR_ZONES = (
    (0.00, 0.80, "Subcarga", "#4A9FD4"),
    (0.80, 1.30, "Optimo", "#4FC97E"),
    (1.30, 1.50, "Precaucion", "#E8C84A"),
    (1.50, 9.99, "Alto riesgo", "#D94F4F"),
)

WEEKLY_LOAD_COLUMNS = [
    "Athlete",
    "week_start",
    "is_current_week",
    "weekly_sRPE",
    "sessions_count",
    "sRPE_mean_session",
    "monotony",
    "monotony_status",
    "monotony_warning",
    "strain",
    "ACWR_EWMA_last",
    "sessions_done",
    "sessions_missing",
    "weekly_sRPE_model",
    # PR S: cobertura de sRPE (modules.rpe_coverage) y motivo del ACWR oculto.
    "ACWR_reason_last",
    "ACWR_date_last",
    "rpe_sessions_week",
    "rpe_logged_week",
    "rpe_coverage_week",
    "rpe_coverage_28d",
    "rpe_coverage_forming",
    "rpe_stable_from",
]
WEEKLY_WELLNESS_COLUMNS = [
    "Athlete",
    "week_start",
    "is_current_week",
    "Sueno_mean",
    "Estres_mean",
    "Dolor_mean",
    "Wellness_mean",
    "wellness_days",
    "wellness_compliance",
]
WEEKLY_EXTERNAL_COLUMNS = [
    "Athlete",
    "week_start",
    "is_current_week",
    "strength_kg",
    "plyo_contacts",
    "landing_contacts",
    "throws_mmss",
    "iso_exposures",
    "core_exposures",
    "mobility_exposures",
    "olympic_exposures",
    "sprint_exposures",
    "sprint_distance_m",
]
WEEKLY_TEAM_COLUMNS = [
    "week_start",
    "is_current_week",
    "team_sRPE_mean",
    "team_sRPE_sum",
    "athletes_active",
    "team_wellness_mean",
    "team_monotony_mean",
    "team_strain_mean",
    "completion_mean",
]


def _ensure_store_dir() -> None:
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    _migrate_legacy_store()


def _dataset_path(state_key: str) -> Path:
    spec = DATASET_SPECS[state_key]
    return STORE_DIR / str(spec["filename"])


def _legacy_dataset_path(state_key: str) -> Path:
    spec = DATASET_SPECS[state_key]
    return LEGACY_STORE_DIR / str(spec["filename"])


def get_local_store_version(keys: list[str] | None = None) -> tuple[tuple[str, bool, int, int], ...]:
    selected_keys = keys or list(DATASET_SPECS.keys())
    version_parts: list[tuple[str, bool, int, int]] = []

    for state_key in selected_keys:
        path = _dataset_path(state_key)
        if path.exists():
            stat = path.stat()
            version_parts.append((state_key, True, int(stat.st_mtime_ns), int(stat.st_size)))
        else:
            version_parts.append((state_key, False, 0, 0))

    return tuple(version_parts)


def _migrate_legacy_store() -> None:
    if STORE_DIR == LEGACY_STORE_DIR or not LEGACY_STORE_DIR.exists():
        return

    copy_pairs = [(LEGACY_STORE_DIR / "athletes.csv", ATHLETE_REGISTRY_PATH)]
    copy_pairs.extend((_legacy_dataset_path(state_key), _dataset_path(state_key)) for state_key in DATASET_SPECS)

    for source, target in copy_pairs:
        if source.exists() and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


def _empty_dataset_columns(state_key: str, columns: list[str] | None = None) -> list[str]:
    if columns:
        unique_columns: list[str] = []
        for column in columns:
            if column and column not in unique_columns:
                unique_columns.append(str(column))
        if unique_columns:
            return unique_columns

    spec = DATASET_SPECS[state_key]
    fallback_columns: list[str] = []
    athlete_col = spec.get("athlete_col")
    date_col = spec.get("date_col")
    dedupe_cols = spec.get("dedupe_cols") or []

    for column in [athlete_col, date_col, *dedupe_cols]:
        if column and column not in fallback_columns:
            fallback_columns.append(str(column))

    return fallback_columns or ["_empty"]


def _persist_empty_dataset(state_key: str, columns: list[str] | None = None) -> pd.DataFrame:
    empty_df = pd.DataFrame(columns=_empty_dataset_columns(state_key, columns))
    empty_df.to_csv(_dataset_path(state_key), index=False)
    return empty_df


# La normalizacion vive en modules.athlete_names (unica fuente); se reexporta
# aca porque muchos modulos la importan desde local_store.
from modules.athlete_names import normalize_athlete_name  # noqa: E402


def collect_athlete_names(*frames: pd.DataFrame | None) -> list[str]:
    names: set[str] = set()
    for frame in frames:
        if frame is None or frame.empty or "Athlete" not in frame.columns:
            continue
        for value in frame["Athlete"].dropna().tolist():
            normalized = normalize_athlete_name(value)
            if normalized:
                names.add(normalized)
    return sorted(names)


def athlete_name_columns(*frames: pd.DataFrame | None) -> tuple[pd.DataFrame | None, ...]:
    """Lo unico de cada tabla que lee `collect_athlete_names`: la columna Athlete.

    Sirve para firmar el cache de nombres con esa columna y no con la tabla
    entera (Raw Workouts: ~80.000 filas x 29 columnas en cada rerun).
    `collect_athlete_names` da exactamente lo mismo con el resultado que con
    las tablas completas: una tabla sin columna Athlete se salta igual que None.
    """
    return tuple(
        (frame[["Athlete"]] if "Athlete" in frame.columns else None) if isinstance(frame, pd.DataFrame) else frame
        for frame in frames
    )


def load_athlete_registry() -> list[str]:
    _ensure_store_dir()
    if not ATHLETE_REGISTRY_PATH.exists():
        return []
    df = pd.read_csv(ATHLETE_REGISTRY_PATH)
    if df.empty:
        return []
    source_col = "Athlete" if "Athlete" in df.columns else df.columns[0]
    names = {
        normalize_athlete_name(value)
        for value in df[source_col].dropna().tolist()
        if normalize_athlete_name(value)
    }
    return sorted(names)


def persist_athlete_names(names: list[str]) -> list[str]:
    normalized = {
        normalize_athlete_name(name)
        for name in names
        if normalize_athlete_name(name)
    }
    merged = sorted(set(load_athlete_registry()) | normalized)
    _ensure_store_dir()
    pd.DataFrame({"Athlete": merged}).to_csv(ATHLETE_REGISTRY_PATH, index=False)
    return merged


def _normalize_frame(df: pd.DataFrame, spec: dict[str, object]) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()

    result = df.copy()
    athlete_col = spec.get("athlete_col")
    date_col = spec.get("date_col")
    source_col = spec.get("source_col")
    if date_col == RAW_SESSION_DATE_COL:
        # Historial guardado antes de Fecha_ref/Fecha_sesion: se derivan
        # antes de filtrar por fecha.
        result = ensure_raw_fecha_sesion(result)
    allow_missing_date = bool(spec.get("allow_missing_date"))

    # Punto de paso unico: toda lectura y escritura del store atraviesa esta
    # funcion, asi que canonicalizar aca garantiza que Source nunca llegue
    # vacio ni con alias a la capa de dedup o de calculo. El historial previo
    # a esta columna queda como plataforma, que es su origen real.
    if source_col:
        if source_col in result.columns:
            result[source_col] = result[source_col].map(normalize_source)
        else:
            result[source_col] = DEFAULT_SOURCE

    if athlete_col and athlete_col in result.columns:
        result[athlete_col] = result[athlete_col].map(normalize_athlete_name)
        result[athlete_col] = result[athlete_col].replace("", np.nan)

    if date_col and date_col in result.columns:
        result[date_col] = pd.to_datetime(result[date_col], errors="coerce").dt.normalize()
        if not allow_missing_date:
            result = result.dropna(subset=[date_col])

    return result.reset_index(drop=True)


def _sort_frame(df: pd.DataFrame, spec: dict[str, object]) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()

    sort_cols = []
    athlete_col = spec.get("athlete_col")
    date_col = spec.get("date_col")
    source_col = spec.get("source_col")
    if athlete_col and athlete_col in df.columns:
        sort_cols.append(athlete_col)
    if date_col and date_col in df.columns:
        sort_cols.append(date_col)
    if source_col and source_col in df.columns:
        sort_cols.append(source_col)
    if sort_cols:
        df = df.sort_values(sort_cols)
    return df.reset_index(drop=True)


def _collapse_duplicate_rows(df: pd.DataFrame, key_cols: list[str]) -> pd.DataFrame:
    """Colapsa por key_cols quedandose, por columna, con el ultimo valor no nulo.

    Antes iteraba grupo por grupo y columna por columna con llamadas de
    pandas individuales: con el historial completo (decenas de miles de
    filas) cada subida pagaba minutos de overhead por-fila. Ordenar por
    `_merge_order` y aplicar `ffill` dentro de cada grupo propaga el ultimo
    valor no nulo hasta la ultima fila del grupo -exactamente lo que
    devolvia el loop- en una sola pasada vectorizada.
    """
    ordered_cols = [col for col in df.columns if col != "_merge_order"]
    value_cols = [col for col in ordered_cols if col not in key_cols]

    sorted_df = df.sort_values("_merge_order")
    filled = sorted_df.copy()
    if value_cols:
        filled[value_cols] = sorted_df.groupby(key_cols, dropna=False, sort=False)[value_cols].ffill()
    collapsed = filled.drop_duplicates(subset=key_cols, keep="last")
    return collapsed[ordered_cols].reset_index(drop=True)


def _row_has_jump_dj_context(row: pd.Series | dict[str, object]) -> bool:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row)
    for field in _JUMP_DJ_CONTEXT_FIELDS:
        if field not in row_series.index:
            continue
        numeric = pd.to_numeric(pd.Series([row_series.get(field)]), errors="coerce").iloc[0]
        if pd.notna(numeric):
            return True
    return False


def _collapse_jump_duplicate_rows(df: pd.DataFrame, key_cols: list[str]) -> pd.DataFrame:
    """Como `_collapse_duplicate_rows`, mas la regla propia de saltos: si la
    fila entrante mas reciente del grupo trae contexto de altura de caida
    (DJ), sus campos dependientes de DRI pisan al valor colapsado aunque esa
    fila entrante no haya ganado el resto de las columnas por fecha.
    """
    ordered_cols = [col for col in df.columns if col not in {"_merge_order", "_merge_source"}]
    value_cols = [col for col in ordered_cols if col not in key_cols]

    sorted_df = df.sort_values("_merge_order")
    filled = sorted_df.copy()
    if value_cols:
        filled[value_cols] = sorted_df.groupby(key_cols, dropna=False, sort=False)[value_cols].ffill()
    collapsed = filled.drop_duplicates(subset=key_cols, keep="last")[ordered_cols].reset_index(drop=True)

    dependent_fields = [field for field in _JUMP_DRI_DEPENDENT_FIELDS if field in ordered_cols]
    incoming = df[df["_merge_source"] == "incoming"] if "_merge_source" in df.columns else df.iloc[0:0]
    if dependent_fields and not incoming.empty:
        has_context = incoming.apply(_row_has_jump_dj_context, axis=1)
        contextual = incoming[has_context]
        if not contextual.empty:
            # `.tail(1)` conserva la fila literal, nulos incluidos: a
            # diferencia de `.last()` (que busca el ultimo valor no nulo),
            # una fila entrante que trae DJ pero deja el campo vacio tiene
            # que poder vaciar el valor colapsado, no heredar el viejo.
            latest = (
                contextual.sort_values("_merge_order")
                .groupby(key_cols, dropna=False, sort=False)
                .tail(1)
                .set_index(key_cols)[dependent_fields]
            )
            collapsed = collapsed.set_index(key_cols)
            collapsed.loc[latest.index, dependent_fields] = latest
            collapsed = collapsed.reset_index()[ordered_cols]

    return collapsed


def _dedupe_dataset_frame(df: pd.DataFrame, state_key: str) -> pd.DataFrame:
    spec = DATASET_SPECS[state_key]
    df = _normalize_frame(df, spec)
    if df.empty:
        return df

    dedupe_cols = [col for col in (spec.get("dedupe_cols") or []) if col in df.columns]
    if dedupe_cols:
        df = df.copy()
        df["_merge_order"] = np.arange(len(df))
        df = _collapse_duplicate_rows(df, dedupe_cols)
    else:
        df = df.drop_duplicates().reset_index(drop=True)

    return _sort_frame(df, spec)


def merge_dataset(existing: pd.DataFrame, incoming: pd.DataFrame, state_key: str) -> pd.DataFrame:
    spec = DATASET_SPECS[state_key]
    existing = _normalize_frame(existing, spec)
    incoming = _normalize_frame(incoming, spec)

    if existing.empty:
        merged = incoming
    elif incoming.empty:
        merged = existing
    else:
        existing = existing.copy()
        incoming = incoming.copy()
        existing["_merge_source"] = "existing"
        incoming["_merge_source"] = "incoming"
        combined = pd.concat([existing, incoming], ignore_index=True, sort=False)
        dedupe_cols = [col for col in (spec.get("dedupe_cols") or []) if col in combined.columns]

        if dedupe_cols:
            combined["_merge_order"] = np.arange(len(combined))
            merged = (
                _collapse_jump_duplicate_rows(combined, dedupe_cols)
                if state_key == "jump_df"
                else _collapse_duplicate_rows(combined, dedupe_cols)
            )
        else:
            merged = combined.drop_duplicates().reset_index(drop=True)

    athlete_col = spec.get("athlete_col")
    if athlete_col and athlete_col in merged.columns:
        persist_athlete_names(merged[athlete_col].dropna().tolist())

    return _sort_frame(merged, spec)


def read_full_dataset(state_key: str) -> pd.DataFrame:
    _ensure_store_dir()
    path = _dataset_path(state_key)
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path)
    normalized = _sort_frame(_normalize_frame(df, DATASET_SPECS[state_key]), DATASET_SPECS[state_key])
    if state_key == "jump_df":
        # Re-canonicalize historical EUR values on read so legacy percentages
        # (for example 16.7) become ratio values (1.167) without rewriting the
        # stored CSV schema.
        normalized = _prepare_jump_df(normalized)
    return normalized


def dataset_span(state_key: str, df: pd.DataFrame | None) -> tuple[pd.Timestamp, pd.Timestamp, set[str]] | None:
    """(inicio, fin, atletas) que cubre un archivo entrante, para reemplazo por rango."""
    spec = DATASET_SPECS[state_key]
    date_col, athlete_col = spec.get("date_col"), spec.get("athlete_col")
    if df is None or df.empty or date_col not in df.columns or athlete_col not in df.columns:
        return None
    dates = pd.to_datetime(df[date_col], errors="coerce").dt.normalize().dropna()
    athletes = {name for name in df[athlete_col].map(normalize_athlete_name) if name}
    if dates.empty or not athletes:
        return None
    return dates.min(), dates.max(), athletes


def replace_dataset_span(
    state_key: str,
    df: pd.DataFrame,
    span: tuple[pd.Timestamp, pd.Timestamp, set[str]] | None,
) -> pd.DataFrame:
    """Reemplaza el historial guardado de esos atletas dentro de [inicio, fin].

    Para exports que son la fuente completa de su periodo (el cuestionario
    de TeamBuildr trae todas las respuestas del rango): mezclar fila a fila
    deja vivas las filas viejas cuya fecha cambio (p.ej. la correccion de
    UTC a hora local movio respuestas al dia anterior) y quedarian dos
    registros de la misma sesion. Fuera del rango y de esos atletas no se
    toca nada.
    """
    if df is None or df.empty or span is None:
        return read_full_dataset(state_key)
    spec = DATASET_SPECS[state_key]
    start, end, athletes = span
    existing = read_full_dataset(state_key)
    if not existing.empty:
        existing_dates = pd.to_datetime(existing[spec["date_col"]], errors="coerce").dt.normalize()
        existing_athletes = existing[spec["athlete_col"]].map(normalize_athlete_name)
        inside = existing_athletes.isin(athletes) & existing_dates.between(start, end)
        existing = existing.loc[~inside].reset_index(drop=True)
    _ensure_store_dir()
    merged = merge_dataset(existing, df, state_key)
    merged.to_csv(_dataset_path(state_key), index=False)
    return merged


def save_dataset(state_key: str, df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return read_full_dataset(state_key)

    _ensure_store_dir()
    merged = merge_dataset(read_full_dataset(state_key), df, state_key)
    merged.to_csv(_dataset_path(state_key), index=False)
    return merged


def upsert_athlete_profile(profile: dict[str, object]) -> pd.DataFrame:
    """Upsert a single athlete profile row by Athlete, replacing the full row.

    Unlike `save_dataset`/`merge_dataset`, this does not merge field-by-field:
    an existing row for the same athlete is dropped entirely and replaced by
    the incoming profile, so cleared fields are actually cleared.
    """
    athlete_norm = normalize_athlete_name(profile.get("Athlete"))
    if not athlete_norm:
        raise ValueError("El nombre del atleta es obligatorio para guardar el perfil.")

    _ensure_store_dir()

    row: dict[str, object] = {column: profile.get(column) for column in ATHLETE_PROFILE_COLUMNS}
    row["Athlete"] = athlete_norm
    row["Fecha_actualizacion"] = app_now()
    new_row_df = pd.DataFrame([row], columns=ATHLETE_PROFILE_COLUMNS)

    existing = read_full_dataset("athlete_profile_df")
    if existing is None or existing.empty:
        merged = new_row_df
    else:
        existing = existing.reindex(columns=ATHLETE_PROFILE_COLUMNS)
        keep_mask = existing["Athlete"].map(normalize_athlete_name) != athlete_norm
        merged = pd.concat([existing.loc[keep_mask], new_row_df], ignore_index=True, sort=False)

    merged = merged.reindex(columns=ATHLETE_PROFILE_COLUMNS).sort_values("Athlete").reset_index(drop=True)
    merged.to_csv(_dataset_path("athlete_profile_df"), index=False)
    persist_athlete_names([athlete_norm])
    return merged


def overwrite_dataset(state_key: str, df: pd.DataFrame | None) -> pd.DataFrame:
    _ensure_store_dir()
    path = _dataset_path(state_key)

    if df is None or df.empty:
        existing_columns = read_full_dataset(state_key).columns.tolist() if path.exists() else None
        return _persist_empty_dataset(state_key, existing_columns)

    normalized = _dedupe_dataset_frame(df, state_key)
    if normalized.empty:
        return _persist_empty_dataset(state_key, df.columns.tolist())

    athlete_col = DATASET_SPECS[state_key].get("athlete_col")
    if athlete_col and athlete_col in normalized.columns:
        persist_athlete_names(normalized[athlete_col].dropna().tolist())

    normalized.to_csv(path, index=False)
    return normalized


def backfill_jump_drop_height_history(default_drop_height_cm: float = 30.0) -> dict[str, int | float]:
    default_value = float(default_drop_height_cm)
    if default_value <= 0:
        raise ValueError("La altura de caida por defecto debe ser mayor a 0.")

    full_df = read_full_dataset("jump_df")
    candidates = build_dj_drop_height_backfill_candidates(full_df)
    if candidates.empty:
        return {
            "updated_rows": 0,
            "athletes": 0,
            "default_drop_height_cm": default_value,
        }

    updated = full_df.copy()
    mask = dj_drop_height_backfill_mask(updated)
    if "Athlete" in updated.columns:
        updated.loc[mask, "DJ_drop_height_cm"] = resolve_dj_drop_height_series(
            updated.loc[mask, "Athlete"], default_value
        )
    else:
        updated.loc[mask, "DJ_drop_height_cm"] = default_value
    updated = _prepare_jump_df(updated)
    overwrite_dataset("jump_df", updated)

    athletes = int(candidates["Athlete"].dropna().nunique()) if "Athlete" in candidates.columns else 0
    return {
        "updated_rows": int(len(candidates)),
        "athletes": athletes,
        "default_drop_height_cm": default_value,
    }


def _available_week_starts(
    df: pd.DataFrame | None,
    *,
    date_col: str | None = None,
    week_col: str = "week_start",
) -> pd.DatetimeIndex:
    if df is None or df.empty:
        return pd.DatetimeIndex([])

    if week_col in df.columns:
        week_series = pd.to_datetime(df[week_col], errors="coerce").dt.normalize()
    elif date_col and date_col in df.columns:
        dates = pd.to_datetime(df[date_col], errors="coerce").dt.normalize()
        week_series = dates - pd.to_timedelta(dates.dt.weekday, unit="D")
    else:
        return pd.DatetimeIndex([])

    unique_weeks = pd.to_datetime(pd.Index(week_series.dropna().unique()), errors="coerce")
    unique_weeks = unique_weeks[~pd.isna(unique_weeks)].sort_values()
    return pd.DatetimeIndex(unique_weeks)


def get_available_week_range(
    df: pd.DataFrame | None,
    *,
    date_col: str | None = None,
    week_col: str = "week_start",
    weeks: int | None = RECENT_WEEKS,
) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
    available_weeks = _available_week_starts(df, date_col=date_col, week_col=week_col)
    if available_weeks.empty:
        return None, None
    visible_weeks = available_weeks if weeks is None or weeks <= 0 else available_weeks[-weeks:]
    return pd.Timestamp(visible_weeks[0]).normalize(), pd.Timestamp(visible_weeks[-1]).normalize()


def filter_by_history_mode(
    df: pd.DataFrame | None,
    *,
    mode: str = HISTORY_MODE_RECENT,
    date_col: str | None = None,
    week_col: str = "week_start",
    weeks: int = RECENT_WEEKS,
    include_undated: bool = False,
) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame() if df is None else df
    if mode == HISTORY_MODE_FULL:
        return df.copy().reset_index(drop=True)

    result = df.copy()
    if week_col in result.columns:
        temporal_series = pd.to_datetime(result[week_col], errors="coerce").dt.normalize()
    elif date_col and date_col in result.columns:
        dates = pd.to_datetime(result[date_col], errors="coerce").dt.normalize()
        temporal_series = dates - pd.to_timedelta(dates.dt.weekday, unit="D")
    else:
        return result.reset_index(drop=True) if include_undated else result.iloc[0:0].copy()

    available_weeks = _available_week_starts(result, date_col=date_col, week_col=week_col)
    if available_weeks.empty:
        return result.loc[temporal_series.isna()].reset_index(drop=True) if include_undated else result.iloc[0:0].copy()

    visible_weeks = available_weeks if weeks <= 0 else available_weeks[-weeks:]
    mask = temporal_series.isin(visible_weeks)
    if include_undated:
        mask |= temporal_series.isna()
    return result.loc[mask].reset_index(drop=True)


def filter_recent_window(
    df: pd.DataFrame,
    date_col: str,
    weeks: int = RECENT_WEEKS,
    *,
    include_undated: bool = False,
) -> pd.DataFrame:
    return filter_by_history_mode(
        df,
        mode=HISTORY_MODE_RECENT,
        date_col=date_col,
        weeks=weeks,
        include_undated=include_undated,
    )


def load_recent_dataset(state_key: str, weeks: int = RECENT_WEEKS) -> pd.DataFrame:
    spec = DATASET_SPECS[state_key]
    df = read_full_dataset(state_key)
    date_col = str(spec["date_col"])
    df = filter_recent_window(
        df,
        date_col,
        weeks=weeks,
        include_undated=bool(spec.get("include_undated_in_recent")),
    )
    return _sort_frame(df, spec)


def load_dataset_for_history_mode(
    state_key: str,
    mode: str = HISTORY_MODE_RECENT,
    *,
    weeks: int = RECENT_WEEKS,
) -> pd.DataFrame:
    spec = DATASET_SPECS[state_key]
    df = read_full_dataset(state_key)
    if mode == HISTORY_MODE_FULL:
        return _sort_frame(df, spec)
    return _sort_frame(
        filter_recent_window(
            df,
            str(spec["date_col"]),
            weeks=weeks,
            include_undated=bool(spec.get("include_undated_in_recent")),
        ),
        spec,
    )


def load_recent_state(weeks: int = RECENT_WEEKS) -> dict[str, pd.DataFrame | None]:
    state: dict[str, pd.DataFrame | None] = {}
    for state_key in DATASET_SPECS:
        if state_key in ("jump_df", "athlete_profile_df"):
            # Evaluations are sparse historical checkpoints and athlete profiles
            # are a per-athlete upsert table, so trimming either to the recent
            # daily-data window would hide valid records after rehydration.
            df = read_full_dataset(state_key)
        else:
            df = load_recent_dataset(state_key, weeks=weeks)
        state[state_key] = None if df.empty else df
    return state


def load_full_history_state(keys: list[str] | None = None) -> dict[str, pd.DataFrame | None]:
    selected_keys = keys or list(DATASET_SPECS.keys())
    state: dict[str, pd.DataFrame | None] = {}
    for state_key in selected_keys:
        df = read_full_dataset(state_key)
        state[state_key] = None if df.empty else df
    return state


def build_load_models(
    rpe_df: pd.DataFrame | None,
    *,
    weeks: int | None = RECENT_WEEKS,
    raw_df: pd.DataFrame | None = None,
) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame]]:
    if rpe_df is None or rpe_df.empty:
        return {}, {}
    if not {"Athlete", "Date", "sRPE"}.issubset(rpe_df.columns):
        return {}, {}

    source = rpe_df.copy()
    source["Athlete"] = source["Athlete"].map(normalize_athlete_name)
    source["Date"] = pd.to_datetime(source["Date"], errors="coerce").dt.normalize()
    source["sRPE"] = pd.to_numeric(source["sRPE"], errors="coerce")
    source = source.dropna(subset=["Athlete", "Date", "sRPE"])
    if source.empty:
        return {}, {}

    acwr_dict: dict[str, pd.DataFrame] = {}
    mono_dict: dict[str, pd.DataFrame] = {}
    training_ledger = training_dates_by_athlete(raw_df)

    for athlete in sorted(source["Athlete"].unique()):
        athlete_df = source[source["Athlete"] == athlete].sort_values("Date")
        acwr_df = calc_acwr(
            athlete_df["sRPE"],
            pd.DatetimeIndex(athlete_df["Date"]),
            training_dates=training_ledger.get(athlete_match_key(athlete)),
        )
        mono_df = calc_monotony_strain(acwr_df)
        if weeks is None:
            acwr_dict[athlete] = acwr_df.reset_index(drop=True)
            mono_dict[athlete] = mono_df.reset_index(drop=True)
        else:
            acwr_dict[athlete] = filter_recent_window(acwr_df, "Date", weeks=weeks)
            mono_dict[athlete] = filter_recent_window(mono_df, "Semana", weeks=weeks)

    return acwr_dict, mono_dict


def _empty_weekly_frame(columns: list[str]) -> pd.DataFrame:
    return pd.DataFrame(columns=columns)


def _monotony_log_incomplete(weekly: pd.DataFrame, missing_frac: pd.Series) -> pd.Series:
    """Semanas cuya monotonia/strain no se muestran por registro incompleto.

    PR S: con registro de sesiones, cobertura de sRPE de la semana < 70%
    (modules.rpe_coverage). Sin registro, la regla anterior (mas de un tercio
    de sesiones sin sRPE).
    """
    legacy = missing_frac.fillna(0.0) > MONOTONY_MAX_MISSING_FRAC
    if "rpe_coverage_week" not in weekly.columns:
        return legacy
    coverage = pd.to_numeric(weekly["rpe_coverage_week"], errors="coerce")
    return (coverage.notna() & (coverage < COVERAGE_MIN - 1e-9)) | (coverage.isna() & legacy)


def _week_start(series: pd.Series) -> pd.Series:
    dates = pd.to_datetime(series, errors="coerce").dt.normalize()
    return dates - pd.to_timedelta(dates.dt.weekday, unit="D")


def _resolve_today(today: pd.Timestamp | str | None = None) -> pd.Timestamp:
    if today is None:
        return app_today()
    return pd.Timestamp(today).normalize()


def _current_week_start(today: pd.Timestamp | str | None = None) -> pd.Timestamp:
    today_ts = _resolve_today(today)
    return today_ts - pd.Timedelta(days=int(today_ts.weekday()))


def _calendar_load_series(
    load_series: pd.Series,
    week_start: pd.Timestamp | str,
    week_end: pd.Timestamp | str | None = None,
) -> pd.Series:
    start = pd.Timestamp(week_start).normalize()
    end = pd.Timestamp(week_end).normalize() if week_end is not None else start + pd.Timedelta(days=6)
    if end < start:
        end = start

    values = pd.to_numeric(pd.Series(load_series), errors="coerce").dropna()
    if isinstance(values.index, pd.DatetimeIndex):
        dates = pd.to_datetime(values.index, errors="coerce")
        valid_dates = ~pd.isna(dates)
        values = pd.Series(values.to_numpy()[valid_dates], index=pd.DatetimeIndex(dates[valid_dates]).normalize())
        values = values.groupby(values.index).sum()

    return values.reindex(pd.date_range(start, end, freq="D"), fill_value=0.0)


def _mark_current_week(df: pd.DataFrame, columns: list[str], *, today: pd.Timestamp | str | None = None) -> pd.DataFrame:
    if df is None or df.empty:
        return _empty_weekly_frame(columns)

    result = df.copy()
    current_week = _current_week_start(today)
    if "week_start" in result.columns:
        result["week_start"] = pd.to_datetime(result["week_start"], errors="coerce").dt.normalize()
        result["is_current_week"] = result["week_start"].eq(current_week)
    else:
        result["is_current_week"] = False

    for column in columns:
        if column not in result.columns:
            result[column] = np.nan

    return result[columns]


def _append_missing_week_rows(base_df: pd.DataFrame, extra_df: pd.DataFrame, *, key_cols: list[str]) -> pd.DataFrame:
    if extra_df is None or extra_df.empty:
        return base_df
    if base_df is None or base_df.empty:
        return extra_df.reset_index(drop=True)

    existing_keys = {
        tuple(base_df.loc[idx, col] for col in key_cols)
        for idx in base_df.index
    }
    extra_rows = [
        idx
        for idx in extra_df.index
        if tuple(extra_df.loc[idx, col] for col in key_cols) not in existing_keys
    ]
    if not extra_rows:
        return base_df.reset_index(drop=True)
    return pd.concat([base_df, extra_df.loc[extra_rows]], ignore_index=True, sort=False).reset_index(drop=True)



def _weekly_acwr_last(acwr_df: pd.DataFrame, reference_date: object | None = None) -> pd.DataFrame:
    """ACWR por semana segun el gate unico (`load_monitoring.weekly_acwr_gate`).

    week_start, ACWR_EWMA_last (NaN si el gate lo bloquea), ACWR_reason_last y
    ACWR_date_last (el ultimo dia entrenado de la semana, no el domingo).
    """
    gate = weekly_acwr_gate(acwr_df, reference_date)
    if gate.empty:
        return pd.DataFrame(columns=["week_start", "ACWR_EWMA_last", "ACWR_reason_last", "ACWR_date_last"])
    return pd.DataFrame(
        {
            "week_start": pd.to_datetime(gate["week_start"]).dt.normalize(),
            "ACWR_EWMA_last": pd.to_numeric(gate["value"], errors="coerce"),
            "ACWR_reason_last": gate["reason"].fillna("").astype(str),
            "ACWR_date_last": pd.to_datetime(gate["date"]),
        }
    )


def _resolve_acwr_models(
    rpe_df: pd.DataFrame | None,
    acwr_dict: dict[str, pd.DataFrame] | None = None,
) -> dict[str, pd.DataFrame]:
    resolved = acwr_dict or {}
    if resolved:
        return {normalize_athlete_name(name): df for name, df in resolved.items()}
    # build_weekly_summaries llega aca dos veces con el mismo rpe_df (resumen y
    # semana en curso): dentro de la app se memoiza por contenido y la segunda
    # vez se reutiliza. Fuera de Streamlit es una llamada directa.
    from modules.derived_cache import cached_call

    built_acwr, _ = cached_call("local_store.build_load_models", build_load_models, rpe_df)
    return built_acwr


def _build_weekly_load_summary(
    rpe_df: pd.DataFrame | None,
    acwr_dict: dict[str, pd.DataFrame] | None = None,
) -> pd.DataFrame:
    if rpe_df is None or rpe_df.empty:
        return _empty_weekly_frame(WEEKLY_LOAD_COLUMNS)
    if not {"Athlete", "Date", "sRPE"}.issubset(rpe_df.columns):
        return _empty_weekly_frame(WEEKLY_LOAD_COLUMNS)

    acwr_models = _resolve_acwr_models(rpe_df, acwr_dict=acwr_dict)
    if not acwr_models:
        return _empty_weekly_frame(WEEKLY_LOAD_COLUMNS)

    rows: list[pd.DataFrame] = []
    for athlete, acwr_df in acwr_models.items():
        if acwr_df is None or acwr_df.empty or not {"Date", "sRPE_diario", "ACWR_EWMA"}.issubset(acwr_df.columns):
            continue

        athlete_df = acwr_df.copy()
        athlete_df["Date"] = pd.to_datetime(athlete_df["Date"], errors="coerce").dt.normalize()
        athlete_df["sRPE_diario"] = pd.to_numeric(athlete_df["sRPE_diario"], errors="coerce").fillna(0.0)
        athlete_df["ACWR_EWMA"] = pd.to_numeric(athlete_df["ACWR_EWMA"], errors="coerce")
        athlete_df = athlete_df.dropna(subset=["Date"])
        if athlete_df.empty:
            continue

        # Con registro de sesiones (Dia_Estado), la semana sabe cuantas
        # sesiones se entrenaron y cuantas quedaron sin sRPE; sin el, las
        # sesiones realizadas son las reportadas, como antes.
        if "Dia_Estado" in athlete_df.columns:
            athlete_df["_missing"] = athlete_df["Dia_Estado"].eq(DAY_STATUS_MISSING).astype(int)
        else:
            athlete_df["_missing"] = 0
        athlete_df["_done"] = athlete_df["sRPE_diario"].gt(0).astype(int) + athlete_df["_missing"]
        if "sRPE_modelo" in athlete_df.columns:
            athlete_df["_model_load"] = pd.to_numeric(athlete_df["sRPE_modelo"], errors="coerce").fillna(0.0)
        else:
            athlete_df["_model_load"] = athlete_df["sRPE_diario"]

        athlete_df["week_start"] = _week_start(athlete_df["Date"])
        weekly = (
            athlete_df.groupby("week_start", as_index=False)
            .agg(
                weekly_sRPE=("sRPE_diario", "sum"),
                weekly_sRPE_model=("_model_load", "sum"),
                sessions_done=("_done", "sum"),
                sessions_missing=("_missing", "sum"),
                sessions_count=("sRPE_diario", lambda s: int(pd.Series(s).gt(0).sum())),
                sRPE_mean_session=(
                    "sRPE_diario",
                    lambda s: float(pd.Series(s)[pd.Series(s).gt(0)].mean())
                    if pd.Series(s).gt(0).any()
                    else np.nan,
                ),
                _mean_daily=("sRPE_diario", "mean"),
                _sd_daily=("sRPE_diario", lambda s: float(pd.Series(s).std(ddof=0))),
            )
        )
        # El ACWR de la semana es el del gate unico: su ultimo dia ENTRENADO
        # (no el domingo del calendario) y vacio si el gate lo bloquea.
        weekly = weekly.merge(_weekly_acwr_last(acwr_df), on="week_start", how="left")
        weekly = weekly.merge(acwr_frame_week_coverage(acwr_df), on="week_start", how="left")
        monotony_rows = []
        for week_start, week_df in athlete_df.groupby("week_start"):
            calendar_loads = _calendar_load_series(week_df.set_index("Date")["sRPE_diario"], week_start)
            monotony_result = calculate_monotony(calendar_loads)
            monotony_rows.append(
                {
                    "week_start": week_start,
                    "monotony": monotony_result.value,
                    "monotony_status": monotony_result.method,
                    "monotony_warning": monotony_result.warning,
                }
            )
        weekly = weekly.merge(
            pd.DataFrame(monotony_rows),
            on="week_start",
            how="left",
        )
        weekly["monotony"] = pd.to_numeric(weekly["monotony"], errors="coerce")
        # Misma regla que calc_monotony_strain: con sesiones sin sRPE, los
        # dias sin reporte entrarian como carga 0 y la monotonia mediria los
        # huecos, no la distribucion real de la carga.
        missing_frac = weekly["sessions_missing"] / weekly["sessions_done"].where(weekly["sessions_done"] > 0)
        incomplete = _monotony_log_incomplete(weekly, missing_frac)
        weekly.loc[incomplete, "monotony"] = np.nan
        weekly.loc[incomplete, "monotony_status"] = "incomplete_log"
        weekly.loc[incomplete, "monotony_warning"] = "sesiones_sin_registro"
        weekly["strain"] = np.where(
            weekly["monotony_status"].eq("standard"),
            weekly["weekly_sRPE"] * weekly["monotony"],
            np.nan,
        )
        weekly["Athlete"] = athlete
        weekly["is_current_week"] = False
        # Una semana entrenada sin ningun sRPE se conserva: si se borrara, la
        # cronica "4 semanas previas" del ACWR semanal tomaria otras semanas.
        weekly = weekly[~((weekly["weekly_sRPE"] <= 0) & (weekly["sessions_done"] <= 0))]
        rows.append(weekly[WEEKLY_LOAD_COLUMNS])

    if not rows:
        return _empty_weekly_frame(WEEKLY_LOAD_COLUMNS)

    result = pd.concat(rows, ignore_index=True)
    result["is_current_week"] = False
    return result[WEEKLY_LOAD_COLUMNS].sort_values(["Athlete", "week_start"]).reset_index(drop=True)


def _build_weekly_wellness_summary(
    wellness_df: pd.DataFrame | None,
    weekly_load: pd.DataFrame,
) -> pd.DataFrame:
    if wellness_df is None or wellness_df.empty:
        return _empty_weekly_frame(WEEKLY_WELLNESS_COLUMNS)
    if not {"Athlete", "Date"}.issubset(wellness_df.columns):
        return _empty_weekly_frame(WEEKLY_WELLNESS_COLUMNS)

    source = wellness_df.copy()
    source["Athlete"] = source["Athlete"].map(normalize_athlete_name)
    source["Date"] = pd.to_datetime(source["Date"], errors="coerce").dt.normalize()
    for column in ["Sueno_hs", "Estres", "Dolor", "Wellness_Score"]:
        if column in source.columns:
            source[column] = pd.to_numeric(source[column], errors="coerce")
        else:
            source[column] = pd.Series(index=source.index, dtype="float64")
    source = source.dropna(subset=["Athlete", "Date"])
    if source.empty:
        return _empty_weekly_frame(WEEKLY_WELLNESS_COLUMNS)

    source["week_start"] = _week_start(source["Date"])
    weekly = (
        source.groupby(["Athlete", "week_start"], as_index=False)
        .agg(
            Sueno_mean=("Sueno_hs", "mean"),
            Estres_mean=("Estres", "mean"),
            Dolor_mean=("Dolor", "mean"),
            Wellness_mean=("Wellness_Score", "mean"),
            wellness_days=("Wellness_Score", lambda s: int(pd.Series(s).notna().sum())),
        )
    )

    sessions = weekly_load[["Athlete", "week_start", "sessions_count"]] if not weekly_load.empty else _empty_weekly_frame(
        ["Athlete", "week_start", "sessions_count"]
    )
    weekly = weekly.merge(sessions, on=["Athlete", "week_start"], how="left")
    sessions_count = pd.to_numeric(weekly["sessions_count"], errors="coerce")
    weekly["wellness_compliance"] = np.where(
        sessions_count.fillna(0).gt(0),
        weekly["wellness_days"] / sessions_count,
        np.nan,
    )
    weekly["is_current_week"] = False
    return weekly[WEEKLY_WELLNESS_COLUMNS].sort_values(["Athlete", "week_start"]).reset_index(drop=True)


def _build_weekly_external_summary(
    raw_df: pd.DataFrame | None,
    *,
    prepared_raw_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    prepared = prepared_raw_df if prepared_raw_df is not None else prepare_raw_workouts_df(raw_df)
    if prepared is None or prepared.empty:
        return _empty_weekly_frame(WEEKLY_EXTERNAL_COLUMNS)

    athlete_col = "Athlete" if "Athlete" in prepared.columns else None
    date_col = raw_session_date_column(prepared)
    if athlete_col is None or date_col is None:
        return _empty_weekly_frame(WEEKLY_EXTERNAL_COLUMNS)

    source = prepared.copy()
    source["Athlete"] = source[athlete_col].map(normalize_athlete_name)
    source[date_col] = pd.to_datetime(source[date_col], errors="coerce").dt.normalize()
    source = source.dropna(subset=["Athlete", date_col])
    if source.empty:
        return _empty_weekly_frame(WEEKLY_EXTERNAL_COLUMNS)

    source = source[
        ~source.get("is_invalid", pd.Series(False, index=source.index)).fillna(False)
        & ~source.get("is_untagged", pd.Series(False, index=source.index)).fillna(False)
    ].copy()
    if source.empty:
        return _empty_weekly_frame(WEEKLY_EXTERNAL_COLUMNS)

    source["week_start"] = _week_start(source[date_col])
    base = source[["Athlete", "week_start"]].drop_duplicates().reset_index(drop=True)

    metric_map = {
        "strength_kg": ("strength_loaded", "Volume_Load_kg"),
        "plyo_contacts": ("plyo_jump", "Contacts"),
        "landing_contacts": ("landing_mechanics", "Contacts"),
        "throws_mmss": ("lanzamientos_mmss", "Throws"),
        "iso_exposures": ("iso", "Exposures"),
        "core_exposures": ("core_stability", "Exposures"),
        "mobility_exposures": ("mobility_prehab", "Exposures"),
        "olympic_exposures": ("olympic_derivatives", "Exposures"),
        "sprint_exposures": ("sprint_cod", "Exposures"),
        "sprint_distance_m": ("sprint_cod", "Distance_m"),
    }

    result = base.copy()
    for output_col, (category, value_col) in metric_map.items():
        if value_col not in source.columns:
            result[output_col] = 0.0
            continue
        grouped = (
            source[source["stimulus_category"].eq(category)]
            .groupby(["Athlete", "week_start"], as_index=False)[value_col]
            .sum(min_count=1)
            .rename(columns={value_col: output_col})
        )
        result = result.merge(grouped, on=["Athlete", "week_start"], how="left")
        result[output_col] = pd.to_numeric(result[output_col], errors="coerce").fillna(0.0)

    result["is_current_week"] = False
    return result[WEEKLY_EXTERNAL_COLUMNS].sort_values(["Athlete", "week_start"]).reset_index(drop=True)


def _build_weekly_team_summary(
    weekly_load: pd.DataFrame,
    weekly_wellness: pd.DataFrame,
) -> pd.DataFrame:
    if weekly_load.empty and weekly_wellness.empty:
        return _empty_weekly_frame(WEEKLY_TEAM_COLUMNS)

    load_team = _empty_weekly_frame(
        [
            "week_start",
            "team_sRPE_mean",
            "team_sRPE_sum",
            "athletes_active",
            "team_monotony_mean",
            "team_strain_mean",
        ]
    )
    if not weekly_load.empty:
        load_team = (
            weekly_load.groupby("week_start", as_index=False)
            .agg(
                team_sRPE_mean=("weekly_sRPE", "mean"),
                team_sRPE_sum=("weekly_sRPE", "sum"),
                athletes_active=("sessions_count", lambda s: int(pd.Series(s).gt(0).sum())),
                team_monotony_mean=("monotony", "mean"),
                team_strain_mean=("strain", "mean"),
            )
        )

    wellness_team = _empty_weekly_frame(["week_start", "team_wellness_mean", "completion_mean"])
    if not weekly_wellness.empty:
        wellness_team = (
            weekly_wellness.groupby("week_start", as_index=False)
            .agg(
                team_wellness_mean=("Wellness_mean", "mean"),
                completion_mean=("wellness_compliance", "mean"),
            )
        )

    result = load_team.merge(wellness_team, on="week_start", how="outer")
    for column in WEEKLY_TEAM_COLUMNS:
        if column not in result.columns:
            result[column] = np.nan
    result["athletes_active"] = pd.to_numeric(result["athletes_active"], errors="coerce").fillna(0).astype(int)
    result["is_current_week"] = False
    return result[WEEKLY_TEAM_COLUMNS].sort_values("week_start").reset_index(drop=True)


def _ensure_current_week_load(
    weekly_load: pd.DataFrame,
    rpe_df: pd.DataFrame | None,
    *,
    acwr_dict: dict[str, pd.DataFrame] | None = None,
    today: pd.Timestamp | str | None = None,
) -> pd.DataFrame:
    if rpe_df is None or rpe_df.empty:
        return _mark_current_week(weekly_load, WEEKLY_LOAD_COLUMNS, today=today)

    today_ts = _resolve_today(today)
    current_week = _current_week_start(today_ts)
    result = _mark_current_week(weekly_load, WEEKLY_LOAD_COLUMNS, today=today_ts)

    source = rpe_df.copy()
    if not {"Athlete", "Date", "sRPE"}.issubset(source.columns):
        return result.sort_values(["Athlete", "week_start"]).reset_index(drop=True)
    source["Athlete"] = source["Athlete"].map(normalize_athlete_name)
    source["Date"] = pd.to_datetime(source["Date"], errors="coerce").dt.normalize()
    source["sRPE"] = pd.to_numeric(source["sRPE"], errors="coerce")
    source = source.dropna(subset=["Athlete", "Date", "sRPE"])
    source = source[source["Date"].between(current_week, today_ts)]
    if source.empty:
        return result.sort_values(["Athlete", "week_start"]).reset_index(drop=True)

    current_daily = (
        source.groupby(["Athlete", "Date"], as_index=False)["sRPE"]
        .sum()
        .rename(columns={"sRPE": "sRPE_diario"})
    )
    current_rows = (
        current_daily.groupby("Athlete", as_index=False)
        .agg(
            weekly_sRPE=("sRPE_diario", "sum"),
            sessions_count=("sRPE_diario", lambda s: int(pd.Series(s).gt(0).sum())),
            sRPE_mean_session=(
                "sRPE_diario",
                lambda s: float(pd.Series(s)[pd.Series(s).gt(0)].mean()) if pd.Series(s).gt(0).any() else np.nan,
            ),
            _mean_daily=("sRPE_diario", "mean"),
            _sd_daily=("sRPE_diario", lambda s: float(pd.Series(s).std(ddof=0))),
        )
    )
    current_rows["week_start"] = current_week
    acwr_models = _resolve_acwr_models(rpe_df, acwr_dict=acwr_dict)
    acwr_last_rows: list[dict[str, object]] = []
    for athlete, athlete_df in acwr_models.items():
        if athlete_df is None or athlete_df.empty or not {"Date", "ACWR_EWMA"}.issubset(athlete_df.columns):
            continue
        scoped = athlete_df.copy()
        scoped["Date"] = pd.to_datetime(scoped["Date"], errors="coerce").dt.normalize()
        scoped = scoped[scoped["Date"].between(current_week, today_ts)].sort_values("Date")
        if scoped.empty:
            continue
        logged_days = int(pd.to_numeric(scoped["sRPE_diario"], errors="coerce").gt(0).sum()) if "sRPE_diario" in scoped.columns else 0
        missing_days = int(scoped["Dia_Estado"].eq(DAY_STATUS_MISSING).sum()) if "Dia_Estado" in scoped.columns else 0
        model_load = (
            float(pd.to_numeric(scoped["sRPE_modelo"], errors="coerce").fillna(0.0).sum())
            if "sRPE_modelo" in scoped.columns
            else np.nan
        )
        gate = _weekly_acwr_last(athlete_df, today_ts)
        gate = gate[gate["week_start"].eq(current_week)]
        gate_row = gate.iloc[0] if not gate.empty else pd.Series(dtype=object)
        acwr_last_rows.append(
            {
                "Athlete": athlete,
                "week_start": current_week,
                "ACWR_EWMA_last": pd.to_numeric(pd.Series([gate_row.get("ACWR_EWMA_last")]), errors="coerce").iloc[0],
                "ACWR_reason_last": gate_row.get("ACWR_reason_last", ""),
                "ACWR_date_last": gate_row.get("ACWR_date_last", pd.NaT),
                "sessions_done": logged_days + missing_days,
                "sessions_missing": missing_days,
                "weekly_sRPE_model": model_load,
            }
        )
    current_rows = current_rows.merge(
        pd.DataFrame(
            acwr_last_rows,
            columns=[
                "Athlete", "week_start", "ACWR_EWMA_last", "ACWR_reason_last", "ACWR_date_last",
                "sessions_done", "sessions_missing", "weekly_sRPE_model",
            ],
        ),
        on=["Athlete", "week_start"],
        how="left",
    )
    current_rows["sessions_done"] = current_rows["sessions_done"].fillna(current_rows["sessions_count"])
    current_rows["sessions_missing"] = current_rows["sessions_missing"].fillna(0)
    current_rows["weekly_sRPE_model"] = current_rows["weekly_sRPE_model"].fillna(current_rows["weekly_sRPE"])
    monotony_rows = []
    for athlete, athlete_daily in current_daily.groupby("Athlete"):
        calendar_loads = _calendar_load_series(
            athlete_daily.set_index("Date")["sRPE_diario"],
            current_week,
            today_ts,
        )
        monotony_result = calculate_monotony(calendar_loads)
        monotony_rows.append(
            {
                "Athlete": athlete,
                "week_start": current_week,
                "monotony": monotony_result.value,
                "monotony_status": monotony_result.method,
                "monotony_warning": monotony_result.warning,
            }
        )
    current_rows = current_rows.merge(
        pd.DataFrame(monotony_rows),
        on=["Athlete", "week_start"],
        how="left",
    )
    current_rows["monotony"] = pd.to_numeric(current_rows["monotony"], errors="coerce")
    current_coverage = [
        acwr_frame_week_coverage(frame).assign(Athlete=athlete)
        for athlete, frame in acwr_models.items()
        if frame is not None and not frame.empty
    ]
    current_coverage = [frame for frame in current_coverage if not frame.empty]
    if current_coverage:
        current_rows = current_rows.merge(
            pd.concat(current_coverage, ignore_index=True), on=["Athlete", "week_start"], how="left"
        )
    current_missing_frac = current_rows["sessions_missing"] / current_rows["sessions_done"].where(current_rows["sessions_done"] > 0)
    current_incomplete = _monotony_log_incomplete(current_rows, current_missing_frac)
    current_rows.loc[current_incomplete, "monotony"] = np.nan
    current_rows.loc[current_incomplete, "monotony_status"] = "incomplete_log"
    current_rows.loc[current_incomplete, "monotony_warning"] = "sesiones_sin_registro"
    current_rows["strain"] = np.where(
        current_rows["monotony_status"].eq("standard"),
        current_rows["weekly_sRPE"] * current_rows["monotony"],
        np.nan,
    )
    current_rows["is_current_week"] = True
    current_rows = current_rows.reindex(columns=WEEKLY_LOAD_COLUMNS)
    if not result.empty:
        result = result[~result["week_start"].eq(current_week)].copy()
    result = _append_missing_week_rows(result, current_rows, key_cols=["Athlete", "week_start"])
    return _mark_current_week(result, WEEKLY_LOAD_COLUMNS, today=today_ts).sort_values(["Athlete", "week_start"]).reset_index(drop=True)


def _ensure_current_week_wellness(
    weekly_wellness: pd.DataFrame,
    wellness_df: pd.DataFrame | None,
    weekly_load: pd.DataFrame,
    *,
    today: pd.Timestamp | str | None = None,
) -> pd.DataFrame:
    if wellness_df is None or wellness_df.empty:
        return _mark_current_week(weekly_wellness, WEEKLY_WELLNESS_COLUMNS, today=today)

    today_ts = _resolve_today(today)
    current_week = _current_week_start(today_ts)
    result = _mark_current_week(weekly_wellness, WEEKLY_WELLNESS_COLUMNS, today=today_ts)
    if not result.empty and result["week_start"].eq(current_week).any():
        return result.sort_values(["Athlete", "week_start"]).reset_index(drop=True)

    source = wellness_df.copy()
    if not {"Athlete", "Date"}.issubset(source.columns):
        return result.sort_values(["Athlete", "week_start"]).reset_index(drop=True)
    source["Athlete"] = source["Athlete"].map(normalize_athlete_name)
    source["Date"] = pd.to_datetime(source["Date"], errors="coerce").dt.normalize()
    for column in ["Sueno_hs", "Estres", "Dolor", "Wellness_Score"]:
        if column in source.columns:
            source[column] = pd.to_numeric(source[column], errors="coerce")
        else:
            source[column] = pd.Series(index=source.index, dtype="float64")
    source = source.dropna(subset=["Athlete", "Date"])
    source = source[source["Date"].between(current_week, today_ts)]
    if source.empty:
        return result.sort_values(["Athlete", "week_start"]).reset_index(drop=True)

    current_rows = (
        source.groupby("Athlete", as_index=False)
        .agg(
            Sueno_mean=("Sueno_hs", "mean"),
            Estres_mean=("Estres", "mean"),
            Dolor_mean=("Dolor", "mean"),
            Wellness_mean=("Wellness_Score", "mean"),
            wellness_days=("Wellness_Score", lambda s: int(pd.Series(s).notna().sum())),
        )
    )
    current_rows["week_start"] = current_week
    current_rows = current_rows.merge(
        weekly_load.loc[weekly_load["week_start"] == current_week, ["Athlete", "week_start", "sessions_count"]],
        on=["Athlete", "week_start"],
        how="left",
    )
    current_sessions_count = pd.to_numeric(current_rows["sessions_count"], errors="coerce")
    current_rows["wellness_compliance"] = np.where(
        current_sessions_count.fillna(0).gt(0),
        current_rows["wellness_days"] / current_sessions_count,
        np.nan,
    )
    current_rows["is_current_week"] = True
    current_rows = current_rows[WEEKLY_WELLNESS_COLUMNS]
    result = _append_missing_week_rows(result, current_rows, key_cols=["Athlete", "week_start"])
    return _mark_current_week(result, WEEKLY_WELLNESS_COLUMNS, today=today_ts).sort_values(["Athlete", "week_start"]).reset_index(drop=True)


def _ensure_current_week_external(
    weekly_external: pd.DataFrame,
    raw_df: pd.DataFrame | None,
    *,
    prepared_raw_df: pd.DataFrame | None = None,
    today: pd.Timestamp | str | None = None,
) -> pd.DataFrame:
    source_df = prepared_raw_df if prepared_raw_df is not None else raw_df
    if source_df is None or source_df.empty:
        return _mark_current_week(weekly_external, WEEKLY_EXTERNAL_COLUMNS, today=today)

    today_ts = _resolve_today(today)
    current_week = _current_week_start(today_ts)
    result = _mark_current_week(weekly_external, WEEKLY_EXTERNAL_COLUMNS, today=today_ts)
    if not result.empty and result["week_start"].eq(current_week).any():
        return result.sort_values(["Athlete", "week_start"]).reset_index(drop=True)

    date_col = raw_session_date_column(source_df)
    if date_col is None:
        return result.sort_values(["Athlete", "week_start"]).reset_index(drop=True)

    current_source = source_df.copy()
    current_source[date_col] = pd.to_datetime(current_source[date_col], errors="coerce").dt.normalize()
    current_source = current_source[current_source[date_col].between(current_week, today_ts)]
    if current_source.empty:
        return result.sort_values(["Athlete", "week_start"]).reset_index(drop=True)

    current_rows = _build_weekly_external_summary(current_source, prepared_raw_df=current_source)
    if current_rows.empty:
        return result.sort_values(["Athlete", "week_start"]).reset_index(drop=True)
    current_rows["is_current_week"] = True
    result = _append_missing_week_rows(result, current_rows[WEEKLY_EXTERNAL_COLUMNS], key_cols=["Athlete", "week_start"])
    return _mark_current_week(result, WEEKLY_EXTERNAL_COLUMNS, today=today_ts).sort_values(["Athlete", "week_start"]).reset_index(drop=True)


def _ensure_current_week_team(
    weekly_team: pd.DataFrame,
    weekly_load: pd.DataFrame,
    weekly_wellness: pd.DataFrame,
    *,
    today: pd.Timestamp | str | None = None,
) -> pd.DataFrame:
    today_ts = _resolve_today(today)
    current_week = _current_week_start(today_ts)
    result = _mark_current_week(weekly_team, WEEKLY_TEAM_COLUMNS, today=today_ts)
    if not result.empty and result["week_start"].eq(current_week).any():
        return result.sort_values("week_start").reset_index(drop=True)

    current_load = weekly_load[weekly_load["week_start"] == current_week] if not weekly_load.empty else _empty_weekly_frame(WEEKLY_LOAD_COLUMNS)
    current_wellness = weekly_wellness[weekly_wellness["week_start"] == current_week] if not weekly_wellness.empty else _empty_weekly_frame(WEEKLY_WELLNESS_COLUMNS)
    if current_load.empty and current_wellness.empty:
        return result.sort_values("week_start").reset_index(drop=True)

    current_rows = _build_weekly_team_summary(current_load, current_wellness)
    if current_rows.empty:
        return result.sort_values("week_start").reset_index(drop=True)
    current_rows["is_current_week"] = True
    result = _append_missing_week_rows(result, current_rows[WEEKLY_TEAM_COLUMNS], key_cols=["week_start"])
    return _mark_current_week(result, WEEKLY_TEAM_COLUMNS, today=today_ts).sort_values("week_start").reset_index(drop=True)


def build_weekly_summaries(
    rpe_df: pd.DataFrame | None,
    wellness_df: pd.DataFrame | None,
    raw_df: pd.DataFrame | None,
    *,
    acwr_dict: dict[str, pd.DataFrame] | None = None,
    prepared_raw_df: pd.DataFrame | None = None,
    today: pd.Timestamp | str | None = None,
) -> dict[str, pd.DataFrame]:
    weekly_load = _build_weekly_load_summary(rpe_df, acwr_dict=acwr_dict)
    weekly_load = _ensure_current_week_load(weekly_load, rpe_df, acwr_dict=acwr_dict, today=today)
    weekly_wellness = _build_weekly_wellness_summary(wellness_df, weekly_load)
    weekly_wellness = _ensure_current_week_wellness(weekly_wellness, wellness_df, weekly_load, today=today)
    weekly_external = _build_weekly_external_summary(raw_df, prepared_raw_df=prepared_raw_df)
    weekly_external = _ensure_current_week_external(
        weekly_external,
        raw_df,
        prepared_raw_df=prepared_raw_df,
        today=today,
    )
    weekly_team = _build_weekly_team_summary(weekly_load, weekly_wellness)
    weekly_team = _ensure_current_week_team(weekly_team, weekly_load, weekly_wellness, today=today)
    return {
        "weekly_load": weekly_load,
        "weekly_wellness": weekly_wellness,
        "weekly_external": weekly_external,
        "weekly_team": weekly_team,
    }


def build_dataset_summaries(
    state: dict[str, pd.DataFrame | None],
    weeks: int = RECENT_WEEKS,
    keys: list[str] | None = None,
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []

    for state_key, spec in DATASET_SPECS.items():
        if keys is not None and state_key not in keys:
            continue

        df = state.get(state_key)
        if df is None or df.empty:
            continue

        date_col = str(spec["date_col"])
        athlete_col = spec.get("athlete_col")
        latest = None
        earliest = None
        if date_col in df.columns:
            dates = pd.to_datetime(df[date_col], errors="coerce").dropna()
            if not dates.empty:
                earliest = dates.min().normalize()
                latest = dates.max().normalize()

        athlete_count = None
        if athlete_col and athlete_col in df.columns:
            athlete_count = int(df[athlete_col].dropna().nunique())

        if latest is not None:
            window_start, window_end = get_available_week_range(df, date_col=date_col, weeks=weeks)
            if window_start is not None and window_end is not None:
                window_label = f"{window_start:%d/%m/%Y} - {window_end:%d/%m/%Y}"
            else:
                window_label = latest.strftime("%d/%m/%Y")
            latest_label = latest.strftime("%d/%m/%Y")
            earliest_label = earliest.strftime("%d/%m/%Y") if earliest is not None else "—"
        else:
            window_label = "Sin fecha"
            latest_label = "—"
            earliest_label = "—"

        rows.append({
            "state_key": state_key,
            "Dataset": DATASET_LABELS.get(state_key, state_key),
            "Registros": int(len(df)),
            "Atletas": athlete_count,
            "Primera fecha": earliest_label,
            "Ultima fecha": latest_label,
            "Ventana activa": window_label,
        })

    return rows


def find_athlete_name_conflicts(
    names: list[str] | None = None,
    threshold: float = 0.86,
) -> list[dict[str, object]]:
    candidate_names = sorted(set(names or load_athlete_registry()))
    conflicts: list[dict[str, object]] = []

    for left, right in combinations(candidate_names, 2):
        l_norm = normalize_athlete_name(left)
        r_norm = normalize_athlete_name(right)
        if not l_norm or not r_norm or l_norm == r_norm:
            continue

        similarity = SequenceMatcher(None, l_norm.casefold(), r_norm.casefold()).ratio()
        shared_tokens = set(l_norm.casefold().split()) & set(r_norm.casefold().split())
        strong_token_overlap = len(shared_tokens) >= 2

        if similarity >= threshold or strong_token_overlap:
            conflicts.append({
                "Nombre A": l_norm,
                "Nombre B": r_norm,
                "Similaridad": round(similarity, 2),
            })

    conflicts.sort(key=lambda row: row["Similaridad"], reverse=True)
    return conflicts


def rename_athlete_in_store(old_name: str, new_name: str) -> dict[str, object]:
    old_norm = normalize_athlete_name(old_name)
    new_norm = normalize_athlete_name(new_name)

    if not old_norm or not new_norm:
        raise ValueError("Debes indicar un nombre actual y un nombre nuevo validos.")
    if old_norm == new_norm:
        raise ValueError("El nombre nuevo debe ser distinto al nombre actual.")

    _ensure_store_dir()
    changed: dict[str, int] = {}

    for state_key, spec in DATASET_SPECS.items():
        athlete_col = spec.get("athlete_col")
        if not athlete_col:
            continue

        path = _dataset_path(state_key)
        if not path.exists():
            continue

        df = read_full_dataset(state_key)
        if df.empty or athlete_col not in df.columns:
            continue

        athlete_series = df[athlete_col].map(normalize_athlete_name)
        mask = athlete_series == old_norm
        if not mask.any():
            continue

        df = df.copy()
        df.loc[mask, athlete_col] = new_norm
        df = _dedupe_dataset_frame(df, state_key)
        df.to_csv(path, index=False)
        changed[state_key] = int(mask.sum())

    registry_names = sorted((set(load_athlete_registry()) - {old_norm}) | {new_norm})
    pd.DataFrame({"Athlete": registry_names}).to_csv(ATHLETE_REGISTRY_PATH, index=False)

    return {
        "old": old_norm,
        "new": new_norm,
        "datasets": changed,
        "total": sum(changed.values()),
    }
