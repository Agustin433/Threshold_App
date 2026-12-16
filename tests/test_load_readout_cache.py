"""El cache de `athlete_load_readout` (app._load_readout_for) nunca devuelve una lectura vieja.

La lectura de carga (la misma que el PDF profe) se memoiza con
`derived_cache.cached_call`: la firma incluye las tablas que lee, el atleta y
el dia de la app. Estos tests usan un store sintetico y fijan el contrato:

* rerun sin cambios -> se reutiliza (no se recalcula);
* una sesion nueva del atleta -> se recalcula y se ve el valor nuevo;
* otro dia de app_today() -> se recalcula y se ve el valor de ese dia.

En los dos casos lo que muestra la app es exactamente lo que da
`athlete_load_readout` sin cache con los mismos datos y el mismo dia.
"""

from __future__ import annotations

import importlib
import os
import shutil
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

import modules.derived_cache as derived_cache
import modules.report_generator as report_generator
from modules.app_clock import frozen_app_now
from modules.data_loader import raw_session_date_column
from scripts.benchmark_views import seed_store

APP_PY = Path(__file__).resolve().parent.parent / "app.py"
TMP_ROOT = Path(__file__).resolve().parent / ".tmp_load_readout_cache"
THURSDAY = "2026-12-10 12:00"
FRIDAY = "2026-12-11 12:00"
SNAPSHOT_KEYS = (
    "rpe_df", "wellness_df", "completion_df", "rep_load_df", "raw_df", "prepared_raw_df",
    "session_notes_df", "maxes_df", "jump_df", "athlete_profile_df",
)


def _team_load_row(at: AppTest, athlete: str) -> dict[str, object]:
    """Fila del atleta en Equipo > Carga del grupo (todas sus columnas salen del readout)."""
    for element in at.dataframe:
        frame = element.value.data if hasattr(element.value, "data") else element.value
        if "ACWR EWMA (contexto)" in frame.columns:
            return frame[frame["Atleta"] == athlete].iloc[0].to_dict()
    raise AssertionError("No aparecio la tabla de Carga del grupo")


def _fresh_readout(at: AppTest, athlete: str) -> dict[str, object]:
    """`athlete_load_readout` sin cache, con el mismo snapshot que arma la app."""
    state = {key: at.session_state[key] for key in SNAPSHOT_KEYS if key in at.session_state}
    state["acwr_dict"] = at.session_state["acwr_dict"] or {}
    state["mono_dict"] = at.session_state["mono_dict"] or {}
    state["weekly_summaries"] = at.session_state["weekly_summaries"] or {}
    return report_generator.athlete_load_readout(state, athlete)


