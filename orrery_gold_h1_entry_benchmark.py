# SPDX-License-Identifier: GPL-3.0-only
"""Matched-time controls for H1 crossover timing; descriptive, not a p-value."""
import argparse
from collections import Counter,defaultdict
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean,median

from orrery_gold_ab_archive_comparison import aggregate_complete
from orrery_gold_clock_audit import NY
from orrery_gold_entry_routing import START as Q2_START, END as Q2_END, load as load_q2
from orrery_gold_h1_half_target import candidates,replay_target
from orrery_gold_h1_state import EVIDENCE,describe,features
from orrery_gold_nested_wave_october import complete_m5
from orrery_gold_pullback_study import START,END,load_archive
from orrery_gold_session_breakout import Q4_START,load_q4
from orrery_gold_session_hourly import chains,open_horizon

SEEDS=tuple(range(40))


def snapshot(window,bid,ask):
    current=window[-1];previous=window[:-1];at=current['close_time']
    average=mean(r['close'] for r in previous)
    side='BUY' if current['close']>average else 'SELL' if current['close']<average else None
    if side is None:return None
    ranges=[max(b['high']-b['low'],abs(b['high']-a['close']),abs(b['low']-a['close']))
            for a,b in zip(previous[-15:],previous[-14:])]
    distance=2*mean(ranges)
    if distance<=0:return None
    signal=dict(at_utc=at,side=side,stop_distance=distance)
    f=features(window,signal,bid[at]['open'] if at in bid else None,ask[at]['open'] if at in ask else None)
    if f['vhf14_slope']!='RISING':return None
    utc=datetime.fromtimestamp(at,timezone.utc);ny=utc.astimezone(NY)
    key=f"{utc:%Y-%m}|{ny.hour:02}|{side}|{f['groups']['friction_r']}"
    return dict(signal=signal,stratum=key,known_at_utc=at)


def cohorts(source,catalog,end):
    if len({r['at_utc'] for r in source})!=len(source):raise ValueError('Duplicate source clocks')
    by_clock={r['signal']['at_utc']:r for r in catalog}
    if len(by_clock)!=len(catalog):raise ValueError('Duplicate catalog clocks')
    all_source={r['at_utc'] for r in source};real=defaultdict(list);pools=defaultdict(list)
    closed=0
    for r in source:
        at=r['at_utc'];entry=by_clock.get(at)
        if entry is None or entry['signal']!=r or entry['known_at_utc']!=at:
            raise ValueError('Source and causal catalog disagree')
        if not open_horizon(at,end):closed+=1;continue
        real[entry['stratum']].append(r)
    for item in catalog:
        r=item['signal'];at=r['at_utc']
        if item['known_at_utc']!=at:raise ValueError('Unconfirmed control features')
        if at not in all_source and at<end and open_horizon(at,end):pools[item['stratum']].append(r)
    matched={};audit=[];unmatched=[]
    for key,rows in sorted(real.items()):
        pool=sorted(pools[key],key=lambda r:r['at_utc'])
        enough=len(pool)>=len(rows)
        audit.append(dict(stratum=key,source_candidates=len(rows),control_pool=len(pool),included=enough))
        if enough:matched[key]=(sorted(rows,key=lambda r:r['at_utc']),pool)
        else:unmatched.extend(rows)
    return matched,dict(source_raw_candidates=len(source),source_closed_or_boundary=closed,
        eligible_source_candidates=sum(map(len,real.values())),matched_source_candidates=sum(len(v[0]) for v in matched.values()),
        unmatched_source_candidates=len(unmatched),strata=audit,unmatched_signals=sorted(unmatched,key=lambda r:r['at_utc']))


def draw(matched,seed):
    if seed not in SEEDS:raise ValueError('Seed outside fixed benchmark set')
    selected=[]
    for key,(real,pool) in sorted(matched.items()):
        def rank(r):
            return (sha256(f'{seed}|{key}|{r["at_utc"]}'.encode()).hexdigest(),r['at_utc'])
        chosen=sorted(pool,key=rank)[:len(real)]
        if len(chosen)!=len(real):raise ValueError('Incomplete matched sample')
        selected.extend(chosen)
    if len({r['at_utc'] for r in selected})!=len(selected):raise ValueError('Duplicate sampled control')
    return sorted(selected,key=lambda r:r['at_utc'])


