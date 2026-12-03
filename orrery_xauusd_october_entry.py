"""Offline XAUUSD exploratory entry comparison. No broker, orders, or risk settings."""
from bisect import bisect_left
from collections import Counter
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from itertools import groupby
from math import fsum
from pathlib import Path
from zipfile import ZipFile
import argparse
import json
from orrery_public_xau_sequence_study import report_from_bars

ARCHIVE_SHA = "feb3b05031db23ec7c9eea706cd050e32656b5771ba01fe734c39ce2a95285e1"
CSV = "DAT_ASCII_XAUUSD_T_202610.csv"
SCALE = 1_000_000
RISK_REWARD = 1.5
HOLD = 7200
MAX_GAP = 60
FEES_USD_PER_OZ = (0.0, 0.3, 0.6, 1.2)
EST = timezone(timedelta(hours=-5))
START = int(datetime(2026, 10, 1, 5, tzinfo=timezone.utc).timestamp())
END = int(datetime(2026, 11, 1, 5, tzinfo=timezone.utc).timestamp())


def load(path):
    if sha256(path.read_bytes()).hexdigest() != ARCHIVE_SHA:
        raise ValueError("Archive hash mismatch")
    sec, days = {}, {}
    count = backwards = 0
    last = -1
    with ZipFile(path) as z, z.open(CSV) as f:
        for line in f:
            stamp, bid, ask, _ = line.strip().split(b",")
            day = stamp[:8]
            if day not in days:
                days[day] = int(datetime.strptime(day.decode(), "%Y%m%d").replace(tzinfo=EST).timestamp())
            ts = days[day] + int(stamp[9:11])*3600 + int(stamp[11:13])*60 + int(stamp[13:15])
            ms = int(stamp[15:])
            if not all(px.count(b".")==1 and len(px.rsplit(b".",1)[1])==6 for px in (bid, ask)):
                raise ValueError("Prices must be in millionths of one USD/oz")
            b, a = int(bid.replace(b".", b"")), int(ask.replace(b".", b""))
            if not START <= ts < END or len(stamp) != 18 or not 0 < b <= a or not 0 <= ms < 1000:
                raise ValueError("Invalid quote")
            clock = ts*1000+ms
            backwards += clock < last
            last = clock
            count += 1
            if ts not in sec:
                sec[ts] = [b, b, a, a, ms, b, b, ms, b, b]
                continue
            q = sec[ts]
            q[0] = min(q[0], b); q[1] = max(q[1], b)
            q[2] = min(q[2], a); q[3] = max(q[3], a)
            if ms < q[4]: q[4:7] = [ms,b,b]
            elif ms == q[4]: q[5] = min(q[5],b); q[6] = max(q[6],b)
            if ms > q[7]: q[7:10] = [ms,b,b]
            elif ms == q[7]: q[8] = min(q[8],b); q[9] = max(q[9],b)
    return sec, {"ticks":count,"out_of_order_rows":backwards,"quote_seconds":len(sec)}


