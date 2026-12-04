import unittest
import orrery_fixed_dollar_replay as r
class FixedDollarTests(unittest.TestCase):
    def test_inverse_dollar_levels(self):
        for s in r.LOT:
            for buy in (True,False):
                e=4100 if s=='XAUUSD' else 150
                for p in (250,-500):
                    x=r.level(s,buy,e,p)
                    self.assertAlmostEqual(r.usd(s,buy,e,x),p,places=8)
    def test_stop_executes_at_adverse_and_priority(self):
        sec={1:(4_100_000_000,4_100_000_000,4_100_300_000,4_100_300_000),2:(4_093_000_000,4_104_000_000,4_093_300_000,4_104_300_000)}
        status,end,pnl=r.exit_trade('XAUUSD',True,4100,sec,[1,2],0)
        self.assertEqual((status,end,pnl),('STOP',2,-700))
    def test_causal_break_no_gap(self):
        ds=[dict(close_time=t,high=101,low=99,close=100) for t in range(300,3601,300)]
        ds+=[dict(close_time=3900,close=102),dict(close_time=4200,close=98)]
        self.assertEqual(r.signals(ds),[(3900,True)])
        self.assertEqual(r.signals([x for x in ds if x['close_time']!=3900]),[])
