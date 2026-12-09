"""PR T: carga de MyJump en el momento (CMJ + DJ) y fiabilidad propia."""

from __future__ import annotations

import math
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from modules import myjump as mj
from modules.evaluation_sources import SOURCE_NONPLATFORM, SOURCE_PLATFORM

DAY = pd.Timestamp("2026-12-07")


class FormulaTest(unittest.TestCase):
    def test_height_from_flight_time(self):
        self.assertAlmostEqual(mj.flight_height_cm(500), 30.66, places=2)
        self.assertIsNone(mj.flight_height_cm(None))
        self.assertIsNone(mj.flight_height_cm(0))

    def test_dj_rsi(self):
        # 500 ms de vuelo = 0.3066 m; 200 ms de contacto -> 1.533 m/s.
        self.assertAlmostEqual(mj.dj_rsi(500, 200), 0.30656 / 0.2, places=3)
        self.assertIsNone(mj.dj_rsi(500, None))
        self.assertEqual(mj.MYJUMP_RSI_LABEL, "RSI (DJ, MyJump)")

    def test_plausibility_warns_but_does_not_block(self):
        self.assertEqual(mj.plausibility_warnings("CMJ", 500), [])
        self.assertEqual(len(mj.plausibility_warnings("CMJ", 900)), 1)
        self.assertEqual(len(mj.plausibility_warnings("DJ", 800, 100)), 2)
        self.assertEqual(mj.plausibility_warnings("DJ", 450, 200), [])


class TakesRuleTest(unittest.TestCase):
    def test_mean_vs_best(self):
        result = mj.summarize_takes([30.0, 31.0])
        self.assertAlmostEqual(result.reported, 30.5)
        self.assertEqual(result.best, 31.0)
        self.assertFalse(result.needs_third)
        contact = mj.summarize_takes([200.0, 210.0], higher_is_better=False)
        self.assertEqual(contact.best, 200.0)

    def test_third_take_rule(self):
        two = mj.summarize_takes([30.0, 36.0])  # 18% del promedio
        self.assertTrue(two.needs_third)
        self.assertAlmostEqual(two.reported, 33.0)
        self.assertFalse(mj.summarize_takes([30.0, 33.0]).needs_third)  # 9.5%
        three = mj.summarize_takes([30.0, 36.0, 31.0])
        self.assertEqual(three.used, (0, 2))
        self.assertAlmostEqual(three.reported, 30.5)
        self.assertEqual(three.best, 36.0)

    def test_athlete_day_summary(self):
        takes = pd.DataFrame([
            {"Test": "CMJ", "Take": 1, "Flight_ms": 480, "Contact_ms": None, "Drop_height_cm": None},
            {"Test": "CMJ", "Take": 2, "Flight_ms": 560, "Contact_ms": None, "Drop_height_cm": None},
            {"Test": "CMJ", "Take": 3, "Flight_ms": 485, "Contact_ms": None, "Drop_height_cm": None},
            {"Test": "DJ", "Take": 1, "Flight_ms": 450, "Contact_ms": 200, "Drop_height_cm": 30},
            {"Test": "DJ", "Take": 2, "Flight_ms": 460, "Contact_ms": 210, "Drop_height_cm": 30},
        ])
        summary = mj.summarize_athlete_day(takes)
        self.assertEqual(summary["CMJ_used"], "1,3")
        self.assertAlmostEqual(summary["CMJ_cm"], (mj.flight_height_cm(480) + mj.flight_height_cm(485)) / 2)
        self.assertAlmostEqual(summary["CMJ_best_cm"], mj.flight_height_cm(560))
        rsis = [mj.dj_rsi(450, 200), mj.dj_rsi(460, 210)]
        self.assertAlmostEqual(summary["DJ_RSI"], np.mean(rsis))
        self.assertAlmostEqual(summary["DJ_best_RSI"], max(rsis))
        self.assertAlmostEqual(summary["DJ_tc_ms"], 205.0)
        self.assertEqual(summary["Drop_height_cm"], 30)


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.store = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.store, ignore_errors=True)

    def _save(self, athlete="Ana Lopez", cmj=(500, 510), dj=((450, 200), (460, 210)), **kwargs):
        takes = {
            "CMJ": [{"Flight_ms": value} for value in cmj],
            "DJ": [{"Flight_ms": f, "Contact_ms": c} for f, c in dj],
        }
        return mj.save_athlete_takes(athlete, DAY, takes, store_dir=self.store, remote=False,
                                     session_id="s1", **kwargs)

    def test_upsert_does_not_duplicate(self):
        self._save()
        self._save()  # recargar: misma clave atleta+fecha+test+toma
        takes = mj.load_takes(self.store, remote=False)
        self.assertEqual(len(takes), 4)
        self.assertEqual(takes["row_key"].nunique(), 4)
        self.assertIn("ana lopez|2026-12-07|CMJ|1", set(takes["row_key"]))

    def test_evaluation_row_is_nonplatform_myjump(self):
        self._save()
        history = pd.read_csv(self.store / "evaluations_history.csv")
        self.assertEqual(len(history), 1)
        row = history.iloc[0]
        self.assertEqual(row["Source"], SOURCE_NONPLATFORM)
        self.assertEqual(row["Device"], mj.DEVICE_MYJUMP)
        self.assertAlmostEqual(row["CMJ_cm"], round((mj.flight_height_cm(500) + mj.flight_height_cm(510)) / 2, 2))
        self.assertEqual(row["DJ_drop_height_cm"], 30)

    def test_editing_down_to_two_takes_and_deleting(self):
        self._save(cmj=(480, 560, 485))
        self._save(cmj=(500, 505))  # editar: la 3.a toma desaparece
        takes = mj.load_takes(self.store, remote=False)
        self.assertEqual(int((takes["Test"] == "CMJ").sum()), 2)
        mj.delete_athlete_day("Ana Lopez", DAY, store_dir=self.store, remote=False)
        self.assertTrue(mj.load_takes(self.store, remote=False).empty)
        history = pd.read_csv(self.store / "evaluations_history.csv")
        self.assertTrue(history.empty)

    def test_only_cmj_leaves_dj_empty(self):
        self._save(dj=())
        row = pd.read_csv(self.store / "evaluations_history.csv").iloc[0]
        self.assertTrue(pd.notna(row["CMJ_cm"]))
        self.assertNotIn("DJ_RSI", row.dropna().index)


