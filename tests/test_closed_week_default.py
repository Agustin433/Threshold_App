"""Hoy usa por defecto la ULTIMA SEMANA CERRADA, no la semana en curso.

La carga semanal (sRPE) y las sesiones son sumas: una semana en curso
(lunes a hoy) contra la anterior completa siempre "cae". Con fecha fija
(`frozen_app_now`) y datos sinteticos (`seed_store` + completion con fecha):

a) jueves: el selector arranca en la semana cerrada, Asistencia sin "Bajo" de
   la semana parcial y alertas de carga/adherencia sobre la semana cerrada;
b) eligiendo la semana en curso: valores, sin deltas ni estados, y el texto
   "En curso: se compara al cerrar";
c) lunes: ninguna alerta de carga ni de adherencia sale de la semana en curso;
d) sin semanas cerradas: la en curso sin comparacion y con aviso;
e) dashboard = PDF profe: misma semana ("last_complete_week") y mismo sRPE.
"""

from __future__ import annotations

import html
import importlib
import os
import re
import shutil
import sys
import unittest
import uuid
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

import pandas as pd
from streamlit.testing.v1 import AppTest

import modules.alerts as alerts_module
from modules.alerts import build_alert_feed
from modules.app_clock import frozen_app_now
from modules.week_scope import (
    NO_CLOSED_WEEK_NOTICE,
    OPEN_WEEK_COMPARISON_TEXT,
    default_week,
    is_closed_week,
    last_closed_week_start,
)

ROOT = Path(__file__).resolve().parent.parent
APP_PY = ROOT / "app.py"
TMP_ROOT = Path(__file__).resolve().parent / ".tmp_closed_week"

THURSDAY = "2026-12-10 12:00"
MONDAY = "2026-12-07 12:00"
CURRENT_WEEK = pd.Timestamp("2026-12-07")
CLOSED_WEEK = pd.Timestamp("2026-11-30")
LOW_ATHLETE = "Bruno Alvarez"  # adherencia baja real en la semana cerrada
FLAT_ATHLETE = "Ana Lopez"  # misma carga todos los dias de la semana en curso


def _seed(store: Path, now: str, *, days_back: int = 40, n_athletes: int = 6) -> None:
    """Store sintetico: seed_store + completion con fecha + Ana sin variabilidad en el parcial."""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import benchmark_views
    finally:
        sys.path.pop(0)
    with frozen_app_now(now):
        benchmark_views.seed_store(store, n_athletes=n_athletes, days_back=days_back, raw_rows=None, maxes_rows=60)
    today = pd.Timestamp(now).normalize()
    week = today - pd.Timedelta(days=today.weekday())
    closed = week - pd.Timedelta(days=7)
    athletes = sorted(pd.read_csv(store / "rpe_history.csv")["Athlete"].astype(str).unique())
    rows = []
    for day in pd.date_range(today - pd.Timedelta(days=days_back), today, freq="D"):
        if day.weekday() not in (0, 2, 4) and day != today:
            continue
        for athlete in athletes:
            completed = 1
            if day == today:
                completed = 0  # asignada hoy, todavia sin completar: artefacto de semana parcial
            elif athlete == LOW_ATHLETE and closed <= day <= closed + pd.Timedelta(days=6) and day.weekday() in (2, 4):
                completed = 0
            rows.append({"Athlete": athlete, "Date": day.strftime("%Y-%m-%d"), "Assigned": 1, "Completed": completed})
    pd.DataFrame(rows).to_csv(store / "completion_history.csv", index=False)
    rpe = pd.read_csv(store / "rpe_history.csv")
    keep = ~((rpe["Athlete"] == FLAT_ATHLETE) & (pd.to_datetime(rpe["Date"]) >= week))
    flat = [{"Athlete": FLAT_ATHLETE, "Date": d.strftime("%Y-%m-%d"), "RPE": 5, "Duration_min": 80, "sRPE": 400.0}
            for d in pd.date_range(week, today, freq="D")]
    pd.concat([rpe[keep], pd.DataFrame(flat)], ignore_index=True).to_csv(store / "rpe_history.csv", index=False)


