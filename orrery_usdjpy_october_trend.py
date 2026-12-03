"""USDJPY pullback continuation, October development sample only, no orders."""
from bisect import bisect_right
import argparse
from pathlib import Path
import json
from orrery_usdjpy_october_entry import load, minute_rows, bars, play, ARCHIVE_SHA


def ema_states(rows, period, step, max_lookback):
    """Use only available completed bars; do not fill missing quotes."""
    alpha=2/(period+1)
    avg=None
    states=[]
    for i,row in enumerate(rows):
        if i and (row['close_time']-rows[i-1]['close_time']<=0 or (row['close_time']-rows[i-1]['close_time'])%step):
            raise ValueError('Invalid completed-bar grid')
        close=row["close"]
        previous=avg
        avg=close if avg is None else avg+alpha*(close-avg)
        has_history=(i>=period and row["close_time"]-rows[i-period]["close_time"]<=max_lookback)
        side=(("BUY" if close>avg>previous else "SELL" if close<avg<previous else None)
              if has_history else None)
        states.append((row["close_time"],avg,side,has_history))
    return states


def build(m5,m15,h4):
    """M15 touch and reclaim of prior EMA20, then a fresh M5 break."""
    hstate=ema_states(h4,10,14400,5*86400)
    times=[x[0] for x in hstate]
    mstate=ema_states(m15,20,900,20*900)
    m5map={b["close_time"]:b for b in m5}
    used=set()
    candidates=[]
    for i,b in enumerate(m15):
        if i==0 or not mstate[i-1][3]:continue
        s=b["close_time"]
        old_t,avg,dir15,_=mstate[i-1]
        if old_t!=s-900:continue
        if dir15=="BUY" and b["low"]<=avg<b["close"] and b["close"]>b["open"]:side="BUY"
        elif dir15=="SELL" and b["high"]>=avg>b["close"] and b["close"]<b["open"]:side="SELL"
        else:continue
        for t in range(s+300,s+901,300):
            k=m5map.get(t)
            if k is None:break
            if (side=="BUY" and k["close"]>b["high"]) or (side=="SELL" and k["close"]<b["low"]):
                if t in used:break
                used.add(t)
                p=bisect_right(times,s)-1
                direction=(hstate[p][2] if p>=0 and s-times[p]<14400 else None)
                candidates.append({"sweep_close":s,"confirmation_close":t,"side":side,
                                   "h4_direction_at_setup":direction})
                break
    return candidates


def run(path):
    sec,audit=load(path)
    clocks=sorted(sec); mins=minute_rows(sec,clocks)
    results={}
    for tie in (0,1):
        m5=bars(mins,300,tie);m15=bars(mins,900,tie);h4=bars(mins,14400,tie)
        pool=build(m5,m15,h4)
        aligned=[s for s in pool if s["h4_direction_at_setup"]==s["side"]]
        results[str(tie)]={"bars":{"M5":len(m5),"M15":len(m15),"H4":len(h4)},
            "base_candidates":len(pool),"h4_known_direction":sum(s["h4_direction_at_setup"] is not None for s in pool),
            "matched_h4_candidates":len(aligned),"arms":{
            label:play(dict(confirmation_evidence=group,retest_observations=[]),
                        sec,clocks,mins,m15,"CONFIRMATION")
            for label,group in (("M15_ONLY",pool),("H4_ALIGNED",aligned))}}
    return dict(study="USDJPY_OCT_2026_HISTDATA_TREND_EXPLORATION",audit=audit,archive_sha=ARCHIVE_SHA,
         assumption="M15 EMA20 pullback + M5 break; H4 EMA10 with no forward fill; M15 sweep_close field holds the setup close",
         results=results,independent_holdout_verified=False,adoption_allowed=False,execution_allowed=False,
         account_return_pct=None)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path);p.add_argument("output",type=Path)
    a=p.parse_args()
    v=run(a.archive)
    with a.output.open("x",encoding="utf-8") as f:json.dump(v,f,indent=2,allow_nan=False)