def _hand_icc(a, b):
    """ICC(3,1) calculado a mano (ANOVA de dos vias, k = 2)."""
    data = np.c_[a, b]
    n, k = data.shape
    grand = data.mean()
    msr = k * ((data.mean(axis=1) - grand) ** 2).sum() / (n - 1)
    ss_cols = n * ((data.mean(axis=0) - grand) ** 2).sum()
    mse = (((data - grand) ** 2).sum() - msr * (n - 1) - ss_cols) / ((n - 1) * (k - 1))
    return (msr - mse) / (msr + (k - 1) * mse)


class ReliabilityTest(unittest.TestCase):
    # Caso a mano: diferencias = 1, 0, 1, -1, 1 -> SD = 0.8944 -> TE = 0.6325.
    A = [10.0, 12.0, 14.0, 16.0, 18.0]
    B = [11.0, 12.0, 15.0, 15.0, 19.0]

    def test_te_cv_icc_against_hand_calculation(self):
        result = mj.test_retest(self.A, self.B, "CMJ_cm")
        self.assertEqual(result.n, 5)
        self.assertAlmostEqual(result.te, np.std(np.subtract(self.B, self.A), ddof=1) / math.sqrt(2))
        self.assertAlmostEqual(result.te, 0.6325, places=4)
        self.assertAlmostEqual(result.cv_pct, 0.6325 / 14.2 * 100, places=2)
        self.assertAlmostEqual(result.icc, _hand_icc(self.A, self.B))
        self.assertAlmostEqual(result.icc, 0.9596, places=4)
        self.assertLess(result.icc_low, result.icc)
        self.assertGreater(result.icc_high, result.icc)
        self.assertAlmostEqual(result.icc_low, 0.669, places=2)
        self.assertAlmostEqual(result.icc_high, 0.996, places=2)

    def test_f_quantiles_match_tables(self):
        self.assertAlmostEqual(mj.f_ppf(0.975, 9, 9), 4.026, places=2)
        self.assertAlmostEqual(mj.f_ppf(0.975, 4, 4), 9.605, places=2)
        self.assertAlmostEqual(mj.f_ppf(0.95, 1, 10), 4.965, places=2)

    def test_pairs_athletes_with_both_dates(self):
        rows = []
        for i, (a, b) in enumerate(zip(self.A, self.B)):
            rows.append({"Athlete": f"Atleta {i}", "Date": "2026-11-30", "CMJ_cm": a})
            rows.append({"Athlete": f"Atleta {i}", "Date": "2026-12-07", "CMJ_cm": b})
        rows.append({"Athlete": "Solo Una", "Date": "2026-12-07", "CMJ_cm": 20.0})
        table, athletes = mj.reliability_table(pd.DataFrame(rows), "2026-11-30", "2026-12-07")
        self.assertEqual(len(athletes), 5)
        cmj = table[table["_variable"] == "CMJ_cm"].iloc[0]
        self.assertEqual(cmj["n"], 5)
        self.assertAlmostEqual(cmj["TE"], 0.63, places=2)


