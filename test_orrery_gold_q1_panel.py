# SPDX-License-Identifier: GPL-3.0-only
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json,subprocess,sys,tempfile,unittest
from orrery_gold_q1_panel import load_panel

PATH=Path('research_evidence/local-history-20261101/gold_h1_q1_results.json')


class GoldQ1PanelTests(unittest.TestCase):
    def load(self,value):
        raw=json.dumps(value).encode()
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'report.json';p.write_bytes(raw)
            return load_panel(p,sha256(raw).hexdigest())

    def test_real_archive_preserves_negative_full_result_and_all_months(self):
        v=load_panel(PATH,sha256(PATH.read_bytes()).hexdigest())
        self.assertEqual(v['arms']['TP_05R']['resolved'],37)
        self.assertLess(v['arms']['TP_05R']['mean_r'],0)
        self.assertTrue(all(m['mean_r']<0 for m in v['arms']['TP_05R']['by_month'].values()))
        self.assertEqual(set(v['arms']),{'TP_05R','TP_2R'})
        self.assertIsNone(v['account_return_pct'])

    def test_hash_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):load_panel(PATH,'0'*64)

    def test_rehashed_success_or_account_claims_are_rejected(self):
        base=json.loads(PATH.read_text())
        for key in ('adoption_allowed','execution_allowed','independent_holdout_verified'):
            v=deepcopy(base);v[key]=True
            with self.subTest(key=key),self.assertRaises(ValueError):self.load(v)
        v=deepcopy(base);v['account_return_pct']=0
        with self.assertRaises(ValueError):self.load(v)

    def test_rehashed_mean_or_month_changes_are_rejected(self):
        base=json.loads(PATH.read_text())
        for kind in ('mean','month'):
            v=deepcopy(base)
            if kind=='mean':v['arms']['TP_05R']['scenarios'][1]['mean_resolved_r']=.5
            else:del v['arms']['TP_05R']['by_utc_month']['2025-01']
            with self.subTest(kind=kind),self.assertRaises(ValueError):self.load(v)

    def test_period_and_source_changes_are_rejected(self):
        base=json.loads(PATH.read_text())
        for key in ('start_utc','source_revision'):
            v=deepcopy(base);v[key]=0
            with self.subTest(key=key),self.assertRaises(ValueError):self.load(v)

    def test_cli_disallows_missing_hash_and_non_history_modes(self):
        for args in (['--gold-q1-report',str(PATH)],['--test-data','--gold-q1-report',str(PATH),'--gold-q1-report-sha256','0'*64]):
            p=subprocess.run([sys.executable,'mt5_local_dashboard.py',*args],capture_output=True,timeout=10)
            self.assertEqual(p.returncode,2)


if __name__=='__main__':unittest.main()
