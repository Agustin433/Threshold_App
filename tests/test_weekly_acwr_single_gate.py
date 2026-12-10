"""El ACWR semanal de local_store (alertas, tabla semanal) sale del gate unico.

Antes `_build_weekly_load_summary` tomaba la ultima fila del frame diario de la
semana: el domingo del calendario, aunque no se hubiera entrenado, y sin el
gate de cobertura. Ahora: el ultimo dia ENTRENADO de la semana, vacio si el
gate lo bloquea, igual que `load_monitoring.weekly_acwr_gate`.
"""

from __future__ import annotations

import unittest

import pandas as pd

import local_store
from modules.load_monitoring import weekly_acwr_gate
from tests.test_acwr_single_gate import _GateCase


class WeeklyAcwrSingleGateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        _GateCase.setUpClass()
        cls.state = dict(_GateCase.state)

    @classmethod
    def tearDownClass(cls) -> None:
        _GateCase.tearDownClass()

    def test_weekly_load_uses_last_trained_day_and_gate(self) -> None:
        rpe = self.state["rpe_df"]
        acwr_dict, _ = local_store.build_load_models(rpe)
        weekly = local_store._build_weekly_load_summary(rpe, acwr_dict=acwr_dict)
        self.assertFalse(weekly.empty)
        checked = 0
        for athlete, acwr_df in acwr_dict.items():
            gate = weekly_acwr_gate(acwr_df).set_index("week_start")
            rows = weekly[weekly["Athlete"].eq(local_store.normalize_athlete_name(athlete))]
            for _, row in rows.iterrows():
                week = pd.Timestamp(row["week_start"]).normalize()
                if week not in gate.index:
                    self.assertTrue(pd.isna(row["ACWR_EWMA_last"]))
                    continue
                expected = gate.loc[week]
                with self.subTest(athlete=athlete, week=f"{week:%d/%m}"):
                    self.assertEqual(pd.Timestamp(row["ACWR_date_last"]), pd.Timestamp(expected["date"]))
                    # Nunca el domingo si el domingo no se entreno.
                    self.assertLess(pd.Timestamp(row["ACWR_date_last"]).day_of_week, 5)
                    if expected["gated"]:
                        self.assertTrue(pd.isna(row["ACWR_EWMA_last"]))
                        self.assertTrue(str(row["ACWR_reason_last"]))
                    else:
                        self.assertAlmostEqual(float(row["ACWR_EWMA_last"]), float(expected["value"]))
                    checked += 1
        self.assertGreater(checked, 10)


if __name__ == "__main__":
    unittest.main()
