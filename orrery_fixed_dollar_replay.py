"""Read-only historical XAUUSD / USDJPY one-lot scenario, not a broker specification."""
import json,sys
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import datetime,timedelta
from math import fsum,isclose
from pathlib import Path
from unittest.mock import patch
import orrery_xauusd_october_entry as b
from orrery_xauusd_vhf_ablation import digest

LOT={'XAUUSD':100,'USDJPY':100_000}
TARGET,STOP,LAG=250,500,30

def usd(sym,buy,e,x):
    amount=(x-e)*(1 if buy else -1)*LOT[sym]
    return amount if sym=='XAUUSD' else amount/x

def level(sym,buy,entry,pnl):
    sign=1 if buy else -1
    share=sign*pnl/LOT[sym]
    return entry+share if sym=='XAUUSD' else entry/(1-share)

def signals(m5):
    by={x['close_time']:x for x in m5}
    found=[]
    for h in sorted(t for t in by if t%3600==0):
        prior=[by.get(t) for t in range(h-3300,h+1,300)]
        if not all(prior):continue
        hi=max(x['high'] for x in prior)
        lo=min(x['low'] for x in prior)
        for t in range(h+300,h+3601,300):
            x=by.get(t)
            if x is None:break
            if x['close']>hi or x['close']<lo:
                found.append((t,x['close']>hi))
                break
    return found

def exit_trade(sym,buy,entry,sec,clocks,i):
    sl,tp=level(sym,buy,entry,-STOP),level(sym,buy,entry,TARGET)
    start=prev=clocks[i]
    for j in range(i,len(clocks)):
        t=clocks[j]
        if t-prev>b.MAX_GAP:return 'UNKNOWN_GAP',None,None
        prev=t
        q=sec[t]
        adverse=q[0 if buy else 3]/b.SCALE
        favorable=q[1 if buy else 2]/b.SCALE
        pnl=usd(sym,buy,entry,adverse)
        if (adverse<=sl if buy else adverse>=sl):return 'STOP',t,pnl
        if t>=start+b.HOLD:return 'TIMEOUT',t,pnl
        if j>i and (favorable>=tp if buy else favorable<=tp):return 'TARGET',t,float(TARGET)
    return 'UNKNOWN_END',None,None

def localday(t):
    return datetime.fromtimestamp(t,b.EST).date()

def monday(day):
    return day-timedelta(days=day.weekday())

def report(clocks,rows):
    start,last=map(localday,(clocks[0],clocks[-1]))
    weeks={}
    w=monday(start)
    while w<=last:
        weeks[str(w)]=dict(full_week=start<=w and w+timedelta(days=4)<=last,trade_pnl=[],unknown=0)
        w+=timedelta(days=7)
    for ent,out,pnl,_ in rows:
        w=weeks[str(monday(localday(out if out is not None else ent)))]
        if out is None:w['unknown']+=1
        else:w['trade_pnl'].append(pnl)
    money={}
    for fee in (0,10,25):
        out={}; streak=max_streak=0; equity=peak=drawdown=0.0
        for ent,ex,pnl,_ in rows:
            if ex is None:continue
            equity+=pnl-fee
            peak=max(equity,peak);drawdown=max(drawdown,peak-equity)
            streak=streak+1 if pnl-fee<0 else 0
            max_streak=max(max_streak,streak)
        for k,w in weeks.items():
            vals=[x-fee for x in w['trade_pnl']]
            net=fsum(vals)
            out[k]=dict(resolved=len(vals),wins=sum(x>0 for x in vals),net_usd=net,
                        under_planned_stop=sum(x< -500.000001 for x in w['trade_pnl']),
                        unknown=w['unknown'],stress_net_usd=net-w['unknown']*(500+fee),full_week=w['full_week'])
        assert sum(w['resolved']+w['unknown'] for w in out.values())==len(rows)
        assert isclose(equity,fsum(x['net_usd'] for x in out.values()),abs_tol=1e-7)
        money[str(fee)]=dict(exit_weeks=out,known_net_usd=equity,known_closed_drawdown_usd=drawdown,
                            longest_known_loss_streak=max_streak)
    return money

def run(m, data):
    sym=m['symbol']; ym=m['month']
    with patch.multiple(b,ARCHIVE_SHA=m['archive_sha'],CSV=f'DAT_ASCII_{sym}_T_{ym}.csv',
          START=int(datetime.fromisoformat(m['start']).timestamp()),END=int(datetime.fromisoformat(m['end']).timestamp())):
        sec,a=b.load(data)
    clocks=sorted(sec); mins=b.minute_rows(sec,clocks); arms={}
    for tie in (0,1):
        sig=signals(b.bars(mins,300,tie))
        rows=[];skips=Counter();until=-1
        for t,buy in sig:
            if t<=until:skips['position_or_unknown']+=1;continue
            i=bisect_left(clocks,t+LAG)
            if i==len(clocks) or clocks[i]>t+LAG+2:skips['no_fresh_quote']+=1;continue
            q=sec[clocks[i]]
            entry=q[3 if buy else 0]/b.SCALE
            reason,end,pnl=exit_trade(sym,buy,entry,sec,clocks,i)
            until=end if end is not None else clocks[i]+b.HOLD
            rows.append((clocks[i],end,pnl,reason))
        assert len(rows)+sum(skips.values())==len(sig)
        arms[str(tie)]=dict(signals=len(sig),skips=skips,outcomes=Counter(row[3] for row in rows),costs=report(clocks,rows))
    a.update(first_est=localday(clocks[0]).isoformat(),last_est=localday(clocks[-1]).isoformat())
    return dict(symbol=sym,month=ym,archives=a,ties=arms,assumed_lot_units=LOT[sym],
                execution_allowed=False,broker_contract_verified=False)

if __name__=='__main__':
    _,p,sym,data_path,out=sys.argv
    path=Path(p); plan=json.loads(path.read_text())
    for f,h in plan['sources'].items():assert digest(Path(f))==h,f
    m=next(x for x in plan['inputs'] if x['symbol']==sym)
    r=run(m,Path(data_path));r['plan_sha256']=digest(path)
    with Path(out).open('x') as f:json.dump(r,f,indent=2,allow_nan=False)
