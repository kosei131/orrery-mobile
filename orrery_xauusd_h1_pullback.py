"""Historical H1 direction + M15 EMA pullback + M5 break; no order interface."""
from bisect import bisect_right
from pathlib import Path
from unittest.mock import patch
import json,sys
import orrery_xauusd_delay_replay as replay
from orrery_xauusd_vhf_ablation import digest

def ema20(vals):
    v=None
    for i,x in enumerate(vals):
        v=x if v is None else v+(2/21)*(x-v)
        yield v if i>=19 else None

def select_hourly(m15):
    lookup={b["close_time"]:b for b in m15}
    return [b for b in m15 if b["close_time"]%3600==0 and
            all(b["close_time"]-900*i in lookup for i in (1,2,3))]

def direction(hours, ht, he, t):
    i=bisect_right(ht,t)-1
    if i<3 or he[i-3] is None or t-ht[i]>=7200:
        return None
    close=hours[i]['close']
    if close>he[i]>he[i-3]: return 'BUY'
    if close<he[i]<he[i-3]: return 'SELL'
    return None

def confirm(m5_lookup, setup, side):
    for lead in (300,600,900):
        t=setup['close_time']+lead
        bar=m5_lookup.get(t)
        if bar is None: return None
        if side=='BUY' and bar['close']>setup['high']: return t
        if side=='SELL' and bar['close']<setup['low']: return t
    return None

def signal_report(m15,m5,*,require_vhf=False):
    if require_vhf: raise ValueError('No VHF in fixed pullback model')
    hours=select_hourly(m15)
    ht=[b['close_time'] for b in hours]
    he=list(ema20(b['close'] for b in hours))
    pe=list(ema20(b['close'] for b in m15))
    by5={b['close_time']:b for b in m5}
    candidates=[]
    seen=set()
    for i,s in enumerate(m15):
        t=s['close_time']
        if i==0 or pe[i-1] is None: continue
        p=m15[i-1]
        if p['close_time']!=t-900: continue
        side=direction(hours,ht,he,t)
        if side=='BUY':
            ok=p['close']>pe[i-1] and s['low']<=pe[i]<s['close']
        elif side=='SELL':
            ok=p['close']<pe[i-1] and s['high']>=pe[i]>s['close']
        else: continue
        if not ok: continue
        at=confirm(by5,s,side)
        if at is not None and (at,side) not in seen:
            seen.add((at,side))
            candidates.append(dict(sweep_close=t,confirmation_close=at,side=side))
    return dict(retest_observations=[],confirmation_evidence=candidates,unique_one_to_one_sweep_m5_matches=len(candidates))

def main():
    _, plan_file, ym, output=sys.argv
    p=Path(plan_file)
    plan=json.loads(p.read_text())
    for f,h in plan["sources"].items():
        assert digest(Path(f))==h,f
    m=next(x for x in plan["months"] if x["month"]==ym)
    with patch.object(replay,'report_from_bars',signal_report):
        r=replay.study(m,p.parent)
    r.update(study='XAUUSD_H1_EMA20_PULLBACK_V1',plan_sha256=digest(p))
    with Path(output).open('x') as f: json.dump(r,f,indent=2,allow_nan=False)
if __name__=='__main__': main()