def _hoy_table(at: AppTest) -> pd.DataFrame:
    src = next(str(m.value) for m in at.markdown if 'data-table="hoy-carga-semanal"' in str(m.value))
    head = [html.unescape(h) for h in re.findall(r"<th>(.*?)</th>", src)]
    rows = []
    for tr in re.findall(r"<tr>(.*?)</tr>", src.split("<tbody>")[1]):
        cells = [html.unescape(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr)]
        rows.append(cells + [None] * (len(head) - len(cells)))
    return pd.DataFrame(rows, columns=head)


def _frames(at: AppTest) -> list[pd.DataFrame]:
    out = []
    for element in at.dataframe:
        value = element.value
        out.append(value.data if hasattr(value, "data") else value)
    return out


def _texts(at: AppTest) -> str:
    return " ".join(str(e.value) for e in [*at.markdown, *at.caption, *at.info, *at.warning])


class _AppCase(unittest.TestCase):
    NOW = THURSDAY
    DAYS_BACK = 40

    @classmethod
    def setUpClass(cls) -> None:
        cls._stack = ExitStack()
        cls._original = os.environ.get("THRESHOLD_STORE_DIR")
        cls.tmp = TMP_ROOT / uuid.uuid4().hex[:8]
        store = cls.tmp / "store"
        store.mkdir(parents=True)
        os.environ["THRESHOLD_STORE_DIR"] = str(store)
        _seed(store, cls.NOW, days_back=cls.DAYS_BACK)
        import local_store

        importlib.reload(local_store)
        cls.feeds: list[list[dict]] = []
        original_feed = alerts_module.build_alert_feed

        def _spy(**kwargs):
            feed = original_feed(**kwargs)
            cls.feeds.append(feed)
            return feed

        cls._stack.enter_context(frozen_app_now(cls.NOW))
        cls._stack.enter_context(mock.patch.object(alerts_module, "build_alert_feed", _spy))
        cls.at = AppTest.from_file(str(APP_PY), default_timeout=300).run()
        assert not cls.at.exception, cls.at.exception

    @classmethod
    def tearDownClass(cls) -> None:
        cls._stack.close()
        if cls._original is None:
            os.environ.pop("THRESHOLD_STORE_DIR", None)
        else:
            os.environ["THRESHOLD_STORE_DIR"] = cls._original
        shutil.rmtree(cls.tmp, ignore_errors=True)
        if TMP_ROOT.exists() and not any(TMP_ROOT.iterdir()):
            TMP_ROOT.rmdir()

    def _attendance(self) -> pd.DataFrame:
        return next(f for f in _frames(self.at) if any(str(c).startswith("Sesiones semana") for c in f.columns))

    def _load_adherence_alerts(self) -> list[dict]:
        return [a for a in self.feeds[-1] if a.get("category") in ("load_risk", "adherence")]

    def _select_current_week(self) -> None:
        box = self.at.selectbox(key="decision_week")
        index = next(i for i, label in enumerate(box.options) if "en curso" in str(label))
        box.select_index(index).run()
        self.assertFalse(self.at.exception, self.at.exception)


_CARD = re.compile(
    r'<div class="th-eyebrow">([^<]+)</div><div class="th-card-value">([^<]*)</div><div class="th-card-detail">([^<]*)</div>'
)


