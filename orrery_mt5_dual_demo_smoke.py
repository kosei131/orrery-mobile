"""Run bounded, read-only history checks for XAUUSD and USDJPY on one DEMO session."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

SYMBOLS = ("XAUUSD", "USDJPY")


def probe(mt5, *, output, end, now, account, spec, history):
    for x in (end, now):
        if not isinstance(x, datetime) or x.utcoffset() != timedelta(0) or x.microsecond:
            raise ValueError("Whole-second UTC required")
    if end > now:
        raise ValueError("Historical window required")
    identity = account(mt5)
    baseline = {s: spec(mt5, s) for s in SYMBOLS}

    def verify():
        if account(mt5) != identity or any(spec(mt5, s) != baseline[s] for s in SYMBOLS):
            raise ValueError("Account or specification changed")

    verify()
    output = Path(output)
    output.mkdir()  # never overwrite a previous run
    start = end - timedelta(minutes=10)
    receipts = {}
    for symbol in SYMBOLS:
        verify()
        try:
            item = history(mt5, output=output / symbol, symbol=symbol,
                           start=start, end=end, now=now)
        except ValueError:
            item = None  # Preserve child files but do not expose exception/account details.
        verify()
        if (not isinstance(item, dict) or item.get("symbol") != symbol
                or type(item.get("rows")) is not int or item["rows"] <= 0
                or item.get("execution_allowed") is not False
                or item.get("backtest_ready") is not False
                or item.get("status") != "HISTORY_SAVED_REVIEW_REQUIRED"):
            receipts[symbol] = {"status": "HISTORY_NOT_READY"}
        else:
            receipts[symbol] = {"status": "HISTORY_SAVED_REVIEW_REQUIRED",
                                "rows": item["rows"]}
    captured = all(v["status"] == "HISTORY_SAVED_REVIEW_REQUIRED" for v in receipts.values())
    result = dict(
        status="BOTH_HISTORY_SAMPLES_SAVED" if captured else "BLOCKED_INCOMPLETE_PAIR",
        start_utc=start.isoformat(), end_utc=end.isoformat(), symbols=receipts,
        bar_coverage_verified=False, fees_verified=False, backtest_ready=False,
        profitability_evaluated=False, execution_allowed=False,
    )
    # Last marker; a raised integrity check leaves no pair receipt.
    verify()
    with (output / "dual_demo_smoke.json").open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2, sort_keys=True, allow_nan=False)
        f.write("\n")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--terminal-path", required=True)
    parser.add_argument("--end-utc", required=True, help="Example: 2026-11-17T14:10:00Z")
    parser.add_argument("--output", required=True, help="New output folder, with an existing parent")
    args = parser.parse_args(argv)
    mt5 = None
    try:
        if sys.platform != "win32" or sys.version_info[:2] != (3, 12):
            raise ValueError("Windows Python 3.12 required")
        end = datetime.fromisoformat(args.end_utc)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        if end.utcoffset() != timedelta(0) or end.microsecond or end > now:
            raise ValueError("Whole-second historical UTC required")
        import MetaTrader5 as mt5
        from lsr03_mt5_pilot import _account, _spec
        from orrery_mt5_history_check import check_history
        if not mt5.initialize(args.terminal_path, timeout=30000):
            raise ValueError("Terminal unavailable")
        result = probe(mt5, output=args.output, end=end, now=now,
                       account=_account, spec=_spec, history=check_history)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["status"] == "BOTH_HISTORY_SAMPLES_SAVED" else 2
    except Exception:
        print("BLOCKED: Demo history smoke check did not complete. No orders were sent.")
        return 1
    finally:
        if mt5 is not None:
            mt5.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
