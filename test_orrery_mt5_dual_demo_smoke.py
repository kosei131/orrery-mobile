from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest

from orrery_mt5_dual_demo_smoke import probe, SYMBOLS


class DualSmokeTest(unittest.TestCase):
    def setUp(self):
        path = tempfile.TemporaryDirectory()
        self.addCleanup(path.cleanup)
        self.output = Path(path.name) / "fresh"
        self.end = datetime(2026, 11, 17, 14, 10, tzinfo=timezone.utc)
        self.calls = []
        self.ident = object()
        self.specs = dict.fromkeys(SYMBOLS, "verified")
        self.mode = None

    def account(self, _):
        if self.mode == "real":
            raise ValueError("Broker-reported DEMO required")
        return self.ident

    def spec(self, _, symbol):
        return self.specs[symbol]

    def history(self, _, **kw):
        self.calls.append(kw)
        symbol = kw["symbol"]
        if self.mode == "switch":
            self.ident = object()
        if self.mode == "spec":
            self.specs["USDJPY"] = "changed"
        if self.mode == "missing" and symbol == "USDJPY":
            raise ValueError("raw internal failure")
        return dict(status="HISTORY_SAVED_REVIEW_REQUIRED", symbol=symbol, rows=20,
                    execution_allowed=self.mode == "unsafe", backtest_ready=False)

    def run_probe(self, **extra):
        kw = dict(output=self.output, end=self.end, now=self.end, account=self.account,
                  spec=self.spec, history=self.history)
        return probe(object(), **(kw | extra))

    def test_common_window_and_no_trade(self):
        got = self.run_probe()
        self.assertEqual(got["status"], "BOTH_HISTORY_SAMPLES_SAVED")
        self.assertEqual([r["symbol"] for r in self.calls], list(SYMBOLS))
        self.assertTrue(all(r["start"] == self.end - timedelta(minutes=10)
                            and r["end"] == self.end for r in self.calls))
        self.assertEqual(got, json.loads((self.output / "dual_demo_smoke.json").read_text()))
        for key in ("execution_allowed", "fees_verified", "bar_coverage_verified",
                    "backtest_ready", "profitability_evaluated"):
            self.assertIs(got[key], False)

    def test_missing_leg_is_blocked(self):
        self.mode = "missing"
        got = self.run_probe()
        self.assertEqual(got["status"], "BLOCKED_INCOMPLETE_PAIR")
        self.assertEqual(got["symbols"]["USDJPY"]["status"], "HISTORY_NOT_READY")
        self.assertNotIn("raw internal failure", str(got))

    def test_refuses_unsafe_child(self):
        self.mode = "unsafe"
        self.assertEqual(self.run_probe()["status"], "BLOCKED_INCOMPLETE_PAIR")

    def test_refuses_real_before_capture(self):
        self.mode = "real"
        with self.assertRaises(ValueError):
            self.run_probe()
        self.assertEqual(self.calls, [])
        self.assertFalse(self.output.exists())

    def test_refuses_account_changes(self):
        self.mode = "switch"
        with self.assertRaises(ValueError):
            self.run_probe()
        self.assertEqual(len(self.calls), 1)
        self.assertFalse((self.output / "dual_demo_smoke.json").exists())

    def test_refuses_other_symbol_spec_change(self):
        self.mode = "spec"
        with self.assertRaises(ValueError):
            self.run_probe()
        self.assertEqual(len(self.calls), 1)
        self.assertFalse((self.output / "dual_demo_smoke.json").exists())

    def test_refuses_future_or_non_utc_or_microseconds(self):
        for end in (self.end + timedelta(seconds=1), self.end.replace(tzinfo=None),
                    self.end.replace(microsecond=1)):
            with self.assertRaises(ValueError):
                self.run_probe(end=end)
        self.assertFalse(self.output.exists())

    def test_no_overwrite(self):
        self.output.mkdir()
        keep = self.output / "dual_demo_smoke.json"
        keep.write_text("original")
        with self.assertRaises(FileExistsError):
            self.run_probe()
        self.assertEqual(keep.read_text(), "original")
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
