"""Escenarios de cobertura de RPE 50% y 100% para la huella de salida (fase 0, PR 1).

Uso (desde la raiz del repo):
    python scripts/fingerprint_scenarios.py <carpeta> "<fecha-hora>" [--checkout <repo>] [--only 100|50]

1. Siembra un store sintetico con `seed_store` (scripts/benchmark_views.py) con
   el reloj congelado en <fecha-hora>, en <carpeta>/seed/store.
2. Reemplaza el sRPE por uno derivado de las sesiones de Raw Workouts (fecha de
   sesion = la completada, la misma que usa modules/rpe_coverage.py):
   * 100%: un sRPE por cada dia con series de cada atleta;
   * 50%: el mismo sRPE, sin uno de cada dos dias de sesion de cada atleta.
   Valores deterministicos (semilla fija). La cobertura lograda se mide con
   modules.rpe_coverage.coverage_by_athlete y queda en <carpeta>/scenarios.json.
3. Para cada escenario copia el store a una carpeta nueva (la app escribe en
   el store) y corre scripts/output_fingerprint.py con THRESHOLD_STORE_DIR
   apuntando a la copia, desde <repo> (por defecto, este checkout). Salida:
   <carpeta>/fingerprint_<escenario>.json.

Para comparar main con una rama: correr el script de la rama dos veces con la
misma <fecha-hora>, una con `--checkout <worktree de main>` y otra sin; las
dos huellas usan el mismo store sembrado si se reusa <carpeta>/seed (la
siembra se salta si ya existe). Comparar en el mismo entorno (mismo Chromium):
la entrada "kaleido" de cada huella tiene que coincidir.

Solo datos sinteticos. Nunca usar datos de atletas reales.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

APP_ROOT = Path(__file__).resolve().parent.parent
FINGERPRINT_SCRIPT = APP_ROOT / "scripts" / "output_fingerprint.py"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

# Store chico pero completo: alcanza para todas las vistas y el PDF, y la
# huella corre en minutos (el tamano real es del benchmark, no de la huella).
SEED_KWARGS = {
    "n_athletes": 6,
    "days_back": 150,
    "raw_rows": None,
    "maxes_rows": 120,
    "flight_times": True,
    "teambuildr_lift_names": True,
}
SCENARIOS = {"100": 1, "50": 2}  # escenario -> se queda 1 de cada N dias de sesion
RPE_SEED = 2026


def _seed(seed_dir: Path, now: str) -> Path:
    store = seed_dir / "store"
    if store.exists():
        return store
    store.mkdir(parents=True)
    os.environ["THRESHOLD_STORE_DIR"] = str(store)
    sys.path.insert(0, str(APP_ROOT / "scripts"))
    import benchmark_views  # noqa: E402

    from modules.app_clock import frozen_app_now  # noqa: E402

    with frozen_app_now(now):
        benchmark_views.seed_store(store, **SEED_KWARGS)
    return store


def _session_days(store: Path) -> pd.DataFrame:
    from modules.data_loader import RAW_SESSION_DATE_COL

    raw = pd.read_csv(store / "raw_workouts_history.csv", usecols=["Athlete", RAW_SESSION_DATE_COL])
    raw["Date"] = pd.to_datetime(raw[RAW_SESSION_DATE_COL], errors="coerce").dt.normalize()
    days = raw.dropna(subset=["Date"]).drop_duplicates(["Athlete", "Date"])
    return days.sort_values(["Athlete", "Date"])[["Athlete", "Date"]].reset_index(drop=True)


def _rpe_frame(days: pd.DataFrame, keep_every: int) -> pd.DataFrame:
    rng = np.random.default_rng(RPE_SEED)
    rpe = rng.integers(4, 9, size=len(days))
    duration = rng.integers(45, 90, size=len(days))
    frame = days.assign(RPE=rpe, Duration_min=duration, sRPE=(rpe * duration).astype(float))
    position = frame.groupby("Athlete").cumcount()
    frame = frame[position % keep_every == 0]
    frame = frame.assign(Date=frame["Date"].dt.strftime("%Y-%m-%d"))
    return frame[["Athlete", "Date", "RPE", "Duration_min", "sRPE"]].reset_index(drop=True)


def _coverage(store: Path, rpe: pd.DataFrame, now: str) -> dict[str, object]:
    from modules.data_loader import RAW_SESSION_DATE_COL
    from modules.rpe_coverage import coverage_by_athlete

    raw = pd.read_csv(store / "raw_workouts_history.csv")
    raw[RAW_SESSION_DATE_COL] = pd.to_datetime(raw[RAW_SESSION_DATE_COL], errors="coerce")
    reference = pd.Timestamp(now).normalize()
    by_athlete = coverage_by_athlete(raw, rpe, reference)
    ratios = {key: (cov.logged / cov.sessions if cov.sessions else None) for key, cov in by_athlete.items()}
    values = [v for v in ratios.values() if v is not None]
    return {
        "reference_date": str(reference.date()),
        "window_days": 28,
        "per_athlete": {k: (None if v is None else round(v, 4)) for k, v in sorted(ratios.items())},
        "min": round(min(values), 4) if values else None,
        "max": round(max(values), 4) if values else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("now")
    parser.add_argument("--checkout", type=Path, default=APP_ROOT, help="repo sobre el que corre la huella")
    parser.add_argument("--only", choices=sorted(SCENARIOS), default=None)
    parser.add_argument("--tag", default="", help="sufijo de los archivos de salida (p. ej. main, rama)")
    args = parser.parse_args()

    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    seed_store_dir = _seed(out / "seed", args.now)
    days = _session_days(seed_store_dir)

    meta: dict[str, object] = {"now": args.now, "seed": SEED_KWARGS, "rpe_seed": RPE_SEED, "scenarios": {}}
    for name, keep_every in SCENARIOS.items():
        if args.only and name != args.only:
            continue
        scenario_store = out / f"scenario_{name}" / "store"
        if not scenario_store.exists():
            shutil.copytree(seed_store_dir, scenario_store)
            rpe = _rpe_frame(days, keep_every)
            rpe.to_csv(scenario_store / "rpe_history.csv", index=False)
        rpe = pd.read_csv(scenario_store / "rpe_history.csv")
        meta["scenarios"][name] = {"rpe_rows": int(len(rpe)), "coverage": _coverage(scenario_store, rpe, args.now)}

        with tempfile.TemporaryDirectory() as tmp:
            run_store = Path(tmp) / "store"
            shutil.copytree(scenario_store, run_store)
            suffix = f"_{args.tag}" if args.tag else ""
            target = out / f"fingerprint_{name}{suffix}.json"
            env = dict(os.environ, THRESHOLD_STORE_DIR=str(run_store))
            subprocess.run(
                [sys.executable, str(FINGERPRINT_SCRIPT), args.now, str(target)],
                cwd=args.checkout.resolve(),
                env=env,
                check=True,
            )
            print(f"escenario {name}%: {target}", flush=True)

    (out / "scenarios.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
