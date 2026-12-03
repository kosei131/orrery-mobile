import unittest
from orrery_xauusd_h1_pullback import ema20, select_hourly, direction, confirm, signal_report

class PullbackTests(unittest.TestCase):
    def test_legacy_baseline_schema(self):
        self.assertEqual(signal_report([],[])["retest_observations"], [])

    def test_ema_warmup_and_causality(self):
        a=list(ema20([10]*20+[40]))
        self.assertEqual(a[:19],[None]*19)
        self.assertEqual(a[19],10)
        self.assertGreater(a[20],10)
    def test_no_unclosed_or_incomplete_hour(self):
        m=[dict(close_time=i*900,close=42) for i in (1,2,3,4,5,6,8)]
        self.assertEqual([x['close_time'] for x in select_hourly(m)],[3600])
        hours=[dict(close=50)]*4+[dict(close=1)]
        times=[3600,7200,10800,14400,18000]
        self.assertEqual(direction(hours,times,[25,30,35,40,20],17999),'BUY')
        self.assertIsNone(direction(hours,times,[25,30,35,40,20],25200))
    def test_only_later_closed_m5_and_gaps_are_not_bridged(self):
        s=dict(close_time=900,high=101,low=99)
        self.assertIsNone(confirm({900:dict(close=102),1500:dict(close=102)},s,'BUY'))
        self.assertEqual(confirm({1200:dict(close=101),1500:dict(close=102)},s,'BUY'),1500)
        self.assertEqual(confirm({1200:dict(close=98)},s,'SELL'),1200)

if __name__=='__main__':unittest.main()
