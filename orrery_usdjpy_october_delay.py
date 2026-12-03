"""Offline delayed-entry sensitivity; not existing approval or execution behavior."""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import datetime, timezone
from math import fsum
from pathlib import Path
import json

from orrery_usdjpy_october_entry import load, bars, minute_rows, HOLD, MAX_GAP, PIP, SCALE, play
from orrery_usdjpy_october_trend import build

DELAYS=(0,5,15,30,60)
FEE_PIPS=.2


def delayed_replay(candidates, sec, clocks, mins, m15, delay):
    if delay not in DELAYS:raise ValueError("Delay outside fixed research cases")
    by15={x["close_time"]:x for x in m15}
    stats=Counter()
    outcomes=Counter()
    weekly=defaultdict(list)
    net=[];gated=-1; entries=[]
    for c in sorted(candidates,key=lambda row:row['confirmation_close']):
        t,s,side=(c[k] for k in ('confirmation_close','sweep_close','side'))
        buy=side=='BUY'
        if t<=gated:stats['POSITION_OR_UNKNOWN_GAP']+=1;continue
        level=round(by15[s]["low" if buy else "ask_high"]*SCALE)
        if any(m not in mins for m in range(s,t,60)):
            stats['UNKNOWN_PRE_ENTRY']+=1;continue
        if any((mins[m][3]<=level if buy else mins[m][6]>=level) for m in range(s,t,60)):
            stats['STRUCTURE_INVALIDATED']+=1;continue
        first=bisect_left(clocks,t)
        if first==len(clocks) or clocks[first]>t+2:
            stats['NO_TIMELY_QUOTE']+=1;continue
        q=sec[clocks[first]]; old=q[3] if buy else q[0]
        sign=1 if buy else -1
        risk0=sign*(old-level)
        if risk0<=0:stats['STOP_BREACHED_AT_ENTRY']+=1;continue
        target=old+1.5*sign*risk0
        i=first
        if delay:
            i=bisect_left(clocks,t+delay)
            if i==len(clocks) or clocks[i]>t+delay+2:
                stats['NO_FRESH_QUOTE_AT_DELAY']+=1;continue
            past=clocks[first:i]
            full=clocks[first:i+1]
            if any(y-x>MAX_GAP for x,y in zip(full,full[1:])):
                stats['UNKNOWN_DURING_DELAY']+=1;continue
            if any((sec[x][0]<=level or sec[x][1]>=target) if buy
                   else (sec[x][3]>=level or sec[x][2]<=target) for x in past):
                stats['BARRIER_TOUCHED_BEFORE_APPROVAL']+=1;continue
        q=sec[clocks[i]]; price=q[3] if buy else q[0]
        risk=sign*(price-level)
        if risk<=0:stats['STOP_BREACHED_AT_ENTRY']+=1;continue
        if delay and sign*(target-price)<=0:
            stats['NO_REWARD_ROOM_AT_DELAY']+=1;continue
        entries.append(clocks[i]-t)
        # Original target/stop, 120m maximum from modeled entry, exit using Bid for
        # long and Ask for short. No brokerage, order authority or quote-age changes.
        first_t=prev=clocks[i]
        deadline=first_t+HOLD
        reason='UNKNOWN_END';fill=exit_t=None
        for p in range(i,len(clocks)):
            at=clocks[p]; row=sec[at]
            if at-prev>MAX_GAP:reason='UNKNOWN_GAP';break
            prev=at; worst=row[0] if buy else row[3];best=row[1] if buy else row[2]
            if sign*(worst-level)<=0:
                reason='STOP';fill=worst;exit_t=at;break
            if at>=deadline:
                reason='TIMEOUT';fill=worst;exit_t=at;break
            if p>i and sign*(best-target)>=0:
                reason='TARGET';fill=target;exit_t=at;break
        outcomes[reason]+=1
        gated=exit_t if exit_t is not None else t+HOLD+delay
        if fill is None:continue
        v=(sign*(fill-price)-FEE_PIPS*PIP)/risk
        net.append(v)
        w=datetime.fromtimestamp(exit_t,timezone.utc).isocalendar()
        weekly[f"{w.year}-W{w.week:02d}"].append(v)
    assert sum(stats.values())+len(entries)==len(candidates)
    return {"candidates":len(candidates),"resolved":len(net),"modeled":len(entries),
            "rejected":dict(stats),"outcomes":dict(outcomes),"entry_delay_seconds":dict(Counter(entries)),
            "extra_fee_pips":FEE_PIPS,"mean_r":fsum(net)/len(net) if net else None,
            "total_r":fsum(net),"wins":sum(v>0 for v in net),
            "weekly_r":{w:fsum(weekly[w]) for w in ("2026-W40","2026-W41","2026-W42","2026-W43","2026-W44")}}


def run(path):
    sec,audit=load(path);clocks=sorted(sec);mins=minute_rows(sec,clocks)
    result={}
    for tie in (0,1):
        m5=bars(mins,300,tie);m15=bars(mins,900,tie);h4=bars(mins,14400,tie)
        pool=build(m5,m15,h4)
        row={str(delay):delayed_replay(pool,sec,clocks,mins,m15,delay) for delay in DELAYS}
        check=play(dict(confirmation_evidence=pool,retest_observations=[]),sec,clocks,mins,m15,'CONFIRMATION')
        b=row["0"]
        assert b["resolved"]==check["resolved"] and b["modeled"]==check["modeled"]
        assert abs(b["total_r"]-check["scenarios"][1]["total_r"])<1e-10
        result[str(tie)]=row
    return dict(study="USDJPY_OCTOBER_OFFLINE_DELAY_SENSITIVITY",audit=audit,results=result,
                matched_zero_delay_reference=True,approval_system_tested=False,
                mt5_tested=False,execution_allowed=False,adoption_allowed=False)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path);p.add_argument("output",type=Path)
    a=p.parse_args()
    data=run(a.archive)
    with a.output.open("x",encoding="utf-8") as f:json.dump(data,f,indent=2,allow_nan=False)

