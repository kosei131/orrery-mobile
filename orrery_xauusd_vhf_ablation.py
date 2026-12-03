"""Frozen historical XAUUSD filter comparison; never executes orders."""
import argparse
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
from unittest.mock import patch
import orrery_xauusd_october_entry as replay
from orrery_public_xau_sequence_study import report_from_bars as original
from orrery_xauusd_vhf_signals import report_from_bars

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def study(meta, data_dir):
    month=meta['month']
    p=data_dir/f"XAUUSD_{month}.zip"
    with patch.multiple(replay, ARCHIVE_SHA=meta['archive_sha256'],
                        CSV=f"DAT_ASCII_XAUUSD_T_{month}.csv",
                        START=int(datetime.fromisoformat(meta['start']).timestamp()),
                        END=int(datetime.fromisoformat(meta['end']).timestamp())):
        sec,audit=replay.load(p)
    clocks=sorted(sec)
    minutes=replay.minute_rows(sec,clocks)
    all_arms={}
    for tie in (0,1):
        m15=replay.bars(minutes,900,tie)
        m5=replay.bars(minutes,300,tie)
        on=report_from_bars(m15,m5,require_vhf=True)
        off=report_from_bars(m15,m5,require_vhf=False)
        assert on==original(m15,m5), "Original filter result changed"
        assert len(off['confirmation_evidence'])==on['unique_one_to_one_sweep_m5_matches']
        key=lambda c:(c['sweep_close'], c['confirmation_close'], c['side'])
        assert set(map(key,on['confirmation_evidence']))<=set(map(key,off['confirmation_evidence']))
        arms={}
        for label, seq in [('VHF_ON',on),('VHF_OFF',off)]:
            a=replay.play(seq,sec,clocks,minutes,m15,'CONFIRMATION')
            for s in a['scenarios']:
                w=s['weekly_by_entry_est'].values()
                assert sum(x['n'] for x in w)==a['resolved']
                assert math.isclose(math.fsum(x['total_r'] for x in w),s['total_r'],abs_tol=1e-12)
            arms[label]=a
        all_arms[str(tie)]={'sweeps':on['m15_sweeps'],'confirmed':on['unique_one_to_one_sweep_m5_matches'],
            'vhf_evaluable':on['sweep_time_vhf_evaluable'],'vhf_passed':on['sweep_time_vhf_research_passed'],
            'm5':len(m5),'m15':len(m15),'arms':arms}
    return {'archive':meta,'audit':audit,'bar_ties':all_arms}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('plan',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--month')
    args=p.parse_args()
    plan=json.loads(args.plan.read_text())
    for f, expected in plan['files'].items():
        assert digest(Path(f))==expected, f
    months=[x for x in plan['months'] if args.month is None or x['month']==args.month]
    assert months
    result={'plan_sha256':digest(args.plan),'execution_allowed':False,'account_pnl':None,
            'periods':[study(x,args.plan.parent) for x in months]}
    with args.output.open('x') as out:
        json.dump(result,out,indent=2,allow_nan=False)

if __name__=='__main__':
    main()
