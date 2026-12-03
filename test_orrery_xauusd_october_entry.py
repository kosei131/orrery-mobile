import unittest
from orrery_xauusd_october_entry import model_exit, bars, play


class EntryReplay(unittest.TestCase):
    def test_stop_wins_when_both_touch_in_one_second(self):
        q={0:[100,100,101,101], 1:[89,125,90,126]}
        self.assertEqual(model_exit(q,[0,1],0,101,90,"BUY"),("STOP",1,-12,11))

    def test_stop_during_entry_second_is_not_discarded(self):
        q={0:[88,101,89,102]}
        self.assertEqual(model_exit(q,[0],0,102,90,"BUY"),("STOP",0,-14,12))

    def test_short_uses_ask(self):
        q={0:[100,101,101,102], 1:[83,104,84,111]}
        self.assertEqual(model_exit(q,[0,1],0,100,110,"SELL"),("STOP",1,-11,10))

    def test_gap_censors_before_known_touch(self):
        q={0:[100,100,101,101], 61:[89,125,90,126]}
        self.assertEqual(model_exit(q,[0,61],0,101,90,"BUY"),("UNKNOWN_GAP",None,None,11))

    def test_dollar_wedge_is_round_trip_not_pips(self):
        # Buy worst Ask 100.2; Bid 106.5 reaches 1.5R target on next second.
        scale=1_000_000
        m15=[dict(close_time=900,low=96.2,ask_high=113.0)]
        seq=dict(confirmation_evidence=[dict(sweep_close=900,confirmation_close=1200,side="BUY")],
                 retest_observations=[])
        minutes={t:(0,0,0,97*scale,0,0,0) for t in range(900,1200,60)}
        sec={1200:[100*scale,100*scale,100_200_000,100_200_000],
             1201:[106_500_000,106_500_000,106_800_000,106_800_000]}
        out=play(seq,sec,list(sec),minutes,m15,"CONFIRMATION")
        self.assertAlmostEqual(out["scenarios"][0]["total_r"],1.5)
        self.assertAlmostEqual(out["scenarios"][2]["total_r"],1.35)
        self.assertAlmostEqual(out["scenarios"][2]["extra_cost_015r_total_r"],1.2)

    def test_bar_requires_every_minute(self):
        x=(9,10,15,6,11,12,16)
        d={n:x for n in [0,60,120,180]}
        self.assertEqual(bars(d,300,0),[])
        d[240]=x
        self.assertEqual(bars(d,300,0)[0]["close"],11e-6)
        self.assertEqual(bars(d,300,1)[0]["close"],12e-6)


if __name__=="__main__":
    unittest.main()