def comparison(real,trials):
    value=real['scenarios'][1]['mean_resolved_r']
    means=[t['summary']['scenarios'][1]['mean_resolved_r'] for t in trials]
    available=sorted(v for v in means if v is not None)
    def order(p):return available[int((len(available)-1)*p)] if available else None
    center=median(available) if available else None
    return dict(actual_matched_mean_resolved_r=value,control_median_mean_resolved_r=center,
        actual_minus_control_median_r=value-center if value is not None and center is not None else None,
        control_empirical_p05=order(.05),control_empirical_p95=order(.95),
        controls_with_mean_at_least_actual=sum(x>=value for x in available) if value is not None else None,
        controls_with_numeric_mean=len(available),fixed_trials=len(trials),
        trials_with_unresolved=sum(t['summary']['candidates']!=t['summary']['resolved'] for t in trials),
        descriptive_only_not_p_value=True,independent_holdout_verified=False)


def measure(bid,ask,m5,start,end,expected):
    h1=aggregate_complete(m5,3600);source=list(candidates(h1,bid,ask,end))
    actual,_=replay_target(source,bid,ask,end,.5)
    if actual!=expected:raise ValueError('Original 0.5R records did not reproduce')
    catalog=[]
    for window in chains(h1,session=True):
        if window[-1]['close_time']>=end:break
        item=snapshot(window,bid,ask)
        if item is not None:catalog.append(item)
    matched,coverage=cohorts(source,catalog,end)
    real_signals=sorted([r for real,_ in matched.values() for r in real],key=lambda r:r['at_utc'])
    real_rows,real_skips=replay_target(real_signals,bid,ask,end,.5)
    real_summary=describe(real_rows);trials=[]
    for seed in SEEDS:
        selected=draw(matched,seed)
        rows,skip=replay_target(selected,bid,ask,end,.5)
        trials.append(dict(seed=seed,sampled_clocks=[r['at_utc'] for r in selected],
            signal_sha256=sha256(json.dumps(selected,sort_keys=True,separators=(',',':')).encode()).hexdigest(),
            summary=describe(rows),skipped=skip,
            unresolved_records=[r for r in rows if r['status']!='RESOLVED_REFERENCE']))
    return dict(start_utc=start,end_utc_exclusive=end,original_reproduced=True,coverage=coverage,
        full_actual_summary=describe(actual),matched_actual_summary=real_summary,matched_actual_skipped=real_skips,
        matched_actual_signals=real_signals,matched_actual_records=real_rows,
        comparison=comparison(real_summary,trials),trials=trials,
        same_raw_candidates_not_same_trades=True,condition_matching_is_retrospective=True)


def run(current,prior,q2root):
    raw=(EVIDENCE/'gold_h1_entry_benchmark_plan.json').read_bytes();plan=json.loads(raw)
    for name,expected in plan['files_sha256'].items():
        if sha256(Path(__file__).parent.joinpath(name).read_bytes()).hexdigest()!=expected:
            raise ValueError('Benchmark code/input pin mismatch: '+name)
    original=json.loads((EVIDENCE/'gold_h1_half_target_results.json').read_text())['periods']
    bid,ask,m5,_,_,_=load_archive(current)
    recent=measure(bid,ask,m5,START,END,original['historical_2026']['records']['TP_05R'])
    bid,ask,_,_=load_q4(prior)
    m5=complete_m5({t:bid[t] for t in bid.keys() & ask.keys()},Q4_START,START)
    older=measure(bid,ask,m5,Q4_START,START,original['separate_2025_q4']['records']['TP_05R'])
    bid,ask,m5,_=load_q2(q2root)
    q2result=measure(bid,ask,m5,Q2_START,Q2_END,original['separate_2025_q2']['records']['TP_05R'])
    return dict(study='gold_h1_entry_benchmark_v1',plan_sha256=sha256(raw).hexdigest(),fixed_seeds=list(SEEDS),
        periods=dict(historical_2026=recent,separate_2025_q4=older,separate_2025_q2=q2result),
        out_of_sample=False,independent_holdout_verified=False,benchmark_is_tradable_policy=False,
        execution_allowed=False,adoption_allowed=False,account_return_pct=None,account_max_dd_pct=None)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive_2026',type=Path);p.add_argument('archive_q4',type=Path)
    p.add_argument('archive_q2',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();v=run(a.archive_2026,a.archive_q4,a.archive_q2)
    with a.output.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(v,stream,indent=2,allow_nan=False);stream.write('\n')
