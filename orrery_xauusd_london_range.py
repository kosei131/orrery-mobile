"""Offline first break of the 08:00–08:30 Europe/London XAUUSD range."""
from collections import Counter
from datetime import datetime, time
from math import fsum, isclose
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo
import json,sys
import orrery_xauusd_october_entry as b
import orrery_xauusd_delay_replay as d
from orrery_xauusd_vhf_ablation import digest

LONDON=ZoneInfo("Europe/London")

def markers(day):
    return tuple(int(datetime.combine(day,time(h,m),LONDON).timestamp())
                 for h,m in ((8,0),(8,30),(10,0)))

def signals(m5):
    by5={x["close_time"]:x for x in m5}
    days=sorted({datetime.fromtimestamp(t,LONDON).date() for t in by5})
    stop_rows=[]
    evidence=[]
    audit=Counter()
    for day in days:
        if day.weekday()>=5:continue
        start,end,deadline=markers(day)
        ks=range(start+300,end+1,300)
        if any(t not in by5 for t in ks):
            audit["missing_opening_range"]+=1;continue
        bars=[by5[t] for t in ks]
        high=max(x["high"] for x in bars)
        low=min(x["low"] for x in bars)
        ask_high=max(x["ask_high"] for x in bars)
        for t in range(end+300,deadline+1,300):
            x=by5.get(t)
            if x is None:
                audit["missing_breakout_window_before_signal"]+=1;break
            close=x["close"]
            side="BUY" if close>high else "SELL" if close<low else None
            if side:
                stop_rows.append(dict(close_time=end,low=low,ask_high=ask_high))
                evidence.append(dict(sweep_close=end,confirmation_close=t,side=side))
                audit["confirmed"]+=1
                break
        else:
            audit["no_confirmed_breakout"]+=1
    return dict(confirmation_evidence=evidence,retest_observations=[]),stop_rows,dict(audit)

def run(m,folder):
    ym=m["month"]
    with patch.multiple(b, ARCHIVE_SHA=m["archive_sha"],CSV=f"DAT_ASCII_XAUUSD_T_{ym}.csv",
                        START=int(datetime.fromisoformat(m["start"]).timestamp()),
                        END=int(datetime.fromisoformat(m["end"]).timestamp())):
        sec,a=b.load(folder/f"XAUUSD_{ym}.zip")
    clocks=sorted(sec)
    a.update(first_est=datetime.fromtimestamp(clocks[0],b.EST).isoformat(),
             last_est=datetime.fromtimestamp(clocks[-1],b.EST).isoformat())
    mins=b.minute_rows(sec,clocks)
    arms={}
    for t in (0,1):
        seq,stops,audit=signals(b.bars(mins,300,t))
        base=b.play(seq,sec,clocks,mins,stops,'CONFIRMATION')
        rows={}
        for lag in (0,15,30,60):
            ds,skips=d.play(seq,sec,clocks,mins,stops,lag)
            if lag==0: assert ds==base['details'] and skips==base['skipped']
            fees={str(f):d.stats(ds,f) for f in b.FEES_USD_PER_OZ}
            primary=fees["0.6"]
            assert isclose(fsum(w["r"] for w in primary["by_entry_week"].values()),primary["total_r"],abs_tol=1e-10)
            for fee,stat in fees.items():
                if fee!="0.6": stat.pop("by_entry_week")
            rows[str(lag)]=dict(scenarios=fees,skips=skips,outcomes=dict(Counter(x["reason"] for x in ds)))
        arms[str(t)]=dict(audit=audit,delays=rows)
    return dict(month=ym,archive_audit=a,arms=arms,execution_allowed=False)

def main():
    _,path,ym,out=sys.argv
    plan=Path(path)
    p=json.loads(plan.read_text())
    for file,h in p['sources'].items(): assert digest(Path(file))==h,file
    data=next(m for m in p["months"] if m["month"]==ym)
    r=run(data,plan.parent)
    r["plan_sha256"]=digest(plan)
    with Path(out).open("x") as f:json.dump(r,f,indent=2,allow_nan=False)

if __name__=="__main__":main()