class ProvisionalGateTest(unittest.TestCase):
    def test_without_te_or_with_small_n_is_provisional(self):
        for record in (None, {"TE": 0.5, "n": 6}):
            with self.subTest(record=record):
                threshold = mj.myjump_change_threshold("CMJ_cm", 30.0, [30.0], record)
                self.assertTrue(threshold.provisional)
                self.assertAlmostEqual(threshold.threshold_abs, 0.9)  # 3% de 30
                self.assertIn(mj.PROVISIONAL_TEXT, threshold.label)

    def test_own_te_with_enough_n(self):
        threshold = mj.myjump_change_threshold("CMJ_cm", 30.0, [30.0], {"TE": 1.4, "n": 12})
        self.assertFalse(threshold.provisional)
        self.assertAlmostEqual(threshold.threshold_abs, 1.4)
        self.assertNotIn("provisorio", threshold.label)

    def test_swc_wins_when_larger(self):
        threshold = mj.myjump_change_threshold("CMJ_cm", 30.0, [24.0, 30.0, 36.0], {"TE": 0.5, "n": 12})
        self.assertAlmostEqual(threshold.threshold_abs, 0.2 * np.std([24.0, 30.0, 36.0], ddof=1))

    def test_change_text_marks_provisional(self):
        text = mj.change_text([30.0, 32.0], None, 1)
        self.assertIn("+2.0", text)
        self.assertIn("cambio real", text)
        self.assertIn(mj.PROVISIONAL_TEXT, text)

    def test_saved_te_is_used(self):
        store = Path(tempfile.mkdtemp())
        try:
            result = mj.test_retest(list(range(10, 20)), [v + 0.5 * (-1) ** v for v in range(10, 20)], "CMJ_cm")
            mj.save_te(result, date_1="2026-11-30", date_2="2026-12-07", store_dir=store, remote=False)
            current = mj.current_te("CMJ_cm", store, remote=False)
            self.assertEqual(int(current["n"]), 10)
            threshold = mj.myjump_change_threshold("CMJ_cm", 30.0, [30.0], current)
            self.assertFalse(threshold.provisional)
        finally:
            shutil.rmtree(store, ignore_errors=True)


class IsolationTest(unittest.TestCase):
    """MyJump nunca entra a cohortes, z ni mapa de plataforma."""

    def _jump_df(self):
        rows = []
        for i in range(10):
            rows.append({"Athlete": f"Atleta {i:02d}", "Date": "2026-11-10", "Source": SOURCE_PLATFORM,
                         "CMJ_cm": 30.0 + i, "CMJ_flight_ms": 495.0 + 5 * i, "IMTP_N": 2000.0 + 50 * i,
                         "BW_kg": 70.0})
        rows.append({"Athlete": "Atleta 00", "Date": "2026-12-07", "Source": SOURCE_NONPLATFORM,
                     "Device": mj.DEVICE_MYJUMP, "CMJ_cm": 60.0, "CMJ_flight_ms": 700.0})
        return pd.DataFrame(rows)

    def _profiles(self):
        return pd.DataFrame([{"Athlete": f"Atleta {i:02d}", "Sexo": "Masculino", "Deporte": "Handball",
                              "Nivel": "Competitivo"} for i in range(10)])

    def test_platform_cohort_ignores_myjump(self):
        from modules.jump_analysis import _prepare_jump_df

        prepared = _prepare_jump_df(self._jump_df(), profile_df=self._profiles())
        platform = prepared[prepared["Source"] == SOURCE_PLATFORM]
        without = _prepare_jump_df(self._jump_df().iloc[:-1], profile_df=self._profiles())
        np.testing.assert_allclose(
            pd.to_numeric(platform.sort_values("Athlete")["CMJ_Z"], errors="coerce").to_numpy(),
            pd.to_numeric(without.sort_values("Athlete")["CMJ_Z"], errors="coerce").to_numpy(),
            equal_nan=True,
        )
        myjump = prepared[prepared["Source"] == SOURCE_NONPLATFORM].iloc[0]
        # Un solo atleta con MyJump: no hay cohorte (n >= 8) para su z.
        self.assertTrue(pd.isna(myjump.get("CMJ_Z")))

    def test_gym_map_ignores_myjump(self):
        from modules.strength_quadrant import build_quadrant_map

        data = self._jump_df()
        only_myjump = data[data["Source"] == SOURCE_NONPLATFORM].assign(IMTP_N=2500.0, BW_kg=70.0)
        quadrant = build_quadrant_map(only_myjump, self._profiles(), today="2026-12-08")
        self.assertEqual(quadrant.placements, [])

    def test_professional_history_is_platform_only(self):
        from modules.report_generator import _professional_jump_history

        history = _professional_jump_history({"jump_df": self._jump_df()}, "Atleta 00")
        self.assertTrue((history["Source"] == SOURCE_PLATFORM).all())


