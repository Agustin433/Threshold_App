"""Lista de ejercicios "a confirmar" y "sin_clasificar" del pre-llenado del catalogo pliometrico.

Uso:
    python scripts/plyo_catalog_report.py ruta/al/raw_workouts_export.csv [salida.csv]

Lee el export de Raw Workouts de TeamBuildr (el mismo archivo que se carga en
la app), aplica el pre-llenado (modules.plyo_catalog.prefill_entry) y lista,
con la cantidad de series de cada uno, los ejercicios que quedaron sin clase
o con "por pierna" sin decidir. Tambien lista las series con reps imposibles.
No escribe nada en el store ni en Supabase.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import pandas as pd  # noqa: E402

from modules import plyo_catalog as pc  # noqa: E402
from modules.data_loader import parse_raw_workouts, prepare_raw_workouts_df  # noqa: E402


class _Upload:
    def __init__(self, path: Path):
        self._path = path
        self.name = path.name

    def read(self, *args):
        return self._path.read_bytes()

    def seek(self, *args):
        return 0

    def getvalue(self):
        return self._path.read_bytes()


def contacts_table(prepared: pd.DataFrame) -> pd.DataFrame:
    """Total de contactos (y lanzamientos MMSS) por clase en todo el export."""
    weekly = pc.contacts_by_class(prepared)
    if weekly.empty:
        return pd.DataFrame(columns=["clase", "unidad", "total"])
    table = weekly.groupby(["clase", "unidad"], as_index=False)["valor"].sum().rename(columns={"valor": "total"})
    order = {label: i for i, label in enumerate(pc.CONTACT_STACK_ORDER + (pc.THROWS_MMSS_LABEL,))}
    table["total"] = table["total"].round().astype(int)
    return table.sort_values("clase", key=lambda s: s.map(order)).reset_index(drop=True)


def build_report(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    prepared = prepare_raw_workouts_df(raw, plyo_catalog=pd.DataFrame())
    # Lanzamientos_mmss por categoria no suman contactos: no se listan.
    rows = prepared[prepared["stimulus_category"].isin(pc.PLYO_CATEGORIES)]
    tags = rows.groupby("Exercise Name")["Tags"].agg(lambda s: "|".join(sorted({str(v) for v in s.dropna()})))
    series = rows.groupby("Exercise Name").size()
    catalog = pd.DataFrame([pc.prefill_entry(name, tags.get(name, "")) for name in series.index])
    catalog["Tags"] = catalog["Exercise Name"].map(tags)
    catalog["Series"] = catalog["Exercise Name"].map(series).astype(int)
    catalog["Estado"] = [
        "sin_clasificar" if clase == pc.CLASS_UNCLASSIFIED
        else "a confirmar (por pierna)" if por_pierna is None else "a confirmar"
        for clase, por_pierna in zip(catalog["clase"], catalog["por_pierna"])
    ]
    pending = catalog[catalog["a_confirmar"]].sort_values(["Estado", "Series"], ascending=[True, False])
    columns = ["Estado", "Exercise Name", "Tags", "Series", "clase", "contactos_por_rep", "por_pierna", "nota"]
    return pending[columns].reset_index(drop=True), pc.implausible_reps_rows(prepared)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    source = Path(sys.argv[1])
    raw = parse_raw_workouts(_Upload(source))
    pending, implausible = build_report(raw)
    table = contacts_table(prepare_raw_workouts_df(raw, plyo_catalog=pd.DataFrame()))
    with pd.option_context("display.max_rows", None, "display.width", 200, "display.max_colwidth", 60):
        print("Contactos por clase (pre-llenado):\n")
        print(table.to_string(index=False))
        print()
        print(f"Ejercicios a revisar: {len(pending)} ({int(pending['Series'].sum())} series)\n")
        print(pending.to_string(index=False))
        print(f"\nSeries con reps imposibles: {len(implausible)}\n")
        if not implausible.empty:
            print(implausible.to_string(index=False))
    if len(sys.argv) > 2:
        pending.to_csv(sys.argv[2], index=False)
        print(f"\nGuardado en {sys.argv[2]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
