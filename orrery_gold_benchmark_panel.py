# SPDX-License-Identifier: GPL-3.0-only
"""Bounded, pinned archive projection for the offline history dashboard."""
from collections import Counter
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path

from orrery_gold_h1_entry_benchmark import SEEDS,comparison,START,END,Q4_START,Q2_START,Q2_END
from orrery_gold_h1_state import describe,EVIDENCE

PERIODS=('historical_2026','separate_2025_q4','separate_2025_q2')


def count(v):
    if type(v) is not int or v<0:raise ValueError('Nonnegative count required')
    return v


def check_summary(s):
    n=count(s['candidates']);done=count(s['resolved'])
    if done>n or sum(count(v) for v in s['statuses'].values())!=n or s['statuses'].get('RESOLVED_REFERENCE',0)!=done:
        raise ValueError('Summary population mismatch')
    if len(s['scenarios'])!=3:raise ValueError('All cost sensitivities required')
    for c,cost in zip(s['scenarios'],(0,.3,.6)):
        if c['additional_cost_price']!=cost:raise ValueError('Cost assumption mismatch')
        for k in ('mean_resolved_r','positive_rate_pct','pf','resolved_sequence_drawdown_r'):
            v=c[k]
            if v is not None and (type(v) not in (int,float) or not isfinite(v)):
                raise ValueError('Finite metrics required')
        if done==0 and any(c[k] is not None for k in ('mean_resolved_r','positive_rate_pct','pf','resolved_sequence_drawdown_r')):
            raise ValueError('Empty sample cannot have performance')
    if done!=n and s['net_mean_all_candidates_r'] is not None:
        raise ValueError('Unknown all-candidate mean required')


def project_summary(s):
    c=s['scenarios'][1]
    return dict(candidates=s['candidates'],resolved=s['resolved'],unresolved=s['candidates']-s['resolved'],
        mean_r=c['mean_resolved_r'],positive_rate_pct=c['positive_rate_pct'],pf=c['pf'])


def load_panel(path,expected_sha256):
    with Path(path).open('rb') as stream:raw=stream.read(2*1024*1024+1)
    if len(raw)>2*1024*1024 or sha256(raw).hexdigest()!=expected_sha256:
        raise ValueError('Benchmark archive size/hash mismatch')
    def reject(value):raise ValueError('Non-finite archive')
    v=json.loads(raw,parse_constant=reject)
    if v.get('study')!='gold_h1_entry_benchmark_v1' or v.get('fixed_seeds')!=list(SEEDS):
        raise ValueError('Fixed benchmark version/seeds required')
    for key in ('out_of_sample','independent_holdout_verified','benchmark_is_tradable_policy','execution_allowed','adoption_allowed'):
        if v.get(key) is not False:raise ValueError('Research-only scope required')
    for key in ('account_return_pct','account_max_dd_pct'):
        if key not in v or v[key] is not None:raise ValueError('Unknown account metrics required')
    if set(v['periods'])!=set(PERIODS):raise ValueError('All three periods required')
    plan_raw=(EVIDENCE/'gold_h1_entry_benchmark_plan.json').read_bytes()
    if sha256(plan_raw).hexdigest()!=v['plan_sha256']:raise ValueError('Fixed plan mismatch')
    plan=json.loads(plan_raw)
    source_raw=(EVIDENCE/'gold_h1_half_target_results.json').read_bytes()
    source_path='research_evidence/local-history-20261101/gold_h1_half_target_results.json'
    if sha256(source_raw).hexdigest()!=plan['files_sha256'][source_path]:raise ValueError('Original evidence pin mismatch')
    source=json.loads(source_raw)['periods']
    bounds={'historical_2026':(START,END),'separate_2025_q4':(Q4_START,START),'separate_2025_q2':(Q2_START,Q2_END)}
    periods={}
    for name in PERIODS:
        p=v['periods'][name];cov=p['coverage']
        if (p['start_utc'],p['end_utc_exclusive'])!=bounds[name]:raise ValueError('Period mismatch')
        if describe(source[name]['records']['TP_05R'])!=p['full_actual_summary']:raise ValueError('Full strategy summary mismatch')
        for key in ('source_raw_candidates','source_closed_or_boundary','eligible_source_candidates','matched_source_candidates','unmatched_source_candidates'):count(cov[key])
        if (cov['source_closed_or_boundary']+cov['eligible_source_candidates']!=cov['source_raw_candidates'] or
            cov['matched_source_candidates']+cov['unmatched_source_candidates']!=cov['eligible_source_candidates']):
            raise ValueError('Coverage population mismatch')
        check_summary(p['full_actual_summary']);check_summary(p['matched_actual_summary'])
        if describe(p['matched_actual_records'])!=p['matched_actual_summary']:
            raise ValueError('Matched outcomes and summary disagree')
        if len(p['matched_actual_signals'])!=cov['matched_source_candidates']:
            raise ValueError('Matched raw population mismatch')
        if sum(count(x['source_candidates']) for x in cov['strata'])!=cov['eligible_source_candidates']:
            raise ValueError('Strata population mismatch')
        included=0
        for x in cov['strata']:
            enough=count(x['control_pool'])>=count(x['source_candidates'])
            if x['included'] is not enough:raise ValueError('Stratum inclusion mismatch')
            if enough:included+=x['source_candidates']
        if included!=cov['matched_source_candidates']:raise ValueError('Matched strata mismatch')
        trials=p['trials']
        if [t['seed'] for t in trials]!=list(SEEDS):raise ValueError('All fixed trials required')
        for t in trials:
            check_summary(t['summary'])
            if len(t['sampled_clocks'])!=cov['matched_source_candidates'] or len(set(t['sampled_clocks']))!=len(t['sampled_clocks']):
                raise ValueError('Control sample population mismatch')
            unknown=t['unresolved_records']
            if len(unknown)!=t['summary']['candidates']-t['summary']['resolved']:
                raise ValueError('Unresolved records mismatch')
            if dict(Counter(r['status'] for r in unknown))!={k:n for k,n in t['summary']['statuses'].items() if k!='RESOLVED_REFERENCE'}:
                raise ValueError('Unresolved statuses mismatch')
        c=comparison(p['matched_actual_summary'],trials)
        if c!=p['comparison']:raise ValueError('Descriptive comparison mismatch')
        periods[name]=dict(start_utc=p['start_utc'],end_utc_exclusive=p['end_utc_exclusive'],
            eligible_raw=cov['eligible_source_candidates'],matched_raw=cov['matched_source_candidates'],
            unmatched_raw=cov['unmatched_source_candidates'],full_actual=project_summary(p['full_actual_summary']),
            matched_actual=project_summary(p['matched_actual_summary']),control_median_r=c['control_median_mean_resolved_r'],
            controls_at_least_actual=c['controls_with_mean_at_least_actual'],fixed_trials=c['fixed_trials'],
            control_trials_with_unresolved=c['trials_with_unresolved'])
    return dict(status='ARCHIVED_GOLD_ENTRY_BENCHMARK',report_sha256=expected_sha256,periods=periods,
                execution_allowed=False,adoption_allowed=False,account_return_pct=None,account_max_dd_pct=None)
