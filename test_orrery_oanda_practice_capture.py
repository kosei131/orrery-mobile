from copy import deepcopy
from datetime import datetime, timezone, timedelta
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from orrery_oanda_practice_capture import capture, decode, request_page, NoRedirect, main, LIMIT

NOW=datetime(2026,11,28,12,tzinfo=timezone.utc)
ACCOUNT='101-001-1234567-001';TOKEN='synthetic-token-for-tests-only-12345'


def page(frame='M5'):
    return dict(instrument='XAU_USD',granularity=frame,candles=[dict(
        time='2026-11-27T12:00:00.000000000Z',complete=True,volume=10,
        bid=dict(o='3600',h='3602',l='3598',c='3601'),
        ask=dict(o='3600.5',h='3602.5',l='3598.5',c='3601.5'))])


def raw(p):return json.dumps(p).encode()


class CaptureTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.out=Path(t.name)/'new'
    def collect(self,download=None,**kw):
        return capture(self.out,account=ACCOUNT,token=TOKEN,now=NOW,
            download=download or (lambda a,t,f,n,c:raw(page(f))),**kw)
    def test_success_three_requests_private_receipt_and_no_adoption(self):
        calls=[]
        def get(a,t,f,n,c):calls.append((a,t,f,n,c));return raw(page(f))
        r=self.collect(get)
        self.assertEqual([x[2] for x in calls],['M5','M15','H4'])
        self.assertEqual(set(x.name for x in self.out.iterdir()),{'receipt.json',*[f+s+'.json' for f in ('M5','M15','H4') for s in ('_source','_confirmed')]})
        for flag in ('execution_allowed','adoption_allowed','original_halftrend_plan_eligible','live_market_verified'):
            self.assertFalse(r[flag])
        self.assertIsNone(r['account_return_pct'])
        content=''.join(x.read_text() for x in self.out.iterdir())
        self.assertNotIn(ACCOUNT,content);self.assertNotIn(TOKEN,content)
        self.assertEqual(r['frames']['H4']['confirmed'],1)
    def test_success_spaces_new_connections_without_retry(self):
        with patch('orrery_oanda_practice_capture.time.sleep') as pause:
            self.collect()
        self.assertEqual(pause.call_args_list,[unittest.mock.call(0.6),unittest.mock.call(0.6)])

    def test_incomplete_not_used_but_source_preserved(self):
        p=page();c=deepcopy(p['candles'][0]);c.update(time='2026-11-28T12:00:00Z',complete=False);p['candles'].append(c)
        clean,a=decode(raw(p),'M5',NOW,120)
        self.assertEqual(a['incomplete_not_used'],1);self.assertEqual(len(clean['candles']),1)
        p['candles'][1]['complete']=True
        with self.assertRaisesRegex(ValueError,'Future close'):decode(raw(p),'M5',NOW,120)
    def test_wrong_source_frame_mid_only_and_extra_private_fields_rejected(self):
        for mutate in (lambda p:p.update(instrument='USD_JPY'),lambda p:p.update(granularity='H4'),lambda p:p.update(accountID=ACCOUNT),lambda p:p['candles'][0].update(mid={'o':'1'})):
            p=page();mutate(p)
            with self.assertRaises(ValueError):decode(raw(p),'M5',NOW,120)
    def test_grid_duplicate_order_and_naive_time_rejected(self):
        for clock in ('2026-11-27T12:01:00Z','2026-11-27T12:00:00','2026-11-29T12:00:00Z'):
            p=page();p['candles'][0]['time']=clock
            with self.assertRaises(ValueError):decode(raw(p),'M5',NOW,120)
        p=page();p['candles']*=2
        with self.assertRaises(ValueError):decode(raw(p),'M5',NOW,120)
        with self.assertRaises(ValueError):decode(raw(page()),'M5',NOW.replace(tzinfo=None),120)
    def test_crossed_invalid_price_infinity_and_nonboolean_complete(self):
        for mutate in (lambda c:c['ask'].update(o='3599'),lambda c:c['bid'].update(l='3603'),lambda c:c['ask'].update(c='NaN'),lambda c:c.update(complete=1),lambda c:c.update(volume=True)):
            p=page();mutate(p['candles'][0])
            with self.assertRaises(ValueError):decode(raw(p),'M5',NOW,120)
    def test_limits_duplicate_json_and_empty_response(self):
        for r in (b'{}'*(LIMIT//2+1),b'{"instrument":"XAU_USD","instrument":"XAU_USD"}',raw(dict(instrument='XAU_USD',granularity='M5',candles=[]))):
            with self.assertRaises(ValueError):decode(r,'M5',NOW,120)
        for count in (True,0,501):
            with self.assertRaises(ValueError):self.collect(count=count)
        self.assertFalse(self.out.exists())
    def test_error_stops_after_one_get_no_retry_no_false_receipt(self):
        calls=[]
        def get(*args):calls.append(1);raise HTTPError('https://example/'+ACCOUNT,429,'SECRET '+TOKEN,{},None)
        with self.assertRaises(HTTPError):self.collect(get)
        self.assertEqual(calls,[1]);self.assertFalse(self.out.exists())
    def test_later_invalid_page_does_not_create_partial_success(self):
        with self.assertRaises(ValueError):self.collect(lambda a,t,f,n,c:raw(page(f)) if f=='M5' else b'{}')
        self.assertFalse(self.out.exists())
    def test_existing_directory_preserved_before_network(self):
        self.out.mkdir();(self.out/'keep').write_text('keep')
        with patch('orrery_oanda_practice_capture.request_page') as net:
            with self.assertRaises(FileExistsError):self.collect()
            net.assert_not_called()
        self.assertEqual((self.out/'keep').read_text(),'keep')
    def test_request_is_practice_get_gold_ba_utc_only_and_bounded(self):
        response=unittest.mock.MagicMock()
        response.__enter__.return_value=response
        def opened(req,timeout):
            self.assertEqual(req.get_method(),'GET');self.assertEqual(timeout,20)
            self.assertTrue(req.full_url.startswith('https://api-fxpractice.oanda.com/v3/accounts/'+ACCOUNT+'/instruments/XAU_USD/candles?'))
            for q in ('price=BA','alignmentTimezone=UTC','dailyAlignment=0','smooth=false'):
                self.assertIn(q,req.full_url)
            self.assertNotIn('fxtrade.oanda',req.full_url);response.geturl.return_value=req.full_url;return response
        opener=unittest.mock.Mock();opener.open.side_effect=opened
        with patch('urllib.request.build_opener',return_value=opener):request_page(ACCOUNT,TOKEN,'M5',NOW,120)
        response.read.assert_called_once_with(LIMIT+1)
        with self.assertRaisesRegex(ValueError,'Redirect refused'):
            NoRedirect().redirect_request(None,None,302,'Found',{},'https://api-fxtrade.oanda.com/')
    def test_request_helper_rejects_injection_and_unsupported_frames_before_network(self):
        with patch('urllib.request.build_opener') as net:
            for a,t,f,n,c in ((ACCOUNT+'/../orders',TOKEN,'M5',NOW,120),(ACCOUNT,TOKEN+'\\n','M5',NOW,120),(ACCOUNT,TOKEN,'S5',NOW,120),(ACCOUNT,TOKEN,'M5',NOW.replace(tzinfo=None),120)):
                with self.assertRaises(ValueError):request_page(a,t,f,n,c)
            net.assert_not_called()

    def test_missing_credentials_never_connect_or_create_and_cli_redacts_failure(self):
        with patch.dict('os.environ',{},clear=True),patch('urllib.request.build_opener') as net,patch('sys.stdout',new_callable=io.StringIO) as output:
            self.assertEqual(main(['--output',str(self.out)]),2)
            net.assert_not_called();self.assertNotIn(ACCOUNT,output.getvalue());self.assertNotIn(TOKEN,output.getvalue())
        self.assertFalse(self.out.exists())
        with patch.dict('os.environ',{'ORRERY_OANDA_PRACTICE_ACCOUNT':ACCOUNT,'ORRERY_OANDA_PRACTICE_TOKEN':TOKEN},clear=True),patch('orrery_oanda_practice_capture.capture',side_effect=ValueError(ACCOUNT+TOKEN)),patch('sys.stdout',new_callable=io.StringIO) as output:
            self.assertEqual(main(['--output',str(self.out)]),2)
            self.assertNotIn(ACCOUNT,output.getvalue());self.assertNotIn(TOKEN,output.getvalue())

if __name__=='__main__':unittest.main()