class ReportSectionTest(unittest.TestCase):
    def test_tables_for_pdfs(self):
        from modules.report_generator import myjump_report_table

        summaries = pd.DataFrame([
            {"Athlete": "Ana Lopez", "Date": "2026-11-30", "CMJ_cm": 30.0, "DJ_RSI": 1.40, "DJ_tc_ms": 210.0},
            {"Athlete": "Ana Lopez", "Date": "2026-12-07", "CMJ_cm": 32.0, "DJ_RSI": 1.50, "DJ_tc_ms": 200.0},
        ])
        state = {"myjump_summary_df": summaries}
        headers, rows = myjump_report_table(state, "Ana Lopez", professional=False)
        self.assertEqual(headers, ["Fecha", "Salto CMJ (cm)", "RSI (DJ, MyJump)"])
        self.assertEqual(rows[-1], ["07/12/2026", "32.0", "1.50"])
        headers, rows = myjump_report_table(state, "Ana Lopez", professional=True)
        self.assertIn("Cambio CMJ", headers)
        self.assertIn(mj.PROVISIONAL_TEXT, rows[-1][4])
        self.assertIsNone(myjump_report_table(state, "Otro Atleta", professional=False))


if __name__ == "__main__":
    unittest.main()


class LoadViewAppTest(unittest.TestCase):
    """No-Plataforma > Cargar sesion MyJump: guardar y siguiente, 3.a toma, editar y borrar."""

    def test_load_two_athletes_edit_and_delete(self):
        import importlib
        import sys

        from streamlit.testing.v1 import AppTest

        root = Path(__file__).resolve().parents[1]
        original = os.environ.get("THRESHOLD_STORE_DIR")
        tmp = Path(tempfile.mkdtemp())
        store = tmp / "store"
        store.mkdir()
        try:
            os.environ["THRESHOLD_STORE_DIR"] = str(store)
            sys.path.insert(0, str(root / "scripts"))
            try:
                import benchmark_views
            finally:
                sys.path.pop(0)
            benchmark_views.seed_store(store, n_athletes=4, days_back=20, raw_rows=None, maxes_rows=10, flight_times=True)
            import local_store

            importlib.reload(local_store)
            at = AppTest.from_file(str(root / "app.py"), default_timeout=300).run()
            next(bg for bg in at.button_group if bg.label == "Vista principal").set_value("No-Plataforma").run()
            at.session_state["noplat_tab"] = "Cargar sesión MyJump"
            at.run()
            self.assertFalse(at.exception, at.exception)

            def version():
                return at.session_state["myjump_form_v"]

            def fill(name, cmj, dj):
                at.selectbox(key=f"mj_ath_{version()}").set_value(name)
                for i, value in enumerate(cmj, 1):
                    at.number_input(key=f"mj_cmj_f{i}_{version()}").set_value(value)
                for i, (flight, contact) in enumerate(dj, 1):
                    at.number_input(key=f"mj_dj_f{i}_{version()}").set_value(flight)
                    at.number_input(key=f"mj_dj_c{i}_{version()}").set_value(contact)
                at.run()

            names = list(at.selectbox(key=f"mj_ath_{version()}").options)
            fill(names[0], [500, 510], [(450, 200), (460, 210)])
            at.button(key="myjump_save").click().run()
            self.assertFalse(at.exception, at.exception)
            self.assertIsNone(at.selectbox(key=f"mj_ath_{version()}").value)  # formulario limpio
            fill(names[1], [480, 560], [])
            self.assertIn(mj.THIRD_TAKE_TEXT, [w.value for w in at.warning])
            at.number_input(key=f"mj_cmj_f3_{version()}").set_value(485).run()
            at.button(key="myjump_save").click().run()
            takes = pd.read_csv(store / "myjump_takes.csv")
            self.assertEqual(len(takes), 7)
            # Editar y volver a guardar: no duplica.
            at.button(key="mj_edit_0").click().run()
            at.button(key="myjump_save").click().run()
            self.assertEqual(len(pd.read_csv(store / "myjump_takes.csv")), 7)
            at.button(key="mj_del_1").click().run()
            self.assertFalse(at.exception, at.exception)
            self.assertEqual(len(pd.read_csv(store / "myjump_takes.csv")), 4)
            evaluations = pd.read_csv(store / "evaluations_history.csv")
            myjump_rows = evaluations[evaluations.get("Device").astype(str) == mj.DEVICE_MYJUMP]
            self.assertEqual(myjump_rows["Athlete"].tolist(), [names[0]])
        finally:
            if original is None:
                os.environ.pop("THRESHOLD_STORE_DIR", None)
            else:
                os.environ["THRESHOLD_STORE_DIR"] = original
            shutil.rmtree(tmp, ignore_errors=True)