class _ReferenceWeekChecks:
    """Para jueves y lunes: tarjetas de Hoy y coherencia con el PDF profe."""

    def _cards(self) -> dict[str, tuple[str, str]]:
        grid = next(str(m.value) for m in self.at.markdown if 'class="th-card-grid"' in str(m.value))
        return {html.unescape(t): (html.unescape(v), html.unescape(d)) for t, v, d in _CARD.findall(grid)}

    def test_load_and_adherence_cards_show_the_closed_week(self):
        """a) "Carga semanal" y "Adherencia" de Hoy: la semana cerrada, no la parcial."""
        from modules.athlete_report import completed_sessions

        cards = self._cards()
        weekly_team = self.at.session_state["weekly_summaries"]["weekly_team"].copy()
        weekly_team["week_start"] = pd.to_datetime(weekly_team["week_start"]).dt.normalize()
        team_row = weekly_team.loc[weekly_team["week_start"].eq(CLOSED_WEEK)].iloc[-1]
        load_value, load_detail = cards["Carga semanal"]
        self.assertEqual(load_value, f"{float(team_row['team_sRPE_sum']):,.0f} UA")
        self.assertTrue(load_detail.startswith("Semana 30/11 - 06/12 ·"), load_detail)

        raw = self.at.session_state["raw_df"]
        athletes = sorted(raw["Athlete"].dropna().astype(str).str.strip().unique())
        closed_sessions = sum(
            completed_sessions(raw, a, window_start=CLOSED_WEEK, window_end=CLOSED_WEEK + pd.Timedelta(days=6))
            for a in athletes
        )
        _, adherence_detail = cards["Adherencia"]
        self.assertIn(f"semana 30/11 - 06/12: {closed_sessions}", adherence_detail)
        self.assertNotIn("esta semana", adherence_detail)

    def test_dashboard_week_and_srpe_match_the_pdf(self):
        """e) misma semana que analysis_scope "last_complete_week" del PDF y mismo sRPE."""
        from modules import report_generator as rg

        keys = ("jump_df", "rpe_df", "wellness_df", "completion_df", "raw_df", "maxes_df", "acwr_dict", "mono_dict",
                "weekly_summaries", "athlete_profile_df", "rep_load_df")
        state = {key: self.at.session_state[key] for key in keys if key in self.at.session_state}
        dashboard_week = pd.Timestamp(self.at.selectbox(key="decision_week").value).normalize()
        self.assertEqual(dashboard_week, CLOSED_WEEK)
        table = _hoy_table(self.at)
        checked = 0
        for _, row in table.iterrows():
            athlete = str(row["Atleta"]).split("  ")[0]
            context = rg._build_professional_internal_load_context(dict(state), athlete)
            with self.subTest(athlete=athlete):
                self.assertEqual(context["analysis_scope"], "last_complete_week")
                self.assertEqual(pd.Timestamp(context["analysis_week_start"]).normalize(), dashboard_week)
                self.assertEqual(row["sRPE semana (reportado)"], f"{context['last_week_total']:.0f}")
                checked += 1
        self.assertGreater(checked, 0)


class ThursdayDefaultTest(_ReferenceWeekChecks, _AppCase):
    """a) y e): jueves, semana en curso lun-jue y la anterior completa."""

    def test_selector_defaults_to_last_closed_week(self):
        self.assertEqual(pd.Timestamp(self.at.selectbox(key="decision_week").value).normalize(), CLOSED_WEEK)

    def test_attendance_has_no_partial_week_drop(self):
        attendance = self._attendance()
        self.assertIn("Estado", attendance.columns)
        self.assertNotIn("Bajo", attendance["Estado"].astype(str).tolist())
        self.assertNotIn("Comparación", attendance.columns)

    def test_load_and_adherence_alerts_come_from_the_closed_week(self):
        alerts = self._load_adherence_alerts()
        self.assertTrue(alerts, "el escenario tiene una adherencia baja real en la semana cerrada")
        for alert in alerts:
            self.assertEqual(pd.Timestamp(alert["meta"]["week_start"]).normalize(), CLOSED_WEEK, alert["message"])
        self.assertEqual({a["athlete"] for a in alerts if a["category"] == "adherence"}, {LOW_ATHLETE})
        # La "monotonia sin variabilidad" de Ana es de los 4 dias del parcial: no sale.
        self.assertFalse([a for a in alerts if a["category"] == "load_risk"])

    def test_navy_panel_uses_the_closed_week_with_previous_bar(self):
        from modules import hoy_component

        captured = []
        with mock.patch.object(hoy_component, "render_hoy_panel", lambda payload, key="hoy_panel": captured.append(payload)):
            self.at.run()
        bars = captured[-1]["bars"]
        self.assertIn("30/11 - 06/12", bars["legend"])
        self.assertNotIn(OPEN_WEEK_COMPARISON_TEXT, bars["legend"])
        self.assertTrue(all(row["prev"] is not None for row in bars["rows"]))

