import csv
import io
import tempfile
import unittest
from pathlib import Path
import test_lsr03_account_study as fixture
import test_lsr03_account_replay as account_fixture
from lsr04_tick_archive import _encode
from orrery_tradingview_study import study,prepare,verify


def export(bars,interval):
    s=io.StringIO();w=csv.writer(s);w.writerow(['time','open','high','low','close'])
    for b in bars:w.writerow([b['close_time']-interval,*(b[k] for k in ('open','high','low','close'))])
    return s.getvalue().encode()

class StudyTests(unittest.TestCase):
    def setUp(self):
        f=fixture.AccountStudyTests();f.setUp();self.f=f.fixture;self.addCleanup(f.doCleanups)
        f=self.f
        self.raw={name:export(bars,seconds) for name,bars,seconds in (('H4',f.h,14400),('M15',f.f,900),('M5',f.m,300))}
        self.settings=dict(symbol='XAUUSD',data_source='SYNTHETIC_STUDY',chart_type='STANDARD',price_basis='UNKNOWN',
            time_format='UNIX_SECONDS',column_map={k:k for k in ('time','open','high','low','close')},as_of_s=f.end,
            strategy=dict(buffer=.1,target_r=2,period=2,min_vhf=0,left=1,right=1,lifetime=6000))
    def test_invalid_ohlc_is_rejected_before_float_rounding(self):
        from orrery_tradingview_study import normalize

        raw = b'time,open,high,low,close\n0,100.00000000000000001,100,99,100\n'
        with self.assertRaisesRegex(ValueError, 'Invalid OHLC'):
            normalize(raw, timeframe='M5', settings=self.settings)

    def test_out_of_range_csv_blocks_only_its_session_before_catalog_access(self):
        from unittest.mock import patch
        from orrery_aligned_account_study import compare_sessions

        bad = dict(start_s=0, end_s=self.f.end, raw_csvs=dict(self.raw, M5=b'time,open,high,low,close\n0,1e999999999,100,100,100\n'),
                   path='must not be opened', catalog_sha256='fixture')
        later = dict(bad, start_s=self.f.end, end_s=self.f.end + 14400,
                     raw_csvs=self.raw, path=None)
        with patch('orrery_aligned_account_study.load_catalog_ticks') as loader:
            result = compare_sessions(
                [bad, later], self.settings, max_gap_msc=60000, price_tolerance=0,
                volume_min=.01, volume_max=100, volume_step=.01,
                pnl_quote=account_fixture.pnl, round_trip_cost_per_lot_usd=.01,
                cost_source='SYNTHETIC', slippage=0)
            loader.assert_not_called()
        self.assertEqual(len(result['sessions']), 2)
        self.assertEqual(result['blocked_by_status'], {
            'BLOCKED_STUDY_INPUT_VALIDATION': 1, 'BLOCKED_MISSING_SESSION_INPUT': 1})
        self.assertIsNone(result['sessions'][0]['result']['accounts'])
        self.assertEqual(result['sessions'][0]['result']['study_error'], 'ValueError')
        self.assertEqual(result['completed_sessions'], 0)
        self.assertEqual(result['sessions_without_candidates'], 0)

    def test_current_strategy_plans_without_quotes_never_invent_profit(self):
        r=study(self.raw,self.settings)
        self.assertEqual(len(r['plans']['plans']),1);self.assertIsNone(r['verified_profit_usd'])
        self.assertIsNone(r['modelled_account_summary']);self.assertFalse(r['execution_allowed'])
        self.assertIn('HALFTREND05',r['excluded_modules'])
    def test_optional_pinned_bid_ask_account_returns_match_existing_engine(self):
        f=self.f;f.build([f.q(105900001,12,12.1),f.q(106000000,20,20.1)])
        opts=dict(path=f.path,expected_catalog_sha256=f.saved['catalog_sha256'],volume_min=.01,volume_max=100.,volume_step=.01,
            pnl_quote=account_fixture.pnl,round_trip_cost_per_lot_usd=.01,cost_source='SYNTHETIC_USD_MODEL',slippage=0.)
        r=study(self.raw,self.settings,account_inputs=opts)
        self.assertGreater(r['modelled_account_summary']['LSR02']['closed_trade_net_usd'],0)
        native=fixture.AccountStudyTests();native.fixture=f;expected=native.compare()
        for name,summary in r['modelled_account_summary'].items():
            self.assertEqual(summary,{k:expected['accounts'][name][k] for k in summary})
        self.assertEqual(r['modelled_account_summary']['LSR03']['initial_equity_usd'],3000)
        self.assertIsNone(r['verified_profit_usd']);self.assertFalse(r['six_month_backtest_complete'])
    def test_missing_bar_blocks_without_session_invention(self):
        raw=dict(self.raw);raw['M5']=export(self.f.m[:2]+self.f.m[3:],300)
        r=study(raw,self.settings);self.assertEqual(r['status'],'BLOCKED_SESSION_OR_HISTORY_GAPS')
        self.assertIsNone(r['plans']);self.assertIsNone(r['modelled_account_summary'])
    def test_large_gapped_import_reports_all_blockers_and_range(self):
        raw={}
        for frame,interval in (('M5',300),('M15',900),('H4',14400)):
            bars=[dict(close_time=100000+i*interval*2+interval,open=12,high=13,low=11,close=12) for i in range(5000)]
            raw[frame]=export(bars,interval)
        r=study(raw,dict(self.settings,as_of_s=200000000))
        ready=r['import_readiness']
        self.assertEqual(len(ready['blockers']),6)
        self.assertEqual(ready['shared_range_start_s'],100000)
        self.assertEqual(ready['shared_range_end_s'],100000+9999*300)
        self.assertFalse(ready['shared_range_is_gap_free_verified'])
        self.assertEqual(r['audit']['H4']['contiguous_segment_count'],5000)
        self.assertEqual(r['audit']['H4']['longest_contiguous_rows'],1)
        self.assertIsNone(r['verified_profit_usd']);self.assertIsNone(r['plans'])
    def test_nonoverlapping_histories_do_not_compile_strategy(self):
        raw={}
        for frame,start,interval in (('M5',0,300),('M15',10000,900),('H4',100000,14400)):
            raw[frame]=export([dict(close_time=start+(i+1)*interval,open=12,high=13,low=11,close=12) for i in range(2)],interval)
        r=study(raw,dict(self.settings,as_of_s=200000))
        self.assertEqual(r['status'],'BLOCKED_NO_SHARED_TIME_RANGE')
        self.assertIsNone(r['import_readiness']['shared_range_start_s'])
        self.assertEqual(r['import_readiness']['shared_range_seconds'],0)
        self.assertIsNone(r['plans'])
    def test_gap_before_excluded_unfinished_tail_is_not_history_gap(self):
        raw=dict(self.raw)
        raw['M5']+=f"{self.f.end+600},12,13,11,12\r\n".encode()
        r=study(raw,dict(self.settings,as_of_s=self.f.end+600))
        self.assertEqual(r['audit']['M5']['deferred_unconfirmed_rows'],1)
        self.assertEqual(r['audit']['M5']['gap_count'],0)
        self.assertEqual(r['audit']['M5']['contiguous_segment_count'],1)
    def test_duplicate_and_nonfinite_rows_rejected(self):
        raw=dict(self.raw);raw['M5']+=raw['M5'].splitlines()[-1]+b'\n'
        with self.assertRaises(ValueError):study(raw,self.settings)
        raw=dict(self.raw)
        # Guaranteed nonfinite cell independently of fixture numeric formatting.
        lines=self.raw['M5'].splitlines();cells=lines[1].split(b',');cells[1]=b'NaN';lines[1]=b','.join(cells);raw['M5']=b'\n'.join(lines)
        with self.assertRaises(ValueError):study(raw,self.settings)
    def test_nonstandard_and_ambiguous_time_refused(self):
        with self.assertRaises(ValueError):study(self.raw,dict(self.settings,chart_type='HEIKIN_ASHI'))
        raw={k:v.replace(v.splitlines()[1].split(b',')[0],b'2026-01-01T00:00:00') for k,v in self.raw.items()}
        with self.assertRaises(ValueError):study(raw,dict(self.settings,time_format='ISO8601'))
    def test_trailing_unconfirmed_bar_is_excluded(self):
        raw=dict(self.raw);raw['M5']+=f"{self.f.end},12,13,11,12\r\n".encode()
        r=study(raw,self.settings)
        self.assertEqual(r['audit']['M5']['deferred_unconfirmed_rows'],1)
        self.assertEqual(r['plans'],study(self.raw,self.settings)['plans'])
    def test_optional_account_data_cannot_replace_strategy_inputs(self):
        with self.assertRaises(ValueError):study(self.raw,self.settings,account_inputs={'target_r':10})
    def test_saved_inputs_recompute_and_tampering_is_detected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);paths={k:root/(k+'.csv') for k in self.raw}
            for k,p in paths.items():p.write_bytes(self.raw[k])
            config=root/'config.json';config.write_bytes(_encode(self.settings));out=root/'run'
            result=prepare(paths,config,out);self.assertTrue(verify(out,result['receipt_sha256'])['recomputed'])
            with self.assertRaises(FileExistsError):prepare(paths,config,out)
            (out/'M5.csv').write_bytes(b'changed')
            with self.assertRaises(ValueError):verify(out,result['receipt_sha256'])


