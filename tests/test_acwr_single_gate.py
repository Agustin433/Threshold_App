"""PR W: un solo gate de ACWR y un solo perfil para todas las vistas del atleta.

Gate unico (`load_monitoring.acwr_reading`, envuelto por
`report_generator.professional_acwr_reading`): el ACWR que se mostraria es el
del ultimo dia entrenado; vale si la cobertura de sRPE de los 28 dias que
terminan ESE dia lo habilita (el gate diario de `calc_acwr`), no la de hoy.
Lo leen la pag. 2 del PDF profe (texto y grafico), el anexo, Atleta >
Recorrido / Carga / Resumen, Hoy y Equipo. El KPI de registro (% de RPE en
los 28 dias hasta hoy) sigue midiendo el habito.

Perfil: el radar de Atleta > Resumen, la tabla de z de la pag. 1 del PDF y
el paso Perfil NM del Recorrido salen de `professional_summary_readings`.

Atletas (sinteticos, los de tests/test_athlete_journey.py mas uno):
- Ignacio: cohorte y RPE al 100%.
- Lucas: RPE en 30% de las sesiones de los ultimos 28 dias; el gate lo
  bloquea desde el 29/10.
- Mateo Corte: entreno hasta el viernes 06/11 con el 70% de RPE en los 28
  dias a esa fecha; a hoy (22/11) su cobertura es 60% y lleva 16 dias sin
  entrenar. Antes de PR W la pag. 2 decia que el ACWR "no se muestra"
  (cobertura de hoy) mientras el anexo mostraba "ACWR al dd/mm"; ahora todas
  las vistas dicen "ACWR al 06/11: x.xx · Sin entrenamientos desde 06/11".
"""

from __future__ import annotations

import ast
import re
import shutil
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

import pandas as pd

from modules import athlete_journey as aj
from modules import professional_summary as psum
from modules import report_generator as rg
from modules.app_clock import frozen_app_now
from modules.jump_analysis import UNCLASSIFIED_NO_SJ_TEXT, unclassified_profile_label
from modules.load_monitoring import acwr_reading, weekly_acwr_points
from tests.test_athlete_journey import COHORT, LOW, SESSIONS, TODAY, production_state

