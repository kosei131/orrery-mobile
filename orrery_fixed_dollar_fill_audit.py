"""Paired same-entry exit sensitivity on frozen historical tick archives."""
from array import array
from bisect import bisect_left
from collections import Counter,defaultdict
from datetime import datetime
from math import fsum
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
import json,sys
import orrery_fixed_dollar_replay as f
import orrery_xauusd_october_entry as b
from orrery_xauusd_vhf_ablation import digest

def raw_windows(path,csv,entries):
    ranges=[]
    for lo in sorted(set(entries)):
        hi=lo+b.HOLD+b.MAX_GAP+1
        if ranges and lo<=ranges[-1][1]: ranges[-1][1]=max(hi,ranges[-1][1])
        else:ranges.append([lo,hi])
    ts,bb,aa=(array('Q') for _ in range(3))
    idx,prev,n,unique,multi_ms_secs,tied_rows=0,-1,0,0,0,0
    current_second=-1
    ms_count=0
    days={}
    with ZipFile(path) as z,z.open(csv) as file:
        for raw in file:
            stamp,bid,ask,_=raw.strip().split(b',')
            day=stamp[:8]
            if day not in days:
                days[day]=int(datetime.strptime(day.decode(),'%Y%m%d').replace(tzinfo=b.EST).timestamp())
            second=days[day]+3600*int(stamp[9:11])+60*int(stamp[11:13])+int(stamp[13:15])
            m=second*1000+int(stamp[15:18])
            assert m>=prev, "No assumed ordering for reversed raw timestamps."
            n+=1
            if m!=prev:
                unique+=1
                if second!=current_second:
                    multi_ms_secs+=(ms_count>1)
                    ms_count=0; current_second=second
                ms_count+=1
            else:tied_rows+=1
            prev=m
            while idx<len(ranges) and second>ranges[idx][1]:idx+=1
            if idx==len(ranges) or second<ranges[idx][0]:continue
            ts.append(m);bb.append(int(bid.replace(b'.',b'')));aa.append(int(ask.replace(b'.',b'')))
    multi_ms_secs+=(ms_count>1)
    return ts,bb,aa,dict(rows=n,unique_timestamps=unique,rows_sharing_previous_timestamp=tied_rows,
                           quote_seconds_with_multiple_distinct_milliseconds=multi_ms_secs,retained_rows=len(ts))