class AlignedAccountTests(unittest.TestCase):
    def run_comparison(self, *, h4_high=100, quote_start=14400, expected_start=None, expected_size=None, bad_pin=False, price_basis="BID"):
        from orrery_aligned_account_study import compare

        catalog = fixture.fixtures.StudyTests()
        catalog.setUp()
        self.addCleanup(catalog.doCleanups)
        catalog.start, catalog.end = quote_start, 43200
        catalog.build([catalog.q(at * 1000, 100, 100.1)
                       for at in range(catalog.start, catalog.end, 60)])
        settings = dict(symbol='XAUUSD', data_source='SYNTHETIC_STUDY',
                        chart_type='STANDARD', price_basis=price_basis,
                        time_format='UNIX_SECONDS', as_of_s=catalog.end,
                        column_map={key: key for key in ('time','open','high','low','close')},
                        strategy=dict(buffer=.1,target_r=2,period=2,min_vhf=0,
                                      left=1,right=1,lifetime=6000))
        raw = {}
        for frame, interval in (('M5',300), ('M15',900), ('H4',14400)):
            raw[frame] = export([
                dict(close_time=at + interval, open=100, high=h4_high if frame == 'H4' and at == 14400 else 100,
                     low=100, close=100) for at in range(14400, catalog.end, interval)
            ], interval)
        digest = '0' * 64 if bad_pin else catalog.saved['catalog_sha256']
        return compare(raw, settings, path=catalog.path,
                       expected_catalog_sha256=digest,
                       expected_start_s=expected_start,
                       expected_contract_size=expected_size,
                       max_gap_msc=60000, price_tolerance=0,
                       volume_min=.01, volume_max=100, volume_step=.01,
                       pnl_quote=account_fixture.pnl, round_trip_cost_per_lot_usd=.01,
                       cost_source='SYNTHETIC_USD_MODEL', slippage=0)

    def test_matching_catalog_runs_two_independent_accounts(self):
        result = self.run_comparison()
        self.assertEqual(result['status'], 'ALIGNED_SESSION_MODEL_ACCOUNTS')
        self.assertEqual(result['candidate_counts'], {'LSR02': 0, 'VHF03': 0})
        self.assertFalse(result['paired_metrics']['settled_comparison_available'])
        self.assertTrue(all(v is None for v in result['paired_metrics']['vhf_minus_lsr02'].values()))
        for activity in result['account_activity'].values():
            self.assertEqual(activity, dict(entries=0, closed_trades=0, open_positions=0,
                                            decisions_by_status={}, nonentry_reasons={}))
        self.assertEqual([row['initial_equity_usd'] for row in result['accounts'].values()],
                         [3000, 3000])

    def test_zero_tolerance_compares_original_csv_precision(self):
        result = self.run_comparison(h4_high='100.00000000000000001')
        self.assertEqual(result['status'], 'BLOCKED_BAR_QUOTE_ALIGNMENT')
        self.assertEqual(result['alignment']['frames']['H4']['first_mismatch_fields'], ['high'])
        self.assertIsNone(result['accounts'])

    def test_alignment_report_locates_missing_bars_by_source(self):
        from orrery_bar_quote_alignment import audit_session

        start, end = 0, 43200
        settings = dict(
            chart_type='STANDARD', symbol='XAUUSD', data_source='synthetic',
            as_of_s=end, price_basis='BID', time_format='UNIX_SECONDS',
            column_map={key: key for key in ('time', 'open', 'high', 'low', 'close')})
        raw = {
            frame: export([dict(close_time=at + seconds, open=100, high=100, low=100, close=100)
                           for at in range(start, end, seconds)
                           if frame != 'H4' or at != 14400], seconds)
            for frame, seconds in (('H4', 14400), ('M15', 900), ('M5', 300))
        }
        quotes = [dict(time_msc=at * 1000, bid=100, ask=101)
                  for at in range(start, end, 60) if not 28800 <= at < end]
        result = audit_session(raw, settings, quotes, start_s=start, end_s=end,
                               max_gap_msc=60000, quote_symbol='XAUUSD',
                               quote_source='synthetic', price_tolerance=0)
        self.assertFalse(result['aligned'])
        self.assertEqual(result['frames']['H4']['first_missing_csv_close_s'], 28800)
        self.assertEqual(result['frames']['H4']['first_missing_quote_close_s'], 43200)
        self.assertIsNone(result['frames']['M5']['first_missing_csv_close_s'])

    def test_wrong_h4_blocks_both_accounts(self):
        result = self.run_comparison(h4_high=101)
        self.assertEqual(result['status'], 'BLOCKED_BAR_QUOTE_ALIGNMENT')
        audit = result['alignment']['frames']['H4']
        self.assertEqual(audit['mismatched_bars'], 1)
        self.assertEqual(audit['first_mismatch_close_s'], 28800)
        self.assertEqual(audit['first_mismatch_fields'], ['high'])
        self.assertIsNone(result['accounts'])

    def test_partial_first_bar_is_not_verified_context(self):
        result = self.run_comparison(quote_start=14460)
        self.assertTrue(result['alignment']['aligned'])
        self.assertEqual(result['status'], 'BLOCKED_BAR_CROSSES_SESSION_START')
        self.assertEqual(result['crossing_frames'], ['H4', 'M15', 'M5'])
        self.assertIsNone(result['accounts'])

    def test_unsupported_price_basis_blocks_before_catalog_load(self):
        from unittest.mock import patch

        for basis in ('LAST', 'UNKNOWN'):
            with self.subTest(basis=basis), patch(
                    'orrery_aligned_account_study.load_catalog_ticks') as loader:
                result = self.run_comparison(price_basis=basis)
                loader.assert_not_called()
                self.assertEqual(result['status'], 'BLOCKED_UNSUPPORTED_PRICE_BASIS')
                self.assertEqual(result['price_basis'], basis)
                self.assertIsNone(result['accounts'])

    def test_other_symbol_catalog_is_blocked_before_alignment(self):
        from unittest.mock import patch
        from lsr03_tick_study import load_catalog_ticks

        def load_other_symbol(*args, **kwargs):
            return dict(load_catalog_ticks(*args, **kwargs), symbol='USDJPY')

        with patch('orrery_aligned_account_study.load_catalog_ticks',
                   side_effect=load_other_symbol):
            result = self.run_comparison()
        self.assertEqual(result['status'], 'BLOCKED_CATALOG_SYMBOL_MISMATCH')
        self.assertEqual(result['catalog_symbol'], 'USDJPY')
        self.assertIsNone(result['accounts'])

    def test_catalog_start_must_match_declared_session(self):
        result = self.run_comparison(expected_start=0)
        self.assertEqual(result['status'], 'BLOCKED_CATALOG_START_MISMATCH')
        self.assertEqual(result['actual_start_s'], 14400)
        self.assertIsNone(result['accounts'])

    def test_fractional_catalog_start_blocks_without_rounding(self):
        from unittest.mock import patch
        from lsr03_tick_study import load_catalog_ticks

        def load_fractional_start(*args, **kwargs):
            loaded = load_catalog_ticks(*args, **kwargs)
            return dict(loaded, start_msc=loaded['start_msc'] + 1)

        with patch('orrery_aligned_account_study.load_catalog_ticks',
                   side_effect=load_fractional_start):
            result = self.run_comparison(expected_start=14400)
        self.assertEqual(result['status'], 'BLOCKED_CATALOG_SUBSECOND_BOUNDARY')
        self.assertEqual(result['actual_start_msc'], 14400001)
        self.assertIsNone(result['accounts'])

    def test_session_batch_retains_missing_and_does_not_combine_accounts(self):
        from unittest.mock import patch
        from orrery_aligned_account_study import compare_sessions

        missing = dict(start_s=0, end_s=14400, raw_csvs=None, path=None, catalog_sha256=None)
        ready = dict(missing, start_s=14400, end_s=43200, raw_csvs=dict.fromkeys(('H4', 'M15', 'M5'), b'fixture'), path='catalog',
                     catalog_sha256='digest')
        with patch('orrery_aligned_account_study.compare',
                   return_value={'accounts': {'LSR02': {'open_position': {'id': 'pending'}},
                                              'VHF03': {'open_position': None}},
                                 'candidate_counts': {'LSR02': 1, 'VHF03': 0}}) as replay:
            result = compare_sessions([missing, ready], {'symbol': 'XAUUSD'}, slippage=.1)
            replay.assert_called_once_with(ready['raw_csvs'], {'symbol': 'XAUUSD', 'as_of_s': 43200},
                                           path='catalog', expected_catalog_sha256='digest',
                                           expected_start_s=14400, slippage=.1)
        self.assertEqual(result['completed_sessions'], 1)
        self.assertEqual(result['declared_session_seconds'], 43200)
        self.assertEqual(result['replayed_session_seconds'], 28800)
        self.assertEqual(result['blocked_session_seconds'], 14400)
        self.assertAlmostEqual(result['replayed_session_fraction'], 2/3)
        self.assertEqual(result['sessions_without_candidates'], 0)
        self.assertEqual(result['zero_candidate_sessions_by_arm'], {'VHF03': 1})
        self.assertEqual(result['sessions'][1]['zero_candidate_arms'], ['VHF03'])
        self.assertEqual(result['sessions_with_open_positions'], 1)
        self.assertEqual(result['open_positions_by_arm'], {'LSR02': 1})
        self.assertEqual(result['sessions'][1]['open_position_arms'], ['LSR02'])
        self.assertNotIn('open_position_arms', result['sessions'][0])
        self.assertEqual(result['blocked_sessions'], 1)
        self.assertEqual(result['sessions'][0]['result']['status'], 'BLOCKED_MISSING_SESSION_INPUT')
        self.assertIsNone(result['combined_accounts'])

    def test_missing_inputs_report_duration_per_input(self):
        from orrery_aligned_account_study import compare_sessions

        first = dict(start_s=0, end_s=14400, raw_csvs=dict(M5=b'available'),
                     path=None, catalog_sha256=None)
        second = dict(start_s=14400, end_s=43200,
                      raw_csvs=dict(H4=b'available', M5=b'available'),
                      path='catalog', catalog_sha256='digest')
        result = compare_sessions([first, second], {})
        self.assertEqual(result['missing_session_seconds_by_input'], {
            'H4': 14400, 'M15': 43200, 'path': 14400, 'catalog_sha256': 14400})
        self.assertEqual(result['blocked_session_seconds'], 43200)

    def test_undeclared_gap_is_distinct_from_blocked_session_time(self):
        from orrery_aligned_account_study import compare_sessions

        first = dict(start_s=0, end_s=14400, raw_csvs=None,
                     path=None, catalog_sha256=None)
        second = dict(first, start_s=28800, end_s=57600)
        result = compare_sessions([first, second], {})
        self.assertEqual(result['session_calendar_span_seconds'], 57600)
        self.assertEqual(result['undeclared_between_sessions_seconds'], 14400)
        self.assertEqual(result['blocked_session_seconds'], 43200)

    def test_session_report_flags_splits_within_the_same_risk_day(self):
        from orrery_aligned_account_study import compare_sessions

        windows = [(0, 18000), (21600, 36000), (36000, 50400)]
        sessions = [dict(start_s=start, end_s=end, raw_csvs=None,
                         path=None, catalog_sha256=None) for start, end in windows]
        result = compare_sessions(sessions, {})
        self.assertEqual(result['same_risk_day_session_starts_s'], [21600])

    def test_session_batch_rejects_overlap(self):
        from orrery_aligned_account_study import compare_sessions

        session = dict(start_s=0, end_s=14400, raw_csvs=None, path=None, catalog_sha256=None)
        with self.assertRaisesRegex(ValueError, 'non-overlapping'):
            compare_sessions([session, dict(session, start_s=14399)], {})

    def test_holdout_protocol_keeps_missing_session_and_refuses_changed_cost(self):
        from orrery_aligned_account_study import compare_holdout, session_plan_sha256

        session = dict(start_s=14400, end_s=28800, raw_csvs=None, path=None, catalog_sha256=None)
        settings = dict(symbol='XAUUSD', strategy={'target_r': 2})
        assumptions = dict(development_end_s=14400, valuation_source='fixture/v1', slippage=.1)
        digest = session_plan_sha256([session], settings, **assumptions)
        self.assertEqual(digest, session_plan_sha256(
            [dict(session, path='received', catalog_sha256='fixture')], settings, **assumptions))
        result = compare_holdout([session], settings, expected_plan_sha256=digest,
                                 pnl_quote=account_fixture.pnl, **assumptions)
        self.assertEqual(result['plan_sha256'], digest)
        self.assertEqual(result['blocked_sessions'], 1)
        with self.assertRaisesRegex(ValueError, 'SHA256 mismatch'):
            compare_holdout([session], settings, expected_plan_sha256=digest,
                            pnl_quote=account_fixture.pnl, **dict(assumptions, slippage=.2))
        with self.assertRaisesRegex(ValueError, 'follow development'):
            session_plan_sha256([dict(session, start_s=14399)], settings, **assumptions)

    def test_holdout_protocol_refuses_dropped_session(self):
        from orrery_aligned_account_study import compare_holdout, session_plan_sha256

        first = dict(start_s=14400, end_s=28800, raw_csvs=None, path=None, catalog_sha256=None)
        second = dict(first, start_s=43200, end_s=57600)
        settings = {'symbol': 'XAUUSD'}
        assumptions = dict(development_end_s=14400, valuation_source='fixture/v1')
        digest = session_plan_sha256([first, second], settings, **assumptions)
        with self.assertRaisesRegex(ValueError, 'SHA256 mismatch'):
            compare_holdout([second], settings, expected_plan_sha256=digest,
                            pnl_quote=account_fixture.pnl, **assumptions)

    def test_catalog_contract_disagreement_blocks_both_accounts(self):
        result = self.run_comparison(expected_size=10)
        self.assertEqual(result['status'], 'BLOCKED_CATALOG_CONTRACT_MISMATCH')
        self.assertIsNone(result['accounts'])

    def test_xauusd_holdout_binds_effective_contract_and_fixed_valuation(self):
        from unittest.mock import patch
        from orrery_aligned_account_study import (
            compare_xauusd_holdout, session_plan_sha256, xauusd_valuation_source,
        )

        spec = dict(source='synthetic statement', start_s=14400, end_s=28800, contract_size=100)
        session = dict(start_s=14400, end_s=28800, raw_csvs=None, path=None, catalog_sha256=None)
        settings = dict(symbol='XAUUSD')
        digest = session_plan_sha256(
            [session], settings, development_end_s=14400,
            valuation_source=xauusd_valuation_source(spec), expected_contract_size=100)
        inputs = dict(contract_spec=spec, expected_plan_sha256=digest, development_end_s=14400)

        with patch('orrery_aligned_account_study.compare_sessions', return_value={'blocked_sessions': 0, 'sessions_with_open_positions': 0}) as replay:
            report = compare_xauusd_holdout([session], settings, **inputs)
            evaluator = replay.call_args.kwargs['pnl_quote']
            self.assertEqual(evaluator('XAUUSD', 'BUY', .25, 100, 102, 14400000), 50)
            self.assertEqual(evaluator('XAUUSD', 'SELL', .25, 100, 102, 14400000), -50)
            self.assertEqual(replay.call_args.kwargs['expected_contract_size'], 100)
        self.assertFalse(report['broker_spec_authenticity_verified'])
        with self.assertRaisesRegex(ValueError, 'SHA256 mismatch'):
            compare_xauusd_holdout([session], settings,
                                   **dict(inputs, contract_spec=dict(spec, contract_size=10)))
        with self.assertRaisesRegex(ValueError, 'cover all'):
            compare_xauusd_holdout([dict(session, end_s=28801)], settings, **inputs)

    def test_xauusd_holdout_rejects_missing_or_changed_cost_evidence(self):
        from orrery_aligned_account_study import (
            compare_xauusd_holdout, session_plan_sha256, xauusd_cost_assumptions,
            xauusd_valuation_source,
        )

        spec = dict(source='synthetic contract', start_s=14400, end_s=28800, contract_size=100)
        costs = dict(fee_source='synthetic tariff', slippage_source='synthetic model',
                     start_s=14400, end_s=28800, round_trip_cost_per_lot_usd=0, slippage=.1)
        session = dict(start_s=14400, end_s=28800, raw_csvs=None, path=None, catalog_sha256=None)
        settings = dict(symbol='XAUUSD')
        digest = session_plan_sha256(
            [session], settings, development_end_s=14400,
            valuation_source=xauusd_valuation_source(spec), expected_contract_size=100,
            **xauusd_cost_assumptions(costs))
        inputs = dict(contract_spec=spec, expected_plan_sha256=digest, development_end_s=14400)
        result = compare_xauusd_holdout([session], settings, cost_spec=costs, **inputs)
        self.assertEqual(result['cost_spec'], costs)
        self.assertEqual(result['blocked_sessions'], 1)
        self.assertFalse(result['all_sessions_replayed'])
        self.assertFalse(result['all_positions_closed'])
        self.assertFalse(result['six_month_backtest_complete'])
        self.assertFalse(result['market_edge_verified'])
        self.assertFalse(result['cost_source_authenticity_verified'])
        for updated, reason in (
            (dict(costs, slippage=None), 'nonnegative'),
            (dict(costs, fee_source=''), 'sources required'),
            (dict(costs, end_s=28799), 'cover all'),
            (dict(costs, slippage=.2), 'SHA256 mismatch'),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                compare_xauusd_holdout([session], settings, cost_spec=updated, **inputs)
        with self.assertRaisesRegex(ValueError, 'cannot override'):
            compare_xauusd_holdout([session], settings, cost_spec=costs, slippage=0, **inputs)
        with self.assertRaisesRegex(ValueError, 'SHA256 mismatch'):
            compare_xauusd_holdout([session], settings, **inputs)

    def test_holdout_data_pin_rejects_changed_csv_before_replay(self):
        from unittest.mock import patch
        from orrery_aligned_account_study import (
            compare_holdout, holdout_data_sha256, session_plan_sha256,
        )

        raw = {frame: b'original' for frame in ('H4', 'M15', 'M5')}
        session = dict(start_s=14400, end_s=28800, raw_csvs=raw,
                       path='catalog', catalog_sha256='fixture')
        settings = {'symbol': 'XAUUSD'}
        protocol = dict(development_end_s=14400, valuation_source='fixture/v1')
        plan = session_plan_sha256([session], settings, **protocol)
        digest = holdout_data_sha256([session])
        with patch('orrery_aligned_account_study.compare_sessions', return_value={'blocked_sessions': 0, 'sessions_with_open_positions': 0}) as replay:
            result = compare_holdout([dict(session, path='relocated')], settings,
                                     expected_plan_sha256=plan, expected_data_sha256=digest,
                                     pnl_quote=account_fixture.pnl, **protocol)
            self.assertEqual(result['data_sha256'], digest)
            self.assertTrue(result['data_pin_checked'])
            self.assertEqual(replay.call_count, 1)
            for updated in (dict(session, raw_csvs=dict(raw, M5=b'changed')),
                            dict(session, catalog_sha256='changed'),
                            dict(session, path=None)):
                with self.assertRaisesRegex(ValueError, 'data SHA256 mismatch'):
                    compare_holdout([updated], settings, expected_plan_sha256=plan,
                                    expected_data_sha256=digest, pnl_quote=account_fixture.pnl,
                                    **protocol)
            self.assertEqual(replay.call_count, 1)

    def test_holdout_reports_partial_csv_and_catalog_inputs(self):
        from orrery_aligned_account_study import compare_holdout, session_plan_sha256

        session = dict(start_s=14400, end_s=28800, raw_csvs={'H4': b'fixture', 'M15': None},
                       path=None, catalog_sha256='fixture')
        settings = {'symbol': 'XAUUSD'}
        protocol = dict(development_end_s=14400, valuation_source='fixture/v1')
        result = compare_holdout(
            [session], settings, expected_plan_sha256=session_plan_sha256([session], settings, **protocol),
            pnl_quote=account_fixture.pnl, **protocol)
        self.assertEqual(result['blocked_by_status'], {'BLOCKED_MISSING_SESSION_INPUT': 1})
        row = result['sessions'][0]['result']
        self.assertCountEqual(row['missing_inputs'], ['M15', 'M5', 'path'])
        self.assertIsNone(row['accounts'])

    def test_unplanned_skip_cannot_publish_candidate_activity(self):
        from unittest.mock import patch
        from orrery_account_coverage_study import replay_continuous_window
        def corrupt(*args, **kwargs):
            result = replay_continuous_window(*args, **kwargs)
            result['account']['decisions'].append(
                {'id': 'not-a-candidate', 'status': 'SKIP', 'reason': 'EXPIRED'})
            return result
        with patch('orrery_aligned_account_study.replay_continuous_window', side_effect=corrupt):
            with self.assertRaisesRegex(ValueError, 'Candidate and decision'):
                self.run_comparison()

    def test_inconsistent_replay_trade_cannot_publish_activity(self):
        from unittest.mock import patch
        from orrery_account_coverage_study import replay_continuous_window
        def corrupt(*args, **kwargs):
            result = replay_continuous_window(*args, **kwargs)
            result['account']['trades'].append({'id': 'unentered'})
            return result
        with patch('orrery_aligned_account_study.replay_continuous_window', side_effect=corrupt):
            with self.assertRaisesRegex(ValueError, 'IDs disagree'):
                self.run_comparison()

    def test_catalog_hash_failure_returns_blocked_session_without_accounts(self):
        result = self.run_comparison(bad_pin=True)
        self.assertEqual(result['status'], 'BLOCKED_CATALOG_VALIDATION')
        self.assertIsNone(result['accounts'])
        self.assertIsNone(result['alignment'])

    def test_batch_reports_both_zero_candidate_arms_after_actual_replay(self):
        from unittest.mock import patch
        from orrery_aligned_account_study import compare_sessions

        replayed = self.run_comparison()
        session = dict(start_s=14400, end_s=43200,
                       raw_csvs=dict.fromkeys(('H4', 'M15', 'M5'), b'fixture'),
                       path='catalog', catalog_sha256='fixture')
        with patch('orrery_aligned_account_study.compare', return_value=replayed):
            batch = compare_sessions([session], {})
        self.assertEqual(batch['completed_sessions'], 1)
        self.assertEqual(batch['sessions_without_candidates'], 1)
        self.assertEqual(batch['zero_candidate_sessions_by_arm'], {'LSR02': 1, 'VHF03': 1})
        self.assertEqual(batch['sessions'][0]['zero_candidate_arms'], ['LSR02', 'VHF03'])

class OffsetClockTests(unittest.TestCase):
    def test_fractional_timezone_offset_is_not_truncated(self):
        from orrery_tradingview_study import normalize
        settings=dict(column_map={k:k for k in ('time','open','high','low','close')},
                      as_of_s=2000000000,time_format='ISO8601')
        raw=b'time,open,high,low,close\n2026-01-01T00:00:00+00:00:01.5,100,101,99,100\n'
        with self.assertRaisesRegex(ValueError, 'Whole UTC seconds'):
            normalize(raw,timeframe='M5',settings=settings)

class SubmicrosecondClockTests(unittest.TestCase):
    def test_parser_cannot_silently_discard_fractional_seconds(self):
        from orrery_tradingview_study import normalize
        settings=dict(column_map={k:k for k in ('time','open','high','low','close')},
                      as_of_s=2000000000,time_format='ISO8601')
        for stamp in ('2026-01-01T00:00:00.0000001+00:00',
                      '2026-01-01T00:00:00+00:00:00.5'):
            raw=('time,open,high,low,close\n'+stamp+',100,101,99,100\n').encode()
            with self.subTest(stamp=stamp), self.assertRaisesRegex(ValueError,'Whole UTC seconds'):
                normalize(raw,timeframe='M5',settings=settings)

class PipelinePinTests(unittest.TestCase):
    def test_changed_pipeline_is_refused_before_session_replay(self):
        from unittest.mock import patch
        from orrery_aligned_account_study import compare_holdout, session_plan_sha256
        session = dict(start_s=14400, end_s=28800, raw_csvs=None,
                       path=None, catalog_sha256=None)
        config = dict(symbol='XAUUSD')
        protocol = dict(development_end_s=14400, valuation_source='synthetic/v1')
        digest = session_plan_sha256([session], config, **protocol)
        with patch('orrery_aligned_account_study.account_pipeline_sha256', return_value='changed'):
            with patch('orrery_aligned_account_study.compare_sessions') as replay:
                with self.assertRaisesRegex(ValueError, 'pipeline SHA256 mismatch'):
                    compare_holdout([session], config, expected_plan_sha256=digest,
                                    expected_pipeline_sha256='saved',
                                    pnl_quote=account_fixture.pnl, **protocol)
                replay.assert_not_called()

class XauPipelinePinTests(unittest.TestCase):
    def test_xau_pipeline_pin_does_not_change_strategy_protocol(self):
        from orrery_aligned_account_study import (
            compare_xauusd_holdout, session_plan_sha256,
            xauusd_valuation_source, account_pipeline_sha256)
        spec = dict(source='synthetic', start_s=14400, end_s=28800, contract_size=100)
        sessions = [dict(start_s=14400, end_s=28800, raw_csvs=None,
                         path=None, catalog_sha256=None)]
        settings = dict(symbol='XAUUSD')
        plan = session_plan_sha256(sessions, settings, development_end_s=14400,
                                   valuation_source=xauusd_valuation_source(spec),
                                   expected_contract_size=100)
        inputs = dict(contract_spec=spec, expected_plan_sha256=plan, development_end_s=14400)
        result = compare_xauusd_holdout(sessions, settings,
                    expected_pipeline_sha256=account_pipeline_sha256(), **inputs)
        self.assertEqual(result['plan_sha256'], plan)
        self.assertEqual(result['blocked_sessions'], 1)
        self.assertIsNone(result['sessions'][0]['result']['accounts'])
        with self.assertRaisesRegex(ValueError, 'pipeline SHA256 mismatch'):
            compare_xauusd_holdout(sessions, settings, expected_pipeline_sha256='changed', **inputs)

class AccountEnginePinTests(unittest.TestCase):
    def test_research_dependency_changes_alter_pipeline_pin(self):
        from unittest.mock import patch
        from orrery_aligned_account_study import account_pipeline_sha256
        original = Path.read_bytes
        baseline = account_pipeline_sha256()
        for name in ('lsr03_account_replay.py', 'lsr04_broker_sizing.py', 'lsr04_account_gate.py',
                     'lsr02_replay.py', 'lsr02_structure.py', 'lsr03_vhf.py',
                     'lsr04_tick_catalog.py', 'lsr04_tick_quality.py', 'lsr04_tick_fills.py'):
            def changed(path):
                raw = original(path)
                return raw + b'\n# synthetic mutation\n' if path.name == name else raw
            with self.subTest(name=name), patch.object(Path, 'read_bytes', changed):
                self.assertNotEqual(account_pipeline_sha256(), baseline)

class HoldoutCompletenessTests(unittest.TestCase):
    def test_missing_or_open_sessions_do_not_look_complete(self):
        from unittest.mock import patch
        from orrery_aligned_account_study import compare_holdout, session_plan_sha256
        sessions = [dict(start_s=14400, end_s=28800, raw_csvs=None, path=None, catalog_sha256=None)]
        protocol = dict(development_end_s=14400, valuation_source='synthetic/v1')
        digest = session_plan_sha256(sessions, {}, **protocol)
        for blocked, opened in ((1,0), (0,1), (0,0)):
            with self.subTest(blocked=blocked, opened=opened), patch(
                    'orrery_aligned_account_study.compare_sessions',
                    return_value=dict(blocked_sessions=blocked, sessions_with_open_positions=opened)):
                result = compare_holdout(sessions, {}, expected_plan_sha256=digest,
                                         pnl_quote=account_fixture.pnl, **protocol)
                self.assertEqual(result['all_sessions_replayed'], blocked == 0)
                self.assertEqual(result['all_positions_closed'], blocked == 0 and opened == 0)
                self.assertFalse(result['six_month_backtest_complete'])
                self.assertFalse(result['market_edge_verified'])

class HoldoutObservationCutoffTests(unittest.TestCase):
    def test_future_end_is_refused_without_changing_fixed_plan(self):
        from unittest.mock import patch
        from orrery_aligned_account_study import compare_holdout, session_plan_sha256
        sessions=[dict(start_s=14400,end_s=28800,raw_csvs=None,path=None,catalog_sha256=None)]
        protocol=dict(development_end_s=14400,valuation_source='synthetic/v1')
        digest=session_plan_sha256(sessions,{},**protocol)
        with patch('orrery_aligned_account_study.compare_sessions') as replay:
            for cutoff in (28799, True, -1):
                with self.subTest(cutoff=cutoff), self.assertRaises(ValueError):
                    compare_holdout(sessions,{},expected_plan_sha256=digest,
                                    observed_through_s=cutoff,pnl_quote=account_fixture.pnl,**protocol)
            replay.assert_not_called()
        result=compare_holdout(sessions,{},expected_plan_sha256=digest,
                               observed_through_s=28800,pnl_quote=account_fixture.pnl,**protocol)
        self.assertEqual(result['plan_sha256'],digest)
        self.assertEqual(result['blocked_sessions'],1)
        self.assertEqual(result['observed_through_s'],28800)
        self.assertTrue(result['observation_cutoff_checked'])
        self.assertFalse(result['pipeline_pin_checked'])
        self.assertFalse(result['data_pin_checked'])

class PairedAccountMetricTests(unittest.TestCase):
    def account(self, outcome, fee=.1):
        from lsr03_account_replay import replay_account
        quotes = [account_fixture.q(1)]
        if outcome == 'win':
            quotes.append(account_fixture.q(1000, 102, 102.1))
        elif outcome == 'loss':
            quotes.append(account_fixture.q(1000, 99, 99.1))
        return replay_account(
            quotes, [] if outcome == 'empty' else [account_fixture.plan()],
            symbol='XAUUSD', volume_min=.01, volume_max=100, volume_step=.01,
            pnl_quote=account_fixture.pnl, round_trip_cost_per_lot_usd=fee,
            cost_source='SYNTHETIC_ONLY', slippage=0)

    def test_real_engine_net_statistics_and_direction_of_delta(self):
        from orrery_aligned_account_study import paired_account_metrics
        baseline, filtered = self.account('loss'), self.account('win')
        result = paired_account_metrics(dict(LSR02=baseline, VHF03=filtered))
        self.assertTrue(result['settled_comparison_available'])
        for name, account in (('LSR02', baseline), ('VHF03', filtered)):
            row = result['arms'][name]
            self.assertEqual(row['expectancy_r'], account['closed_statistics']['expectancy_r'])
            self.assertAlmostEqual(row['settled_net_return_fraction'], account['balance_change_usd']/3000)
        self.assertGreater(result['vhf_minus_lsr02']['expectancy_r'], 0)
        self.assertIsNone(result['vhf_minus_lsr02']['profit_factor'])
        self.assertFalse(result['strategy_adopted'])
        self.assertFalse(result['selection_effect_causal'])

    def test_no_trade_or_unclosed_arm_does_not_imply_improvement(self):
        from orrery_aligned_account_study import paired_account_metrics
        for state in ('empty', 'open'):
            with self.subTest(state=state):
                result = paired_account_metrics(dict(LSR02=self.account('loss'), VHF03=self.account(state)))
                self.assertEqual(result['closed_trade_count_delta'], -1)
                self.assertFalse(result['settled_comparison_available'])
                self.assertIsNone(result['arms']['VHF03']['settled_net_return_fraction'])
                self.assertTrue(all(value is None for value in result['vhf_minus_lsr02'].values()))

    def test_fee_changes_flow_through_existing_account_engine(self):
        from orrery_aligned_account_study import paired_account_metrics
        cheap, costly = self.account('win', 0), self.account('win', .5)
        result = paired_account_metrics(dict(LSR02=cheap, VHF03=costly))
        self.assertLess(result['vhf_minus_lsr02']['settled_net_return_fraction'], 0)
        self.assertLess(result['vhf_minus_lsr02']['expectancy_r'], 0)

class PairedContextTests(unittest.TestCase):
    account = PairedAccountMetricTests.account
    def test_different_symbol_capital_or_fee_source_cannot_be_compared(self):
        from orrery_aligned_account_study import paired_account_metrics
        baseline = self.account('loss')
        filtered = self.account('win')
        for key, value in (('symbol', 'USDJPY'), ('initial_equity_usd', 5000),
                           ('cost_source', 'OTHER_FEE_MODEL')):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'context mismatch: '+key):
                paired_account_metrics(dict(LSR02=baseline, VHF03=dict(filtered, **{key: value})))

