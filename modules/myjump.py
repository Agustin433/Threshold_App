"""MyJump 2 (celular): carga en el momento, calculos, persistencia y fiabilidad (PR T).

Instrumento aparte de la plataforma. Las evaluaciones van a `evaluations`
como No-Plataforma (Source = nonplatform) con Device = "myjump2", asi que
nunca se mezclan con la plataforma en cohortes, z, mapa ni cambios: la
particion por Source ya existe en toda la app.

Persistencia (sin migracion):
- cada TOMA es una fila de `dataset_rows` con dataset_key "myjump_takes" y
  row_key = atleta|fecha|test|toma (upsert: recargar no duplica);
- el resumen por atleta y fecha (valor reportado y mejor toma) va a
  "myjump_summary", y el valor reportado tambien a `evaluations`;
- el TE propio elegido en Datos va a "myjump_te" (igual que quadrant_goals).
Sin Supabase, todo queda en CSV del store local.

Calculos (una sola funcion por cosa):
- altura por tiempo de vuelo: h = g * t^2 / 8 (Bosco et al. 1983);
- RSI DJ = altura (m) / tiempo de contacto (s). Es "RSI (DJ, MyJump)": no se
  compara con el "RSI" de Valkyria ni con el RSI-mod del CMJ;
- valor reportado = promedio de 2 tomas (o de las 2 mas cercanas si hay 3);
  si 2 tomas difieren > 10%, se pide una 3.a.
Fiabilidad propia (Hopkins 2000, Sports Med 30:1; Koo & Li 2016, J Chiropr
Med 15:155): TE = SD(diferencias)/sqrt(2), CV% = TE/media*100, ICC(3,1) con
IC 95%.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from modules.evaluation_sources import SOURCE_NONPLATFORM

DEVICE_MYJUMP = "myjump2"
MYJUMP_LABEL = "MyJump (celular)"
MYJUMP_RSI_LABEL = "RSI (DJ, MyJump)"
GRAVITY = 9.81
DEFAULT_DROP_HEIGHT_CM = 30.0

TEST_CMJ = "CMJ"
TEST_DJ = "DJ"
TESTS = (TEST_CMJ, TEST_DJ)
MAX_TAKES = 3
THIRD_TAKE_DIFF_PCT = 10.0
THIRD_TAKE_TEXT = "Diferencia alta entre tomas: conviene una 3.ª toma"

# Plausibilidad (aviso, no bloquea), en ms.
PLAUSIBLE_RANGES_MS = {
    ("CMJ", "flight"): (250.0, 800.0),
    ("DJ", "flight"): (250.0, 750.0),
    ("DJ", "contact"): (120.0, 500.0),
}

TAKES_KEY = "myjump_takes"
SUMMARY_KEY = "myjump_summary"
TE_KEY = "myjump_te"
TAKE_COLUMNS = [
    "row_key", "Athlete", "Date", "Test", "Take", "Flight_ms", "Contact_ms",
    "Drop_height_cm", "Filmed_by", "Session_id", "Saved_at",
]
SUMMARY_COLUMNS = [
    "row_key", "Athlete", "Date", "Drop_height_cm",
    "CMJ_cm", "CMJ_best_cm", "CMJ_flight_ms", "CMJ_takes", "CMJ_used", "CMJ_diff_pct",
    "DJ_cm", "DJ_best_cm", "DJ_tc_ms", "DJ_best_tc_ms", "DJ_flight_ms", "DJ_RSI", "DJ_best_RSI",
    "DJ_takes", "DJ_used", "DJ_diff_pct", "CMJ_cv_pct", "DJ_cv_pct", "Saved_at",
]
TE_COLUMNS = [
    "row_key", "Variable", "TE", "CV_pct", "ICC", "ICC_low", "ICC_high", "n",
    "Date_1", "Date_2", "Saved_at",
]

# Variables de fiabilidad: (clave, rotulo, unidad, mayor es mejor).
RELIABILITY_VARIABLES = (
    ("CMJ_cm", "CMJ altura", "cm", True),
    ("DJ_cm", "DJ altura", "cm", True),
    ("DJ_tc_ms", "DJ contacto", "ms", False),
    ("DJ_RSI", MYJUMP_RSI_LABEL, "m/s", True),
)
MIN_RELIABILITY_N = 8
DEFAULT_TE_PCT = 3.0
PROVISIONAL_TEXT = "provisorio (sin fiabilidad propia)"


# ── Calculos ────────────────────────────────────────────────────────────────
def _number(value: object) -> float | None:
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    return None if pd.isna(numeric) or float(numeric) <= 0 else float(numeric)


def flight_height_cm(flight_ms: object) -> float | None:
    """h = g * t^2 / 8, t en s, resultado en cm. 500 ms -> 30.66 cm."""
    flight = _number(flight_ms)
    if flight is None:
        return None
    seconds = flight / 1000.0
    return GRAVITY * seconds * seconds / 8.0 * 100.0


def dj_rsi(flight_ms: object, contact_ms: object) -> float | None:
    """RSI (DJ, MyJump) = altura (m) / tiempo de contacto (s)."""
    height = flight_height_cm(flight_ms)
    contact = _number(contact_ms)
    if height is None or contact is None:
        return None
    return (height / 100.0) / (contact / 1000.0)


def plausibility_warnings(test: str, flight_ms: object = None, contact_ms: object = None) -> list[str]:
    """Avisos de valores fuera de rango (no bloquean el guardado)."""
    warnings: list[str] = []
    for kind, value, label in (("flight", flight_ms, "vuelo"), ("contact", contact_ms, "contacto")):
        limits = PLAUSIBLE_RANGES_MS.get((test, kind))
        number = _number(value)
        if limits is None or number is None:
            continue
        low, high = limits
        if number < low or number > high:
            warnings.append(f"{test} {label} {number:.0f} ms fuera de {low:.0f}-{high:.0f} ms: revisá el video.")
    return warnings


def diff_pct(a: float, b: float) -> float:
    """Diferencia entre dos tomas en % de su promedio."""
    mean = (a + b) / 2.0
    return abs(a - b) / mean * 100.0 if mean else float("inf")


@dataclass(frozen=True)
class TakeSummary:
    reported: float | None
    best: float | None
    used: tuple[int, ...]
    diff_pct: float | None
    needs_third: bool
    n_takes: int


def summarize_takes(values: list[float | None], *, higher_is_better: bool = True) -> TakeSummary:
    """Valor reportado (promedio), mejor toma y regla de la 3.a toma.

    - 1 toma: esa.
    - 2 tomas: promedio; si difieren > 10% del promedio, `needs_third`.
    - 3 tomas: promedio de las 2 mas cercanas entre si.
    `used` son los indices (0, 1, 2) de las tomas promediadas.
    """
    takes = [(index, float(value)) for index, value in enumerate(values) if _number(value) is not None]
    if not takes:
        return TakeSummary(None, None, (), None, False, 0)
    numbers = [value for _, value in takes]
    best = max(numbers) if higher_is_better else min(numbers)
    if len(takes) == 1:
        return TakeSummary(numbers[0], best, (takes[0][0],), None, False, 1)
    if len(takes) == 2:
        (i, a), (j, b) = takes
        difference = diff_pct(a, b)
        return TakeSummary((a + b) / 2.0, best, (i, j), difference, difference > THIRD_TAKE_DIFF_PCT, 2)
    pairs = [
        (abs(a - b), (i, j), (a + b) / 2.0, diff_pct(a, b))
        for k, (i, a) in enumerate(takes)
        for (j, b) in takes[k + 1:]
    ]
    _, used, reported, difference = min(pairs, key=lambda item: (item[0], item[1]))
    return TakeSummary(reported, best, used, difference, False, len(takes))


def _mean_of(values: list[float | None], used: tuple[int, ...]) -> float | None:
    picked = [values[index] for index in used if index < len(values) and _number(values[index]) is not None]
    return float(np.mean(picked)) if picked else None


def _cv_pct(values: list[float | None], used: tuple[int, ...]) -> float | None:
    picked = [values[index] for index in used if index < len(values) and _number(values[index]) is not None]
    if len(picked) < 2:
        return None
    mean = float(np.mean(picked))
    return float(np.std(picked, ddof=1)) / mean * 100.0 if mean else None


def summarize_athlete_day(takes: pd.DataFrame) -> dict[str, object]:
    """Resumen de un atleta en una fecha a partir de sus tomas (CMJ y DJ).

    CMJ: altura por toma, regla de la 3.a toma sobre la altura.
    DJ: altura, contacto y RSI por toma; la regla de la 3.a toma usa el RSI y
    las mismas tomas se promedian para altura y contacto.
    """
    summary: dict[str, object] = {}
    for test in TESTS:
        rows = takes[takes["Test"] == test].sort_values("Take") if not takes.empty else takes
        by_take = {int(row.Take): row for row in rows.itertuples(index=False)} if not rows.empty else {}
        ordered = [by_take.get(number) for number in range(1, MAX_TAKES + 1)]
        flights = [_number(row.Flight_ms) if row is not None else None for row in ordered]
        heights = [flight_height_cm(value) for value in flights]
        if test == TEST_CMJ:
            result = summarize_takes(heights)
            summary.update({
                "CMJ_cm": result.reported,
                "CMJ_best_cm": result.best,
                "CMJ_flight_ms": _mean_of(flights, result.used),
                "CMJ_takes": result.n_takes,
                "CMJ_used": ",".join(str(i + 1) for i in result.used),
                "CMJ_diff_pct": result.diff_pct,
                "CMJ_needs_third": result.needs_third,
                "CMJ_cv_pct": _cv_pct(heights, result.used),
            })
        else:
            contacts = [_number(row.Contact_ms) if row is not None else None for row in ordered]
            rsis = [dj_rsi(f, c) for f, c in zip(flights, contacts)]
            result = summarize_takes(rsis)
            contact_summary = summarize_takes(contacts, higher_is_better=False)
            height_summary = summarize_takes(heights)
            drops = [_number(row.Drop_height_cm) for row in ordered if row is not None]
            summary.update({
                "DJ_cm": _mean_of(heights, result.used),
                "DJ_best_cm": height_summary.best,
                "DJ_tc_ms": _mean_of(contacts, result.used),
                "DJ_best_tc_ms": contact_summary.best,
                "DJ_flight_ms": _mean_of(flights, result.used),
                "DJ_RSI": result.reported,
                "DJ_best_RSI": result.best,
                "DJ_takes": result.n_takes,
                "DJ_used": ",".join(str(i + 1) for i in result.used),
                "DJ_diff_pct": result.diff_pct,
                "DJ_needs_third": result.needs_third,
                "DJ_cv_pct": _cv_pct(rsis, result.used),
                "Drop_height_cm": drops[0] if drops else None,
            })
    return summary


# ── Claves y almacenamiento ─────────────────────────────────────────────────
def athlete_key(athlete: object) -> str:
    from modules.load_monitoring import athlete_match_key

    return athlete_match_key(athlete)


def _iso_date(value: object) -> str:
    return pd.Timestamp(value).date().isoformat()


def take_row_key(athlete: object, date: object, test: str, take: int) -> str:
    return f"{athlete_key(athlete)}|{_iso_date(date)}|{test}|{int(take)}"


def summary_row_key(athlete: object, date: object) -> str:
    return f"{athlete_key(athlete)}|{_iso_date(date)}"


def new_session_id() -> str:
    return uuid.uuid4().hex[:12]


def _store_dir(store_dir: Path | None) -> Path:
    if store_dir is not None:
        return Path(store_dir)
    from local_store import STORE_DIR

    return Path(STORE_DIR)


def _local_path(dataset_key: str, store_dir: Path | None) -> Path:
    return _store_dir(store_dir) / f"{dataset_key}.csv"


def _read_local(dataset_key: str, columns: list[str], store_dir: Path | None) -> pd.DataFrame:
    path = _local_path(dataset_key, store_dir)
    if not path.exists():
        return pd.DataFrame(columns=columns)
    return pd.read_csv(path, dtype={"row_key": str}).reindex(columns=columns)


def _write_local(dataset_key: str, frame: pd.DataFrame, columns: list[str], store_dir: Path | None) -> None:
    path = _local_path(dataset_key, store_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.reindex(columns=columns).to_csv(path, index=False)


def _upsert_local(dataset_key: str, row: dict[str, object], columns: list[str], store_dir: Path | None) -> None:
    existing = _read_local(dataset_key, columns, store_dir)
    existing = existing[existing["row_key"].astype(str) != str(row["row_key"])]
    merged = pd.concat([existing, pd.DataFrame([row]).reindex(columns=columns)], ignore_index=True)
    _write_local(dataset_key, merged, columns, store_dir)


def _delete_local(dataset_key: str, row_key: str, columns: list[str], store_dir: Path | None) -> None:
    existing = _read_local(dataset_key, columns, store_dir)
    _write_local(dataset_key, existing[existing["row_key"].astype(str) != str(row_key)], columns, store_dir)


def _load_rows(dataset_key: str, columns: list[str], store_dir: Path | None, remote: bool) -> pd.DataFrame:
    local = _read_local(dataset_key, columns, store_dir)
    frames = [local]
    if remote:
        try:
            from modules.remote_store import load_remote_dataset_rows

            remote_rows = load_remote_dataset_rows(dataset_key)
            if not remote_rows.empty:
                remote_rows = remote_rows.rename(columns={"_row_key": "row_key"}).reindex(columns=columns)
                frames.insert(0, remote_rows)
        except Exception:
            pass
    merged = pd.concat(frames, ignore_index=True, sort=False).reindex(columns=columns)
    if merged.empty:
        return merged
    # Lo local (lo ultimo escrito en esta maquina) gana sobre lo remoto.
    return merged.drop_duplicates(subset=["row_key"], keep="last").reset_index(drop=True)


def load_takes(store_dir: Path | None = None, *, remote: bool = True) -> pd.DataFrame:
    takes = _load_rows(TAKES_KEY, TAKE_COLUMNS, store_dir, remote)
    if takes.empty:
        return takes
    takes["Date"] = pd.to_datetime(takes["Date"], errors="coerce").dt.normalize()
    takes["Take"] = pd.to_numeric(takes["Take"], errors="coerce").astype("Int64")
    for column in ("Flight_ms", "Contact_ms", "Drop_height_cm"):
        takes[column] = pd.to_numeric(takes[column], errors="coerce")
    return takes.dropna(subset=["Athlete", "Date", "Test", "Take"]).reset_index(drop=True)


def load_summaries(store_dir: Path | None = None, *, remote: bool = True) -> pd.DataFrame:
    """Resumen por atleta y fecha, recalculado desde las tomas (fuente de verdad)."""
    return summaries_from_takes(load_takes(store_dir, remote=remote))


def summaries_from_takes(takes: pd.DataFrame) -> pd.DataFrame:
    if takes is None or takes.empty:
        return pd.DataFrame(columns=SUMMARY_COLUMNS)
    rows = []
    for (athlete, date), group in takes.groupby(["Athlete", "Date"], sort=True):
        rows.append({"row_key": summary_row_key(athlete, date), "Athlete": athlete, "Date": date,
                     **summarize_athlete_day(group)})
    return pd.DataFrame(rows)


# ── Guardado: tomas -> resumen -> evaluations ───────────────────────────────
@dataclass
class SaveResult:
    takes_saved: int = 0
    takes_deleted: int = 0
    summary: dict[str, object] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    remote_errors: list[str] = field(default_factory=list)


def save_athlete_takes(
    athlete: str,
    date: object,
    takes: dict[str, list[dict[str, object]]],
    *,
    drop_height_cm: float = DEFAULT_DROP_HEIGHT_CM,
    filmed_by: str = "",
    session_id: str = "",
    store_dir: Path | None = None,
    remote: bool = True,
    saved_at: object = None,
) -> SaveResult:
    """Guarda las tomas de un atleta en una fecha (upsert por atleta+fecha+test+toma).

    `takes` = {"CMJ": [{"Flight_ms": ...}, ...], "DJ": [{"Flight_ms": ..., "Contact_ms": ...}]}.
    Una toma vacia borra la que hubiera en esa posicion (editar baja de 3 a 2
    tomas). Despues recalcula el resumen y escribe el valor reportado en
    evaluations (No-Plataforma, Device = myjump2).
    """
    from modules.app_clock import app_now

    result = SaveResult()
    stamp = pd.Timestamp(saved_at if saved_at is not None else app_now()).isoformat(timespec="seconds")
    for test in TESTS:
        entries = list(takes.get(test) or [])
        for number in range(1, MAX_TAKES + 1):
            entry = entries[number - 1] if number - 1 < len(entries) else {}
            flight = _number(entry.get("Flight_ms"))
            contact = _number(entry.get("Contact_ms")) if test == TEST_DJ else None
            key = take_row_key(athlete, date, test, number)
            if flight is None:
                if _delete_take(key, store_dir=store_dir, remote=remote, errors=result.remote_errors):
                    result.takes_deleted += 1
                continue
            result.warnings += plausibility_warnings(test, flight, contact)
            row = {
                "row_key": key, "Athlete": athlete, "Date": _iso_date(date), "Test": test, "Take": number,
                "Flight_ms": flight, "Contact_ms": contact,
                "Drop_height_cm": float(drop_height_cm) if test == TEST_DJ else None,
                "Filmed_by": filmed_by or None, "Session_id": session_id or None, "Saved_at": stamp,
            }
            _upsert_local(TAKES_KEY, row, TAKE_COLUMNS, store_dir)
            if remote:
                try:
                    from modules.remote_store import save_remote_dataset_row

                    save_remote_dataset_row(TAKES_KEY, key, row, event_date=row["Date"])
                except Exception as exc:  # se informa, la toma queda en local
                    result.remote_errors.append(f"toma {test} {number}: {exc}")
            result.takes_saved += 1
    result.summary = sync_athlete_day(athlete, date, store_dir=store_dir, remote=remote, errors=result.remote_errors)
    return result


def _delete_take(key: str, *, store_dir: Path | None, remote: bool, errors: list[str]) -> bool:
    existing = _read_local(TAKES_KEY, TAKE_COLUMNS, store_dir)
    had_local = bool((existing["row_key"].astype(str) == key).any())
    _delete_local(TAKES_KEY, key, TAKE_COLUMNS, store_dir)
    deleted_remote = 0
    if remote:
        try:
            from modules.remote_store import delete_remote_dataset_row

            deleted_remote = int(delete_remote_dataset_row(TAKES_KEY, key).get("deleted", 0))
        except Exception as exc:
            errors.append(f"borrar {key}: {exc}")
    return had_local or deleted_remote > 0


def delete_athlete_day(
    athlete: str, date: object, *, store_dir: Path | None = None, remote: bool = True
) -> SaveResult:
    """Borra todas las tomas de un atleta en una fecha y limpia su evaluacion MyJump."""
    result = SaveResult()
    for test in TESTS:
        for number in range(1, MAX_TAKES + 1):
            if _delete_take(take_row_key(athlete, date, test, number), store_dir=store_dir, remote=remote,
                            errors=result.remote_errors):
                result.takes_deleted += 1
    result.summary = sync_athlete_day(athlete, date, store_dir=store_dir, remote=remote, errors=result.remote_errors)
    return result


EVALUATION_FIELDS = {
    TEST_CMJ: ("CMJ_cm", "CMJ_flight_ms"),
    TEST_DJ: ("DJ_cm", "DJ_flight_ms", "DJ_tc_ms", "DJ_RSI", "DJ_drop_height_cm"),
}


def evaluation_record(athlete: str, date: object, summary: dict[str, object]) -> dict[str, object]:
    """Fila de evaluations (forma de jump_df) con el valor reportado."""
    record: dict[str, object] = {
        "Athlete": athlete,
        "Date": pd.Timestamp(date).normalize(),
        "Source": SOURCE_NONPLATFORM,
        "Device": DEVICE_MYJUMP,
    }
    if summary.get("CMJ_cm") is not None:
        record.update({"CMJ_cm": round(float(summary["CMJ_cm"]), 2),
                       "CMJ_flight_ms": round(float(summary["CMJ_flight_ms"]), 1)})
    if summary.get("DJ_RSI") is not None:
        record.update({
            "DJ_cm": round(float(summary["DJ_cm"]), 2),
            "DJ_flight_ms": round(float(summary["DJ_flight_ms"]), 1),
            "DJ_tc_ms": round(float(summary["DJ_tc_ms"]), 1),
            "DJ_RSI": round(float(summary["DJ_RSI"]), 3),
            "DJ_drop_height_cm": summary.get("Drop_height_cm"),
        })
    return record


def sync_athlete_day(
    athlete: str, date: object, *, store_dir: Path | None = None, remote: bool = True, errors: list[str] | None = None
) -> dict[str, object]:
    """Recalcula el resumen desde las tomas y lo escribe (myjump_summary + evaluations)."""
    errors = errors if errors is not None else []
    takes = load_takes(store_dir, remote=False)
    day = pd.Timestamp(date).normalize()
    if not takes.empty:
        takes = takes[(takes["Athlete"].map(athlete_key) == athlete_key(athlete)) & (takes["Date"] == day)]
    summary = summarize_athlete_day(takes) if not takes.empty else {}
    key = summary_row_key(athlete, date)
    from modules.app_clock import app_now

    if summary and (summary.get("CMJ_cm") is not None or summary.get("DJ_RSI") is not None):
        row = {"row_key": key, "Athlete": athlete, "Date": _iso_date(date), **summary,
               "Saved_at": pd.Timestamp(app_now()).isoformat(timespec="seconds")}
        _upsert_local(SUMMARY_KEY, row, SUMMARY_COLUMNS, store_dir)
        if remote:
            try:
                from modules.remote_store import save_remote_dataset_row

                save_remote_dataset_row(SUMMARY_KEY, key, {k: row.get(k) for k in SUMMARY_COLUMNS}, event_date=row["Date"])
            except Exception as exc:
                errors.append(f"resumen: {exc}")
    else:
        _delete_local(SUMMARY_KEY, key, SUMMARY_COLUMNS, store_dir)
        if remote:
            try:
                from modules.remote_store import delete_remote_dataset_row

                delete_remote_dataset_row(SUMMARY_KEY, key)
            except Exception as exc:
                errors.append(f"resumen: {exc}")
    _write_evaluation(athlete, date, summary, store_dir=store_dir, remote=remote, errors=errors)
    return summary


def _write_evaluation(
    athlete: str, date: object, summary: dict[str, object], *, store_dir: Path | None, remote: bool, errors: list[str]
) -> None:
    """Valor reportado a evaluations; los tests sin tomas quedan en blanco."""
    record = evaluation_record(athlete, date, summary)
    cleared = [
        column
        for test in TESTS
        for column in EVALUATION_FIELDS[test]
        if column not in record
    ]
    _write_local_evaluation(record, cleared, store_dir)
    if not remote:
        return
    try:
        from modules.remote_store import (
            clear_remote_evaluation_fields,
            save_remote_evaluations,
            supabase_evaluations_enabled,
        )

        if not supabase_evaluations_enabled():
            return
        if any(column in record for test in TESTS for column in EVALUATION_FIELDS[test]):
            save_remote_evaluations(pd.DataFrame([record]))
        if cleared:
            clear_remote_evaluation_fields(athlete, date, SOURCE_NONPLATFORM, cleared)
    except Exception as exc:
        errors.append(f"evaluacion: {exc}")


def _write_local_evaluation(record: dict[str, object], cleared: list[str], store_dir: Path | None) -> None:
    """Upsert de la fila MyJump en el historial local de evaluaciones (Athlete+Date+Source)."""
    from local_store import DATASET_SPECS, _dataset_path, normalize_athlete_name

    path = _dataset_path("jump_df") if store_dir is None else Path(store_dir) / DATASET_SPECS["jump_df"]["filename"]
    path.parent.mkdir(parents=True, exist_ok=True)
    history = pd.read_csv(path) if path.exists() else pd.DataFrame()
    day = pd.Timestamp(record["Date"]).normalize()
    name = normalize_athlete_name(record["Athlete"])
    current = pd.Series(dtype=object)
    if not history.empty and {"Athlete", "Date"}.issubset(history.columns):
        dates = pd.to_datetime(history["Date"], errors="coerce").dt.normalize()
        sources = history["Source"] if "Source" in history.columns else pd.Series("platform", index=history.index)
        mask = (history["Athlete"].map(normalize_athlete_name) == name) & (dates == day) & (
            sources.astype(str) == SOURCE_NONPLATFORM
        )
        if mask.any():
            current = history.loc[mask].iloc[-1]
        history = history.loc[~mask]
    merged = {**{k: v for k, v in current.items() if pd.notna(v)}, **record, "Athlete": name}
    for column in cleared:
        merged.pop(column, None)
    has_values = any(column in merged for test in TESTS for column in EVALUATION_FIELDS[test])
    others = [c for c in merged if c not in {"Athlete", "Date", "Source", "Device"} and c not in
              {col for test in TESTS for col in EVALUATION_FIELDS[test]}]
    if has_values or others:
        merged["Date"] = day.date().isoformat()
        history = pd.concat([history, pd.DataFrame([merged])], ignore_index=True, sort=False)
    history.to_csv(path, index=False)


# ── Fiabilidad propia ───────────────────────────────────────────────────────
def _betacf(a: float, b: float, x: float) -> float:
    """Fraccion continua de la beta incompleta (Numerical Recipes, betacf)."""
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c
        c = c if abs(c) > 1e-300 else 1e-300
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c
        c = c if abs(c) > 1e-300 else 1e-300
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-12:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x))
    if x < (a + 1) / (a + b + 2):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1 - x) / b


def f_cdf(value: float, df1: float, df2: float) -> float:
    if value <= 0:
        return 0.0
    return _betainc(df1 / 2.0, df2 / 2.0, df1 * value / (df1 * value + df2))


def f_ppf(q: float, df1: float, df2: float) -> float:
    """Cuantil de la F de Snedecor por biseccion (sin scipy)."""
    low, high = 0.0, 1.0
    while f_cdf(high, df1, df2) < q:
        high *= 2.0
        if high > 1e8:
            break
    for _ in range(200):
        mid = (low + high) / 2.0
        if f_cdf(mid, df1, df2) < q:
            low = mid
        else:
            high = mid
    return (low + high) / 2.0


@dataclass(frozen=True)
class Reliability:
    variable: str
    n: int
    te: float | None
    cv_pct: float | None
    icc: float | None
    icc_low: float | None
    icc_high: float | None
    mean_1: float | None
    mean_2: float | None


def test_retest(x1: Iterable[float], x2: Iterable[float], variable: str = "") -> Reliability:
    """TE, CV% e ICC(3,1) (consistencia, dos vias mixto, medida simple) con IC 95%.

    TE = SD(x2 - x1) / sqrt(2) (Hopkins 2000). CV% = TE / media general * 100.
    ICC(3,1) = (MSR - MSE) / (MSR + (k - 1) MSE), k = 2 (Shrout & Fleiss 1979;
    Koo & Li 2016). IC 95% por la F (McGraw & Wong 1996).
    """
    a = np.asarray(list(x1), dtype=float)
    b = np.asarray(list(x2), dtype=float)
    mask = ~(np.isnan(a) | np.isnan(b))
    a, b = a[mask], b[mask]
    n = int(len(a))
    if n < 2:
        return Reliability(variable, n, None, None, None, None, None, None, None)
    diffs = b - a
    te = float(np.std(diffs, ddof=1) / math.sqrt(2))
    grand = float(np.mean(np.r_[a, b]))
    cv = te / grand * 100.0 if grand else None
    k = 2
    data = np.c_[a, b]
    row_means = data.mean(axis=1)
    col_means = data.mean(axis=0)
    ss_rows = k * float(np.sum((row_means - grand) ** 2))
    ss_cols = n * float(np.sum((col_means - grand) ** 2))
    ss_total = float(np.sum((data - grand) ** 2))
    ss_error = ss_total - ss_rows - ss_cols
    df_rows, df_error = n - 1, (n - 1) * (k - 1)
    msr = ss_rows / df_rows
    mse = ss_error / df_error if df_error else float("nan")
    icc = low = high = None
    if mse and mse > 0:
        icc = (msr - mse) / (msr + (k - 1) * mse)
        f_value = msr / mse
        f_low = f_value / f_ppf(0.975, df_rows, df_error)
        f_high = f_value * f_ppf(0.975, df_error, df_rows)
        low = (f_low - 1) / (f_low + k - 1)
        high = (f_high - 1) / (f_high + k - 1)
    return Reliability(variable, n, te, cv, icc, low, high, float(np.mean(a)), float(np.mean(b)))


def reliability_table(summaries: pd.DataFrame, date_1: object, date_2: object) -> tuple[pd.DataFrame, list[str]]:
    """Empareja atletas con las dos fechas y calcula la fiabilidad por variable."""
    columns = ["Variable", "Unidad", "n", "TE", "CV %", "ICC(3,1)", "IC 95%"]
    if summaries is None or summaries.empty:
        return pd.DataFrame(columns=columns), []
    frame = summaries.copy()
    for variable, *_ in RELIABILITY_VARIABLES:
        if variable not in frame.columns:
            frame[variable] = np.nan
    frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce").dt.normalize()
    first = frame[frame["Date"] == pd.Timestamp(date_1).normalize()].copy()
    second = frame[frame["Date"] == pd.Timestamp(date_2).normalize()].copy()
    for part in (first, second):
        part["_key"] = part["Athlete"].map(athlete_key)
    paired = first.merge(second, on="_key", suffixes=("_1", "_2"))
    athletes = sorted(paired["Athlete_1"].astype(str).tolist()) if not paired.empty else []
    rows = []
    for variable, label, unit, _ in RELIABILITY_VARIABLES:
        if paired.empty:
            result = Reliability(variable, 0, None, None, None, None, None, None, None)
        else:
            result = test_retest(
                pd.to_numeric(paired[f"{variable}_1"], errors="coerce"),
                pd.to_numeric(paired[f"{variable}_2"], errors="coerce"),
                variable,
            )
        digits = 3 if variable == "DJ_RSI" else 1 if unit == "ms" else 2
        rows.append({
            "Variable": label, "Unidad": unit, "n": result.n,
            "TE": None if result.te is None else round(result.te, digits),
            "CV %": None if result.cv_pct is None else round(result.cv_pct, 1),
            "ICC(3,1)": None if result.icc is None else round(result.icc, 2),
            "IC 95%": "-" if result.icc_low is None else f"{result.icc_low:.2f} – {result.icc_high:.2f}",
            "_variable": variable, "_result": result,
        })
    return pd.DataFrame(rows), athletes


def session_cv_table(summaries: pd.DataFrame) -> pd.DataFrame:
    """CV intra-sesion (entre las tomas promediadas) por fecha: control de calidad del dia."""
    columns = ["Fecha", "Atletas", "CV CMJ altura %", "CV RSI DJ %"]
    if summaries is None or summaries.empty:
        return pd.DataFrame(columns=columns)
    frame = summaries.copy()
    frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce").dt.normalize()
    rows = []
    for date, group in frame.groupby("Date", sort=False):
        cmj = pd.to_numeric(group.get("CMJ_cv_pct"), errors="coerce")
        dj = pd.to_numeric(group.get("DJ_cv_pct"), errors="coerce")
        rows.append({
            "Fecha": pd.Timestamp(date).strftime("%d/%m/%Y"),
            "Atletas": int(group["Athlete"].nunique()),
            "CV CMJ altura %": round(float(cmj.mean()), 1) if cmj.notna().any() else None,
            "CV RSI DJ %": round(float(dj.mean()), 1) if dj.notna().any() else None,
            "_date": date,
        })
    return pd.DataFrame(rows).sort_values("_date", ascending=False).drop(columns="_date").reset_index(drop=True)


# ── TE propio guardado y umbral de cambio ───────────────────────────────────
def save_te(
    result: Reliability, *, date_1: object, date_2: object, store_dir: Path | None = None,
    remote: bool = True, saved_at: object = None,
) -> dict[str, object]:
    """Guarda el TE propio de una variable (historial: nunca pisa los anteriores)."""
    from modules.app_clock import app_now

    stamp = pd.Timestamp(saved_at if saved_at is not None else app_now()).isoformat(timespec="seconds")
    row = {
        "row_key": f"{result.variable}|{stamp}", "Variable": result.variable, "TE": result.te,
        "CV_pct": result.cv_pct, "ICC": result.icc, "ICC_low": result.icc_low, "ICC_high": result.icc_high,
        "n": result.n, "Date_1": _iso_date(date_1), "Date_2": _iso_date(date_2), "Saved_at": stamp,
    }
    _upsert_local(TE_KEY, row, TE_COLUMNS, store_dir)
    remote_result: dict[str, object] = {"enabled": False}
    if remote:
        from modules.remote_store import save_remote_dataset_row

        remote_result = save_remote_dataset_row(TE_KEY, row["row_key"], row, event_date=stamp)
    return {"row": row, "remote": remote_result}


def current_te(variable: str, store_dir: Path | None = None, *, remote: bool = True) -> dict[str, object] | None:
    history = _load_rows(TE_KEY, TE_COLUMNS, store_dir, remote)
    if history.empty:
        return None
    rows = history[history["Variable"] == variable].sort_values("Saved_at")
    return None if rows.empty else rows.iloc[-1].to_dict()


@dataclass(frozen=True)
class MyJumpThreshold:
    threshold_abs: float
    label: str
    provisional: bool


def myjump_change_threshold(
    variable: str, previous_value: object, history_values: Iterable[object], te_record: dict[str, object] | None,
) -> MyJumpThreshold | None:
    """Umbral de cambio con MyJump = max(TE propio, SWC).

    Sin TE guardado, o con n < 8: TE de 3% del valor anterior y el cambio se
    marca "provisorio (sin fiabilidad propia)". SWC = 0.2 * SD de la serie
    propia con >= 3 tomas (Hopkins), si no, no participa.
    """
    previous = _number(previous_value)
    if previous is None:
        return None
    values = [v for v in (_number(x) for x in history_values) if v is not None]
    te_value = _number((te_record or {}).get("TE"))
    te_n = int(pd.to_numeric(pd.Series([(te_record or {}).get("n")]), errors="coerce").fillna(0).iloc[0])
    provisional = te_value is None or te_n < MIN_RELIABILITY_N
    if provisional:
        te_abs, te_label = previous * DEFAULT_TE_PCT / 100.0, f"TE {DEFAULT_TE_PCT:g}% · {PROVISIONAL_TEXT}"
    else:
        te_abs, te_label = te_value, f"TE propio MyJump (n={te_n})"
    candidates = [(te_abs, te_label)]
    if len(values) >= 3:
        candidates.append((0.2 * float(np.std(values, ddof=1)), "SWC 0.2·SD"))
    best = max(candidates, key=lambda item: item[0])
    label = best[1] if not provisional or best[1].startswith("TE") else f"{best[1]} · {PROVISIONAL_TEXT}"
    return MyJumpThreshold(best[0], label, provisional)


def athlete_history(summaries: pd.DataFrame, athlete: str) -> pd.DataFrame:
    """Historial MyJump de un atleta (una fila por fecha), mas reciente al final."""
    if summaries is None or summaries.empty:
        return pd.DataFrame(columns=SUMMARY_COLUMNS)
    rows = summaries[summaries["Athlete"].map(athlete_key) == athlete_key(athlete)].copy()
    rows["Date"] = pd.to_datetime(rows["Date"], errors="coerce")
    return rows.sort_values("Date").reset_index(drop=True)


def history_with_changes(
    summaries: pd.DataFrame, athlete: str, store_dir: Path | None = None, *, remote: bool = True,
) -> pd.DataFrame:
    """Historial con el cambio vs la toma anterior y su umbral (provisorio o no)."""
    history = athlete_history(summaries, athlete)
    columns = ["Fecha", "CMJ altura (cm)", MYJUMP_RSI_LABEL, "DJ contacto (ms)", "Cambio CMJ", "Cambio RSI"]
    if history.empty:
        return pd.DataFrame(columns=columns)
    te_records = {variable: current_te(variable, store_dir, remote=remote) for variable in ("CMJ_cm", "DJ_RSI")}
    rows = []
    for index, row in history.iterrows():
        entry = {
            "Fecha": row["Date"].strftime("%d/%m/%Y"),
            "CMJ altura (cm)": _round(row.get("CMJ_cm"), 1),
            MYJUMP_RSI_LABEL: _round(row.get("DJ_RSI"), 2),
            "DJ contacto (ms)": _round(row.get("DJ_tc_ms"), 0),
        }
        for variable, column, digits in (("CMJ_cm", "Cambio CMJ", 1), ("DJ_RSI", "Cambio RSI", 2)):
            entry[column] = change_text(history.loc[:index, variable].tolist(), te_records[variable], digits)
        rows.append(entry)
    return pd.DataFrame(rows, columns=columns)


def _round(value: object, digits: int) -> float | None:
    number = _number(value)
    return None if number is None else round(number, digits)


def change_text(values: list[object], te_record: dict[str, object] | None, digits: int) -> str:
    """'+1.2 (supera umbral 0.9 · TE ...)' o '-' sin toma anterior."""
    clean = [v for v in (_number(x) for x in values) if v is not None]
    if len(clean) < 2:
        return "-"
    previous, current = clean[-2], clean[-1]
    threshold = myjump_change_threshold("", previous, clean[:-1], te_record)
    delta = current - previous
    verdict = "cambio real" if threshold and abs(delta) > threshold.threshold_abs else "dentro del error"
    return f"{delta:+.{digits}f} ({verdict}; umbral {threshold.threshold_abs:.{digits}f}, {threshold.label})"
