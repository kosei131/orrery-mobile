"""Offline unchanged September replication of the October USDJPY study."""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from math import isclose
from pathlib import Path

import orrery_usdjpy_october_entry as entry
from orrery_usdjpy_october_trend import build
import orrery_usdjpy_october_delay as delay

ARCHIVE_KEY="nextdata/USDJPY_202609_verified.zip"
OLD_WEEKS='("2026-W40","2026-W41","2026-W42","2026-W43","2026-W44")'


def run(root, archive, plan):
    digest=lambda p:sha256(p.read_bytes()).hexdigest()
    for f,h in plan["sha256"].items():
        if digest(archive if f==ARCHIVE_KEY else root/f)!=h:
            raise ValueError(f"Source pin mismatch: {f}")
    if tuple(plan["delays_seconds"])!=delay.DELAYS or plan["base_cost_pips"]!=delay.FEE_PIPS:
        raise ValueError("Frozen delays or fee mismatch")
    start=datetime.fromisoformat(plan["start_utc"])
    end=datetime.fromisoformat(plan["end_utc_exclusive"])
    first=start.date()
    last=(end-timedelta(microseconds=1)).date()
    weeks=sorted({f"{d.year}-W{d.week:02d}" for d in
                  ((first+timedelta(days=i)).isocalendar() for i in range(1+(last-first).days))})
    # The upstream loader uses module-level archive identification and time bounds.
    # Rebind only those four values; no strategy or execution constant is altered.
    entry.ARCHIVE_SHA=plan["sha256"][ARCHIVE_KEY]
    entry.CSV=plan["archive_member"]
    entry.START,entry.END=int(start.timestamp()),int(end.timestamp())
    # Adapt the pinned delay report's hardcoded October week labels only.
    p=root/'orrery_usdjpy_october_delay.py'
    src=p.read_text(encoding='utf-8')
    if src.count(OLD_WEEKS)!=1:raise ValueError("Expected single reporting-only October week list")
    ns={"__name__":"fixed_september_delay_reporting"}
    exec(compile(src.replace(OLD_WEEKS,repr(tuple(weeks))),p.name,"exec"),ns)
    sec,audit=entry.load(archive)
    clocks=sorted(sec);mins=entry.minute_rows(sec,clocks);result={}
    for tie in (0,1):
        m5=entry.bars(mins,300,tie);m15=entry.bars(mins,900,tie);h4=entry.bars(mins,14400,tie)
        candidates=build(m5,m15,h4)
        rows={str(seconds):ns['delayed_replay'](candidates,sec,clocks,mins,m15,seconds)
              for seconds in delay.DELAYS}
        ref=entry.play(dict(confirmation_evidence=candidates,retest_observations=[]),
                       sec,clocks,mins,m15,'CONFIRMATION')
        for row in rows.values():
            if not isclose(sum(row["weekly_r"].values()),row["total_r"],rel_tol=1e-10,abs_tol=1e-10):
                raise ValueError("Weekly summaries do not reconcile")
        if not isclose(rows['0']['total_r'],ref['scenarios'][1]['total_r'],rel_tol=1e-10,abs_tol=1e-10) or rows['0']['resolved']!=ref['resolved']:
            raise ValueError("Zero delay doesn't match direct replay")
        result[str(tie)]=dict(baseline_cost_sensitivity=ref['scenarios'],delays=rows,
                              completed_bars={"M5":len(m5),"M15":len(m15),"H4":len(h4)})
    return dict(study=plan["study"],first_quote_utc=datetime.fromtimestamp(clocks[0],timezone.utc).isoformat(),
                last_quote_utc=datetime.fromtimestamp(clocks[-1],timezone.utc).isoformat(),audit=audit,
                source_code_and_archive_verified=True,zero_delay_and_weekly_crosschecks=True,
                results=result,independent_holdout_verified=False,execution_allowed=False,adoption_allowed=False)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive',type=Path);p.add_argument('plan',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();plan=json.loads(a.plan.read_text(encoding="utf-8"))
    r=run(Path(__file__).resolve().parent,a.archive,plan)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,indent=2,allow_nan=False)
