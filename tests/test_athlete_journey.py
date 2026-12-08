"""Recorrido del atleta (Atleta > Recorrido): datos puros del grafo por pasos.

El recorrido no calcula nada nuevo: arma 6 pasos (perfil, bienestar,
evaluacion, perfil neuromuscular, carga, hoy) con las mismas funciones que
usan el resumen profe y el reporte atleta. Regla de la app: sin dato, el paso
queda INSUFFICIENT con el motivo escrito; nunca un numero inventado.
"""

from __future__ import annotations

import json
import re
import unittest
from datetime import datetime

import pandas as pd

from modules import athlete_journey as aj
from modules.jump_analysis import _prepare_jump_df
from modules.measurement_eras import ERA_INVOLUTION_STRAPS, ERA_VALKYRIA_STRAPS

NOW = datetime(2026, 11, 16, 12, 0)
TODAY = pd.Timestamp(NOW).normalize()
NAME = "Ignacio De La Vega"
STEP_IDS = ["perfil", "bienestar", "evaluacion", "perfil_nm", "carga", "hoy"]


def _take(name: str, date: str, device: str, *, flight_ms: float, dj_cm: float, tc_ms: float, imtp_n: float,
          bw: float = 80.0) -> dict:
    height = round(9.81 * (flight_ms / 1000) ** 2 / 8 * 100, 2)
    return {
        "Athlete": name, "Date": date, "Source": "platform", "Device": device, "BW_kg": bw,
        "CMJ_cm": height, "CMJ_flight_ms": flight_ms, "DJ_cm": dj_cm, "DJ_tc_ms": tc_ms,
        "DJ_drop_height_cm": 30.0, "IMTP_N": imtp_n,
    }


def _jump_history() -> tuple[pd.DataFrame, pd.DataFrame]:
    takes, names = [], []
    for index in range(9):
        name = f"Par {index:02d}"
        names.append(name)
        takes.append(_take(name, "2026-10-10", ERA_INVOLUTION_STRAPS, flight_ms=520.0 + 8 * index,
                           dj_cm=26.0 + index, tc_ms=230.0 - 4 * index, imtp_n=3000.0 + 60 * index))
    takes += [
        _take(NAME, "2026-05-20", ERA_VALKYRIA_STRAPS, flight_ms=570.0, dj_cm=33.0, tc_ms=206.0, imtp_n=3235.0, bw=86.9),
        _take(NAME, "2026-10-08", ERA_INVOLUTION_STRAPS, flight_ms=614.0, dj_cm=36.0, tc_ms=178.0, imtp_n=3491.0, bw=87.5),
    ]
    names.append(NAME)
    profiles = pd.DataFrame(
        [{"Athlete": n, "Sexo": "Masculino", "Deporte": "Fútbol", "Nivel": "Recreativo"} for n in names]
    )
    prepared = _prepare_jump_df(pd.DataFrame(takes), profiles)
    return prepared[prepared["Athlete"] == NAME].sort_values("Date"), profiles


def _full_inputs() -> dict[str, object]:
    history, profiles = _jump_history()
    weeks = pd.date_range("2026-09-28", "2026-11-09", freq="7D")
    rpe = pd.DataFrame([{"Athlete": NAME, "Date": (w + pd.Timedelta(days=1)).strftime("%Y-%m-%d"), "RPE": 7,
                         "Duration_min": 60, "sRPE": 420.0} for w in weeks[:2]])
    raw = pd.DataFrame([{"Athlete": NAME, "Fecha_sesion": (w + pd.Timedelta(days=d)).strftime("%Y-%m-%d"),
                         "Exercise Name": "Sentadilla", "Reps": 5, "Result": 100.0}
                        for w in weeks[:5] for d in (0, 2)])
    days = pd.date_range("2026-07-01", "2026-11-12", freq="4D")
    wellness = pd.DataFrame([{"Athlete": NAME, "Date": d.strftime("%Y-%m-%d"), "Sueno_hs": 7.5 + (d.day % 3) * 0.3,
                              "Estres": 4, "Dolor": 2, "Wellness_Score": 21.0 + (d.day % 4)} for d in days])
    profile_row = profiles[profiles["Athlete"] == NAME].iloc[-1].copy()
    profile_row["Objetivo_primario"] = "Potencia"
    return {
        "profile_row": profile_row, "jump_history": history, "wellness_df": wellness,
        "rpe_df": rpe, "raw_df": raw, "acwr_df": None,
    }


