import unittest
from orrery_usdjpy_october_trend import build, ema_states

S=1_800_000_000

def b(t, c, **kw):
 return dict(close_time=t, close=c, low=kw.get('low',c-.01), high=kw.get('high',c+.01), open=kw.get('open',c))

class TrendTests(unittest.TestCase):
 def setUp(self):
  self.prev=[b(S-(21-i)*900,140+i*.1) for i in range(21)]
  avg=ema_states(self.prev,20,900,18000)[-1][1]
  self.m15=self.prev+[b(S,142.1,low=avg,high=142.2,open=142.0)]
  self.m5=[b(S+300,142.3)]
  self.h4=[b(S-(12-i)*14400,138+i*.3) for i in range(13)]

 def test_aligned_closed_h4_and_no_future(self):
  want=build(self.m5,self.m15,self.h4)
  self.assertEqual([(x['side'],x['h4_direction_at_setup']) for x in want],[('BUY','BUY')])
  self.assertEqual(want,build(self.m5,self.m15,self.h4+[b(S+14400,10)]))

 def test_no_current_or_missing_m5_confirmation(self):
  self.assertEqual(build([b(S,143),b(S+600,143)],self.m15,self.h4),[])

 def test_stale_h4_does_not_match(self):
  got=build(self.m5,self.m15,self.h4[:-1])
  self.assertEqual(len(got),1)
  self.assertIsNone(got[0]['h4_direction_at_setup'])

 def test_m15_missing_bar_blocks_setup(self):
  self.assertEqual(build(self.m5,self.m15[:5]+self.m15[6:],self.h4),[])

 def test_bad_grid_rejected(self):
  with self.assertRaises(ValueError):
   ema_states([b(S,1),b(S+1,2)],20,900,18000)

if __name__=='__main__':unittest.main()