class MissingCarryBatchTests(unittest.TestCase):
    def test_unvalued_overnight_is_blocked_without_hiding_other_value_errors(self):
        from unittest.mock import patch
        from orrery_account_coverage_study import replay_continuous_window
        args = dict(start_msc=0, end_msc=1000, max_gap_msc=1000)
        with patch('orrery_account_coverage_study.replay_account', side_effect=ValueError('Overnight carry callback/source required')):
            result = replay_continuous_window([], [], **args)
        self.assertEqual(result['status'], 'BLOCKED_MISSING_CARRY_EVIDENCE')
        self.assertIsNone(result['account'])
        self.assertIsNone(result['gap'])
        with patch('orrery_account_coverage_study.replay_account', side_effect=ValueError('unrelated')):
            with self.assertRaisesRegex(ValueError, 'unrelated'):
                replay_continuous_window([], [], **args)

    def test_actual_account_engine_raises_typed_missing_evidence(self):
        with self.assertRaisesRegex(ValueError, 'Overnight carry callback/source required'):
            account_fixture.AccountTests().run_account([
                account_fixture.q(1), account_fixture.q(86400000)])

class CarryBlockedSessionContinuationTests(unittest.TestCase):
    def test_carry_block_keeps_window_and_checks_the_next_session(self):
        from unittest.mock import patch
        from orrery_aligned_account_study import compare_sessions
        from orrery_account_coverage_study import replay_continuous_window
        with patch('orrery_account_coverage_study.replay_account', side_effect=
                   ValueError('Overnight carry callback/source required')):
            blocked = replay_continuous_window([], [], start_msc=0,
                                               end_msc=1000, max_gap_msc=1000)
        # Preserve the real coverage status through the compare boundary.
        first = dict(status=blocked['status'], accounts=blocked['account'], gap=blocked['gap'])
        second = dict(status='BLOCKED_BAR_QUOTE_ALIGNMENT', accounts=None)
        sessions = [dict(start_s=start, end_s=start+14400,
                         raw_csvs=dict.fromkeys(('H4','M15','M5'), b'synthetic'),
                         path='synthetic', catalog_sha256='synthetic')
                    for start in (14400, 28800)]
        with patch('orrery_aligned_account_study.compare', side_effect=[first, second]) as replay:
            result = compare_sessions(sessions, {})
        self.assertEqual(replay.call_count, 2)
        self.assertEqual(result['completed_sessions'], 0)
        self.assertEqual(result['blocked_sessions'], 2)
        self.assertEqual(result['blocked_by_status'], {
            'BLOCKED_MISSING_CARRY_EVIDENCE': 1, 'BLOCKED_BAR_QUOTE_ALIGNMENT': 1})
        self.assertEqual(result['blocked_seconds_by_status'], {
            'BLOCKED_MISSING_CARRY_EVIDENCE': 14400, 'BLOCKED_BAR_QUOTE_ALIGNMENT': 14400})
        self.assertEqual(result['blocked_session_seconds'], 28800)
        self.assertEqual(result['sessions_without_candidates'], 0)
        self.assertIsNone(result['combined_accounts'])
        self.assertEqual([row['start_s'] for row in result['sessions']], [14400,28800])

