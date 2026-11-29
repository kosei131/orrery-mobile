# SPDX-License-Identifier: GPL-3.0-only
import copy,json,subprocess,sys,tempfile,unittest
from hashlib import sha256
from pathlib import Path
from orrery_gold_benchmark_panel import load_panel

PATH=Path('research_evidence/local-history-20261101/gold_h1_entry_benchmark_results.json')


class GoldBenchmarkPanelTests(unittest.TestCase):
    def load(self,value):
        raw=json.dumps(value).encode()
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'report.json';p.write_bytes(raw)
            return load_panel(p,sha256(raw).hexdigest())

    def test_real_archive_keeps_full_and_matched_performance_separate(self):
        v=load_panel(PATH,sha256(PATH.read_bytes()).hexdigest())
        q2=v['periods']['separate_2025_q2']
        self.assertLess(q2['full_actual']['mean_r'],0)
        self.assertGreater(q2['matched_actual']['mean_r'],0)
        self.assertEqual(q2['unmatched_raw'],4)
        self.assertEqual(q2['fixed_trials'],40)
        self.assertFalse(v['execution_allowed'])
        self.assertIsNone(v['account_return_pct'])

    def test_wrong_hash_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'hash'):load_panel(PATH,'0'*64)

    def test_rehashed_live_and_account_claims_are_rejected(self):
        base=json.loads(PATH.read_text())
        for key in ('out_of_sample','adoption_allowed','benchmark_is_tradable_policy'):
            v=copy.deepcopy(base);v[key]=True
            with self.subTest(key=key),self.assertRaises(ValueError):self.load(v)
        v=copy.deepcopy(base);v['account_return_pct']=0
        with self.assertRaises(ValueError):self.load(v)

    def test_rehashed_full_and_matched_mean_corruption_is_rejected(self):
        base=json.loads(PATH.read_text())
        for key in ('full_actual_summary','matched_actual_summary'):
            v=copy.deepcopy(base);v['periods']['historical_2026'][key]['scenarios'][1]['mean_resolved_r']+=.1
            with self.subTest(key=key),self.assertRaises(ValueError):self.load(v)

    def test_rehashed_trial_coverage_and_period_corruption_are_rejected(self):
        base=json.loads(PATH.read_text())
        for kind in ('trial','coverage','period'):
            v=copy.deepcopy(base);p=v['periods']['historical_2026']
            if kind=='trial':p['trials'][0]['seed']=1
            elif kind=='coverage':p['coverage']['matched_source_candidates']+=1
            else:p['start_utc']+=60
            with self.subTest(kind=kind),self.assertRaises(ValueError):self.load(v)

    def test_authenticated_history_snapshot_exposes_projected_archive(self):
        import csv,re
        from datetime import datetime,timezone
        from urllib.request import Request,urlopen
        with tempfile.TemporaryDirectory() as tmp:
            for label,step in [('M5',300),('M15',900),('H4',14400)]:
                with (Path(tmp)/f'XAUUSD_{label}_UNVERIFIED_QUOTE.csv').open('w',newline='',encoding='utf-8') as stream:
                    writer=csv.writer(stream);writer.writerow(['timestamp_utc','bid_open','bid_high','bid_low','bid_close'])
                    for i in range(100):writer.writerow([datetime.fromtimestamp(i*step,timezone.utc).isoformat(),100,102,99,101])
            process=subprocess.Popen([sys.executable,'-u','mt5_local_dashboard.py','--history-dir',tmp,
                '--gold-benchmark-report',str(PATH),'--gold-benchmark-report-sha256',sha256(PATH.read_bytes()).hexdigest(),
                '--gold-q1-report','research_evidence/local-history-20261101/gold_h1_q1_results.json',
                '--gold-q1-report-sha256',sha256(Path('research_evidence/local-history-20261101/gold_h1_q1_results.json').read_bytes()).hexdigest()],
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                process.stdout.readline();line=process.stdout.readline()
                token=re.search(r'http://127\.0\.0\.1:8765/#([\w-]+)',line)
                self.assertIsNotNone(token,'History viewer did not start')
                request=Request('http://127.0.0.1:8765/api/snapshot',headers={'X-Orrery-Token':token.group(1)})
                with urlopen(request,timeout=5) as response:value=json.loads(response.read())
                self.assertEqual(value['status'],'PUBLIC_HISTORY_RESEARCH')
                panel=value['gold_benchmark_archive']
                self.assertLess(panel['periods']['separate_2025_q2']['full_actual']['mean_r'],0)
                self.assertNotIn('trials',panel)
                self.assertIsNone(value['balance'])
                self.assertFalse(panel['execution_allowed'])
                self.assertEqual(value['gold_q1_validation']['arms']['TP_05R']['resolved'],37)
                self.assertLess(value['gold_q1_validation']['arms']['TP_05R']['mean_r'],0)
            finally:
                process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
                process.stdout.close();process.stderr.close()

    def test_cli_rejects_missing_hash_and_non_history_modes(self):
        for args in (['--gold-benchmark-report',str(PATH)],['--test-data','--gold-benchmark-report',str(PATH),'--gold-benchmark-report-sha256','0'*64]):
            p=subprocess.run([sys.executable,'mt5_local_dashboard.py',*args],capture_output=True,timeout=10)
            self.assertEqual(p.returncode,2)


if __name__=='__main__':unittest.main()
