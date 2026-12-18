"""Nadie lee el reloj del sistema en threshold_engine/ (fase 0, PR 1).

Misma regla que test_app_clock.test_no_raw_clock_calls_outside_app_clock,
extendida al paquete nuevo (ese test recorre otras carpetas y no se modifica).
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

RAW_CLOCK = re.compile(
    r"datetime\.now\(|Timestamp\.now\(|Timestamp\.today\(|date\.today\(|datetime\.today\("
    r"|utcnow\(|utcfromtimestamp\("
    r"|Timestamp\(\s*[\"'](?:now|today)[\"']|to_datetime\(\s*[\"'](?:now|today)[\"']"
    r"|time\.time\(\)"
)


class EngineClockGuardTest(unittest.TestCase):
    def test_engine_package_exists(self):
        self.assertTrue((ROOT / "threshold_engine" / "__init__.py").is_file())

    def test_no_raw_clock_calls_in_engine(self):
        offenders = []
        for path in sorted((ROOT / "threshold_engine").rglob("*.py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if RAW_CLOCK.search(line) and not line.lstrip().startswith("#"):
                    offenders.append(f"{path.relative_to(ROOT)}:{number}")
        self.assertEqual(offenders, [], "Usar modules.app_clock (app_now/app_today) en lugar del reloj del sistema")

    def test_pattern_catches_raw_clock_calls(self):
        for line in ("x = datetime.now()", "pd.Timestamp.today()", "pd.to_datetime('now')", "t = time.time()"):
            self.assertIsNotNone(RAW_CLOCK.search(line), line)
        for line in ("app_now()", "app_today()", "time.monotonic()", "time.perf_counter()"):
            self.assertIsNone(RAW_CLOCK.search(line), line)


if __name__ == "__main__":
    unittest.main()