def _step(journey: dict, step_id: str) -> dict:
    return next(step for step in journey["steps"] if step["id"] == step_id)


class JourneyShapeTests(unittest.TestCase):
    def test_six_steps_in_fixed_order(self) -> None:
        journey = aj.build_athlete_journey(NAME, today=TODAY, **_full_inputs())
        self.assertEqual([step["id"] for step in journey["steps"]], STEP_IDS)
        for step in journey["steps"]:
            self.assertIn(step["status"], {aj.STATUS_OK, aj.STATUS_INSUFFICIENT})
            self.assertTrue(step["title"])
            self.assertIsInstance(step["lines"], list)
            self.assertIsInstance(step["nodes"], list)

    def test_payload_is_json_serializable(self) -> None:
        journey = aj.build_athlete_journey(NAME, today=TODAY, **_full_inputs())
        json.dumps(journey)

    def test_athlete_name_travels_with_the_payload(self) -> None:
        journey = aj.build_athlete_journey(NAME, today=TODAY, **_full_inputs())
        self.assertEqual(journey["athlete"], NAME)


class JourneyWithDataTests(unittest.TestCase):
    def setUp(self) -> None:
        self.journey = aj.build_athlete_journey(NAME, today=TODAY, **_full_inputs())

    def test_profile_step_uses_profile_fields(self) -> None:
        step = _step(self.journey, "perfil")
        self.assertEqual(step["status"], aj.STATUS_OK)
        values = {node["label"]: node["value"] for node in step["nodes"]}
        self.assertEqual(values["Deporte"], "Fútbol")
        self.assertEqual(values["Objetivo"], "Potencia")

    def test_evaluation_step_shows_last_take_with_units_and_date(self) -> None:
        step = _step(self.journey, "evaluacion")
        self.assertEqual(step["status"], aj.STATUS_OK)
        values = {node["label"]: node["value"] for node in step["nodes"]}
        self.assertRegex(values["CMJ"], r"^\d+\.\d cm$")
        self.assertIn("08/10/2026", " ".join(step["lines"]))

    def test_evaluation_step_reports_changes_vs_previous(self) -> None:
        step = _step(self.journey, "evaluacion")
        self.assertTrue(any("CMJ" in line and "→" in line for line in step["lines"]))

    def test_wellness_step_uses_personal_band(self) -> None:
        step = _step(self.journey, "bienestar")
        self.assertEqual(step["status"], aj.STATUS_OK)
        self.assertIn("/30", " ".join(step["lines"]))

    def test_load_step_reports_weekly_srpe(self) -> None:
        step = _step(self.journey, "carga")
        self.assertEqual(step["status"], aj.STATUS_OK)
        self.assertTrue(any("Sesiones completadas" in line for line in step["lines"]))

    def test_today_step_collects_alerts_from_other_steps(self) -> None:
        step = _step(self.journey, "hoy")
        # Ignacio cruza de era (Valkyria -> Involution): la alerta del resumen profe llega a Hoy.
        self.assertTrue(any("protocolo" in line.lower() or "era" in line.lower() for line in step["lines"]))


class JourneyWithoutDataTests(unittest.TestCase):
    def setUp(self) -> None:
        self.journey = aj.build_athlete_journey(
            "Sin Datos", today=TODAY, profile_row=None, jump_history=None,
            wellness_df=None, rpe_df=None, raw_df=None, acwr_df=None,
        )

    def test_every_data_step_is_insufficient(self) -> None:
        for step_id in STEP_IDS[:-1]:
            self.assertEqual(_step(self.journey, step_id)["status"], aj.STATUS_INSUFFICIENT, step_id)

    def test_no_value_is_invented(self) -> None:
        for step in self.journey["steps"]:
            for node in step["nodes"]:
                self.assertIsNone(node["value"], (step["id"], node))

    def test_insufficient_steps_say_why(self) -> None:
        for step_id in STEP_IDS[:-1]:
            lines = " ".join(_step(self.journey, step_id)["lines"])
            self.assertRegex(lines, re.compile(r"\bSin\b|\bsin\b"), step_id)

    def test_today_step_lists_what_is_missing(self) -> None:
        lines = " ".join(_step(self.journey, "hoy")["lines"])
        self.assertIn("evaluación", lines.lower())


if __name__ == "__main__":
    unittest.main()