def minute_rows(sec, clocks):
    out = {}
    for m, group in groupby(clocks, lambda t:t//60*60):
        times=list(group)
        q0,q1=sec[times[0]],sec[times[-1]]
        out[m] = (q0[5],q0[6],max(sec[t][1] for t in times),min(sec[t][0] for t in times),
                  q1[8],q1[9],max(sec[t][3] for t in times))
    return out


def bars(minutes, width, tie):
    out=[]
    for t, grp in groupby(minutes,lambda a:a//width*width):
        times=list(grp)
        if times != list(range(t,t+width,60)): continue
        first,last = minutes[times[0]],minutes[times[-1]]
        row={"close_time":t+width,"open":first[tie],"high":max(minutes[x][2] for x in times),
             "low":min(minutes[x][3] for x in times),"close":last[4+tie],
             "ask_high":max(minutes[x][6] for x in times)}
        out.append({k:v if k=="close_time" else v/SCALE for k,v in row.items()})
    return out


def model_exit(sec, clocks, idx, enter, stop, side):
    buy=side=="BUY"
    risk=enter-stop if buy else stop-enter
    if risk<=0:return "INVALID", None, None, risk
    first=clocks[idx];until=first+HOLD
    prev=first
    target=enter+RISK_REWARD*risk if buy else enter-RISK_REWARD*risk
    for j in range(idx,len(clocks)):
        t=clocks[j];q=sec[t]
        if t-prev>MAX_GAP:return "UNKNOWN_GAP",None,None,risk
        prev=t
        # Worst observed quote on an ambiguous second. The stop wins ties.
        if buy and q[0]<=stop or not buy and q[3]>=stop:
            return "STOP",t, (q[0]-enter if buy else enter-q[3]),risk
        if t>=until:
            return "TIMEOUT",t,(q[0]-enter if buy else enter-q[3]),risk
        if j>idx and (buy and q[1]>=target or not buy and q[2]<=target):
            return "TARGET",t,(target-enter if buy else enter-target),risk
    return "UNKNOWN_END",None,None,risk


def play(seq, sec, clocks, minutes, m15, mode):
    by15={x["close_time"]:x for x in m15}
    obs={(x["sweep_close"],x["confirmation_close"],x["side"]):x for x in seq["retest_observations"]}
    plans=[]; skipped=Counter()
    for c in seq["confirmation_evidence"]:
        t=c["confirmation_close"]
        if mode=="RETEST":
            x=obs[c["sweep_close"],t,c["side"]]
            if x["status"]!="RETEST":
                skipped[x["status"]]+=1
                continue
            t=x["entry_at"]
        plans.append((t,c["sweep_close"],c["confirmation_close"],c["side"]))
    details=[];watermark=-1
    for t,sweep,confirm,side in sorted(plans):
        if t<=watermark:
            skipped["POSITION_OR_UNKNOWN_GAP"]+=1;continue
        buy=side=="BUY"
        level=round(by15[sweep]["low" if buy else "ask_high"]*SCALE)
        prior=range(sweep,t,60)
        if any(x not in minutes for x in prior):
            skipped["UNKNOWN_PRE_ENTRY"]+=1;continue
        if any((minutes[x][3]<=level if buy else minutes[x][6]>=level) for x in prior):
            skipped["STRUCTURE_INVALIDATED"]+=1;continue
        idx=bisect_left(clocks,t)
        if idx==len(clocks) or clocks[idx]>t+2:
            skipped["NO_TIMELY_QUOTE"]+=1;continue
        q=sec[clocks[idx]];entry=q[3] if buy else q[0]
        if (entry<=level if buy else entry>=level):
            skipped["STOP_BREACHED_AT_ENTRY"]+=1;continue
        code,end,move,risk=model_exit(sec,clocks,idx,entry,level,side)
        watermark=end if end is not None else t+HOLD
        details.append(dict(signal=t,entry=clocks[idx],exit=end,reason=code,
                            side=side,risk_price_micros=risk,gross_price_micros=move))
    assert len(details)+sum(skipped.values())==len(seq["confirmation_evidence"])
    good=[v for v in details if v["gross_price_micros"] is not None]
    stats=[]
    for fee in FEES_USD_PER_OZ:
        rs=[(v["gross_price_micros"]-fee*SCALE)/v["risk_price_micros"] for v in good]
        plus=fsum(x for x in rs if x>0);minus=-fsum(x for x in rs if x<0)
        weekly={}
        for d,r in zip(good, rs, strict=True):
            day=datetime.fromtimestamp(d["entry"], EST).date()
            label=str(day-timedelta(days=day.weekday()))
            weekly.setdefault(label,[]).append(r)
        stats.append(dict(
             weekly_by_entry_est={w:{"n":len(rr),"total_r":fsum(rr)} for w,rr in sorted(weekly.items())},
             unknown_exit_stress_total_r=fsum(rs)-(len(details)-len(good)),
             extra_cost_015r_total_r=fsum(rs)-.15*len(good),extra_round_trip_usd_per_oz=fee,total_r=fsum(rs),
             mean_r=fsum(rs)/len(rs) if rs else None,wins=sum(x>0 for x in rs),
             pf=plus/minus if minus else None))
    return dict(entry_plans=len(plans),modeled=len(details),resolved=len(good),skipped=dict(skipped),
                outcomes=dict(Counter(v["reason"] for v in details)),scenarios=stats,details=details)


def run(path):
    sec,audit=load(path)
    clocks=sorted(sec); mins=minute_rows(sec,clocks)
    variants={}
    for tie in (0,1):
        m15=bars(mins,900,tie);m5=bars(mins,300,tie)
        seq=report_from_bars(m15,m5)
        variants["LOW_BID_TIE" if tie==0 else "HIGH_BID_TIE"]={
            "m5_bars":len(m5),"m15_bars":len(m15),"sweeps":seq["m15_sweeps"],
            "confirmations":seq["unique_one_to_one_sweep_m5_matches"],
            "vhf_candidates":seq["sweep_time_vhf_research_passed"],
            "arms":{mode:play(seq,sec,clocks,mins,m15,mode) for mode in ("CONFIRMATION","RETEST")}}
    return dict(source="HistData Generic ASCII Bid/Ask, fixed EST",range_utc=["2026-10-01T05:00:00Z","2026-11-01T05:00:00Z"],
                extra_costs_are_sensitivity_not_broker_schedule=True,study="XAUUSD_OCT_2026_HISTDATA_EXPLORATORY",audit=audit,archive_sha=ARCHIVE_SHA,
                variants=variants,adoption_allowed=False,execution_allowed=False,
                account_return_pct=None,independent_holdout_verified=False)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path);parser.add_argument("output",type=Path)
    args=parser.parse_args()
    result=run(args.archive)
    with args.output.open("x",encoding="utf-8") as f:json.dump(result,f,indent=2,allow_nan=False)
