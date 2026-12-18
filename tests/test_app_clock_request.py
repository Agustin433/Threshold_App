"""Hora por contexto para un servicio (fase 0, PR 2).

`request_app_now` fija la hora solo en el contexto actual (ContextVar), con
prioridad sobre `frozen_app_now`, que sigue congelando todo el proceso (lo
necesitan AppTest y los tests, que leen la hora desde otro hilo).
"""
from __future__ import annotations

import threading
import unittest
from datetime import datetime, timezone

import pandas as pd

from modules import app_clock
from modules.app_clock import app_now, app_today, frozen_app_now, request_app_now


def _in_thread(fn):
    box: dict[str, object] = {}
    worker = threading.Thread(target=lambda: box.setdefault("value", fn()))
    worker.start()
    worker.join(10)
    return box["value"]


class RequestClockTest(unittest.TestCase):
    def test_request_clock_sets_and_restores(self):
        with request_app_now("2026-11-30 09:15"):
            self.assertEqual(app_now(), pd.Timestamp("2026-11-30 09:15"))
            self.assertEqual(app_today(), pd.Timestamp("2026-11-30"))
        self.assertIsNone(app_clock._request_utc.get())
        real = pd.Timestamp.now(tz=app_clock.APP_TIMEZONE).tz_localize(None)
        self.assertLess(abs((app_now() - real).total_seconds()), 5)

    def test_request_clock_uses_argentina_time(self):
        # 22:00 en Argentina = 01:00 UTC del dia siguiente: "hoy" sigue siendo el local.
        with request_app_now(datetime(2026, 10, 28, 22, 0)):
            self.assertEqual(app_clock._utc_now(), datetime(2026, 10, 29, 1, 0, tzinfo=timezone.utc))
            self.assertEqual(app_today(), pd.Timestamp("2026-10-28"))

    def test_request_clock_wins_over_frozen_and_restores_it(self):
        with frozen_app_now("2026-11-01 10:00"):
            with request_app_now("2026-12-24 08:00"):
                self.assertEqual(app_now(), pd.Timestamp("2026-12-24 08:00"))
            self.assertEqual(app_now(), pd.Timestamp("2026-11-01 10:00"))

    def test_frozen_clock_is_still_process_wide(self):
        # AppTest corre el script en otro hilo: la hora congelada se tiene que ver ahi.
        with frozen_app_now("2026-11-01 10:00"):
            self.assertEqual(_in_thread(app_now), pd.Timestamp("2026-11-01 10:00"))

    def test_request_clock_does_not_leak_to_other_threads(self):
        with frozen_app_now("2026-11-01 10:00"), request_app_now("2026-12-24 08:00"):
            self.assertEqual(_in_thread(app_now), pd.Timestamp("2026-11-01 10:00"))

    def test_concurrent_requests_keep_their_own_time(self):
        barrier = threading.Barrier(2)
        seen: dict[str, pd.Timestamp] = {}

        def _request(name: str, moment: str) -> None:
            with request_app_now(moment):
                barrier.wait(5)
                seen[name] = app_now()
                barrier.wait(5)

        workers = [
            threading.Thread(target=_request, args=("a", "2026-11-02 07:00")),
            threading.Thread(target=_request, args=("b", "2026-11-09 19:30")),
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(10)
        self.assertEqual(seen, {"a": pd.Timestamp("2026-11-02 07:00"), "b": pd.Timestamp("2026-11-09 19:30")})

    def test_cache_signature_day_follows_request_clock(self):
        from modules import derived_cache

        with request_app_now("2026-11-30 23:59:59"):
            before_midnight = derived_cache._app_day()
        with request_app_now("2026-12-01 00:00:00"):
            after_midnight = derived_cache._app_day()
        self.assertEqual(before_midnight, "2026-11-30 00:00:00")
        self.assertEqual(after_midnight, "2026-12-01 00:00:00")


if __name__ == "__main__":
    unittest.main()
