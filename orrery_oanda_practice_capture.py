# SPDX-License-Identifier: GPL-3.0-only
"""Bounded, explicit OANDA practice-only candle capture. No account/order API."""
import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import time
import urllib.request
from urllib.parse import urlencode

BASE = 'https://api-fxpractice.oanda.com'
FRAMES = {'M5': 300, 'M15': 900, 'H4': 14400}
LIMIT = 4*1024*1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('Redirect refused')


def utc(text):
    if not isinstance(text, str) or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.0{1,9})?(?:Z|\+00:00)', text):
        raise ValueError('Exact whole-second UTC required')
    return datetime.fromisoformat(text.replace('Z', '+00:00'))


def decode(raw, frame, now, count):
    if frame not in FRAMES or type(count) is not int or not 1 <= count <= 500:
        raise ValueError('Bounded supported frame required')
    if not isinstance(now, datetime) or now.utcoffset() != timedelta(0):
        raise ValueError('UTC request time required')
    if not isinstance(raw, bytes) or not 0 < len(raw) <= LIMIT:
        raise ValueError('Bounded response required')
    def reject(*args):
        raise ValueError('Non-finite JSON forbidden')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result: raise ValueError('Duplicate JSON field')
            result[key] = value
        return result
    page = json.loads(raw, parse_constant=reject, object_pairs_hook=unique)
    if (not isinstance(page, dict) or set(page) != {'instrument','granularity','candles'}
            or page['instrument'] != 'XAU_USD' or page['granularity'] != frame
            or not isinstance(page['candles'], list) or len(page['candles']) > count):
        raise ValueError('Exact Gold candle response required')
    rows = []; prior = None; incomplete = 0
    for c in page['candles']:
        if not isinstance(c, dict) or set(c) != {'time','complete','volume','bid','ask'}:
            raise ValueError('Exact Bid/Ask candle fields required')
        opened = utc(c['time']); stamp = int(opened.timestamp())
        if stamp % FRAMES[frame] or (prior is not None and stamp <= prior):
            raise ValueError('UTC grid, duplicate or order violation')
        prior = stamp
        if type(c['complete']) is not bool or type(c['volume']) is not int or c['volume'] < 0:
            raise ValueError('Invalid completeness/volume')
        prices = {}
        for side in ('bid','ask'):
            values = c[side]
            if not isinstance(values, dict) or set(values) != {'o','h','l','c'}:
                raise ValueError('Exact OHLC fields required')
            try:
                if any(not isinstance(v,str) or not re.fullmatch(r'\d{1,7}(?:\.\d{1,9})?',v) for v in values.values()):
                    raise ValueError('Bounded decimal strings required')
                p = {k: Decimal(v) for k,v in values.items()}
            except InvalidOperation:
                raise ValueError('Invalid decimal price') from None
            if not (all(Decimal('0.000001') <= v <= 1000000 for v in p.values())
                    and p['l'] <= min(p['o'],p['c']) <= max(p['o'],p['c']) <= p['h']):
                raise ValueError('Invalid OHLC')
            prices[side] = p
        if any(prices['ask'][k] < prices['bid'][k] for k in ('o','h','l','c')):
            raise ValueError('Crossed Bid/Ask')
        if opened > now:
            raise ValueError('Future open forbidden')
        if not c['complete']:
            incomplete += 1
            continue
        if opened + timedelta(seconds=FRAMES[frame]) > now:
            raise ValueError('Future close marked complete')
        rows.append(c)
    if not rows:
        raise ValueError('No confirmed Bid/Ask candles')
    gaps = sum(int((utc(b['time'])-utc(a['time'])).total_seconds()) != FRAMES[frame]
               for a,b in zip(rows,rows[1:]))
    return dict(instrument='XAU_USD',granularity=frame,candles=rows), dict(
        returned=len(page['candles']),confirmed=len(rows),incomplete_not_used=incomplete,
        discontinuities=gaps,first_open_utc=rows[0]['time'],last_open_utc=rows[-1]['time'],
        last_close_utc=(utc(rows[-1]['time'])+timedelta(seconds=FRAMES[frame])).isoformat())


