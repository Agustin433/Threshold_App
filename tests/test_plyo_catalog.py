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
        self.assertEqual(pc.prefill_entry("Box Jump", "Jump_Plyo")["clase"], pc.CLASS_UNCLASSIFIED)

    def test_side_undecided_is_flagged(self):
        entry = pc.prefill_entry("Alternating Split Jump", "Split_Jump")
        self.assertIsNone(entry["por_pierna"])
        self.assertTrue(entry["a_confirmar"])
        self.assertEqual(pc.contacts_multiplier(entry), 1)  # sin decidir cuenta x1


class SavedCatalogTest(unittest.TestCase):
    def setUp(self):
        self.store = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.store, ignore_errors=True)

    def test_new_exercise_after_saving_is_unclassified(self):
        catalog = pd.DataFrame([pc.prefill_entry("1-Leg Pogo", "Jump_Plyo")])
        pc.save_catalog(catalog, store_dir=self.store, remote=False)
        saved = pc.load_saved_catalog(self.store, remote=False)
        exercises = pd.DataFrame({"Exercise Name": ["1-Leg Pogo", "Depth Jump"], "Tags": ["Jump_Plyo", "Jump_Plyo"]})
        effective = pc.effective_catalog(exercises, saved=saved).set_index("Exercise Name")
        self.assertEqual(effective.loc["1-Leg Pogo", "clase"], pc.CLASS_EXTENSIVE)
        # Depth Jump tendria pre-llenado intensivo, pero entra nuevo: sin_clasificar.
        self.assertEqual(effective.loc["Depth Jump", "clase"], pc.CLASS_UNCLASSIFIED)
        prepared = _prepare([_row("Depth Jump", 6), _row("1-Leg Pogo", 10)], catalog=saved)
        by_class = pc.contacts_by_class(prepared).set_index("clase")["valor"]
        self.assertEqual(by_class["Sin clasificar"], 6.0)  # visible, no escondido en otra clase
        self.assertEqual(by_class["Reactivo extensivo"], 20.0)

    def test_saved_edits_change_contacts(self):
        entry = pc.prefill_entry("Alternating Split Jump", "Split_Jump")
        entry.update({"por_pierna": True, "confirmado": True})
        pc.save_catalog(pd.DataFrame([entry]), store_dir=self.store, remote=False)
        saved = pc.load_saved_catalog(self.store, remote=False)
        self.assertFalse(bool(saved["a_confirmar"].iloc[0]))
        self.assertEqual(_prepare([_row("Alternating Split Jump", 5, tags="Split_Jump")], catalog=saved)["Contacts"].iloc[0], 10.0)


class SameTotalsTest(unittest.TestCase):
    def test_app_chart_and_pdf_exposure_agree(self):
        from charts.load_charts import chart_volume_by_tag
        from modules import report_generator as rg

        rows = []
        for week, day in enumerate(("2026-01-05", "2026-01-12", "2026-01-19")):
            rows += [
                _row("1-Leg Pogo", 10, date=day), _row("High Hurdle Jump x3", 4, date=day),
                _row("Box Jump", 6, date=day), _row("Countermovement Jump", 5, tags="Jump_Ballistic", date=day),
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
