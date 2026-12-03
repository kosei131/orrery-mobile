import unittest
import orrery_xauusd_delay_replay as d

class DelayTests(unittest.TestCase):
    def fixture(self):
        scale=1_000_000
        seq={"confirmation_evidence":[{"confirmation_close":1200,"sweep_close":900,"side":"BUY"}]}
        m15=[{"close_time":900,"low":96.2,"ask_high":111.0}]
        minutes={x:(0,0,0,97*scale,0,0,0) for x in range(900,1200,60)}
        def q(bid,ask):
            return tuple(round(x*scale) for x in (bid,bid,ask,ask))
        sec={1200:q(100,100.2),1215:q(101,101.2),1216:q(106.3,106.5)}
        return seq, minutes, m15, sec, q

    def test_delay_keeps_original_target_and_normalizes_new_risk(self):
        seq,minutes,m15,sec,_=self.fixture()
        ds,s=d.play(seq,sec,sorted(sec),minutes,m15,15)
        self.assertEqual(s,{})
        self.assertEqual((ds[0]['exit'],ds[0]['gross_price_micros'],ds[0]['risk_price_micros']),(1216,5_000_000,5_000_000))

    def test_wait_rejects_already_touched_stop_or_target(self):
        seq,minutes,m15,sec,q=self.fixture()
        for price in [(96,96.2),(106.3,106.5)]:
            sec[1210]=q(*price)
            self.assertEqual(d.play(seq,sec,sorted(sec),minutes,m15,15),([],{'LEVEL_TOUCHED_BEFORE_APPROVAL':1}))

    def test_no_stale_quote_used(self):
        seq,minutes,m15,sec,_=self.fixture()
        self.assertEqual(d.play(seq,sec,sorted(sec),minutes,m15,30),([],{'NO_FRESH_DELAYED_QUOTE':1}))

    def test_stop_wins_same_second_at_execution(self):
        sec={4:[89,150,90,151]}
        self.assertEqual(d.exit_trade(sec,[4],0,100,90,115,True,10),('STOP',4,-11))

    def test_gap_remains_unknown_not_a_win(self):
        sec={4:[100,100,101,101],65:[115,115,116,116]}
        self.assertEqual(d.exit_trade(sec,[4,65],0,100,90,115,True,7200),('UNKNOWN_GAP',None,None))

if __name__=='__main__':unittest.main()