class MixedCarryBatchTests(unittest.TestCase):
    def test_successful_window_after_carry_block_preserves_coverage_denominator(self):
        from unittest.mock import patch
        from orrery_aligned_account_study import compare_sessions
        fixture_case = AlignedAccountTests()
        self.addCleanup(fixture_case.doCleanups)
        successful = fixture_case.run_comparison()
        sessions=[dict(start_s=start,end_s=start+14400,
                       raw_csvs=dict.fromkeys(('H4','M15','M5'),b'synthetic'),
                       path='synthetic',catalog_sha256='synthetic')
                  for start in (14400,28800)]
        blocked=dict(status='BLOCKED_MISSING_CARRY_EVIDENCE',accounts=None,gap=None)
        with patch('orrery_aligned_account_study.compare',side_effect=[blocked,successful]) as replay:
            result=compare_sessions(sessions,{})
        self.assertEqual(replay.call_count,2)
        self.assertEqual(result['completed_sessions'],1)
        self.assertEqual(result['blocked_sessions'],1)
        self.assertEqual(result['replayed_session_fraction'],.5)
        self.assertEqual(result['blocked_session_seconds'],14400)
        self.assertEqual(result['sessions_without_candidates'],1)
        self.assertIsNone(result['sessions'][0]['result']['accounts'])
        self.assertIsNone(result['combined_accounts'])

class PartialArmCarryBlockTests(unittest.TestCase):
    def test_second_arm_failure_discards_first_arm_account_and_metrics(self):
        from unittest.mock import patch
        from orrery_account_coverage_study import replay_continuous_window
        fixture_case = AlignedAccountTests()
        self.addCleanup(fixture_case.doCleanups)
        calls = []
        def replay(*args, **kwargs):
            calls.append(True)
            if len(calls) == 2:
                return dict(status='BLOCKED_MISSING_CARRY_EVIDENCE', account=None, gap=None)
            return replay_continuous_window(*args, **kwargs)
        with patch('orrery_aligned_account_study.replay_continuous_window', side_effect=replay):
            result = fixture_case.run_comparison()
        self.assertEqual(len(calls), 2)
        self.assertEqual(result['status'], 'BLOCKED_MISSING_CARRY_EVIDENCE')
        self.assertEqual(result['blocked_arm'], 'VHF03')
        self.assertTrue(result['alignment']['aligned'])
        self.assertIsNone(result['accounts'])
        self.assertNotIn('paired_metrics', result)
        self.assertNotIn('account_activity', result)
        self.assertNotIn('candidate_counts', result)
        self.assertFalse(result['execution_allowed'])
