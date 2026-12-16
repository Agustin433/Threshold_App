"""`map_text_keys` debe dar exactamente lo mismo que `Series.map` / `Series.apply`."""

import unittest

import numpy as np
import pandas as pd
from pandas.testing import assert_series_equal

from modules.load_monitoring import athlete_match_key
from modules.report_generator import _professional_athlete_mask, _professional_name_key
from modules.text_keys import map_text_keys

NAMES = ["Ana Pérez", "ana  perez", "ANA PEREZ ", "José Núñez", "Jose Nunez", "Lucía", "", "  "]


def _cases() -> dict[str, pd.Series]:
    names = NAMES * 3
    index = pd.Index([f"r{i}" for i in range(len(names))])
    return {
        "object": pd.Series(names, index=index, dtype=object, name="Athlete"),
        "str": pd.Series(names, index=index, dtype="str", name="Athlete"),
        "string_pyarrow": pd.Series(names, index=index, dtype="string[pyarrow]", name="Athlete"),
        "vacia": pd.Series([], dtype=object, name="Athlete"),
        "con_nulos": pd.Series(["Ana", None, np.nan, "Ana"], dtype=object),
        "mixta": pd.Series(["1", 1, 1.0, True, "Ana"], dtype=object),
        "numerica": pd.Series([1, 2, 1]),
    }


class MapTextKeysTests(unittest.TestCase):
    def test_igual_a_map_y_apply(self):
        for fn in (athlete_match_key, _professional_name_key):
            for method in ("map", "apply"):
                for label, series in _cases().items():
                    with self.subTest(fn=fn.__name__, method=method, caso=label):
                        expected = getattr(series, method)(fn)
                        assert_series_equal(map_text_keys(series, fn, method=method), expected)

    def test_llama_una_vez_por_valor_distinto(self):
        calls: list[object] = []

        def key(value: object) -> str:
            calls.append(value)
            return athlete_match_key(value)

        series = pd.Series(["Ana", "Beto", "Ana"] * 1000, dtype=object)
        map_text_keys(series, key)
        # Una llamada por nombre distinto + una de la fila usada para el tipo.
        self.assertEqual(len(calls), 3)

    def test_mascara_de_atleta_sin_cambios(self):
        series = _cases()["object"]
        expected = series.apply(_professional_name_key).eq(_professional_name_key("Ana Perez"))
        assert_series_equal(_professional_athlete_mask(series, "Ana Perez"), expected)

    def test_metodo_invalido(self):
        with self.assertRaises(ValueError):
            map_text_keys(pd.Series(["a"]), str, method="agg")


if __name__ == "__main__":
    unittest.main()
