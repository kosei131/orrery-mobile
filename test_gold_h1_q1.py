# SPDX-License-Identifier: GPL-3.0-only
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha1
from pathlib import Path
import tempfile,unittest

from orrery_gold_h1_q1 import load_q1,measure,START,END,SOURCE_REPO,REVISION,validate_manifest


class H1Q1Tests(unittest.TestCase):
    def make_source(self,root):
        manifest=dict(source_repository=SOURCE_REPO,source_revision=REVISION,files={})
        for side in ('bid','ask'):
            for month in (1,2,3):
                at=int(datetime(2025,month,2,tzinfo=timezone.utc).timestamp())
                price=100 if side=='bid' else 100.1
                raw=('timestamp,open,high,low,close\n'+''.join(f'{(at+i*60)*1000},{price},{price+.2},{price-.2},{price+.1}\n' for i in range(2))).encode()
                name=f'{side}_2025_{month:02}.csv';(root/name).write_bytes(raw)
                manifest['files'][name]=dict(path=f'xauusd/{side}/m1/xauusd_{side}_m1_2025_{month:02}.csv',
                    git_blob_sha=sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest(),bytes=len(raw))
        return manifest

    def test_monthly_pins_and_paired_source_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);manifest=self.make_source(root);bid,ask,bars,audit=load_q1(root,manifest)
            self.assertEqual(audit['paired_minutes'],6)
            self.assertEqual(audit['unpaired_minutes'],dict(bid=0,ask=0))
            self.assertEqual(len(audit['source_files']),6)
            self.assertEqual(bars,[])

    def test_modified_csv_is_rejected_without_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);manifest=self.make_source(root);path=root/'bid_2025_01.csv'
            path.write_bytes(path.read_bytes().replace(b'100.2',b'100.3'))
            with self.assertRaises(ValueError):load_q1(root,manifest)
            self.assertIn(b'100.3',path.read_bytes())

    def test_inventory_revision_and_path_cannot_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);base=self.make_source(root)
            for case in ('missing','revision','path'):
                v=deepcopy(base)
                if case=='missing':del v['files']['ask_2025_03.csv']
                elif case=='revision':v['source_revision']='0'*40
                else:v['files']['bid_2025_01.csv']['path']='../other.csv'
                with self.subTest(case=case),self.assertRaises(ValueError):validate_manifest(v)

    def test_wrong_month_even_with_new_blob_pin_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);manifest=self.make_source(root)
            path=root/'bid_2025_01.csv';raw=(root/'bid_2025_02.csv').read_bytes();path.write_bytes(raw)
            manifest['files'][path.name].update(git_blob_sha=sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest(),bytes=len(raw))
            with self.assertRaises(ValueError):load_q1(root,manifest)

    def test_fixed_period_and_empty_performance_remain_unknown(self):
        with self.assertRaises(ValueError):measure({}, {}, [],START+60,END)
        v=measure({}, {}, [])
        for arm in v['arms'].values():
            self.assertEqual(arm['resolved'],0)
            self.assertIsNone(arm['scenarios'][1]['mean_resolved_r'])
            self.assertIsNone(arm['net_mean_all_candidates_r'])

    def test_crossed_bidask_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);manifest=self.make_source(root)
            for month in (1,2,3):
                path=root/f'ask_2025_{month:02}.csv';raw=path.read_bytes().replace(b'100.1',b'99.1').replace(b'100.3',b'99.3').replace(b'99.89999999999999',b'98.9').replace(b'100.19999999999999',b'99.2')
                path.write_bytes(raw);manifest['files'][path.name].update(git_blob_sha=sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest(),bytes=len(raw))
            with self.assertRaisesRegex(ValueError,'Crossed quotes'):load_q1(root,manifest)


if __name__=='__main__':unittest.main()
