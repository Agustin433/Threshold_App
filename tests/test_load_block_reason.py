"""PR X: el motivo del bloqueo de la carga es el que decidio el gate, a SU fecha.

Casos reales anonimizados (tests/load_block_cases.py; reloj 10/12/2026):

- A (historial corto): registra el 100% de sus sesiones desde el 13/11. Su
  ACWR esta bloqueado por historial (25 de 28 dias). Antes, "Carga:", la
  lectura final y el anexo decian "No evaluable: cobertura insuficiente" y
  "RPE en 100% (minimo 70%)... Con cobertura baja...".
- B (dejo de entrenar): ultima sesion 19/11; al 19/11 su RPE estaba en 3 de 9
  sesiones (33%) y el gate bloqueo el ACWR. A hoy su RPE de 28 dias es 3/3
  (100%). Antes el texto mezclaba el 100% de hoy con un bloqueo del 19/11 y
  pedia "Registrá tu RPE" a alguien que no entrena.

Una sola funcion (`report_generator.athlete_load_block`) da el motivo; lo
consumen pag. 2, ejecutivo, lectura final, disponibilidad, Hoy, Atleta >
Carga y bienestar (tarjeta "Lectura de carga"), Resumen, Recorrido y Equipo.
Ademas: el grafico diario marca las sesiones sin RPE, una semana cerrada no
proyecta y la semana en curso no tiene monotonia ni strain.
"""

from __future__ import annotations

import json
import unittest

import pandas as pd

from modules import report_generator as rg
from modules.load_monitoring import BLOCK_INACTIVE, BLOCK_SHORT_HISTORY
from modules.app_clock import frozen_app_now
from tests import load_block_cases as cases
from tests.test_dashboard_load_contract import (
    _ContractCase,
    _GenericChecks,
    _hoy_table,
    _plain,
    _row,
    _texts,
)

HISTORY_REASON = "Historial de RPE corto (25 de 28 días): ACWR desde ~10/12 si seguís registrando"
STOPPED_TEXT = "Sin entrenamientos desde 19/11"
STOPPED_GATE = "RPE en 33% de las sesiones al 19/11 (3/9), mínimo 70%"
FORBIDDEN_A = ("cobertura insuficiente", "con cobertura baja", "rpe en 100%")
FORBIDDEN_B = ("rpe en 100%", "registra tu rpe", "cobertura insuficiente", "con cobertura baja")


