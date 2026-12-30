# SPDX-License-Identifier: GPL-3.0-only
"""Pinned first-Q1 archive for offline history display; no execution claims."""
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
from orrery_gold_h1_q1 import START,END,REVISION,SOURCE_REPO,validate_manifest
from orrery_gold_h1_state import EVIDENCE,describe


def load_panel(path,expected_sha256):
    with Path(path).open('rb') as stream:raw=stream.read(1024*1024+1)
    if len(raw)>1024*1024 or sha256(raw).hexdigest()!=expected_sha256:raise ValueError('Q1 archive size/hash mismatch')
    def reject(value):raise ValueError('Non-finite Q1 archive')
    v=json.loads(raw,parse_constant=reject)
    if v.get('study')!='gold_h1_q1_fixed_validation_v1' or (v['start_utc'],v['end_utc_exclusive'])!=(START,END):raise ValueError('Fixed Q1 scope required')
    if v.get('source_revision')!=REVISION or v.get('source_repository')!=SOURCE_REPO:raise ValueError('Fixed source required')
    for key in ('independent_holdout_verified','prospective_calendar_period','forecast_calibrated','execution_allowed','adoption_allowed'):
        if v.get(key) is not False:raise ValueError('Unverified scope must remain false')
    for key in ('account_return_pct','account_max_dd_pct'):
        if key not in v or v[key] is not None:raise ValueError('Unknown account metrics required')
    plan_raw=(EVIDENCE/'gold_h1_q1_plan.json').read_bytes()
    if sha256(plan_raw).hexdigest()!=v['plan_sha256']:raise ValueError('Fixed plan pin mismatch')
    plan=json.loads(plan_raw);source_raw=(EVIDENCE/'gold_h1_q1_source_manifest.json').read_bytes()
    source_key='research_evidence/local-history-20261101/gold_h1_q1_source_manifest.json'
    if sha256(source_raw).hexdigest()!=plan['files_sha256'][source_key]:raise ValueError('Source manifest pin mismatch')
    manifest=json.loads(source_raw);validate_manifest(manifest)
    if set(v['audit']['source_files'])!=set(manifest['files']):raise ValueError('All source files required')
    if set(v['arms'])!={'TP_05R','TP_2R'} or set(v['records'])!=set(v['arms']):raise ValueError('Both fixed targets required')
    arms={}
    for name,s in v['arms'].items():
        rows=v['records'][name]
        if any(not START<=r['at_utc']<END for r in rows) or len({r['at_utc'] for r in rows})!=len(rows):raise ValueError('Entry period or uniqueness mismatch')
        expected=describe(rows)
        if any(s.get(k)!=x for k,x in expected.items()):raise ValueError('Q1 outcomes and summary disagree')
        if set(s['by_utc_month'])!={'2025-01','2025-02','2025-03'}:raise ValueError('All Q1 months required')
        months={}
        for month,summary in s['by_utc_month'].items():
            subset=[r for r in rows if datetime.fromtimestamp(r['at_utc'],timezone.utc).strftime('%Y-%m')==month]
            if describe(subset)!=summary:raise ValueError('Monthly outcomes disagree')
            months[month]=dict(resolved=summary['resolved'],mean_r=summary['scenarios'][1]['mean_resolved_r'])
        metric=s['scenarios'][1]
        arms[name]=dict(candidates=s['candidates'],resolved=s['resolved'],unresolved=s['candidates']-s['resolved'],
            positive_rate_pct=metric['positive_rate_pct'],mean_r=metric['mean_resolved_r'],pf=metric['pf'],
            resolved_sequence_drawdown_r=metric['resolved_sequence_drawdown_r'],by_month=months)
    return dict(status='ARCHIVED_GOLD_Q1_FIXED_VALIDATION',report_sha256=expected_sha256,
        start_utc=START,end_utc_exclusive=END,arms=arms,execution_allowed=False,adoption_allowed=False,
        account_return_pct=None,account_max_dd_pct=None)
