import unittest
from unittest.mock import patch
from orrery_fixed_dollar_fill_audit import bounds,b

class FillAudit(unittest.TestCase):
    def run_rows(self,rows):
        ts,bid,ask=zip(*[(t,round(x*1e6),round(y*1e6)) for t,x,y in rows])
        with patch.object(b,'HOLD',2):
            return bounds('XAUUSD',True,100_000_000,10,ts,ask,bid)
    def test_earlier_rows_not_after_matching_entry(self):
        z=self.run_rows([(10000,94,95),(10499,99.9,100),(12000,100.5,100.6),(12900,98,98.9)])
        self.assertEqual(z[0],(50,'TIMEOUT',12));self.assertEqual(z[1],z[0])
    def test_same_millisecond_stop_or_target_range(self):
        z=self.run_rows([(10000,99.9,100),(11000,94.5,95),(11000,103,103.2)])
        self.assertEqual(z,((-550,'STOP',11),(250,'TARGET',11),True,None))
    def test_millisecond_order_not_worst_second(self):
        z=self.run_rows([(10000,99.9,100),(11001,103,103.2),(11010,94.5,95)])
        self.assertEqual(z,((250,'TARGET',11),(250,'TARGET',11),False,None))
    def test_ambiguous_entry_can_exit_or_continue(self):
        z=self.run_rows([(10000,99.9,100),(10000,94.5,95),(12000,100.5,100.6)])
        self.assertEqual(z,((-550,'STOP',10),(50,'TIMEOUT',12),True,None))
    def test_gap_stays_unknown(self):
        z=self.run_rows([(10000,99.9,100),(71000,100.5,100.6)])
        self.assertEqual(z,(None,None,False,'UNKNOWN_GAP'))