def validate_request(account, token, frame, now, count):
    if not isinstance(account,str) or not re.fullmatch(r'\d{3}-\d{3}-\d{7}-\d{3}',account):
        raise ValueError('Explicit practice account ID required')
    if not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9_-]{20,256}',token):
        raise ValueError('Explicit practice token required')
    if not isinstance(now,datetime) or now.utcoffset()!=timedelta(0):
        raise ValueError('UTC request time required')
    if type(count) is not int or not 1<=count<=500:raise ValueError('Count must be 1..500')
    if frame not in FRAMES:raise ValueError('Unsupported frame')


def request_page(account, token, frame, now, count):
    validate_request(account,token,frame,now,count)
    query=urlencode(dict(price='BA',granularity=frame,count=count,to=now.isoformat(),
                         smooth='false',dailyAlignment=0,alignmentTimezone='UTC'))
    url=f'{BASE}/v3/accounts/{account}/instruments/XAU_USD/candles?{query}'
    req=urllib.request.Request(url,method='GET',headers={'Authorization':'Bearer '+token,
        'Accept-Datetime-Format':'RFC3339','Accept':'application/json'})
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=20) as response:
        if response.geturl()!=url: raise ValueError('Unexpected destination')
        return response.read(LIMIT+1)


def capture(output, *, account, token, now, count=120, download=request_page):
    # No account enumeration, environment-file scanning, configurable host or live mode.
    validate_request(account,token,'M5',now,count)
    output=Path(output)
    if output.exists() or output.is_symlink():raise FileExistsError('New output directory required')
    prepared=[]
    for frame in FRAMES:
        # Exactly three sequential GETs; no retries and stop immediately on errors.
        if prepared:
            time.sleep(0.6)  # Stay below two new connections/second, including fast responses.
        raw=download(account,token,frame,now,count)
        page,audit=decode(raw,frame,now,count)
        prepared.append((frame,raw,page,audit))
    # Persist only validated whitelisted market data; no URL/account/token/errors.
    output.mkdir()
    receipt=dict(status='PRACTICE_CANDLES_CAPTURED_NOT_STRATEGY_VALIDATED',
        source='OANDA_PRACTICE_API',source_host=BASE,observed_at_utc=now.isoformat(),
        instrument='XAU_USD',price_basis='BID_ASK',daily_alignment=0,alignment_timezone='UTC',
        frames={},live_market_verified=False,session_calendar_verified=False,
        tradingview_source_equivalence_verified=False,original_halftrend_plan_eligible=False,
        execution_allowed=False,adoption_allowed=False,net_expectancy_r=None,account_return_pct=None)
    for frame,raw,page,audit in prepared:
        normalized=(json.dumps(page,indent=2,allow_nan=False)+'\n').encode()
        # Only whitelisted response fields have been accepted, including incomplete flags.
        for name,content in ((frame+'_source.json',raw),(frame+'_confirmed.json',normalized)):
            with (output/name).open('xb') as stream:stream.write(content)
        receipt['frames'][frame]=dict(audit,source_sha256=sha256(raw).hexdigest(),
                                      confirmed_sha256=sha256(normalized).hexdigest())
    with (output/'receipt.json').open('x',encoding='utf-8') as stream:
        json.dump(receipt,stream,indent=2,allow_nan=False);stream.write('\n')
    return receipt


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--count',type=int,default=120)
    a=p.parse_args(argv)
    try:
        r=capture(a.output,account=os.environ.get('ORRERY_OANDA_PRACTICE_ACCOUNT'),
                  token=os.environ.get('ORRERY_OANDA_PRACTICE_TOKEN'),
                  now=datetime.now(timezone.utc),count=a.count)
    except Exception:
        # HTTP exception text may contain account URLs; never print it.
        print('BLOCKED_CAPTURE: check explicit practice settings, network and candle validation; no orders sent')
        return 2
    print(r['status']);return 0


if __name__=='__main__':raise SystemExit(main())
