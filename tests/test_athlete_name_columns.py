"""`athlete_name_columns` deja de cada tabla solo lo que lee `collect_athlete_names`.

La firma del cache de nombres (app.known_athlete_names y el banner de perfiles)
se arma con esas columnas: el resultado tiene que ser identico al de las
tablas completas en todos los casos.
"""

import unittest

import numpy as np
import pandas as pd

from local_store import athlete_name_columns, collect_athlete_names


def _frames() -> list[object]:
    return [
        None,
        pd.DataFrame(),
        pd.DataFrame(columns=["Athlete", "Date"]),
        pd.DataFrame({"Date": ["2026-12-01"], "sRPE": [400.0]}),
        pd.DataFrame({"Athlete": ["Ana Pérez", " ana  pérez ", None, np.nan, "", "Bruno Díaz"], "x": range(6)}),
        pd.DataFrame({"Athlete": pd.Series(["Carla", "carla", None], dtype="string[pyarrow]"), "y": [1, 2, 3]}),
        pd.DataFrame({"Athlete": [1, 2.0, True, "Diego"]}),
    ]


class AthleteNameColumnsTests(unittest.TestCase):
    def test_same_names_as_full_frames(self):
        frames = _frames()
        self.assertEqual(collect_athlete_names(*athlete_name_columns(*frames)), collect_athlete_names(*frames))
        for frame in frames:
            with self.subTest(frame=None if frame is None else list(frame.columns)):
                self.assertEqual(
                    collect_athlete_names(*athlete_name_columns(frame)), collect_athlete_names(frame)
                )

    def test_keeps_only_the_athlete_column(self):
        frame = pd.DataFrame({"Athlete": ["Ana"], "Date": ["2026-12-01"], "sRPE": [400.0]})
        (narrow,) = athlete_name_columns(frame)
        self.assertEqual(list(narrow.columns), ["Athlete"])
        self.assertEqual(athlete_name_columns(None, pd.DataFrame({"Date": [1]})), (None, None))

    def test_name_change_changes_the_narrow_frame(self):
        # La firma sigue viendo cualquier cambio de nombre: nunca un acierto viejo.
        import modules.derived_cache as derived_cache

        before = pd.DataFrame({"Athlete": ["Ana", "Bruno"], "sRPE": [1.0, 2.0]})
        after = before.copy()
        after.loc[1, "Athlete"] = "Carla"
        self.assertNotEqual(
            derived_cache._fingerprint(athlete_name_columns(before)),
            derived_cache._fingerprint(athlete_name_columns(after)),
        )


if __name__ == "__main__":
    unittest.main()