class LoadBlockContractTest(_GenericChecks, _ContractCase):
    NOW = cases.NOW
    ATHLETES = cases.ATHLETES

    @classmethod
    def _seed(cls, local_store) -> None:
        local_store.save_dataset("rpe_df", cases.rpe_frame())
        local_store.save_dataset("raw_df", cases.raw_frame())

    # ── el motivo unico ──────────────────────────────────────────────
    def test_history_case_says_short_history_everywhere(self) -> None:
        readout = self.readout[cases.HISTORY]
        self.assertEqual(readout["block"], rg.LoadBlock(BLOCK_SHORT_HISTORY, HISTORY_REASON, ""))
        self.assertEqual(readout["rpe_pct"], 100)  # el KPI del habito, en su propia linea
        self.assertEqual(readout["load_line"], f"{HISTORY_REASON}.")
        self.assertEqual(readout["acwr"]["text"], HISTORY_REASON)
        self.assertTrue(readout["final_reading"].startswith(f"{HISTORY_REASON}."))
        pdf = " ".join(self.pdf[cases.HISTORY])
        for text in (pdf, _plain(readout["final_reading"]), _plain(readout["load_line"])):
            for forbidden in FORBIDDEN_A:
                self.assertNotIn(forbidden, text)
        for page in (self.pdf[cases.HISTORY][1], self._pdf_exec(cases.HISTORY)):
            self.assertIn(_plain(f"Carga: {HISTORY_REASON}."), page)
        self.assertIn(_plain(f"Lectura final {HISTORY_REASON}."), self._pdf_annex(cases.HISTORY))
        # El motivo de confianza tambien es el del gate, sin proyeccion.
        self.assertIn("historial de rpe corto (25 de 28 dias)", self._pdf_exec(cases.HISTORY))
        # "Cambio vs semana previa" es la comparacion semanal, nunca el motivo del ACWR.
        annex = self._pdf_annex(cases.HISTORY)
        self.assertRegex(annex, r"cambio vs semana previa [-+]\d+\.\d%")
        self.assertNotIn("cambio vs semana previa no calculable", annex)

    def test_stopped_case_says_it_stopped_with_the_gate_detail(self) -> None:
        readout = self.readout[cases.STOPPED]
        self.assertEqual(readout["block"], rg.LoadBlock(BLOCK_INACTIVE, STOPPED_TEXT, STOPPED_GATE))
        self.assertEqual(readout["rpe_pct"], 100)  # 3/3 a hoy: no explica el bloqueo
        self.assertEqual(readout["load_line"], f"{STOPPED_TEXT}.")
        self.assertEqual(readout["final_reading"], f"{STOPPED_TEXT}. Último ACWR no calculable: {STOPPED_GATE}.")
        self.assertEqual(readout["acwr"]["text"], f"{STOPPED_TEXT} (último ACWR no calculable: {STOPPED_GATE})")
        self.assertEqual(readout["register_text"], "")
        pdf = " ".join(self.pdf[cases.STOPPED])
        for text in (pdf, _plain(readout["final_reading"]), _plain(readout["acwr"]["text"])):
            for forbidden in FORBIDDEN_B:
                self.assertNotIn(forbidden, text)
        for page in (self.pdf[cases.STOPPED][1], self._pdf_exec(cases.STOPPED), self._pdf_annex(cases.STOPPED)):
            self.assertIn(_plain(STOPPED_TEXT), page)
        self.assertIn(_plain(STOPPED_GATE), self._pdf_annex(cases.STOPPED))
        # La semana previa de B tuvo 2 de 3 sesiones sin RPE: no comparable.
        self.assertIn("cambio vs semana previa no comparable", self._pdf_annex(cases.STOPPED))

    def test_availability_does_not_repeat_the_load_reading(self) -> None:
        with frozen_app_now(self.NOW):
            for athlete in (cases.HISTORY, cases.STOPPED):
                internal = rg._build_professional_internal_load_context(dict(self.state), athlete)
                wellness_context = rg._professional_wellness_context(dict(self.state), athlete)
                compatibility = str(
                    rg._build_professional_wellness_availability_payload(
                        dict(self.state), athlete, {}, internal, wellness_context
                    )["compatibility"]
                )
                with self.subTest(athlete=athlete):
                    block = self.readout[athlete]["block"]
                    self.assertNotIn(block.text, compatibility)
                    self.assertNotIn("Carga:", compatibility)
                    self.assertNotIn("cobertura insuficiente", compatibility)

    # ── dashboard ─────────────────────────────────────────────────────
    def test_dashboard_never_uses_todays_coverage_as_the_reason(self) -> None:
        for athlete, forbidden in ((cases.HISTORY, FORBIDDEN_A), (cases.STOPPED, FORBIDDEN_B)):
            for tab in ("Resumen", "Carga y bienestar", "Recorrido"):
                with self.subTest(athlete=athlete, tab=tab):
                    self._athlete_tab(athlete, tab)
                    text = _texts(self.at)
                    for phrase in forbidden:
                        if phrase == "rpe en 100%":
                            # El KPI del habito ("RPE: 100% de las sesiones") si aparece; nunca como motivo.
                            self.assertNotIn("rpe en 100% de las sesiones de 28 dias (minimo 70%)", text)
                        else:
                            self.assertNotIn(phrase, text)

    def test_daily_chart_marks_sessions_without_rpe(self) -> None:
        self._athlete_tab(cases.STOPPED, "Carga y bienestar")
        specs = [json.loads(element.proto.spec) for element in self.at.get("plotly_chart")]
        traces = [trace for spec in specs for trace in spec.get("data", []) if trace.get("name") == "Sesión sin RPE"]
        self.assertEqual(len(traces), 1, [trace.get("name") for spec in specs for trace in spec.get("data", [])])
        marked = pd.to_datetime(pd.Series(traces[0]["x"])).dt.normalize().tolist()
        self.assertEqual(marked, list(cases.STOPPED_NO_RPE))
        self.assertIn("10 sesion(es) completadas en teambuildr sin rpe", _texts(self.at))

    def test_hoy_current_week(self) -> None:
        """Semana en curso: el bloqueo es un solo mensaje; sin monotonia ni strain."""
        self._view("Hoy")
        table = _hoy_table(self.at)
        history = _row(table, cases.HISTORY)
        self.assertEqual(history["_span"], f"{HISTORY_REASON}.")
        control = _row(table, cases.CONTROL)
        self.assertIsNone(control["_span"])
        self._assert_hoy_current_row(control, self.readout[cases.CONTROL])
        self.assertTrue(table[table["Atleta"].astype(str).str.startswith(cases.STOPPED)].empty)
        self.assertNotIn("semana analizada (", _texts(self.at))  # sin el caption del rango doble

    def test_hoy_closed_weeks_have_no_projection(self) -> None:
        for athlete in cases.ATHLETES:
            with self.subTest(athlete=athlete):
                readout = self.readout[athlete]
                row = self._hoy_week_row(athlete, readout["week_label"])
                self._assert_hoy_closed_row(row, readout)
        # A en la semana cerrada 30/11: el motivo de esa fecha, sin "ACWR desde ~".
        row = self._hoy_week_row(cases.HISTORY, "30/11/2026 - 06/12/2026")
        self.assertTrue(str(row["_span"] or row["ACWR EWMA (contexto)"]).startswith("Historial de RPE corto ("))
        self._view("Hoy")
        self.at.selectbox(key="decision_week").set_value(self.at.selectbox(key="decision_week").options[0]).run()

    def test_week_monotony_strain_only_for_closed_weeks(self) -> None:
        with frozen_app_now(self.NOW):
            current = rg.week_monotony_strain(dict(self.state), cases.CONTROL, pd.Timestamp("2026-12-07"), 3)
            closed = rg.week_monotony_strain(dict(self.state), cases.CONTROL, pd.Timestamp("2026-11-30"), 5)
        self.assertEqual(current, (rg.MONOTONY_OPEN_WEEK_TEXT, rg.MONOTONY_OPEN_WEEK_TEXT))
        self.assertTrue(all(value.replace(".", "", 1).isdigit() for value in closed), closed)


if __name__ == "__main__":
    unittest.main()
