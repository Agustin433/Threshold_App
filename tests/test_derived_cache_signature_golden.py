"""Firma del cache derivado fija (fase 0, PR 1).

El PR del cache (docs/fase0-plan.md, seccion 3.1) separa almacenamiento y
proveedores sin tocar la firma. Este test fija `build_signature` para entradas
conocidas: si la firma cambia, cambia que llamadas comparten resultado, y eso
puede servir un resultado viejo sin que ningun otro test lo note.

La version del store y el dia de la app se fijan con patch: lo que se prueba
es la firma del contenido, no el disco ni el reloj.
"""
from __future__ import annotations

import unittest
from unittest import mock

import numpy as np
import pandas as pd

from modules import derived_cache

STORE_VERSION = ("/store", ("rpe_history.csv", 1700000000000000000, 1234))
APP_DAY = "2026-11-30 00:00:00"


def _frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Athlete": ["Ana Lopez", "Bruno Garcia", "Carla Perez"],
            "Date": pd.to_datetime(["2026-11-02", "2026-11-03", "2026-11-04"]),
            "RPE": np.array([6, 7, 8], dtype="int64"),
            "Duration_min": np.array([60.0, 75.5, 45.0]),
            "sRPE": pd.array([360.0, None, 360.0], dtype="Float64"),
            "Es_RTP": [False, True, False],
        }
    )


CASES = {
    "frame": lambda: (("frame_fn", (_frame(),), {})),
    "frame_kwargs": lambda: (("frame_fn", (_frame(),), {"athlete": "Ana Lopez", "weeks": 6})),
    "nested": lambda: (
        "nested_fn",
        ({"rpe_df": _frame(), "acwr_dict": {"Ana Lopez": _frame().iloc[:1]}, "athletes": ["Ana Lopez", "Bruno Garcia"]},),
        {"reference": pd.Timestamp("2026-11-30"), "flags": {"b", "a"}},
    ),
    "scalars": lambda: ("scalar_fn", (1, 2.5, "x", None, True, np.int64(3), np.float64(0.1)), {}),
    "series": lambda: ("series_fn", (pd.Series([1.0, np.nan, 3.0], name="v"),), {}),
}

# Calculados sobre main (1a69577). No actualizar para que pase un cambio: si
# la firma tiene que cambiar, es una decision explicita y va en su propio PR.
GOLDEN = {
    "frame": "0f4304ee43dfc0c1342485c6bdf8a3c832ee4d14",
    "frame_kwargs": "3bf1ab2c2e8abc3a2d578271eb9d0706b35cee2a",
    "nested": "2accce94df8881766d983baf3120e6eeb91fd53f",
    "scalars": "ac016c12e1b93c857742919c000740635531971c",
    "series": "9a96ae45690dcd16665c53975c156db0e81909ff",
}


def _signature(name: str, args: tuple, kwargs: dict) -> str:
    with mock.patch.object(derived_cache, "_store_version", lambda: STORE_VERSION), \
            mock.patch.object(derived_cache, "_app_day", lambda: APP_DAY):
        return derived_cache.build_signature(name, args, kwargs)


class DerivedCacheSignatureGoldenTest(unittest.TestCase):
    def test_golden_signatures(self):
        for case, build in CASES.items():
            with self.subTest(case=case):
                self.assertEqual(_signature(*build()), GOLDEN[case])

    def test_same_content_new_object_same_signature(self):
        self.assertEqual(_signature("f", (_frame(),), {}), _signature("f", (_frame().copy(),), {}))

    def test_content_changes_change_signature(self):
        base = _signature("f", (_frame(),), {})
        changed_cell = _frame()
        changed_cell.loc[1, "RPE"] = 9
        renamed = _frame().rename(columns={"RPE": "rpe"})
        retyped = _frame().astype({"RPE": "float64"})
        reordered = _frame().iloc[::-1]
        for label, frame in (("celda", changed_cell), ("columna", renamed), ("dtype", retyped), ("orden", reordered)):
            with self.subTest(change=label):
                self.assertNotEqual(_signature("f", (frame,), {}), base)

    def test_store_version_and_day_enter_the_signature(self):
        args = ((_frame(),), {})
        base = _signature("f", *args)
        with mock.patch.object(derived_cache, "_store_version", lambda: ("/store", ("rpe_history.csv", 1, 1))), \
                mock.patch.object(derived_cache, "_app_day", lambda: APP_DAY):
            self.assertNotEqual(derived_cache.build_signature("f", *args), base)
        with mock.patch.object(derived_cache, "_store_version", lambda: STORE_VERSION), \
                mock.patch.object(derived_cache, "_app_day", lambda: "2026-12-01 00:00:00"):
            self.assertNotEqual(derived_cache.build_signature("f", *args), base)

    def test_opaque_object_is_unsignable(self):
        with self.assertRaises(derived_cache._Unsignable):
            _signature("f", (object(),), {})


if __name__ == "__main__":
    unittest.main()
