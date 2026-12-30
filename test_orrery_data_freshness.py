from datetime import datetime, timezone
from copy import deepcopy
import unittest
from unittest.mock import patch
from orrery_data_freshness import summarize

class FreshnessTests(unittest.TestCase):
    def fixture(self, mode='PUBLIC_HISTORY_RESEARCH'):
        return dict(status=mode, charts=[dict(symbol='XAUUSD', timeframe='5m',
            status='CLOSED_BARS_AVAILABLE', last_close_utc='2026-11-27T19:45:00Z',
            bars=[dict(time=1795808400)])])
    def now(self):
        return datetime(2026,11,29,6,0,tzinfo=timezone.utc)
    def test_age_uses_candle_not_server_check_and_never_claims_live(self):
        v=self.fixture();v['checked_at_utc']=self.now().isoformat();before=deepcopy(v)
        r=summarize(v,self.now());self.assertEqual(v,before)
        self.assertEqual(r['charts'][0]['status'],'OFFLINE_ARCHIVE')
        self.assertEqual(r['charts'][0]['calendar_age_seconds'],123300)
        self.assertFalse(r['live_market_verified']);self.assertFalse(r['execution_allowed'])
    def test_even_current_archive_stays_archive(self):
        r=summarize(self.fixture(),datetime(2026,11,27,19,45,tzinfo=timezone.utc))
        self.assertEqual(r['charts'][0]['calendar_age_seconds'],0)
        self.assertEqual(r['charts'][0]['status'],'OFFLINE_ARCHIVE')
    def test_demo_does_not_infer_weekend_or_market_freshness(self):
        r=summarize(self.fixture('READ_ONLY_DEMO'),self.now())
        self.assertEqual(r['charts'][0]['status'],'OBSERVED_DEMO_CLOSE_ONLY')
        self.assertFalse(r['session_calendar_verified'])
    def test_future_close_not_negative_age(self):
        r=summarize(self.fixture(),datetime(2026,11,27,19,44,tzinfo=timezone.utc))
        self.assertEqual(r['charts'][0]['status'],'FUTURE_CLOSE_REJECTED')
        self.assertIsNone(r['charts'][0]['calendar_age_seconds'])
    def test_bad_clocks_stale_and_simulated_do_not_become_recent(self):
        for key,value in [('last_close_utc','2026-11-27T19:46:00Z'),('last_close_utc','2026-11-27T19:45:00'),('status','STALE'),('bars',[])]:
            v=self.fixture();v['charts'][0][key]=value
            self.assertIsNone(summarize(v,self.now())['charts'][0]['calendar_age_seconds'])
        for bad in (True,float('nan'),float('inf'),1795808401):
            v=self.fixture();v['charts'][0]['bars'][0]['time']=bad
            self.assertIsNone(summarize(v,self.now())['charts'][0]['calendar_age_seconds'])
        self.assertIsNone(summarize(self.fixture('SIMULATED_TEST_DATA'),self.now())['charts'][0]['calendar_age_seconds'])
        with self.assertRaises(ValueError):summarize(self.fixture(),datetime(2026,11,29))
    def test_history_request_recomputes_age_without_mutating_archive(self):
        import mt5_local_dashboard as d
        v=self.fixture()
        with patch.object(d,'HISTORY_SNAPSHOT',v):
            r=d.snapshot()
        self.assertIn('data_freshness',r);self.assertNotIn('data_freshness',v)
        self.assertFalse(r['data_freshness']['live_market_verified'])

if __name__=='__main__':unittest.main()
