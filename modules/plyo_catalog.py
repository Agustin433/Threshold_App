"""Catalogo pliometrico: contactos por intensidad (PR U).

El tag de TeamBuildr (Jump_Plyo / Jump_Ballistic) separa reactivo de
balistico, no extensivo de intensivo, y solo ~16% de las series trae
"Extensive/Intensive" en el nombre. El catalogo dice, por ejercicio:

- clase: reactivo_extensivo | reactivo_intensivo | balistico | lanzamiento |
  sin_clasificar;
- contactos_por_rep (entero >= 1): "x3" o "triple" = 3;
- por_pierna: True (1-leg: cuenta ambas piernas), False, o None (sin decidir:
  se cuenta x1 y queda "a confirmar");
- confirmado: lo reviso el entrenador.

Contactos = reps x contactos_por_rep x (2 si por_pierna). Las clases se
reportan separadas; sin_clasificar se muestra como tal, nunca se suma
escondido en otra. Los lanzamientos de miembro superior (tags MMSS) son otra
categoria (lanzamientos_mmss): reps, nunca contactos de tren inferior.

Persistencia: dataset_rows "plyo_catalog" (como quadrant_goals) + CSV local.
Sin catalogo guardado se usa el pre-llenado (confirmado = False); con
catalogo guardado, un ejercicio nuevo entra solo como sin_clasificar.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

CATALOG_KEY = "plyo_catalog"
CATALOG_FILENAME = "plyo_catalog.csv"

CLASS_EXTENSIVE = "reactivo_extensivo"
CLASS_INTENSIVE = "reactivo_intensivo"
CLASS_BALLISTIC = "balistico"
CLASS_THROW = "lanzamiento"
CLASS_UNCLASSIFIED = "sin_clasificar"
CLASSES = (CLASS_EXTENSIVE, CLASS_INTENSIVE, CLASS_BALLISTIC, CLASS_THROW, CLASS_UNCLASSIFIED)
CLASS_LABELS = {
    CLASS_EXTENSIVE: "Reactivo extensivo",
    CLASS_INTENSIVE: "Reactivo intensivo",
    CLASS_BALLISTIC: "Balístico",
    CLASS_THROW: "Lanzamiento",
    CLASS_UNCLASSIFIED: "Sin clasificar",
}
LANDING_LABEL = "Aterrizajes"
THROWS_MMSS_LABEL = "Lanzamientos MMSS"

CATALOG_COLUMNS = [
    "Exercise Name", "clase", "contactos_por_rep", "por_pierna", "confirmado", "a_confirmar", "nota", "Saved_at",
]

# Tope de plausibilidad de reps por serie (no se borra la fila: se excluye de
# contactos, tonelaje y exposiciones y se lista para revisar en TeamBuildr).
REPS_CAP_JUMP_DLO = 50
REPS_CAP_DEFAULT = 100
IMPLAUSIBLE_REPS_TEXT = "Serie con reps imposibles (revisar en TeamBuildr)"

_EXTENSIVE_KEYWORDS = ("pogo", "mini hurdle", "scissors", "banded assisted")
_INTENSIVE_KEYWORDS = ("drop", "depth", "high hurdle", "triple", "bound")
_UNDECIDED_SIDE_KEYWORDS = ("alternating", "skater", "split")
_BALLISTIC_TAGS = ("jump_ballistic", "jump_loaded", "split_jump")
_MULTIPLIER_RE = re.compile(r"(?:^|[\s(\-])x\s?(\d{1,2})\b", re.IGNORECASE)


def _norm(text: object) -> str:
    value = "" if text is None or (isinstance(text, float) and np.isnan(text)) else str(text)
    value = unicodedata.normalize("NFKD", value)
    return " ".join("".join(ch for ch in value if not unicodedata.combining(ch)).lower().split())


def _tag_tokens(tags: object) -> set[str]:
    return {token.strip() for token in re.split(r"[|,;/]+", _norm(tags)) if token.strip()}


def prefill_entry(exercise_name: object, tags: object = "") -> dict[str, object]:
    """Pre-llenado del catalogo para un ejercicio (confirmado = False)."""
    name = _norm(exercise_name)
    tokens = _tag_tokens(tags)
    if any(token.endswith("mmss") and ("ballistic" in token or "balistic" in token or "plyo" in token) for token in tokens):
        clase = CLASS_THROW
    elif "extensive" in name:
        clase = CLASS_EXTENSIVE
    elif "intensive" in name or "reactive" in name:
        clase = CLASS_INTENSIVE
    elif tokens & set(_BALLISTIC_TAGS):
        clase = CLASS_BALLISTIC
    elif "jump_plyo" in tokens and any(keyword in name for keyword in _EXTENSIVE_KEYWORDS):
        clase = CLASS_EXTENSIVE
    elif "jump_plyo" in tokens and any(keyword in name for keyword in _INTENSIVE_KEYWORDS):
        clase = CLASS_INTENSIVE
    else:
        clase = CLASS_UNCLASSIFIED

    contacts = 1
    match = _MULTIPLIER_RE.search(name)
    if match:
        contacts = max(1, int(match.group(1)))
    elif "triple" in name:
        contacts = 3

    single_leg = "1-leg" in name or "1 leg" in name or "single leg" in name or "single-leg" in name
    undecided = any(keyword in name for keyword in _UNDECIDED_SIDE_KEYWORDS)
    por_pierna: bool | None = True if single_leg else (None if undecided else False)
    notes = []
    if por_pierna is None:
        notes.append("¿cuenta por pierna?")
    if clase == CLASS_UNCLASSIFIED:
        notes.append("sin clase")
    return {
        "Exercise Name": str(exercise_name).strip(),
        "clase": clase,
        "contactos_por_rep": contacts,
        "por_pierna": por_pierna,
        "confirmado": False,
        "a_confirmar": por_pierna is None or clase == CLASS_UNCLASSIFIED,
        "nota": "; ".join(notes),
    }


def new_exercise_entry(exercise_name: object) -> dict[str, object]:
    """Ejercicio que aparece despues de guardar el catalogo: entra sin_clasificar."""
    return {
        "Exercise Name": str(exercise_name).strip(), "clase": CLASS_UNCLASSIFIED, "contactos_por_rep": 1,
        "por_pierna": False, "confirmado": False, "a_confirmar": True, "nota": "ejercicio nuevo",
    }


def contacts_multiplier(entry: dict[str, object]) -> int:
    """contactos_por_rep x (2 si por_pierna). Sin decidir cuenta x1."""
    per_rep = int(pd.to_numeric(pd.Series([entry.get("contactos_por_rep")]), errors="coerce").fillna(1).iloc[0])
    per_rep = max(1, per_rep)
    return per_rep * (2 if _as_bool(entry.get("por_pierna")) is True else 1)


def _as_bool(value: object) -> bool | None:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"true", "1", "si", "sí", "yes"}:
        return True
    if text in {"false", "0", "no"}:
        return False
    return None


# ── Persistencia ───────────────────────────────────────────────────────────
def _path(store_dir: Path | None) -> Path:
    if store_dir is None:
        from local_store import STORE_DIR

        store_dir = STORE_DIR
    return Path(store_dir) / CATALOG_FILENAME


def load_saved_catalog(store_dir: Path | None = None, *, remote: bool = True) -> pd.DataFrame:
    """Catalogo guardado (local; si no hay local y Supabase esta habilitado, el remoto)."""
    path = _path(store_dir)
    if path.exists():
        return pd.read_csv(path).reindex(columns=CATALOG_COLUMNS)
    if remote:
        try:
            from modules.remote_store import load_remote_dataset_rows

            rows = load_remote_dataset_rows(CATALOG_KEY)
            if not rows.empty:
                frame = rows.drop(columns=["_row_key"], errors="ignore").reindex(columns=CATALOG_COLUMNS)
                path.parent.mkdir(parents=True, exist_ok=True)
                frame.to_csv(path, index=False)
                return frame
        except Exception:
            pass
    return pd.DataFrame(columns=CATALOG_COLUMNS)


def catalog_row_key(exercise_name: object) -> str:
    return _norm(exercise_name)


def save_catalog(
    catalog: pd.DataFrame, *, store_dir: Path | None = None, remote: bool = True, saved_at: object = None
) -> dict[str, object]:
    """Guarda el catalogo completo (local + dataset_rows "plyo_catalog", upsert por ejercicio)."""
    from modules.app_clock import app_now

    stamp = pd.Timestamp(saved_at if saved_at is not None else app_now()).isoformat(timespec="seconds")
    frame = catalog.reindex(columns=CATALOG_COLUMNS).copy()
    frame["contactos_por_rep"] = pd.to_numeric(frame["contactos_por_rep"], errors="coerce").fillna(1).clip(lower=1).astype(int)
    frame["clase"] = frame["clase"].where(frame["clase"].isin(CLASSES), CLASS_UNCLASSIFIED)
    frame["por_pierna"] = frame["por_pierna"].map(_as_bool)
    frame["confirmado"] = frame["confirmado"].map(lambda v: bool(_as_bool(v)))
    frame["a_confirmar"] = frame["por_pierna"].isna() | frame["clase"].eq(CLASS_UNCLASSIFIED)
    frame["Saved_at"] = stamp
    frame = frame.dropna(subset=["Exercise Name"]).drop_duplicates(subset=["Exercise Name"], keep="last")
    path = _path(store_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    saved_remote = 0
    if remote:
        from modules.remote_store import save_remote_dataset_row

        for row in frame.to_dict("records"):
            saved_remote += int(
                save_remote_dataset_row(CATALOG_KEY, catalog_row_key(row["Exercise Name"]), row, event_date=stamp)
                .get("upserted", 0)
            )
    _CACHE.clear()
    return {"rows": len(frame), "remote": saved_remote}


# Cache del catalogo efectivo por (archivo, mtime): prepare_raw_workouts_df
# lo consulta en cada preparacion.
_CACHE: dict[tuple[str, float], pd.DataFrame] = {}


def _saved_catalog_cached(store_dir: Path | None) -> pd.DataFrame:
    path = _path(store_dir)
    stamp = path.stat().st_mtime if path.exists() else -1.0
    key = (str(path), stamp)
    if key not in _CACHE:
        _CACHE.clear()
        _CACHE[key] = load_saved_catalog(store_dir, remote=stamp < 0)
    return _CACHE[key]


def effective_catalog(
    exercises: pd.DataFrame, *, saved: pd.DataFrame | None = None, store_dir: Path | None = None
) -> pd.DataFrame:
    """Catalogo para los ejercicios presentes (Exercise Name + Tags).

    Sin catalogo guardado: pre-llenado. Con catalogo guardado: lo guardado, y
    los ejercicios que no estan entran como sin_clasificar.
    """
    if saved is None:
        try:
            saved = _saved_catalog_cached(store_dir)
        except Exception:
            saved = pd.DataFrame(columns=CATALOG_COLUMNS)
    has_saved = saved is not None and not saved.empty
    saved_by_key = {catalog_row_key(row["Exercise Name"]): row for row in (saved.to_dict("records") if has_saved else [])}
    rows = []
    seen: set[str] = set()
    for name, tags in zip(exercises["Exercise Name"], exercises.get("Tags", pd.Series("", index=exercises.index))):
        key = catalog_row_key(name)
        if not key or key in seen:
            continue
        seen.add(key)
        if key in saved_by_key:
            row = dict(saved_by_key[key])
            row["Exercise Name"] = str(name).strip()
            row["por_pierna"] = _as_bool(row.get("por_pierna"))
            row["confirmado"] = bool(_as_bool(row.get("confirmado")))
            rows.append(row)
        elif has_saved:
            rows.append(new_exercise_entry(name))
        else:
            rows.append(prefill_entry(name, tags))
    frame = pd.DataFrame(rows, columns=CATALOG_COLUMNS)
    if not frame.empty:
        frame["a_confirmar"] = frame["por_pierna"].isna() | frame["clase"].eq(CLASS_UNCLASSIFIED)
    return frame


# ── Aplicacion al Raw Workouts preparado ────────────────────────────────────
PLYO_CATEGORIES = ("plyo_jump",)


def apply_catalog(df: pd.DataFrame, reps: pd.Series, *, catalog: pd.DataFrame | None = None) -> pd.DataFrame:
    """Contactos por clase para las filas plyo_jump; agrega `plyo_class`.

    Las filas con reps imposibles ya vienen excluidas (reps = NaN).
    """
    df["plyo_class"] = pd.Series(pd.NA, index=df.index, dtype=object)
    plyo_rows = df["stimulus_category"].isin(PLYO_CATEGORIES)
    if not plyo_rows.any() or "Exercise Name" not in df.columns:
        return df
    exercises = df.loc[plyo_rows, ["Exercise Name"] + (["Tags"] if "Tags" in df.columns else [])].dropna(subset=["Exercise Name"])
    catalog = effective_catalog(exercises, saved=catalog)
    by_key = {catalog_row_key(row["Exercise Name"]): row for row in catalog.to_dict("records")}
    keys = df.loc[plyo_rows, "Exercise Name"].map(catalog_row_key)
    classes = keys.map(lambda key: by_key.get(key, {}).get("clase", CLASS_UNCLASSIFIED))
    multipliers = keys.map(lambda key: contacts_multiplier(by_key.get(key, {"contactos_por_rep": 1})))
    df.loc[plyo_rows, "plyo_class"] = classes
    valid = plyo_rows & reps.gt(0)
    df.loc[valid, "Contacts"] = (reps.loc[valid] * multipliers.loc[valid]).astype(float)
    # Un "lanzamiento" del catalogo (p. ej. un ejercicio mal tageado como
    # Jump_Plyo) no es contacto de tren inferior: pasa a Throws.
    throws = valid & df["plyo_class"].eq(CLASS_THROW)
    df.loc[throws, "Throws"] = reps.loc[throws].astype(float)
    df.loc[throws, "Contacts"] = np.nan
    return df


def stack_label(category: object, plyo_class: object) -> str | None:
    """Rotulo de la barra apilada de contactos/lanzamientos."""
    category = "" if category is None or category is pd.NA or (isinstance(category, float) and np.isnan(category)) else str(category)
    plyo_class = None if plyo_class is None or plyo_class is pd.NA or (isinstance(plyo_class, float) and np.isnan(plyo_class)) else plyo_class
    if category == "landing_mechanics":
        return LANDING_LABEL
    if category == "lanzamientos_mmss":
        return THROWS_MMSS_LABEL
    if category == "plyo_jump":
        if plyo_class == CLASS_THROW:
            return THROWS_MMSS_LABEL
        return CLASS_LABELS.get(str(plyo_class), CLASS_LABELS[CLASS_UNCLASSIFIED])
    return None


CONTACT_STACK_ORDER = (
    CLASS_LABELS[CLASS_EXTENSIVE], CLASS_LABELS[CLASS_INTENSIVE], CLASS_LABELS[CLASS_BALLISTIC], LANDING_LABEL,
    CLASS_LABELS[CLASS_UNCLASSIFIED],
)


def contacts_by_class(prepared: pd.DataFrame, athlete: str | None = None) -> pd.DataFrame:
    """Contactos (y lanzamientos MMSS) por semana y clase: la misma cuenta en app y PDF."""
    columns = ["week_start", "clase", "valor", "unidad"]
    if prepared is None or prepared.empty or "stimulus_category" not in prepared.columns:
        return pd.DataFrame(columns=columns)
    data = prepared.copy()
    if athlete is not None and "Athlete" in data.columns:
        data = data[data["Athlete"].astype(str).str.strip() == str(athlete).strip()]
    for flag in ("is_invalid", "is_untagged"):
        if flag in data.columns:
            data = data[~data[flag].fillna(False).astype(bool)]
    if data.empty:
        return pd.DataFrame(columns=columns)
    from modules.data_loader import raw_session_date_column

    dates = pd.to_datetime(data[raw_session_date_column(data) or "Date"], errors="coerce").dt.normalize()
    data["week_start"] = dates - pd.to_timedelta(dates.dt.weekday, unit="D")
    data["clase"] = [stack_label(c, p) for c, p in zip(data["stimulus_category"], data.get("plyo_class", pd.Series(pd.NA, index=data.index)))]
    data = data.dropna(subset=["clase", "week_start"])
    contacts = data.get("Contacts", pd.Series(np.nan, index=data.index))
    throws = data.get("Throws", pd.Series(np.nan, index=data.index))
    data["valor"] = np.where(data["clase"].eq(THROWS_MMSS_LABEL), throws, contacts)
    data["unidad"] = np.where(data["clase"].eq(THROWS_MMSS_LABEL), "lanzamientos", "contactos")
    data["valor"] = pd.to_numeric(data["valor"], errors="coerce")
    grouped = data.groupby(["week_start", "clase", "unidad"], as_index=False)["valor"].sum(min_count=1)
    return grouped.dropna(subset=["valor"])[columns].sort_values(["week_start", "clase"]).reset_index(drop=True)


def series_per_exercise(prepared: pd.DataFrame) -> pd.Series:
    """Series por ejercicio (contador de la tabla del catalogo)."""
    if prepared is None or prepared.empty or "Exercise Name" not in prepared.columns:
        return pd.Series(dtype=int)
    rows = prepared[prepared["stimulus_category"].isin(PLYO_CATEGORIES + ("lanzamientos_mmss",))]
    return rows.groupby(rows["Exercise Name"].map(catalog_row_key)).size()


def implausible_reps_rows(prepared: pd.DataFrame) -> pd.DataFrame:
    """Series con reps imposibles (excluidas de contactos/tonelaje/exposiciones)."""
    columns = ["Atleta", "Fecha", "Ejercicio", "Serie", "Reps", "Motivo"]
    if prepared is None or prepared.empty or "reps_implausible" not in prepared.columns:
        return pd.DataFrame(columns=columns)
    rows = prepared[prepared["reps_implausible"].fillna(False).astype(bool)]
    if rows.empty:
        return pd.DataFrame(columns=columns)
    from modules.data_loader import raw_session_date_column

    date_col = raw_session_date_column(rows) or "Date"
    return pd.DataFrame({
        "Atleta": rows.get("Athlete"),
        "Fecha": pd.to_datetime(rows[date_col], errors="coerce").dt.strftime("%d/%m/%Y"),
        "Ejercicio": rows.get("Exercise Name"),
        "Serie": pd.to_numeric(rows.get("Set Number"), errors="coerce").astype("Int64"),
        "Reps": rows.get("Reps_raw", rows.get("Reps")).map(lambda v: f"{float(v):,.0f}".replace(",", ".")),
        "Motivo": IMPLAUSIBLE_REPS_TEXT,
    }).reset_index(drop=True)
