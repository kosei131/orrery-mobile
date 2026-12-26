# SPDX-License-Identifier: GPL-3.0-only
"""First fixed-condition Q1 evaluation in this H1 workflow; no orders."""
import argparse
from datetime import datetime,timezone
from hashlib import sha1,sha256
import json
from pathlib import Path
import re

from orrery_gold_ab_archive_comparison import aggregate_complete
from orrery_gold_clock_audit import audit as clock_audit
from orrery_gold_h1_half_target import candidates,replay_target
from orrery_gold_h1_state import EVIDENCE,describe
from orrery_gold_nested_wave_october import complete_m5
from orrery_gold_pullback_study import suspect_flat_minutes
from orrery_paired_archive_study import REVISION,read_side

START=int(datetime(2025,1,1,tzinfo=timezone.utc).timestamp())
END=int(datetime(2025,4,1,tzinfo=timezone.utc).timestamp())
SOURCE_REPO='kevingtlin/Market-Data-Lab'


def validate_manifest(manifest):
    expected={f'{s}_2025_{m:02}.csv' for s in ('bid','ask') for m in (1,2,3)}
    if manifest['source_repository']!=SOURCE_REPO or manifest['source_revision']!=REVISION or set(manifest['files'])!=expected:
        raise ValueError('Fixed Q1 source inventory required')
    for side in ('bid','ask'):
        for month in (1,2,3):
            f=manifest['files'][f'{side}_2025_{month:02}.csv']
            if f['path']!=f'xauusd/{side}/m1/xauusd_{side}_m1_2025_{month:02}.csv':raise ValueError('Source path mismatch')
            if not isinstance(f['git_blob_sha'],str) or not re.fullmatch('[0-9a-f]{40}',f['git_blob_sha']):raise ValueError('Fixed blob SHA required')
            if type(f['bytes']) is not int or not 0<f['bytes']<=20*1024*1024:raise ValueError('File size limit')


def load_q1(root,manifest):
    validate_manifest(manifest)
    sides={};audits={}
    for side in ('bid','ask'):
        rows={}
        for month in (1,2,3):
            name=f'{side}_2025_{month:02}.csv';path=Path(root)/name;pin=manifest['files'][name]
            if path.is_symlink() or not path.is_file() or path.stat().st_size!=pin['bytes']:raise ValueError('Regular pinned CSV required: '+name)
            raw=path.read_bytes()
            if sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest()!=pin['git_blob_sha']:raise ValueError('CSV blob pin mismatch: '+name)
            new,audit=read_side(path)
            if rows.keys() & new.keys() or any((d.year,d.month)!=(2025,month) for d in
                (datetime.fromtimestamp(t,timezone.utc) for t in new)):raise ValueError('CSV month/overlap mismatch: '+name)
            rows.update(new);audits[name]=audit
        sides[side]=rows
    bid,ask=sides['bid'],sides['ask'];shared=bid.keys() & ask.keys();before=len(shared)
    if any(ask[t][k]<bid[t][k] for t in shared for k in ('open','high','low','close')):raise ValueError('Crossed quotes')
    unpaired=dict(bid=len(bid)-before,ask=len(ask)-before)
    for t in set(suspect_flat_minutes(bid))|set(suspect_flat_minutes(ask)):
        bid.pop(t,None);ask.pop(t,None)
    shared=bid.keys() & ask.keys()
    m5=complete_m5({t:bid[t] for t in shared},START,END)
    return bid,ask,m5,dict(source_files=audits,paired_minutes=len(shared),unpaired_minutes=unpaired,
        removed_flat_paired_minutes=before-len(shared))


def measure(bid,ask,m5,start=START,end=END):
    if (start,end)!=(START,END):raise ValueError('Fixed Q1 boundaries required')
    h1=aggregate_complete(m5,3600);found=list(candidates(h1,bid,ask,end));arms={};records={}
    for name,target in (('TP_05R',.5),('TP_2R',2)):
        rows,skip=replay_target(found,bid,ask,end,target)
        arms[name]=dict(describe(rows),skipped=skip,
            resolved_per_calendar_week=sum(r['status']=='RESOLVED_REFERENCE' for r in rows)*604800/(end-start),
            by_utc_month={f'2025-{m:02}':describe([r for r in rows if datetime.fromtimestamp(r['at_utc'],timezone.utc).month==m]) for m in (1,2,3)})
        records[name]=rows
    return dict(start_utc=START,end_utc_exclusive=END,complete_h1=len(h1),passing_signals=len(found),arms=arms,records=records)


def run(root):
    raw=(EVIDENCE/'gold_h1_q1_plan.json').read_bytes();plan=json.loads(raw)
    for filename,expected in plan['files_sha256'].items():
        if sha256(Path(__file__).parent.joinpath(filename).read_bytes()).hexdigest()!=expected:raise ValueError('Q1 code/source manifest pin mismatch: '+filename)
    manifest=json.loads((EVIDENCE/'gold_h1_q1_source_manifest.json').read_text())
    bid,ask,m5,audit=load_q1(root,manifest)
    return dict(study='gold_h1_q1_fixed_validation_v1',**measure(bid,ask,m5),audit=audit,
        source_repository=SOURCE_REPO,source_revision=REVISION,clock_audit=clock_audit(bid,ask,START,END),
        plan_sha256=sha256(raw).hexdigest(),first_evaluation_in_saved_h1_workflow=True,
        historical_period_selected_before_outcomes=True,independent_holdout_verified=False,
        prospective_calendar_period=False,forecast_calibrated=False,
        execution_allowed=False,adoption_allowed=False,account_return_pct=None,account_max_dd_pct=None)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive_q1',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();result=run(a.archive_q1)
    with a.output.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(result,stream,indent=2,allow_nan=False);stream.write('\n')
