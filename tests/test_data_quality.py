from __future__ import annotations

import unittest

import pandas as pd

from modules.data_quality import compute_data_quality_report


class DataQualityReportTest(unittest.TestCase):
    def test_dataset_summary_marks_loaded_partial_and_empty(self):
        report = compute_data_quality_report(
            rpe_df=pd.DataFrame(
                [
                    {"Athlete": "Ana Lopez", "Date": "2026-04-10", "sRPE": 420},
                    {"Athlete": "Ana Lopez", "Date": "2026-04-11", "sRPE": 390},
                ]
            ),
            wellness_df=pd.DataFrame(
                [
                    {"Athlete": "Ana Lopez", "Date": "2026-03-20", "Wellness_Score": 18},
                ]
            ),
            completion_df=None,
            raw_df=pd.DataFrame(
                [
                    {
                        "Athlete": "Ana Lopez",
                        "Assigned Date": "2026-04-09",
                        "stimulus_category": "strength_loaded",
                        "Category": "Dominante de Rodilla",
                        "Result": 80,
                        "Reps": 5,
                        "is_untagged": False,
                        "is_invalid": False,
                    }
                ]
            ),
            maxes_df=pd.DataFrame(),
            jump_df=pd.DataFrame(
                [
                    {"Athlete": "Ana Lopez", "Date": "2026-03-01", "CMJ_cm": 35},
                ]
            ),
            athletes_list=["Ana Lopez"],
            window_days=42,
            reference_date="2026-04-12",
        )

        dataset_summary = report["dataset_summary"].set_index("Dataset")
        self.assertEqual(dataset_summary.loc["RPE + Tiempo", "Estado"], "✅ cargado")
        self.assertEqual(dataset_summary.loc["Wellness", "Estado"], "⚠️ parcial")
        self.assertEqual(dataset_summary.loc["Completion", "Estado"], "❌ vacio")
        self.assertEqual(dataset_summary.loc["Maxes", "Estado"], "❌ vacio")
        self.assertEqual(dataset_summary.loc["Evaluaciones", "Estado"], "⚠️ parcial")
        self.assertEqual(dataset_summary.loc["Raw Workouts", "Filas"], 1)
        self.assertEqual(dataset_summary.loc["RPE + Tiempo", "Dias con dato"], 2)
        self.assertIn("raw_category_breakdown", report)
        self.assertIn("raw_classification_summary", report)

    def test_athlete_summary_and_alerts_cover_expected_cases(self):
        rpe_df = pd.DataFrame(
            [
                {"Athlete": "Ana Lopez", "Date": "2026-04-03", "sRPE": 320},
                {"Athlete": "Ana Lopez", "Date": "2026-04-04", "sRPE": 300},
                {"Athlete": "Ana Lopez", "Date": "2026-04-05", "sRPE": 310},
                {"Athlete": "Ana Lopez", "Date": "2026-04-06", "sRPE": 330},
                {"Athlete": "Ana Lopez", "Date": "2026-04-07", "sRPE": 340},
                {"Athlete": "Ana Lopez", "Date": "2026-04-08", "sRPE": 350},
                {"Athlete": "Ana Lopez", "Date": "2026-04-09", "sRPE": 360},
                {"Athlete": "Ana Lopez", "Date": "2026-04-10", "sRPE": 370},
                {"Athlete": "Bruno Rey", "Date": "2026-04-05", "sRPE": 280},
                {"Athlete": "Bruno Rey", "Date": "2026-04-06", "sRPE": 290},
                {"Athlete": "Bruno Rey", "Date": "2026-04-07", "sRPE": 295},
                {"Athlete": "Bruno Rey", "Date": "2026-04-08", "sRPE": 305},
                {"Athlete": "Bruno Rey", "Date": "2026-04-09", "sRPE": 315},
                {"Athlete": "Bruno Rey", "Date": "2026-04-10", "sRPE": 325},
            ]
        )
        wellness_df = pd.DataFrame(
            [
                {"Athlete": "Ana Lopez", "Date": "2026-04-03", "Wellness_Score": 18},
                {"Athlete": "Ana Lopez", "Date": "2026-04-04", "Wellness_Score": 19},
                {"Athlete": "Ana Lopez", "Date": "2026-04-06", "Wellness_Score": 18},
                {"Athlete": "Ana Lopez", "Date": "2026-04-07", "Wellness_Score": 20},
                {"Athlete": "Ana Lopez", "Date": "2026-04-08", "Wellness_Score": 17},
                {"Athlete": "Ana Lopez", "Date": "2026-04-09", "Wellness_Score": 18},
                {"Athlete": "Bruno Rey", "Date": "2026-04-12", "Wellness_Score": 14},
            ]
        )
        raw_df = pd.DataFrame(
            [
                {
                    "Athlete": "Ana Lopez",
                    "Assigned Date": "2026-04-10",
                    "Exercise": "Back Squat",
                    "stimulus_category": "strength_loaded",
                    "Category": "Dominante de Rodilla",
                    "Result": 80,
                    "Reps": 5,
                    "is_untagged": False,
                    "is_invalid": False,
                },
                {
                    "Athlete": "Ana Lopez",
                    "Assigned Date": "2026-04-10",
                    "Exercise": "Unknown Drill",
                    "stimulus_category": "untagged",
                    "Category": "Unknown Drill",
                    "Result": 15,
                    "Reps": 10,
                    "is_untagged": True,
                    "is_invalid": False,
                },
                {
                    "Athlete": "Ana Lopez",
                    "Assigned Date": "2026-04-11",
                    "Exercise": "Dirty Tag",
                    "stimulus_category": "invalid",
                    "Category": "ju",
                    "Result": 20,
                    "Reps": 8,
                    "is_untagged": False,
                    "is_invalid": True,
                },
                {
                    "Athlete": "Ana Lopez",
                    "Assigned Date": "2026-04-11",
                    "Exercise": "Unknown Jump",
                    "stimulus_category": "untagged",
                    "Category": "Unknown Jump",
                    "Result": 10,
                    "Reps": 4,
                    "is_untagged": True,
                    "is_invalid": False,
                },
                {
                    "Athlete": "Ana Lopez",
                    "Assigned Date": "2026-04-11",
                    "Exercise": "Bench Press",
                    "stimulus_category": "strength_loaded",
                    "Category": "Empuje Horizontal",
                    "Result": 0,
                    "Reps": 6,
                    "is_untagged": False,
                    "is_invalid": False,
                },
                {
                    "Athlete": "Ana Lopez",
                    "Assigned Date": "2026-04-12",
                    "Exercise": "Push Press",
                    "stimulus_category": "strength_loaded",
                    "Category": "Empuje Vertical",
                    "Result": 40,
                    "Reps": 0,
                    "is_untagged": False,
                    "is_invalid": False,
                },
            ]
        )

        report = compute_data_quality_report(
            rpe_df=rpe_df,
            wellness_df=wellness_df,
            completion_df=None,
            raw_df=raw_df,
            maxes_df=None,
            jump_df=pd.DataFrame([{"Athlete": "Ana Lopez", "Date": "2026-03-01", "CMJ_cm": 35}]),
            athletes_list=["Ana Lopez", "Bruno Rey", "Carla Diaz"],
            window_days=10,
            reference_date="2026-04-12",
        )

        athlete_summary = report["athlete_summary"].set_index("Atleta")
        raw_breakdown = report["raw_category_breakdown"].set_index("Categoria")
        raw_summary = report["raw_classification_summary"]
        alerts = report["alerts"]

        # PR W: misma definicion que rpe_coverage (28 d, denominador = sesiones
        # de Raw Workouts). Ana entreno 10, 11 y 12/04 y registro RPE solo el
        # 10; el bienestar no cae en ningun dia de sesion.
        self.assertEqual(int(athlete_summary.loc["Ana Lopez", "Sesiones realizadas"]), 3)
        self.assertEqual(float(athlete_summary.loc["Ana Lopez", "% cobertura sRPE"]), 33.3)
        self.assertEqual(float(athlete_summary.loc["Ana Lopez", "% cobertura Wellness"]), 0.0)
        self.assertEqual(athlete_summary.loc["Ana Lopez", "Semaforo"], "🔴 Rojo")
        # Bruno no tiene Raw Workouts: sin denominador de sesiones no hay % de bienestar.
        self.assertEqual(athlete_summary.loc["Bruno Rey", "Base cobertura sRPE"], "dias calendario")
        self.assertTrue(pd.isna(athlete_summary.loc["Bruno Rey", "% cobertura Wellness"]))
        self.assertEqual(athlete_summary.loc["Bruno Rey", "Semaforo"], "🔴 Rojo")
        self.assertEqual(athlete_summary.loc["Carla Diaz", "Semaforo"], "🔴 Rojo")
        self.assertEqual(int(raw_breakdown.loc["strength_loaded", "Filas"]), 3)
        self.assertEqual(int(raw_breakdown.loc["untagged", "Filas"]), 2)
        self.assertEqual(raw_summary["classified_pct"], 50.0)

        self.assertTrue(any("Carla Diaz - sin sRPE registrado en los ultimos 7 dias" in alert for alert in alerts))
        self.assertTrue(any("Ana Lopez - wellness incompleto respecto a sesiones registradas" in alert for alert in alerts))
        self.assertFalse(any("Bruno Rey - wellness incompleto" in alert for alert in alerts))
        self.assertTrue(any("Raw workouts - 33%" in alert for alert in alerts))
        self.assertTrue(any('Raw workouts - 1 fila(s) con tag invalido ("ju")' in alert for alert in alerts))
        self.assertTrue(any("Raw workouts - 1 fila(s) con Result = 0 en strength_loaded" in alert for alert in alerts))
        self.assertTrue(any("Raw workouts - 1 fila(s) con Reps = 0" in alert for alert in alerts))
        self.assertTrue(any("Evaluaciones - ultimo test hace 42 dias" in alert for alert in alerts))

    def test_alerts_detect_dataset_gap_longer_than_seven_days(self):
        report = compute_data_quality_report(
            rpe_df=pd.DataFrame(
                [
                    {"Athlete": "Ana Lopez", "Date": "2026-04-01", "sRPE": 320},
                    {"Athlete": "Ana Lopez", "Date": "2026-04-12", "sRPE": 350},
                ]
            ),
            wellness_df=None,
            completion_df=None,
            raw_df=None,
            maxes_df=None,
            jump_df=None,
            athletes_list=["Ana Lopez"],
            window_days=14,
            reference_date="2026-04-12",
        )

        self.assertTrue(any("RPE + Tiempo - hueco de 10 dias" in alert for alert in report["alerts"]))

    def test_athlete_summary_keeps_rows_when_wellness_is_missing(self):
        report = compute_data_quality_report(
            rpe_df=pd.DataFrame(
                [
                    {"Athlete": "Ana Lopez", "Date": "2026-04-10", "sRPE": 320},
                    {"Athlete": "Bruno Rey", "Date": "2026-04-09", "sRPE": 280},
                ]
            ),
            wellness_df=None,
            completion_df=None,
            raw_df=None,
            maxes_df=None,
            jump_df=None,
            athletes_list=["Ana Lopez", "Bruno Rey"],
            window_days=10,
            reference_date="2026-04-12",
        )

        athlete_summary = report["athlete_summary"].set_index("Atleta")
        self.assertFalse(athlete_summary.empty)
        self.assertEqual(int(athlete_summary.loc["Ana Lopez", "Dias con Wellness"]), 0)
        # Sin Raw Workouts no hay sesiones: el bienestar no tiene porcentaje.
        self.assertTrue(pd.isna(athlete_summary.loc["Ana Lopez", "% cobertura Wellness"]))
        self.assertEqual(athlete_summary.loc["Ana Lopez", "Ultimo Wellness"], "-")
        self.assertEqual(athlete_summary.loc["Ana Lopez", "Semaforo"], "🔴 Rojo")

    def test_athlete_summary_keeps_rows_when_rpe_is_missing(self):
        report = compute_data_quality_report(
            rpe_df=None,
            wellness_df=pd.DataFrame(
                [
                    {"Athlete": "Ana Lopez", "Date": "2026-04-10", "Wellness_Score": 18},
                    {"Athlete": "Bruno Rey", "Date": "2026-04-09", "Wellness_Score": 15},
                ]
            ),
            completion_df=None,
            raw_df=None,
            maxes_df=None,
            jump_df=None,
            athletes_list=["Ana Lopez", "Bruno Rey"],
            window_days=10,
            reference_date="2026-04-12",
        )

        athlete_summary = report["athlete_summary"].set_index("Atleta")
        self.assertFalse(athlete_summary.empty)
        self.assertEqual(int(athlete_summary.loc["Ana Lopez", "Dias con sRPE"]), 0)
        self.assertEqual(float(athlete_summary.loc["Ana Lopez", "% cobertura sRPE"]), 0.0)
        self.assertEqual(athlete_summary.loc["Ana Lopez", "Ultimo sRPE"], "-")
        self.assertEqual(athlete_summary.loc["Ana Lopez", "Semaforo"], "🔴 Rojo")