def bounds(sym,buy,e,entry_sec,ts,entry_side,exit_side):
    t0=entry_sec*1000
    i=bisect_left(ts,t0)
    while i<len(ts) and ts[i]<t0+1000 and entry_side[i]!=e: i+=1
    assert i<len(ts) and ts[i]<t0+1000 and entry_side[i]==e, 'Missing original executable quote'
    at=ts[i]
    i=bisect_left(ts,at)
    j=bisect_left(ts,at+1,i)
    deadline=entry_sec+b.HOLD
    entry=e/b.SCALE
    stop=f.level(sym,buy,entry,-f.STOP)
    target=f.level(sym,buy,entry,f.TARGET)
    def outcome(x,t,expiry=False):
        x=x/b.SCALE
        if x<=stop if buy else x>=stop: return (f.usd(sym,buy,entry,x),'STOP',t//1000)
        if expiry:return (f.usd(sym,buy,entry,x),'TIMEOUT',t//1000)
        if x>=target if buy else x<=target:return (float(f.TARGET),'TARGET',t//1000)
        return None

    anchors=[outcome(exit_side[k],at) for k in range(i,j) if entry_side[k]==e]
    candidates=[x for x in anchors if x is not None]
    if any(x is None for x in anchors):
        candidates.extend(v for k in range(i,j) if entry_side[k]!=e
                          if (v:=outcome(exit_side[k],at)) is not None)
    still_in=all(x is None for x in anchors)
    ambiguous=bool(still_in and candidates)
    prev=entry_sec
    while still_in and j<len(ts):
        t=ts[j]
        second=t//1000
        if second-prev>b.MAX_GAP: return None,None,ambiguous,'UNKNOWN_GAP'
        prev=second
        expiry=second>=deadline
        k=j+1
        while k<len(ts) and ts[k]==t:k+=1
        choices=[v for z in range(j,k) if (v:=outcome(exit_side[z],t,expiry)) is not None]
        if choices:
            ambiguous|=len(set(choices))>1
            candidates.extend(choices)
            still_in=False
        j=k
    if still_in:return None,None,ambiguous,'UNKNOWN_END'
    assert candidates
    ambiguous|=len(set(candidates))>1
    return min(candidates),max(candidates),ambiguous,None

def read_original(sym,m,archive):
    ym=m['month']; csv=f'DAT_ASCII_{sym}_T_{ym}.csv'
    with patch.multiple(b,ARCHIVE_SHA=m['archive_sha'],CSV=csv,
          START=int(datetime.fromisoformat(m['start']).timestamp()),END=int(datetime.fromisoformat(m['end']).timestamp())):
        sec,qa=b.load(archive)
    clocks=sorted(sec)
    mins=b.minute_rows(sec,clocks)
    sig=f.signals(b.bars(mins,300,0))
    selected=[];skips=Counter();until=-1
    for t,buy in sig:
        if t<=until:skips['position_or_unknown']+=1;continue
        i=bisect_left(clocks,t+f.LAG)
        if i==len(clocks) or clocks[i]>t+f.LAG+2:skips['no_fresh_quote']+=1;continue
        ent=clocks[i]
        price=sec[ent][3 if buy else 0]
        reason,end,pnl=f.exit_trade(sym,buy,price/b.SCALE,sec,clocks,i)
        until=end if end is not None else ent+b.HOLD
        selected.append((ent,buy,price,end,pnl,reason))
    original=f.report(clocks,[(ent,end,pnl,r) for ent,_,_,end,pnl,r in selected])
    return csv,qa,selected,original,skips

def audit(spec,path,baseline):
    sym=spec['symbol']
    csv,qa,entries,orig,skips=read_original(sym,spec,path)
    old=baseline['ties']['0']
    assert orig==old['costs'] and skips==old['skips']
    assert Counter(x[-1] for x in entries)==old['outcomes']
    ts,bb,aa,precision=raw_windows(path,csv,[v[0] for v in entries])
    assert precision['rows']==qa['ticks']
    groups=defaultdict(list)
    for ent,buy,price,end,pnl,reason in entries:
        lo,hi,amb,unknown=bounds(sym,buy,price,ent,ts,aa if buy else bb,bb if buy else aa)
        w=str(f.monday(f.localday(end if end is not None else ent)))
        groups[w].append((pnl,reason,lo,hi,amb,unknown))
    weeks={}
    for k,w in orig['10']['exit_weeks'].items():
        group=groups[k]
        pair=[x for x in group if x[0] is not None and x[2] is not None]
        timeout=[x for x in pair if x[1]=='TIMEOUT' and x[2][1]==x[3][1]=='TIMEOUT']
        z=dict(full_week=w['full_week'],entered=len(group),paired=len(pair),old_unknown=w['unknown'],
               raw_unknown=sum(x[2] is None for x in group),
               same_timestamp_ambiguity=sum(x[4] for x in group),
               old_resolved_new_unknown=sum(x[0] is not None and x[2] is None for x in group),
               old_unknown_new_resolved=sum(x[0] is None and x[2] is not None for x in group),
               paired_original_gross=fsum(x[0] for x in pair),
               paired_raw_gross_low=fsum(x[2][0] for x in pair),
               paired_raw_gross_high=fsum(x[3][0] for x in pair),
               paired_original_exceeds_stop=sum(x[0]< -500.000001 for x in pair),
               paired_raw_exceeds_stop_in_both=sum(x[3][0]< -500.000001 for x in pair),
               paired_raw_exceeds_stop_in_any=sum(x[2][0]< -500.000001 for x in pair),
               stable_paired_timeouts=len(timeout),
               timeout_change_low=fsum(x[2][0]-x[0] for x in timeout),
               timeout_change_high=fsum(x[3][0]-x[0] for x in timeout))
        z['paired_net_at_fee_10']=[z[key]-10*len(pair) for key in ('paired_original_gross','paired_raw_gross_low','paired_raw_gross_high')]
        weeks[k]=z
    return dict(symbol=sym,month=spec['month'],precision=precision,weekly_same_original_entries=weeks,
                originals_match_prior_evidence=True,execution_allowed=False)

if __name__=='__main__':
    _,plan,sym,ym,out=sys.argv
    p=Path(plan); plan=json.loads(p.read_text())
    for fn,h in plan['sources'].items():assert digest(Path(fn))==h,fn
    spec=next(m for m in plan['inputs'] if (m['symbol'],m['month'])==(sym,ym))
    base=Path(f'fresh_{sym}_{ym}.json');assert digest(base)==spec['baseline_file_sha256']
    d=audit(spec,Path(f'{sym}_{ym}.zip'),json.loads(base.read_text()))
    d['audit_plan_sha256']=digest(p)
    with Path(out).open('x') as file:json.dump(d,file,indent=2,allow_nan=False)