CUT = "Mateo Corte"
CUT_LAST_DAY = pd.Timestamp("2026-11-06")
# Del 19/10 al 30/10 no registra 6 de 10 sesiones; despues registra todo.
CUT_SKIPPED = {pd.Timestamp(day) for day in ("2026-10-20", "2026-10-22", "2026-10-26", "2026-10-27", "2026-10-28", "2026-10-30")}
NOW = TODAY + pd.Timedelta(hours=12)
APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def _cut_frames() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Sesiones lunes a viernes hasta el viernes 06/11 (CUT_SKIPPED sin RPE); despues deja de entrenar."""
    sessions = [day for day in SESSIONS if day <= CUT_LAST_DAY]
    skipped = CUT_SKIPPED
    raw = pd.DataFrame([
        {"Athlete": CUT, "Assigned Date": day, "Completed Date": day, "Exercise Name": "Sentadilla", "Set Number": 1}
        for day in sessions
    ])
    rpe = pd.DataFrame([
        {"Athlete": CUT, "Date": day, "RPE": 6, "Duration_min": 60, "sRPE": 360.0}
        for day in sessions
        if day not in skipped
    ])
    return raw, rpe


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _step(journey: dict, step_id: str) -> dict:
    return next(step for step in journey["steps"] if step["id"] == step_id)


def _nodes(step: dict) -> dict[str, object]:
    return {node["label"]: node["value"] for node in step["nodes"]}


class _GateCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from local_store import build_load_models

        cls._tmp = Path(tempfile.mkdtemp(prefix="acwr_gate_"))
        state = production_state(cls._tmp / "store")
        cut_raw, cut_rpe = _cut_frames()
        state["raw_df"] = pd.concat([state["raw_df"], cut_raw], ignore_index=True)
        state["rpe_df"] = pd.concat([state["rpe_df"], cut_rpe], ignore_index=True)
        state["acwr_dict"], state["mono_dict"] = build_load_models(state["rpe_df"], weeks=None, raw_df=state["raw_df"])
        cls.state = state
        cls.readings: dict[str, dict] = {}
        cls.journeys: dict[str, dict] = {}
        cls.annex: dict[str, str] = {}
        with frozen_app_now(NOW):
            for name in (COHORT, LOW, CUT):
                cls.readings[name] = rg.professional_summary_readings(dict(state), name, today=TODAY)
                cls.journeys[name] = aj.build_athlete_journey(cls.readings[name])
                rows = dict(rg._build_professional_load_tolerance_payload(dict(state), name, {})["rows"])
                cls.annex[name] = str(rows["ACWR EWMA"])

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def _pdf_text(self, athlete: str, pages: slice) -> str:
        from pypdf import PdfReader

        with frozen_app_now(NOW):
            pdf = rg.generate_visual_report_pdf(dict(self.state), athlete, "profe")
        reader = PdfReader(BytesIO(pdf))
        return _squash(" ".join(page.extract_text() or "" for page in reader.pages[pages]))

    def _load_item(self, athlete: str, code: str) -> str | None:
        return next((item.text for item in self.readings[athlete]["load_items"] if item.code == code), None)


class ValueDateCoverageTest(_GateCase):
    """La validez del numero depende de los datos que lo produjeron."""

    def test_cut_athlete_fixture(self) -> None:
        registration = self.readings[CUT]["coverage"]
        self.assertEqual((registration.logged, registration.sessions), (6, 10))  # 60% a hoy
        self.assertFalse(registration.meets)
        acwr = self.readings[CUT]["acwr"]
        self.assertEqual(pd.Timestamp(acwr["date"]), CUT_LAST_DAY)
        self.assertEqual((acwr["coverage"].logged, acwr["coverage"].sessions), (14, 20))  # 70% al 06/11
        self.assertFalse(acwr["gated"])
        self.assertIsNotNone(acwr["value"])

    def test_gate_uses_the_value_date_not_today(self) -> None:
        frame = self.state["acwr_dict"][CUT]
        reading = acwr_reading(frame, TODAY)
        self.assertFalse(reading.gated)
        self.assertEqual(reading.coverage.reference_date, CUT_LAST_DAY)
        self.assertTrue(reading.display_text.startswith("ACWR al 06/11: "), reading.display_text)

    def test_gated_value_is_never_replaced_by_an_older_valid_one(self) -> None:
        reading = acwr_reading(self.state["acwr_dict"][LOW], TODAY)
        self.assertTrue(reading.gated)
        self.assertIsNone(reading.value)
        self.assertIsNone(re.search(r"\d\.\d\d", reading.display_text), reading.display_text)


class SameAcwrEverywhereTest(_GateCase):
    def test_page_two_text_equals_annex_row(self) -> None:
        for athlete in (COHORT, LOW, CUT):
            with self.subTest(athlete=athlete):
                self.assertEqual(self._load_item(athlete, psum.LOAD_ACWR), f"ACWR EWMA: {self.annex[athlete]}.")

    def test_recorrido_and_app_views_equal_the_gate(self) -> None:
        for athlete in (COHORT, LOW, CUT):
            with self.subTest(athlete=athlete):
                node = _nodes(_step(self.journeys[athlete], "carga"))["ACWR"]
                with frozen_app_now(NOW):
                    # Lo que muestran Carga, Hoy, Equipo y Resumen (`_acwr_reading_for`).
                    app_view = rg.professional_acwr_reading(dict(self.state), athlete, reference_date=TODAY)
                self.assertEqual(node, app_view["display"])
                self.assertIn(node, self.annex[athlete])

    def test_cut_athlete_shows_dated_value_in_every_view(self) -> None:
        self.assertTrue(self.annex[CUT].startswith("ACWR al 06/11: "), self.annex[CUT])
        coverage_line = self._load_item(CUT, psum.LOAD_RPE_COVERAGE)
        # El KPI de registro sigue igual: mide el habito a hoy.
        self.assertTrue(coverage_line.startswith("RPE registrado en 60% de las sesiones de 28 días (6 de 10)."))
        self.assertNotIn("no se muestran", coverage_line)
        page_two = self._pdf_text(CUT, slice(0, 4))
        self.assertIn(_squash(f"ACWR EWMA: {self.annex[CUT]}")[:60], page_two)
        self.assertNotIn("no se muestran", page_two)

    def test_low_coverage_is_blocked_in_every_view(self) -> None:
        # PR X: el motivo del gate a su fecha (ultimo dia entrenado, 20/11).
        reason = "RPE en 30% de las sesiones al 20/11 (6/20), mínimo 70%"
        self.assertEqual(self.annex[LOW], f"No calculable ({reason})")
        node = _nodes(_step(self.journeys[LOW], "carga"))["ACWR"]
        self.assertEqual(node, reason)
        hoy = " ".join(_step(self.journeys[LOW], "hoy")["lines"])
        self.assertIn(f"ACWR EWMA: {self.annex[LOW]}.", hoy)
        # El pedido de registro (con la proyeccion) aparece una vez, en la linea
        # del registro y no dentro del motivo del ACWR.
        items = " ".join(item.text for item in self.readings[LOW]["load_items"])
        self.assertEqual(items.count("Registrá tu RPE"), 1)
        self.assertNotIn("Registrá tu RPE", self.annex[LOW])

    def test_app_has_no_second_acwr_gate(self) -> None:
        source = APP_PATH.read_text(encoding="utf-8")
        for forbidden in ("acwr_display_text(", "acwr_unavailable_reason(", "coverage_from_acwr_frame(",
                          "_weekly_acwr_display(", "_acwr_reason_text("):
            self.assertNotIn(forbidden, source)
        self.assertGreaterEqual(source.count("_acwr_reading_for("), 2)  # definicion + Hoy
        # Carga, Equipo y la columna de Hoy leen la fachada del PDF (que usa el gate unico).
        self.assertGreaterEqual(source.count("_load_readout_for("), 4)


class WeeklyChartTest(_GateCase):
    """Grafico de la pag. 2: ACWR solo en las semanas que el gate habilita, sin interpolar."""

    BLOCKED_WEEKS = [pd.Timestamp(day) for day in ("2026-10-26", "2026-11-02", "2026-11-09", "2026-11-16")]

    def test_lucas_has_no_points_in_blocked_weeks(self) -> None:
        weekly = self.readings[LOW]["weekly"].set_index("week_start")
        for week in self.BLOCKED_WEEKS:
            self.assertTrue(pd.isna(weekly.loc[week, "acwr"]), f"semana {week:%d/%m}")
        self.assertTrue(pd.notna(weekly.loc[pd.Timestamp("2026-10-19"), "acwr"]))

    def test_week_point_is_its_last_training_day_through_the_gate(self) -> None:
        frame = self.state["acwr_dict"][LOW]
        # 28/10 era valido (95%), pero la semana cierra el viernes 30/10 bloqueada: sin punto.
        day = frame[pd.to_datetime(frame["Date"]) == pd.Timestamp("2026-10-28")].iloc[0]
        self.assertTrue(pd.notna(day["ACWR_EWMA"]))
        self.assertNotIn(pd.Timestamp("2026-10-26"), weekly_acwr_points(frame, [pd.Timestamp("2026-10-26")], TODAY))
        # Semana valida: el punto es el viernes entrenado, no el domingo de descanso.
        friday = frame[pd.to_datetime(frame["Date"]) == pd.Timestamp("2026-10-23")].iloc[0]
        points = weekly_acwr_points(frame, [pd.Timestamp("2026-10-19")], TODAY)
        self.assertAlmostEqual(points[pd.Timestamp("2026-10-19")], float(friday["ACWR_EWMA"]))

    def test_current_week_point_equals_the_displayed_value(self) -> None:
        weekly = self.readings[COHORT]["weekly"]
        current = weekly[weekly["in_progress"]].iloc[0]
        self.assertAlmostEqual(float(current["acwr"]), float(self.readings[COHORT]["acwr"]["value"]))

    def test_chart_trace_has_gaps_not_lines(self) -> None:
        from charts.professional_summary_charts import ACWR_LABEL, chart_summary_weekly_load

        weekly = self.readings[LOW]["weekly"]
        figure = chart_summary_weekly_load(weekly, theme=rg._build_report_chart_theme(), mode="screen")
        trace = next(trace for trace in figure.data if trace.name == ACWR_LABEL)
        self.assertFalse(trace.connectgaps)
        blocked = [index for index, week in enumerate(weekly["week_start"]) if pd.Timestamp(week) in self.BLOCKED_WEEKS]
        self.assertTrue(blocked)
        for index in blocked:
            self.assertTrue(pd.isna(trace.y[index]))


    def test_annex_chart_uses_the_same_weekly_points(self) -> None:
        """El grafico de carga del anexo (load_chart) dibuja los mismos puntos que la pag. 2."""
        from charts.report_charts import weekly_load_frame

        for athlete in (COHORT, LOW):
            with self.subTest(athlete=athlete):
                weekly_model = self.state["acwr_dict"][athlete]
                summary = self.readings[athlete]["weekly"].set_index("week_start")["acwr"]
                weekly_load = pd.DataFrame({"week_start": summary.index, "weekly_sRPE": 1000.0, "sessions_done": 5})
                annex = weekly_load_frame(weekly_load, weekly_model, weeks=None).set_index("week_start")["acwr_ewma"]
                for week, value in summary.items():
                    if pd.isna(value):
                        self.assertTrue(pd.isna(annex.loc[week]), f"{athlete} {week:%d/%m}")
                    else:
                        self.assertAlmostEqual(float(annex.loc[week]), float(value))


class ProfileContractTest(_GateCase):
    """Radar de Resumen == tabla de z del PDF == Perfil NM del Recorrido."""

    def test_resumen_radar_equals_pdf_table_and_recorrido(self) -> None:
        readings = self.readings[COHORT]
        view = psum.neuromuscular_profile_view(readings)
        with frozen_app_now(NOW):
            composite = rg._build_professional_composite_profile_payload(dict(self.state), COHORT)
        pdf_rows = rg.radar_fallback_rows(composite["profile_row"])
        self.assertEqual(view["status"], psum.PROFILE_VIEW_OK)
        self.assertEqual(view["z_rows"], pdf_rows)
        nodes = _nodes(_step(self.journeys[COHORT], "perfil_nm"))
        for row in view["z_rows"][: aj.MAX_PROFILE_AXES]:
            self.assertEqual(nodes[row["Variable"]], row["Comparación"])
        page_one = self._pdf_text(COHORT, slice(0, 3))
        for row in view["z_rows"]:
            self.assertIn(row["Comparación"].split(" ")[0], page_one)

    def test_resumen_tab_reads_the_summary_readings(self) -> None:
        tree = ast.parse(APP_PATH.read_text(encoding="utf-8"))
        function = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_render_athlete_summary_tab"
        )
        calls = {
            node.func.id for node in ast.walk(function)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        self.assertIn("professional_summary_readings", calls)
        self.assertIn("neuromuscular_profile_view", calls)
        # El radar viejo leia el jump_df de sesion (sin profile_df: sin z de cohorte).
        self.assertNotIn("build_profile_radar_row", calls)
        self.assertNotIn("build_jump_feedback_lines", calls)
        self.assertNotIn("chart_radar", calls)


class UnclassifiedProfileTextTest(_GateCase):
    def test_label_says_sj_is_missing_in_pdf_and_recorrido(self) -> None:
        composite = self.readings[COHORT]["composite_profile"]
        self.assertEqual(composite["profile_label"], UNCLASSIFIED_NO_SJ_TEXT)
        step = _step(self.journeys[COHORT], "perfil_nm")
        self.assertEqual(_nodes(step)["Perfil"], UNCLASSIFIED_NO_SJ_TEXT)
        self.assertIn(UNCLASSIFIED_NO_SJ_TEXT, step["lines"])
        page_one = self._pdf_text(COHORT, slice(0, 1))
        self.assertIn(f"{UNCLASSIFIED_NO_SJ_TEXT}.", page_one)
        self.assertNotIn("Patrón: Patrón", page_one)
        self.assertNotIn("Sin patrón definido", self._pdf_text(COHORT, slice(0, None)))

    def test_rule_only_applies_with_z_and_without_sj(self) -> None:
        row = self.readings[COHORT]["profile_row"]
        self.assertEqual(unclassified_profile_label("UNCLASSIFIED", "Sin patrón definido", row), UNCLASSIFIED_NO_SJ_TEXT)
        with_sj = row.copy()
        with_sj["SJ_cm"] = 40.0
        with_sj["EUR"] = 1.15
        self.assertEqual(unclassified_profile_label("UNCLASSIFIED", "Sin patrón definido", with_sj), "Sin patrón definido")
        self.assertEqual(unclassified_profile_label("A", "Reactivo", row), "Reactivo")
        no_z = pd.Series({"CMJ_cm": 40.0})
        self.assertEqual(unclassified_profile_label("UNCLASSIFIED", "Sin patrón definido", no_z), "Sin patrón definido")


if __name__ == "__main__":
    unittest.main()
