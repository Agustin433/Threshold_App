"""Aplicar una normalizacion de texto a una columna, una sola vez por valor distinto.

Las claves de nombre (`_professional_name_key`, `athlete_match_key`) se
calculaban fila por fila en cada llamada: con Raw Workouts de ~80.000 filas eso
eran cientos de miles de llamadas por recarga para unas pocas decenas de
nombres distintos. Aca la funcion se aplica a cada valor distinto y el
resultado se expande a todas las filas.

Mismo resultado que `series.map(fn)` / `series.apply(fn)`: valores, tipo,
indice y nombre. El camino rapido solo se usa si la columna es 100% texto y sin
nulos: `pd.factorize` agrupa valores que Python considera iguales (1, 1.0,
True; None y NaN) aunque su clave de texto difiera. Con cualquier otra cosa se
llama a `map`/`apply` como antes.
"""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd


def map_text_keys(series: pd.Series, fn: Callable[[object], object], *, method: str = "map") -> pd.Series:
    """Equivale a `getattr(series, method)(fn)` para una funcion pura de un valor de texto."""
    if method not in ("map", "apply"):
        raise ValueError(f"method debe ser 'map' o 'apply', no {method!r}")
    if series.empty or series.isna().any() or pd.api.types.infer_dtype(series, skipna=False) != "string":
        return getattr(series, method)(fn)
    _, uniques = pd.factorize(series)
    result = series.map(dict(zip(uniques, (fn(value) for value in uniques))))
    # El tipo de salida es el que pandas infiere para `map`/`apply` de esta
    # columna: se toma de una sola fila con el camino original.
    expected_dtype = getattr(series.iloc[:1], method)(fn).dtype
    return result if result.dtype == expected_dtype else result.astype(expected_dtype)
