# SPDX-License-Identifier: GPL-3.0-only
from copy import deepcopy
from datetime import datetime,timezone
import unittest

from orrery_gold_h1_entry_benchmark import cohorts,draw,snapshot,comparison,SEEDS
from orrery_gold_h1_state import describe


def stamp(day):return int(datetime(2026,1,day,15,tzinfo=timezone.utc).timestamp())
def signal(day):return dict(at_utc=stamp(day),side='BUY',stop_distance=1)
def item(day,key='2026-01|10|BUY|002_TO_005'):
    r=signal(day)
    return dict(signal=r,stratum=key,known_at_utc=r['at_utc'])


class EntryBenchmarkTests(unittest.TestCase):
    def test_original_clocks_are_excluded_and_multiplicity_is_preserved(self):
        source=[signal(6),signal(7)]
        catalog=[item(d) for d in (6,7,8,9,12)]
        matched,audit=cohorts(source,catalog,stamp(30))
        self.assertEqual(audit['matched_source_candidates'],2)
        for seed in SEEDS:
            selected=draw(matched,seed)
            self.assertEqual(len(selected),2)
            clocks={r['at_utc'] for r in selected}
            self.assertEqual(len(clocks),2)
            self.assertFalse(clocks & {r['at_utc'] for r in source})

    def test_insufficient_stratum_is_wholly_reported_without_relaxation(self):
        source=[signal(6),signal(7)]
        matched,audit=cohorts(source,[item(d) for d in (6,7,8)],stamp(30))
        self.assertEqual(matched,{})
        self.assertEqual(audit['unmatched_source_candidates'],2)
        self.assertEqual(len(audit['unmatched_signals']),2)
        self.assertEqual(draw(matched,0),[])

    def test_hash_sampling_is_reproducible_and_order_invariant(self):
        source=[signal(6),signal(7)];catalog=[item(d) for d in (6,7,8,9,12)]
        a,_=cohorts(source,catalog,stamp(30))
        b,_=cohorts(list(reversed(source)),list(reversed(catalog)),stamp(30))
        for seed in SEEDS:self.assertEqual(draw(a,seed),draw(b,seed))
        self.assertGreater(len({tuple(r['at_utc'] for r in draw(a,s)) for s in SEEDS}),1)

    def test_unfixed_seed_cannot_select_a_favorable_run(self):
        with self.assertRaises(ValueError):draw({},40)

    def test_duplicate_clocks_are_rejected(self):
        with self.assertRaises(ValueError):cohorts([signal(6),signal(6)],[item(6)],stamp(30))
        with self.assertRaises(ValueError):cohorts([signal(6)],[item(6),item(6)],stamp(30))

    def test_feature_clock_and_source_mismatch_are_rejected(self):
        bad=item(6);bad['known_at_utc']+=60
        with self.assertRaises(ValueError):cohorts([signal(6)],[bad],stamp(30))
        bad=item(6);bad['signal']['stop_distance']=2
        with self.assertRaises(ValueError):cohorts([signal(6)],[bad],stamp(30))

    def test_entry_minute_future_high_low_do_not_affect_control_features(self):
        at=stamp(6)
        prices=[100+(i%3)*.1 for i in range(20)]+[101]
        window=[dict(close_time=at-(20-i)*3600,close=p,high=p+.2,low=p-.2) for i,p in enumerate(prices)]
        bid={at:dict(open=101,high=101.1,low=100.9,close=101)}
        ask={at:dict(open=101.1,high=101.2,low=101,close=101.1)}
        before=snapshot(window,bid,ask)
        self.assertIsNotNone(before)
        bid[at].update(high=10000,low=.1,close=9999)
        ask[at].update(high=20000,low=.2,close=19999)
        self.assertEqual(snapshot(window,bid,ask),before)
        self.assertEqual(before['known_at_utc'],at)
        self.assertIn('|10|BUY|',before['stratum'])

    def test_missing_quote_is_unknown_cost_band_not_zero(self):
        at=stamp(6);prices=[100+(i%3)*.1 for i in range(20)]+[101]
        window=[dict(close_time=at-(20-i)*3600,close=p,high=p+.2,low=p-.2) for i,p in enumerate(prices)]
        result=snapshot(window,{}, {})
        self.assertTrue(result['stratum'].endswith('|UNKNOWN'))

    def test_incomplete_runs_are_retained_and_rank_is_not_p_value(self):
        actual=describe([dict(status='RESOLVED_REFERENCE',r=.5,initial_risk_price=10,exit_reason='TP_TOUCH')])
        unknown=describe([dict(status='CENSORED_AT_SIDE_GAP')])
        same=deepcopy(actual)
        value=comparison(actual,[dict(summary=unknown),dict(summary=same)])
        self.assertEqual(value['fixed_trials'],2)
        self.assertEqual(value['trials_with_unresolved'],1)
        self.assertEqual(value['controls_with_numeric_mean'],1)
        self.assertTrue(value['descriptive_only_not_p_value'])

    def test_no_comparable_candidates_cannot_become_zero_edge(self):
        value=comparison(describe([]),[dict(summary=describe([])) for _ in SEEDS])
        self.assertIsNone(value['actual_minus_control_median_r'])
        self.assertIsNone(value['control_median_mean_resolved_r'])


if __name__=='__main__':unittest.main()
