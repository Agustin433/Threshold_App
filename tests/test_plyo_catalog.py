"""PR U: contactos pliometricos por intensidad y catalogo de ejercicios."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from modules import plyo_catalog as pc
from modules.data_loader import classify_exercise, prepare_raw_workouts_df


def _row(exercise, reps, tags="Jump_Plyo", athlete="Ana Lopez", date="2026-01-14", set_number=1, result=0):
    return {
        "Athlete": athlete, "Assigned Date": date, "Completed Date": date, "Exercise Name": exercise,
        "Set Number": set_number, "Result": result, "Reps": reps, "Tags": tags,
    }


def _prepare(rows, catalog=None):
    return prepare_raw_workouts_df(pd.DataFrame(rows), plyo_catalog=catalog if catalog is not None else pd.DataFrame())


class RepsCapTest(unittest.TestCase):
    def test_impossible_reps_are_excluded_and_listed(self):
        prepared = _prepare([
            _row("Depth Jump", 93_885_720_000, athlete="Franco Alexander", set_number=2),
            _row("Depth Jump", 5, athlete="Franco Alexander", set_number=1),
            _row("Back Squat", 150, tags="Dominante de Rodilla", result=80),
        ])
        self.assertEqual(len(prepared), 3)  # la fila no se borra
        self.assertEqual(int(prepared["reps_implausible"].sum()), 2)
        self.assertEqual(prepared["Contacts"].sum(), 5.0)
        self.assertTrue(pd.isna(prepared.loc[prepared["Exercise Name"] == "Back Squat", "Volume_Load_kg"]).all())
        listed = pc.implausible_reps_rows(prepared)
        franco = listed[listed["Atleta"] == "Franco Alexander"].iloc[0]
        self.assertEqual(franco["Fecha"], "14/01/2026")
        self.assertEqual(franco["Ejercicio"], "Depth Jump")
        self.assertEqual(int(franco["Serie"]), 2)
        self.assertEqual(franco["Reps"], "93.885.720.000")
        self.assertEqual(franco["Motivo"], "Serie con reps imposibles (revisar en TeamBuildr)")

    def test_caps(self):
        prepared = _prepare([
            _row("Pogo", 50), _row("Pogo", 51),
            _row("Bird Dog", 100, tags="Core"), _row("Bird Dog", 101, tags="Core"),
        ])
        self.assertEqual(prepared["reps_implausible"].tolist(), [False, True, False, True])


class ThrowsTest(unittest.TestCase):
    def test_mmss_tags_are_throws_not_contacts(self):
        for tag in ("Ballistic MMSS", "Balistic MMSS", "Plyo MMSS"):
            with self.subTest(tag=tag):
                self.assertEqual(classify_exercise(tag, "Med Ball Chest Pass"), "lanzamientos_mmss")
        prepared = _prepare([_row("Med Ball Chest Pass", 8, tags="Ballistic MMSS"), _row("Pogo", 10)])
        throw = prepared[prepared["Exercise Name"] == "Med Ball Chest Pass"].iloc[0]
        self.assertTrue(pd.isna(throw["Contacts"]))
        self.assertEqual(throw["Throws"], 8.0)
        by_class = pc.contacts_by_class(prepared)
        contacts = by_class[by_class["unidad"] == "contactos"]["valor"].sum()
        self.assertEqual(contacts, 10.0)
        self.assertEqual(by_class[by_class["clase"] == "Lanzamientos MMSS"]["valor"].sum(), 8.0)


class PrefillTest(unittest.TestCase):
    def test_unilateral_pogo_doubles_contacts(self):
        entry = pc.prefill_entry("1-Leg Pogo", "Jump_Plyo")
        self.assertEqual(entry["clase"], pc.CLASS_EXTENSIVE)
        self.assertTrue(entry["por_pierna"])
        prepared = _prepare([_row("1-Leg Pogo", 10)])
        self.assertEqual(prepared["Contacts"].iloc[0], 20.0)

    def test_high_hurdle_x3(self):
        entry = pc.prefill_entry("High Hurdle Jump x3", "Jump_Plyo")
        self.assertEqual(entry["clase"], pc.CLASS_INTENSIVE)
        self.assertEqual(entry["contactos_por_rep"], 3)
        self.assertEqual(_prepare([_row("High Hurdle Jump x3", 4)])["Contacts"].iloc[0], 12.0)

    def test_triple_is_three(self):
        self.assertEqual(pc.prefill_entry("Triple Broad Jump", "Jump_Plyo")["contactos_por_rep"], 3)

    def test_extensive_intensive_by_name_win_over_tag(self):
        self.assertEqual(pc.prefill_entry("Extensive Hops", "Jump_Ballistic")["clase"], pc.CLASS_EXTENSIVE)
        self.assertEqual(pc.prefill_entry("Intensive Bounds", "Jump_Plyo")["clase"], pc.CLASS_INTENSIVE)
        self.assertEqual(pc.prefill_entry("Reactive Hurdle Hop", "")["clase"], pc.CLASS_INTENSIVE)

    def test_tag_rules(self):
        self.assertEqual(pc.prefill_entry("Countermovement Jump", "Jump_Ballistic")["clase"], pc.CLASS_BALLISTIC)
        self.assertEqual(pc.prefill_entry("Trap Bar Jump", "Jump_Loaded")["clase"], pc.CLASS_BALLISTIC)
        self.assertEqual(pc.prefill_entry("Mini Hurdle Hop", "Jump_Plyo")["clase"], pc.CLASS_EXTENSIVE)
        self.assertEqual(pc.prefill_entry("Depth Jump", "Jump_Plyo")["clase"], pc.CLASS_INTENSIVE)
        self.assertEqual(pc.prefill_entry("Box Jump", "Jump_Plyo")["clase"], pc.CLASS_BALLISTIC)
        self.assertEqual(pc.prefill_entry("Lateral Hop", "Jump_Plyo")["clase"], pc.CLASS_UNCLASSIFIED)

    def test_side_undecided_is_flagged(self):
        entry = pc.prefill_entry("Split Jump", "Split_Jump")
        self.assertIsNone(entry["por_pierna"])
        self.assertTrue(entry["a_confirmar"])
        self.assertEqual(pc.contacts_multiplier(entry), 1)  # sin decidir cuenta x1


class RealExportCasesTest(unittest.TestCase):
    """Nombres y tags exactos del export real de Raw Workouts (may-2025 a oct-2026)."""

    def test_intensity_words_beat_ballistic_tag(self):
        for name in ("Depth Jump", "Depth Drop to Broad Jump"):
            with self.subTest(name=name):
                self.assertEqual(classify_exercise("Jump_Ballistic", name), "plyo_jump")
                self.assertEqual(pc.prefill_entry(name, "Jump_Ballistic")["clase"], pc.CLASS_INTENSIVE)
        prepared = _prepare([_row("Depth Jump", 5, tags="Jump_Ballistic")])
        self.assertEqual(prepared["plyo_class"].iloc[0], pc.CLASS_INTENSIVE)
        self.assertEqual(prepared["Contacts"].iloc[0], 5.0)

    def test_drop_catch_is_landing_not_drop_jump(self):
        self.assertEqual(classify_exercise("", "Drop Catch"), "landing_mechanics")
        self.assertNotEqual(pc.prefill_entry("Drop Catch", "Jump_Plyo")["clase"], pc.CLASS_INTENSIVE)

    def test_untagged_name_rules(self):
        for name in ("Lineal Pogo Jumps", "Forward Pogo Jumps", "Zig-Zag Pogos Jumps"):
            with self.subTest(name=name):
                self.assertEqual(classify_exercise("", name), "plyo_jump")
                self.assertEqual(pc.prefill_entry(name, "")["clase"], pc.CLASS_EXTENSIVE)
        for name in ("Seated Vertical Jump", "Seated Hurdle Jump", "Db Counter Movement Jump (CMJ)",
                     "1-Leg Box Jump", "Seated 1-Leg Vertical Jump"):
            with self.subTest(name=name):
                self.assertEqual(pc.prefill_entry(name, "")["clase"], pc.CLASS_BALLISTIC)
        self.assertTrue(pc.prefill_entry("1-Leg Box Jump", "")["por_pierna"])
        self.assertEqual(pc.prefill_entry("Lateral Hops", "")["clase"], pc.CLASS_UNCLASSIFIED)
        prepared = _prepare([_row("Lineal Pogo Jumps", 20, tags="")])
        self.assertEqual(prepared["stimulus_category"].iloc[0], "plyo_jump")
        self.assertEqual(prepared["plyo_class"].iloc[0], pc.CLASS_EXTENSIVE)

    def test_chops_and_plyo_push_up_are_not_contacts(self):
        chops = ("Db Half Kneeling Chop", "Kb Half Kneeling Chop", "Half Kneeling Band Chop", "Standing Band Chop",
                 "Standing Plate Chop")
        for name in chops:
            with self.subTest(name=name):
                self.assertEqual(classify_exercise("Jump_Plyo", name), "core_stability")
                self.assertEqual(classify_exercise("", name), "core_stability")
        self.assertEqual(classify_exercise("Jump_Plyo", "Plyo Push Up"), "lanzamientos_mmss")
        self.assertEqual(classify_exercise("Jump_Plyo", "Skater Jump with Medicine Ball Side Toss"), "lanzamientos_mmss")
        prepared = _prepare([_row(name, 8) for name in chops] + [_row("Plyo Push Up", 6), _row("Pogo", 10)])
        self.assertEqual(prepared["Contacts"].sum(), 10.0)
        self.assertEqual(prepared.loc[prepared["Exercise Name"] == "Plyo Push Up", "Throws"].iloc[0], 6.0)

    def test_hurdle_jumps_confirmed_intensive(self):
        entry = pc.prefill_entry("Hurdle Jumps", "Jump_Ballistic")
        self.assertEqual((entry["clase"], entry["contactos_por_rep"], entry["confirmado"]), (pc.CLASS_INTENSIVE, 1, True))
        self.assertEqual(pc.prefill_entry("Mini Hurdle Jumps", "Jump_Plyo")["clase"], pc.CLASS_EXTENSIVE)
        approach = pc.prefill_entry("Approach High Hurdle Jump", "Jump_Ballistic")
        self.assertEqual(approach["clase"], pc.CLASS_BALLISTIC)
        self.assertTrue(approach["confirmado"])

    def test_skaters_count_each_side(self):
        cases = {
            "Skater Jump Continuous": pc.CLASS_EXTENSIVE,
            "Skater Jump Intensive": pc.CLASS_INTENSIVE,
            "Reactive Skater Jump": pc.CLASS_INTENSIVE,
            "2-Leg Skater Jump": pc.CLASS_UNCLASSIFIED,
            "Skater Jump": pc.CLASS_UNCLASSIFIED,
        }
        for name, clase in cases.items():
            with self.subTest(name=name):
                entry = pc.prefill_entry(name, "Jump_Plyo")
                self.assertTrue(entry["por_pierna"])
                self.assertEqual(entry["clase"], clase)
                self.assertEqual(entry["a_confirmar"], clase == pc.CLASS_UNCLASSIFIED)
        self.assertEqual(_prepare([_row("Skater Jump Continuous", 10)])["Contacts"].iloc[0], 20.0)

    def test_alternating_split_is_not_per_leg(self):
        for name in ("Alternating Split Squat Jump", "Split Squat Jump Alternating", "Db Split Squat Jumps Alternating",
                     "Kb Split Squat Jumps Alternating", "Banded Assisted Alternating Split Pogo Jumps"):
            with self.subTest(name=name):
                entry = pc.prefill_entry(name, "Split_Jump")
                self.assertIs(entry["por_pierna"], False)
                self.assertTrue(entry["confirmado"])
                self.assertFalse(entry["a_confirmar"])
        self.assertEqual(pc.prefill_entry("Banded Assisted Alternating Split Pogo Jumps", "Jump_Plyo")["clase"],
                         pc.CLASS_EXTENSIVE)
        self.assertEqual(_prepare([_row("Alternating Split Squat Jump", 6, tags="Split_Jump")])["Contacts"].iloc[0], 6.0)

    def test_report_skips_mmss_category(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("plyo_report", Path(__file__).resolve().parents[1] / "scripts" / "plyo_catalog_report.py")
        report = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(report)
        raw = pd.DataFrame([
            _row("Med Ball Chest Pass", 8, tags="Ballistic MMSS"), _row("Plyo Push Up", 6), _row("Lateral Hops", 4),
        ])
        pending, _ = report.build_report(raw)
        self.assertEqual(pending["Exercise Name"].tolist(), ["Lateral Hops"])


class SavedCatalogTest(unittest.TestCase):
    def setUp(self):
        self.store = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.store, ignore_errors=True)

    def test_new_exercise_after_saving_is_prefilled_and_pending(self):
        catalog = pd.DataFrame([pc.prefill_entry("1-Leg Pogo", "Jump_Plyo")])
        pc.save_catalog(catalog, store_dir=self.store, remote=False)
        saved = pc.load_saved_catalog(self.store, remote=False)
        exercises = pd.DataFrame({
            "Exercise Name": ["1-Leg Pogo", "Depth Jump", "Lateral Hop"],
            "Tags": ["Jump_Plyo", "Jump_Ballistic", "Jump_Plyo"],
        })
        effective = pc.effective_catalog(exercises, saved=saved).set_index("Exercise Name")
        self.assertEqual(effective.loc["1-Leg Pogo", "clase"], pc.CLASS_EXTENSIVE)
        self.assertFalse(bool(effective.loc["1-Leg Pogo", "a_confirmar"]))
        # Ejercicio nuevo: mismas reglas de pre-llenado, sin confirmar y a confirmar.
        self.assertEqual(effective.loc["Depth Jump", "clase"], pc.CLASS_INTENSIVE)
        self.assertFalse(bool(effective.loc["Depth Jump", "confirmado"]))
        self.assertTrue(bool(effective.loc["Depth Jump", "a_confirmar"]))
        self.assertEqual(effective.loc["Lateral Hop", "clase"], pc.CLASS_UNCLASSIFIED)
        prepared = _prepare(
            [_row("Depth Jump", 6, tags="Jump_Ballistic"), _row("Lateral Hop", 4), _row("1-Leg Pogo", 10)], catalog=saved
        )
        by_class = pc.contacts_by_class(prepared).set_index("clase")["valor"]
        self.assertEqual(by_class["Reactivo intensivo"], 6.0)
        self.assertEqual(by_class["Sin clasificar"], 4.0)  # visible, no escondido en otra clase
        self.assertEqual(by_class["Reactivo extensivo"], 20.0)

    def test_new_exercise_pending_until_confirmed(self):
        pc.save_catalog(pd.DataFrame([pc.new_exercise_entry("Depth Jump", "Jump_Ballistic")]),
                        store_dir=self.store, remote=False)
        saved = pc.load_saved_catalog(self.store, remote=False)
        self.assertTrue(bool(saved["a_confirmar"].iloc[0]))
        confirmed = saved.assign(confirmado=True)
        pc.save_catalog(confirmed, store_dir=self.store, remote=False)
        self.assertFalse(bool(pc.load_saved_catalog(self.store, remote=False)["a_confirmar"].iloc[0]))

    def test_saved_edits_change_contacts(self):
        entry = pc.prefill_entry("Split Jump", "Split_Jump")
        entry.update({"por_pierna": True, "confirmado": True})
        pc.save_catalog(pd.DataFrame([entry]), store_dir=self.store, remote=False)
        saved = pc.load_saved_catalog(self.store, remote=False)
        self.assertFalse(bool(saved["a_confirmar"].iloc[0]))
        self.assertEqual(_prepare([_row("Split Jump", 5, tags="Split_Jump")], catalog=saved)["Contacts"].iloc[0], 10.0)


class SameTotalsTest(unittest.TestCase):
    def test_app_chart_and_pdf_exposure_agree(self):
        from charts.load_charts import chart_volume_by_tag
        from modules import report_generator as rg

        rows = []
        for week, day in enumerate(("2026-01-05", "2026-01-12", "2026-01-19")):
            rows += [
                _row("1-Leg Pogo", 10, date=day), _row("High Hurdle Jump x3", 4, date=day),
                _row("Lateral Hop", 6, date=day), _row("Countermovement Jump", 5, tags="Jump_Ballistic", date=day),
                _row("Med Ball Chest Pass", 8, tags="Ballistic MMSS", date=day),
                _row("Back Squat", 5, tags="Dominante de Rodilla", result=80, date=day),
            ]
        rows.append(_row("Depth Jump", 93_885_720_000, date="2026-01-14", set_number=2))
        raw = pd.DataFrame(rows)
        prepared = prepare_raw_workouts_df(raw, plyo_catalog=pd.DataFrame())
        expected_contacts = 3 * (20 + 12 + 6 + 5)
        self.assertEqual(pc.contacts_by_class(prepared, "Ana Lopez").query("unidad == 'contactos'")["valor"].sum(),
                         expected_contacts)
        # App: grafico de volumen por patron (seccion pliometria).
        theme = rg._build_report_chart_theme()
        figure = chart_volume_by_tag(prepared, "Ana Lopez", theme=theme)
        chart_contacts = sum(
            float(sum(trace.y)) for trace in figure.data
            if trace.name in {"Reactivo extensivo", "Reactivo intensivo", "Balístico", "Sin clasificar", "Aterrizajes"}
        )
        self.assertEqual(chart_contacts, expected_contacts)
        # PDF profe: seccion de exposicion.
        payload = rg._build_professional_exposure_payload({"raw_df": prepared}, "Ana Lopez")
        table = payload["table"].set_index(payload["table"].columns[0])
        dose = table.loc["Pliometría y aterrizajes"].iloc[0]
        self.assertTrue(str(dose).startswith(f"{expected_contacts}"), dose)
        sub_rows = [index for index in table.index if index.strip().startswith("·")]
        self.assertTrue(any("Reactivo extensivo" in row for row in sub_rows))
        self.assertTrue(any("Sin clasificar" in row for row in sub_rows))
        self.assertIn("Lanzamientos MMSS", table.index)
        implausible = payload["implausible"]
        self.assertEqual(len(implausible), 1)


if __name__ == "__main__":
    unittest.main()