class SrpeCoverageBasisTest(unittest.TestCase):
    # 6 semanas, 3 sesiones/semana (lun-mie-vie) segun Raw Workouts. La
    # cobertura es la de rpe_coverage: ultimos 28 dias (12 sesiones).
    DAYS = pd.date_range("2026-08-24", "2026-10-04", freq="D")
    TRAINED = [day for day in DAYS if day.weekday() in (0, 2, 4)]

    def _summary(self, logged_dates, *, with_raw=True):
        rpe_df = pd.DataFrame([{"Athlete": "Mariano Díaz", "Date": day, "sRPE": 450} for day in logged_dates])
        wellness_df = pd.DataFrame([{"Athlete": "Mariano Díaz", "Date": day, "Wellness_Score": 20} for day in logged_dates])
        raw_df = (
            pd.DataFrame([{"Athlete": "mariano diaz", "Assigned Date": day, "Exercise": "Back Squat"} for day in self.TRAINED])
            if with_raw
            else None
        )
        report = compute_data_quality_report(
            rpe_df=rpe_df,
            wellness_df=wellness_df,
            completion_df=None,
            raw_df=raw_df,
            maxes_df=None,
            jump_df=None,
            athletes_list=["Mariano Díaz"],
            window_days=42,
            reference_date="2026-10-04",
        )
        return report["athlete_summary"].set_index("Atleta").loc["Mariano Díaz"]

    def test_perfect_reporting_three_days_a_week_is_full_coverage(self):
        # Con la base calendario esto daba 18/42 = 43% y semaforo rojo.
        row = self._summary(self.TRAINED)

        self.assertEqual(row["Base cobertura sRPE"], "sesiones")
        self.assertEqual(int(row["Sesiones realizadas"]), 12)
        self.assertEqual(float(row["% cobertura sRPE"]), 100.0)
        self.assertEqual(row["Semaforo"], "🟢 Verde")

    def test_partial_reporting_is_measured_against_sessions_done(self):
        row = self._summary(self.TRAINED[::3])

        self.assertEqual(int(row["Dias con sRPE"]), 4)
        self.assertAlmostEqual(float(row["% cobertura sRPE"]), round(4 / 12 * 100, 1))
        self.assertEqual(row["Semaforo"], "🔴 Rojo")

    def test_without_raw_workouts_falls_back_to_calendar_and_says_so(self):
        row = self._summary(self.TRAINED, with_raw=False)

        self.assertEqual(row["Base cobertura sRPE"], "dias calendario")
        self.assertTrue(pd.isna(row["Sesiones realizadas"]))
        self.assertAlmostEqual(float(row["% cobertura sRPE"]), round(12 / 28 * 100, 1))

    def test_same_function_as_rpe_coverage(self):
        from modules.rpe_coverage import registration_by_athlete

        logged = self.TRAINED[::3]
        row = self._summary(logged)
        rpe_df = pd.DataFrame([{"Athlete": "Mariano Díaz", "Date": day, "sRPE": 450} for day in logged])
        wellness_df = pd.DataFrame([{"Athlete": "Mariano Díaz", "Date": day, "Wellness_Score": 20} for day in logged])
        raw_df = pd.DataFrame([{"Athlete": "mariano diaz", "Assigned Date": day, "Exercise": "Back Squat"} for day in self.TRAINED])
        registration = registration_by_athlete(raw_df, rpe_df, wellness_df, "2026-10-04")["mariano diaz"]
        self.assertAlmostEqual(float(row["% cobertura sRPE"]), round(registration.rpe.pct, 1))
        self.assertAlmostEqual(float(row["% cobertura Wellness"]), round(registration.wellness_pct, 1))

    def test_wellness_never_above_100_and_never_blocks_red(self):
        # Caso real anonimizado: 12 dias de bienestar sobre 1 dia con RPE. El
        # "% bienestar" viejo (dias bienestar / dias RPE) daba 1200%.
        trained = self.TRAINED[-12:]
        rpe_df = pd.DataFrame([{"Athlete": "Mariano Díaz", "Date": trained[-1], "sRPE": 450}])
        wellness_df = pd.DataFrame(
            [{"Athlete": "Mariano Díaz", "Date": day, "Wellness_Score": 20} for day in pd.date_range(trained[0], trained[-1])]
        )
        raw_df = pd.DataFrame([{"Athlete": "mariano diaz", "Assigned Date": day, "Exercise": "Back Squat"} for day in trained])
        report = compute_data_quality_report(
            rpe_df=rpe_df, wellness_df=wellness_df, completion_df=None, raw_df=raw_df, maxes_df=None,
            jump_df=None, athletes_list=["Mariano Díaz"], window_days=42, reference_date="2026-10-04",
        )
        row = report["athlete_summary"].set_index("Atleta").loc["Mariano Díaz"]
        self.assertLessEqual(float(row["% cobertura Wellness"]), 100.0)
        self.assertEqual(float(row["% cobertura Wellness"]), 100.0)

        # RPE completo y bienestar en 0: el bienestar no pone rojo.
        rpe_full = pd.DataFrame([{"Athlete": "Mariano Díaz", "Date": day, "sRPE": 450} for day in trained])
        report = compute_data_quality_report(
            rpe_df=rpe_full, wellness_df=None, completion_df=None, raw_df=raw_df, maxes_df=None,
            jump_df=None, athletes_list=["Mariano Díaz"], window_days=42, reference_date="2026-10-04",
        )
        row = report["athlete_summary"].set_index("Atleta").loc["Mariano Díaz"]
        self.assertEqual(float(row["% cobertura sRPE"]), 100.0)
        self.assertNotEqual(row["Semaforo"], "🔴 Rojo")

if __name__ == "__main__":
    unittest.main()