class LoadReadoutCacheTest(unittest.TestCase):
    def setUp(self):
        self.original = os.environ.get("THRESHOLD_STORE_DIR")
        self.tmp = TMP_ROOT / uuid.uuid4().hex[:8]
        self.store = self.tmp / "store"
        self.store.mkdir(parents=True)
        os.environ["THRESHOLD_STORE_DIR"] = str(self.store)
        import local_store

        self.local_store = importlib.reload(local_store)
        with frozen_app_now(THURSDAY):
            seed_store(self.store, n_athletes=3, days_back=70, raw_rows=None, maxes_rows=50)

        # Cuenta los calculos reales (los aciertos de cache no llegan aca).
        self.computed: list[str] = []
        original = report_generator.athlete_load_readout

        def counting(state, athlete):
            self.computed.append(athlete)
            return original(state, athlete)

        patcher = patch.object(report_generator, "athlete_load_readout", counting)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        if self.original is None:
            os.environ.pop("THRESHOLD_STORE_DIR", None)
        else:
            os.environ["THRESHOLD_STORE_DIR"] = self.original
        import local_store

        importlib.reload(local_store)
        shutil.rmtree(self.tmp, ignore_errors=True)
        if TMP_ROOT.exists() and not any(TMP_ROOT.iterdir()):
            TMP_ROOT.rmdir()

    def _run(self, at: AppTest) -> AppTest:
        at.run()
        self.assertFalse(at.exception, at.exception)
        return at

    def _open_team_load(self) -> AppTest:
        at = AppTest.from_file(str(APP_PY), default_timeout=600)
        self._run(at)
        next(bg for bg in at.button_group if bg.label == "Vista principal").set_value("Equipo")
        self._run(at)
        at.session_state["equipo_tab"] = "Carga del grupo"
        return self._run(at)

    def _assert_row_matches_readout(self, row: dict[str, object], readout: dict[str, object]) -> None:
        self.assertEqual(row["RPE 28 d"], f"{readout['rpe_pct']:.0f}%")
        self.assertEqual(row["Bienestar 28 d"], f"{readout['wellness_pct']:.0f}%")
        self.assertEqual(row["ACWR EWMA (contexto)"], str(readout["acwr_text"]))
        self.assertEqual(row["Monotonía"], str(readout["monotony_text"]))
        self.assertEqual(row["Strain"], str(readout["strain_text"]))

    def test_new_session_of_the_athlete_changes_the_readout(self):
        # Sin las otras dos redes (version del store en la firma y vaciado del
        # cache al rehidratar): la invalidacion tiene que salir sola de la
        # huella de las tablas que lee el readout.
        import modules.page_state as page_state

        with (
            frozen_app_now(THURSDAY),
            patch.object(derived_cache, "_store_version", return_value=()),
            patch.object(page_state, "invalidate_derived_cache", lambda: None),
        ):
            at = self._open_team_load()
            athlete = sorted(at.session_state["acwr_dict"])[0]
            before = _team_load_row(at, athlete)
            self._assert_row_matches_readout(before, _fresh_readout(at, athlete))

            # Rerun sin cambios: la lectura sale del cache.
            self.computed.clear()
            self._run(at)
            self.assertEqual(self.computed, [])
            self.assertEqual(_team_load_row(at, athlete), before)

            # Una sesion nueva con RPE en un dia que tenia entrenamiento sin RPE.
            raw = at.session_state["raw_df"]
            raw_days = pd.to_datetime(raw.loc[raw["Athlete"] == athlete, raw_session_date_column(raw)]).dt.normalize()
            rpe = self.local_store.read_full_dataset("rpe_df")
            rpe_days = set(pd.to_datetime(rpe.loc[rpe["Athlete"] == athlete, "Date"]).dt.normalize())
            day = max(d for d in set(raw_days) - rpe_days if d <= pd.Timestamp(THURSDAY))
            self.local_store.save_dataset(
                "rpe_df", pd.DataFrame([{"Athlete": athlete, "Date": day, "RPE": 7, "Duration_min": 60, "sRPE": 420.0}])
            )
            self.computed.clear()
            self._run(at)
            self.assertIn(athlete, self.computed)
            after = _team_load_row(at, athlete)
            self.assertNotEqual(after["RPE 28 d"], before["RPE 28 d"])
            self.assertNotEqual(after["ACWR EWMA (contexto)"], before["ACWR EWMA (contexto)"])
            self._assert_row_matches_readout(after, _fresh_readout(at, athlete))

    def test_another_app_day_changes_the_readout(self):
        with frozen_app_now(THURSDAY):
            at = self._open_team_load()
            athlete = sorted(at.session_state["acwr_dict"])[0]
            thursday = _team_load_row(at, athlete)
        with frozen_app_now(FRIDAY):
            # Mismos datos, otro dia: la ventana de 28 dias se corre.
            self.computed.clear()
            self._run(at)
            self.assertIn(athlete, self.computed)
            friday = _team_load_row(at, athlete)
            self.assertNotEqual(friday["RPE 28 d"], thursday["RPE 28 d"])
            self._assert_row_matches_readout(friday, _fresh_readout(at, athlete))
        with frozen_app_now(THURSDAY):
            # Volver al jueves da otra vez la lectura del jueves.
            self._run(at)
            self.assertEqual(_team_load_row(at, athlete), thursday)


class LoadReadoutStateKeysTest(unittest.TestCase):
    """Las claves que el cache firma son todas las que lee `athlete_load_readout`."""

    def test_readout_reads_only_the_signed_keys(self):
        import ast

        source = (APP_PY).read_text(encoding="utf-8")
        tree = ast.parse(source)
        signed = None
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_LOAD_READOUT_STATE_KEYS" for t in node.targets
            ):
                signed = set(ast.literal_eval(node.value))
        self.assertIsNotNone(signed, "app.py debe definir _LOAD_READOUT_STATE_KEYS")

        reads: set[str] = set()

        class Tracking(dict):
            def get(self, key, default=None):
                reads.add(key)
                return super().get(key, default)

            def __getitem__(self, key):
                reads.add(key)
                return super().__getitem__(key)

            def __contains__(self, key):
                reads.add(key)
                return super().__contains__(key)

        tmp = TMP_ROOT / uuid.uuid4().hex[:8]
        tmp.mkdir(parents=True)
        try:
            with frozen_app_now(THURSDAY):
                seed_store(tmp, n_athletes=2, days_back=70, raw_rows=None, maxes_rows=50)
                with patch.dict(os.environ, {"THRESHOLD_STORE_DIR": str(tmp)}):
                    import local_store

                    importlib.reload(local_store)
                    at = AppTest.from_file(str(APP_PY), default_timeout=600)
                    at.run()
                    self.assertFalse(at.exception, at.exception)
                    state = {key: at.session_state[key] for key in SNAPSHOT_KEYS if key in at.session_state}
                    state["acwr_dict"] = at.session_state["acwr_dict"] or {}
                    state["mono_dict"] = at.session_state["mono_dict"] or {}
                    state["weekly_summaries"] = at.session_state["weekly_summaries"] or {}
                    for athlete in sorted(state["acwr_dict"]) + ["Atleta Sin Datos"]:
                        report_generator.athlete_load_readout(Tracking(state), athlete)
                    # Sin datos: las ramas vacias tampoco leen otras claves.
                    report_generator.athlete_load_readout(Tracking(), "Atleta Sin Datos")
                importlib.reload(local_store)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            if TMP_ROOT.exists() and not any(TMP_ROOT.iterdir()):
                TMP_ROOT.rmdir()
        data_reads = {key for key in reads if not str(key).startswith("__professional_jump_history_cache__")}
        self.assertLessEqual(data_reads, signed)


if __name__ == "__main__":
    unittest.main()
