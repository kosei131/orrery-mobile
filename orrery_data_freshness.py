# SPDX-License-Identifier: GPL-3.0-only
"""Compare observed candle clocks to request time, without inferring sessions."""
from datetime import datetime, timezone
from math import isfinite

STEPS = {'5m': 300, '15m': 900, '4H': 14400}


def summarize(snapshot, now):
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError('Aware request time required')
    at = now.timestamp()
    if not isfinite(at):
        raise ValueError('Finite request time required')
    mode = snapshot.get('status')
    rows = []
    for chart in snapshot.get('charts', []):
        row = dict(symbol=chart.get('symbol'), timeframe=chart.get('timeframe'),
                   last_close_utc=None, calendar_age_seconds=None,
                   status='NO_VERIFIED_CLOSE_CLOCK')
        step = STEPS.get(chart.get('timeframe'))
        bars = chart.get('bars')
        if (mode in ('PUBLIC_HISTORY_RESEARCH', 'READ_ONLY_DEMO') and step
                and chart.get('status') == 'CLOSED_BARS_AVAILABLE' and bars):
            try:
                opened = bars[-1]['time']
                if type(opened) not in (int, float) or not isfinite(opened) or opened % step:
                    raise ValueError('Invalid candle clock')
                closed = opened + step
                declared = datetime.fromisoformat(chart['last_close_utc'].replace('Z', '+00:00'))
                if declared.utcoffset() is None or declared.timestamp() != closed:
                    raise ValueError('Close clock disagrees with candle')
                if closed > at:
                    row['status'] = 'FUTURE_CLOSE_REJECTED'
                else:
                    row.update(last_close_utc=datetime.fromtimestamp(closed, timezone.utc).isoformat(),
                               calendar_age_seconds=at-closed,
                               status='OFFLINE_ARCHIVE' if mode == 'PUBLIC_HISTORY_RESEARCH'
                               else 'OBSERVED_DEMO_CLOSE_ONLY')
            except (KeyError, TypeError, ValueError, OverflowError, OSError):
                pass
        rows.append(row)
    return dict(requested_at_utc=now.astimezone(timezone.utc).isoformat(),
                source_mode=mode, charts=rows, live_market_verified=False,
                session_calendar_verified=False, execution_allowed=False,
                limitation='Calendar age only. Server polling is not price renewal; closures and missing data are not distinguished.')