class ThursdayCurrentWeekSelectedTest(_AppCase):
    """b) eligiendo la semana en curso: valores sin comparacion."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        box = cls.at.selectbox(key="decision_week")
        index = next(i for i, label in enumerate(box.options) if "en curso" in str(label))
        box.select_index(index).run()
        assert not cls.at.exception, cls.at.exception

    def test_selected_week_is_the_current_one(self):
        self.assertEqual(pd.Timestamp(self.at.selectbox(key="decision_week").value).normalize(), CURRENT_WEEK)

    def test_weekly_load_shows_values_without_deltas(self):
        table = _hoy_table(self.at)
        self.assertFalse(table.empty)
        self.assertTrue(table["sRPE semana (reportado)"].str.fullmatch(r"\d+").all(), table["sRPE semana (reportado)"])
        self.assertEqual(set(table["Delta sRPE"]), {OPEN_WEEK_COMPARISON_TEXT})

    def test_attendance_shows_sessions_without_states(self):
        attendance = self._attendance()
        self.assertEqual(list(attendance.columns), ["Atleta", "Sesiones semana (en curso)", "Comparación"])
        self.assertEqual(set(attendance["Comparación"]), {OPEN_WEEK_COMPARISON_TEXT})
        self.assertTrue((pd.to_numeric(attendance["Sesiones semana (en curso)"]) > 0).all())
        for frame in _frames(self.at):
            for label in ("Bajo", "Regular", "Sin registro"):
                self.assertNotIn(label, frame.astype(str).values.ravel().tolist())

    def test_open_week_text_and_no_delta_metric(self):
        self.assertIn(OPEN_WEEK_COMPARISON_TEXT, _texts(self.at))
        labels = [str(m.label) for m in self.at.metric]
        self.assertIn("Promedio sRPE equipo (reportado)", labels)
        self.assertNotIn("Delta promedio vs semana anterior", labels)

    def test_navy_panel_shows_only_the_current_bar(self):
        from modules import hoy_component

        captured = []
        with mock.patch.object(hoy_component, "render_hoy_panel", lambda payload, key="hoy_panel": captured.append(payload)):
            self.at.run()
        bars = captured[-1]["bars"]
        self.assertIn("(en curso)", bars["legend"])
        self.assertIn(OPEN_WEEK_COMPARISON_TEXT, bars["legend"])
        self.assertTrue(bars["rows"])
        self.assertTrue(all(row["prev"] is None for row in bars["rows"]))


class MondayTest(_ReferenceWeekChecks, _AppCase):
    """c) lunes: la semana en curso tiene 1 dia."""

    NOW = MONDAY

    def test_selector_defaults_to_last_closed_week(self):
        self.assertEqual(pd.Timestamp(self.at.selectbox(key="decision_week").value).normalize(), CLOSED_WEEK)

    def test_no_load_or_adherence_alert_from_the_current_week(self):
        for alert in self._load_adherence_alerts():
            self.assertNotEqual(pd.Timestamp(alert["meta"]["week_start"]).normalize(), CURRENT_WEEK, alert["message"])
        self.assertFalse([a for a in self._load_adherence_alerts() if "07/12" in str(a["message"])])

    def test_hoy_title_does_not_count_partial_week_alerts(self):
        """c) el titulo cuenta las alertas ejecutivas, y ninguna de carga/adherencia es del parcial."""
        from modules.alerts import select_executive_alerts
        from modules.hoy_component import hoy_title

        executive = select_executive_alerts(self.feeds[-1], limit=5)
        for alert in executive:
            if alert["category"] in ("load_risk", "adherence"):
                self.assertEqual(pd.Timestamp(alert["meta"]["week_start"]).normalize(), CLOSED_WEEK, alert["message"])
        hero = next(str(m.value) for m in self.at.markdown if 'class="module-header module-header--hero"' in str(m.value))
        title = re.findall(r'class="module-title">([^<]+)<', hero)[0]
        self.assertEqual(title, hoy_title(executive)[0])
        # La adherencia baja real (semana cerrada) cuenta; la sesion de hoy sin completar no.
        self.assertIn(LOW_ATHLETE, {a["athlete"] for a in executive if a["severity"] == "danger"})


class NoClosedWeekTest(_AppCase):
    """d) solo hay datos de la semana en curso."""

    # jueves 10/12 - 2 dias = martes 08/12: el seed fecha el completado de Raw
    # Workouts 0-1 dia antes, asi ninguna sesion cae en la semana anterior.
    DAYS_BACK = 2

    def test_current_week_is_shown_without_comparison_and_with_notice(self):
        self.assertEqual(pd.Timestamp(self.at.selectbox(key="decision_week").value).normalize(), CURRENT_WEEK)
        self.assertIn(NO_CLOSED_WEEK_NOTICE, " ".join(str(e.value) for e in self.at.info))
        table = _hoy_table(self.at)
        self.assertEqual(set(table["Delta sRPE"]), {OPEN_WEEK_COMPARISON_TEXT})
        self.assertIn(OPEN_WEEK_COMPARISON_TEXT, _texts(self.at))
        for frame in _frames(self.at):
            self.assertNotIn("Bajo", frame.astype(str).values.ravel().tolist())

    def test_no_weekly_alert_from_the_partial_week(self):
        self.assertFalse(self._load_adherence_alerts())


class AlertFeedDefaultWeekTest(unittest.TestCase):
    """c) en `build_alert_feed` sin week_start: nunca la semana en curso."""

    def _weekly(self, monotony_status_current: str) -> dict[str, pd.DataFrame]:
        return {
            "weekly_load": pd.DataFrame([
                {"Athlete": "Ana", "week_start": CLOSED_WEEK, "is_current_week": False, "weekly_sRPE": 2400.0,
                 "monotony": 1.2, "monotony_status": "standard"},
                {"Athlete": "Ana", "week_start": CURRENT_WEEK, "is_current_week": True, "weekly_sRPE": 400.0,
                 "monotony": None, "monotony_status": monotony_status_current},
            ])
        }

    def _completion(self) -> pd.DataFrame:
        return pd.DataFrame([
            {"Athlete": "Ana", "Date": CLOSED_WEEK + pd.Timedelta(days=d), "Assigned": 1, "Completed": 1}
            for d in (0, 2, 4)
        ] + [{"Athlete": "Ana", "Date": CURRENT_WEEK, "Assigned": 1, "Completed": 0}])

    def test_monday_partial_week_does_not_alert(self):
        feed = build_alert_feed(
            weekly_summaries=self._weekly("zero_variability"),
            completion_df=self._completion(),
            reference_date=pd.Timestamp("2026-12-07"),
        )
        self.assertFalse([a for a in feed if a["category"] in ("load_risk", "adherence")])

    def test_closed_week_still_alerts(self):
        weekly = self._weekly("standard")
        weekly["weekly_load"].loc[0, "monotony_status"] = "zero_variability"
        completion = self._completion()
        completion.loc[completion["Date"].eq(CLOSED_WEEK + pd.Timedelta(days=2)), "Completed"] = 0
        feed = build_alert_feed(weekly_summaries=weekly, completion_df=completion, reference_date=pd.Timestamp("2026-12-10"))
        weeks = {(a["category"], pd.Timestamp(a["meta"]["week_start"])) for a in feed if a["category"] in ("load_risk", "adherence")}
        self.assertEqual(weeks, {("load_risk", CLOSED_WEEK), ("adherence", CLOSED_WEEK)})

    def test_explicit_week_start_is_unchanged(self):
        feed = build_alert_feed(
            weekly_summaries=self._weekly("zero_variability"),
            completion_df=self._completion(),
            reference_date=pd.Timestamp("2026-12-10"),
            week_start=CURRENT_WEEK,
        )
        self.assertTrue([a for a in feed if a["category"] == "load_risk"])


class WeekScopeTest(unittest.TestCase):
    def test_sunday_is_still_open(self):
        self.assertFalse(is_closed_week(CURRENT_WEEK, pd.Timestamp("2026-12-13")))
        self.assertTrue(is_closed_week(CURRENT_WEEK, pd.Timestamp("2026-12-14")))
        self.assertEqual(last_closed_week_start(pd.Timestamp("2026-12-13")), CLOSED_WEEK)

    def test_default_week(self):
        weeks = [CURRENT_WEEK, CLOSED_WEEK, CLOSED_WEEK - pd.Timedelta(days=7)]
        self.assertEqual(default_week(weeks, pd.Timestamp("2026-12-10")), (CLOSED_WEEK, True))
        self.assertEqual(default_week([CURRENT_WEEK], pd.Timestamp("2026-12-10")), (CURRENT_WEEK, False))
        self.assertEqual(default_week([], pd.Timestamp("2026-12-10")), (None, False))


if __name__ == "__main__":
    unittest.main()
