import unittest
from datetime import date, datetime, timezone
from orrery_xauusd_london_range import markers, signals

class LondonRangeTests(unittest.TestCase):
    def data(self):
        start,end,deadline=markers(date(2025,9,3))
        z=[dict(close_time=t,high=101,low=99,ask_high=101.5,close=100)
           for t in range(start+300,end+1,300)]
        return z,end,deadline
    def test_dst(self):
        for day,h in [(date(2025,8,4),7),(date(2025,12,1),8)]:
            self.assertEqual(datetime.fromtimestamp(markers(day)[0],timezone.utc).hour,h)
    def test_requires_all_six_opening_bars(self):
        z,e,_=self.data()
        z.pop()
        z.append(dict(close_time=e+300,close=102))
        self.assertEqual(signals(z)[2],{'missing_opening_range':1})
    def test_earliest_break_and_short_ask_stop(self):
        z,e,_=self.data()
        z.extend([dict(close_time=e+300,close=98),dict(close_time=e+600,close=103)])
        seq,stops,_=signals(z)
        self.assertEqual(seq['confirmation_evidence'],[dict(sweep_close=e,confirmation_close=e+300,side='SELL')])
        self.assertEqual(stops,[dict(close_time=e,low=99,ask_high=101.5)])
    def test_does_not_bridge_gap_or_use_same_close(self):
        z,e,_=self.data()
        z[-1]['close']=101
        z.append(dict(close_time=e+600,close=102))
        self.assertEqual(signals(z)[2],{'missing_breakout_window_before_signal':1})
    def test_ignore_late_break(self):
        z,e,end=self.data()
        z.extend(dict(close_time=t,close=100) for t in range(e+300,end+1,300))
        z.append(dict(close_time=end+300,close=102))
        self.assertEqual(signals(z)[2],{'no_confirmed_breakout':1})
if __name__=='__main__': unittest.main()
