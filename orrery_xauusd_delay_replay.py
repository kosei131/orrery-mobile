"""Offline XAUUSD VHF-off replication and human-approval delay sensitivity."""
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from math import fsum, isclose
import json
from pathlib import Path
import sys
from unittest.mock import patch
import orrery_xauusd_october_entry as b
from orrery_xauusd_vhf_signals import report_from_bars
from orrery_xauusd_vhf_ablation import digest
DELAYS = (0, 15, 30, 60)

def quote_index(clocks, t):
    i = bisect_left(clocks,t)
    return i if i < len(clocks) and clocks[i] <= t+2 else None

def stop_hit(q, buy, stop):
    return q[0] <= stop if buy else q[3] >= stop

def target_hit(q, buy, target):
    return q[1] >= target if buy else q[2] <= target

def exit_trade(sec, clocks, i, entry, stop, target, buy, cutoff):
    prev=clocks[i]
    for j in range(i,len(clocks)):
        t=clocks[j]
        if t-prev > b.MAX_GAP:
            return "UNKNOWN_GAP",None,None
        prev=t
        q=sec[t]
        mark=q[0]-entry if buy else entry-q[3]
        if stop_hit(q,buy,stop):
            return "STOP",t,mark
        if t>=cutoff:
            return "TIMEOUT",t,mark
        if j>i and target_hit(q,buy,target):
            return "TARGET",t,(target-entry if buy else entry-target)
    return "UNKNOWN_END",None,None

def play(seq, sec, clocks, minutes, m15, delay):
    by15={x["close_time"]:x for x in m15}
    candidates=sorted((c["confirmation_close"],c["sweep_close"],c["side"]) for c in seq['confirmation_evidence'])
    skipped=Counter()
    details=[]
    watermark=-1
    for t,sweep,side in candidates:
        if t<=watermark:
            skipped["POSITION_OR_UNKNOWN_GAP"]+=1;continue
        buy=side=="BUY"
        stop=round(by15[sweep]["low" if buy else "ask_high"]*b.SCALE)
        prior=range(sweep,t,60)
        if any(x not in minutes for x in prior):
            skipped["UNKNOWN_PRE_ENTRY"]+=1;continue
        if any((minutes[x][3]<=stop if buy else minutes[x][6]>=stop) for x in prior):
            skipped["STRUCTURE_INVALIDATED"]+=1;continue
        i0=quote_index(clocks,t)
        if i0 is None:
            skipped["NO_TIMELY_QUOTE"]+=1;continue
        q0=sec[clocks[i0]]
        e0=q0[3] if buy else q0[0]
        risk0=e0-stop if buy else stop-e0
        if risk0<=0:
            skipped["STOP_BREACHED_AT_ENTRY"]+=1;continue
        target=e0+b.RISK_REWARD*risk0 if buy else e0-b.RISK_REWARD*risk0
        i=quote_index(clocks,t+delay)
        if i is None:
            skipped["NO_FRESH_DELAYED_QUOTE"]+=1;continue
        if any(clocks[j]-clocks[j-1]>b.MAX_GAP for j in range(i0+1,i+1)):
            skipped["UNKNOWN_DURING_WAIT"]+=1;continue
        if any(stop_hit(sec[clocks[j]],buy,stop) or target_hit(sec[clocks[j]],buy,target)
               for j in range(i0,i)):
            skipped["LEVEL_TOUCHED_BEFORE_APPROVAL"]+=1;continue
        q=sec[clocks[i]]
        entry=q[3] if buy else q[0]
        risk=entry-stop if buy else stop-entry
        if not risk>0 or (entry>=target if buy else entry<=target):
            skipped["ENTRY_OUTSIDE_ORIGINAL_LEVELS"]+=1;continue
        code,end,move=exit_trade(sec,clocks,i,entry,stop,target,buy,clocks[i0]+b.HOLD)
        watermark=end if end is not None else t+b.HOLD
        details.append(dict(signal=t,entry=clocks[i],exit=end,reason=code,side=side,
                            risk_price_micros=risk,gross_price_micros=move))
    assert len(details)+sum(skipped.values())==len(candidates)
    return details,dict(skipped)

def stats(ds, extra):
    week=defaultdict(list)
    rs=[]
    for d in ds:
        if d["gross_price_micros"] is None: continue
        day=datetime.fromtimestamp(d["entry"],b.EST).date()
        r=(d["gross_price_micros"]-extra*b.SCALE)/d["risk_price_micros"]
        week[str(day-timedelta(days=day.weekday()))].append(r)
        rs.append(r)
    wins=sum(r>0 for r in rs)
    n=len(rs)
    value=fsum(rs)
    return dict(resolved=n,unknown=len(ds)-n,wins=wins,total_r=value,
                mean_r=value/n if n else None,one_r_unknown_stress=value-(len(ds)-n),
                by_entry_week={w:dict(n=len(rr),r=fsum(rr)) for w,rr in sorted(week.items())})

def study(m,ro):
    ym=m["month"]
    with patch.multiple(b,ARCHIVE_SHA=m["archive_sha"],CSV=f"DAT_ASCII_XAUUSD_T_{ym}.csv",
                        START=int(datetime.fromisoformat(m["start"]).timestamp()),
                        END=int(datetime.fromisoformat(m["end"]).timestamp())):
        sec,audit=b.load(ro/f"XAUUSD_{ym}.zip")
    clocks=sorted(sec)
    audit.update(first_est=datetime.fromtimestamp(clocks[0],b.EST).isoformat(),
                 last_est=datetime.fromtimestamp(clocks[-1],b.EST).isoformat())
    minutes=b.minute_rows(sec,clocks)
    arms={}
    for tie in (0,1):
        m15,m5=b.bars(minutes,900,tie),b.bars(minutes,300,tie)
        seq=report_from_bars(m15,m5,require_vhf=False)
        assert len(seq['confirmation_evidence'])==seq['unique_one_to_one_sweep_m5_matches']
        old=b.play(seq,sec,clocks,minutes,m15,'CONFIRMATION')
        delays={}
        for delay in DELAYS:
            ds,skipped=play(seq,sec,clocks,minutes,m15,delay)
            if delay==0:
                assert ds==old['details'] and skipped==old['skipped'], "Zero delay diverges from previous replay."
            by_fee={str(cost):stats(ds,cost) for cost in b.FEES_USD_PER_OZ}
            for k,s in by_fee.items():
                assert isclose(fsum(w['r'] for w in s['by_entry_week'].values()),s['total_r'],abs_tol=1e-10)
            delays[str(delay)]=dict(skipped=skipped,outcomes=dict(Counter(d['reason'] for d in ds)),
                                    scenarios=by_fee)
        arms[str(tie)]=dict(confirmed=len(seq['confirmation_evidence']),delays=delays)
    return dict(month=ym,audit=audit,bar_ties=arms,execution_allowed=False)

if __name__=='__main__':
    _, plan_path, ym, output=sys.argv
    path=Path(plan_path)
    j=json.loads(path.read_text())
    for f,h in j["sources"].items():
        assert digest(Path(f))==h,f
    m=next(x for x in j["months"] if x["month"]==ym)
    ans=study(m,path.parent)
    ans["plan_sha256"]=digest(path)
    with Path(output).open('x') as f:json.dump(ans,f,indent=2,allow_nan=False)
