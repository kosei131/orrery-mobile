"""Frozen replication wrapper. Does not change fixed-dollar signals or fill rules."""
import calendar,json,sys
from pathlib import Path
from datetime import date
from orrery_xauusd_vhf_ablation import digest
from orrery_fixed_dollar_replay import run

def main():
    _,pp,sym,ym,out=sys.argv
    p=Path(pp)
    j=json.loads(p.read_text())
    for f,h in j['sources'].items(): assert digest(Path(f))==h,f
    spec=next(m for m in j['inputs'] if (m['symbol'],m['month'])==(sym,ym))
    d=run(spec,p.parent/f'{sym}_{ym}.zip')
    yr,mo=int(ym[:4]),int(ym[4:])
    business=[date(yr,mo,k) for k in range(1,calendar.monthrange(yr,mo)[1]+1) if date(yr,mo,k).weekday()<5]
    assert d['archives']['first_est']<=business[0].isoformat(),d['archives']
    assert d['archives']['last_est']>=business[-1].isoformat(),d['archives']
    d['plan_sha256']=digest(p)
    with Path(out).open('x') as f:json.dump(d,f,indent=2,allow_nan=False)
if __name__=='__main__':main()
