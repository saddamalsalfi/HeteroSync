"""Connection console regression checks. No real credentials, network database or writes."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.client import HTTPConnection

from heterosync.engine import Stop

HAS_DRIVERS = all(importlib.util.find_spec(k) for k in ('pyodbc','pymysql'))


@unittest.skipUnless(HAS_DRIVERS,'Install the live adapters to test the console')
class DeskTests(unittest.TestCase):
    def setUp(self):
        from heterosync import live_desk
        from heterosync.desk.control import Controller
        self.backend=live_desk
        self.cfg=live_desk.defaults()
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'console.sqlite'
        self.ctrl=Controller(self.path)

    def test_profiles_whitelist_and_retention(self):
        self.cfg.update(name='استئناف',password='dummy-secret')
        self.cfg['dst']['secret']='dummy-secret'
        key=self.ctrl.call('save',{'config':self.cfg,'secrets':{'dst':'dummy-secret'}})['id']
        self.assertNotIn(b'dummy-secret',self.path.read_bytes())
        self.assertEqual(self.ctrl.profiles()[key]['name'],'استئناف')
        self.ctrl.call('remove',{'id':key})
        with self.assertRaisesRegex(Stop,'LAST_PROFILE'):
            self.ctrl.call('remove',{'id':'local'})

    def test_block_system_or_wrong_transport(self):
        for side,changes,reason in [
            ('src',{'db':'MSDB'},'SYSTEM_DB'),('dst',{'db':'mysql'},'SYSTEM_DB'),
            ('src',{'host':'remote.invalid'},'LOCAL_ONLY'), ('dst',{'port':3310},'PIN_LOCAL'),
            ('src',{'mode':'tcp','host':'db;test','user':'user'},'HOST')]:
            with self.subTest(side=side, data=changes), self.assertRaisesRegex(Stop,reason):
                self.backend.endpoint(side,dict(self.cfg[side],**changes))

    def test_epoch_bound_to_worker_only(self):
        with patch.dict(os.environ,{'HS_EPOCH':'prior'}):
            with self.assertRaises(RuntimeError):
                with self.backend.bound_epoch('only-job'):
                    self.assertEqual(os.environ['HS_EPOCH'],'only-job')
                    raise RuntimeError()
            self.assertEqual(os.environ['HS_EPOCH'],'prior')

    def ticket(self):
        with patch.object(self.backend,'inspect_pair',return_value={'plan':'1'*64}):
            data=self.ctrl.call('inspect',{'config':self.cfg})
        return dict(data,config=self.cfg,action='once')

    def test_inspection_binds_profile_and_fingerprint(self):
        cmd=self.ticket()
        for bad in [dict(cmd,plan='2'*64),dict(cmd,config=dict(self.cfg,cap=999)),
                    dict(cmd,ticket='missing')]:
            with self.assertRaisesRegex(Stop,'INSPECT'):
                self.ctrl.call('start',bad)

    def test_freeze_ack_required(self):
        cmd=self.ticket()
        for action in ('bootstrap','compare'):
            with self.assertRaisesRegex(Stop,'FREEZE'):
                self.ctrl.call('start',dict(cmd,action=action))

    def test_stop_and_single_worker(self):
        event=threading.Event()
        def run(cfg,secrets,plan,action,stop,progress):
            progress(phase='applying',events=1,commits=1,batches=1)
            event.set()
            stop.wait(5)
        with patch.object(self.backend,'execute',run):
            cmd=dict(self.ticket(),action='follow')
            result=self.ctrl.call('start',cmd)
            self.assertTrue(event.wait(3))
            with self.assertRaisesRegex(Stop,'BUSY'):
                self.ctrl.call('start',cmd)
            with self.assertRaisesRegex(Stop,'ENDED'):
                self.ctrl.call('stop',{'id':'not-current'})
            self.ctrl.call('stop',result)
            self.ctrl.thread.join(3)
            state=self.ctrl.status()
            self.assertIsNone(state['active'])
            self.assertEqual(state['history'][0]['events'],1)
            self.assertEqual(state['history'][0]['status'],'stopped')

    def test_sanitized_exception(self):
        with patch.object(self.backend,'execute',side_effect=RuntimeError('private-dsn')):
            self.ctrl.call('start',dict(self.ticket(),secrets={'dst':'temporary-value'}))
            self.ctrl.thread.join(3)
        self.assertEqual(self.ctrl.status()['history'][0]['status'],'failed')
        self.assertNotIn('private-dsn',json.dumps(self.ctrl.status()))
        self.assertNotIn(b'temporary-value',self.path.read_bytes())

    def test_session_and_origin(self):
        from heterosync.desk.__main__ import Console
        with Console(self.path,0) as httpd:
            threading.Thread(target=httpd.serve_forever,daemon=True).start()
            try:
                for token,origin,code in [('wrong',httpd.address,403),
                    (httpd.token,'example.invalid',403),(httpd.token,httpd.address,200)]:
                    conn=HTTPConnection(httpd.address,timeout=5)
                    conn.request('POST','/api/status',b'{}',{'Content-Type':'application/json',
                                 'X-HS-Session':token,'Origin':'http://'+origin})
                    response=conn.getresponse()
                    self.assertEqual(response.status,code)
                    response.read()
                    conn.close()
            finally:
                httpd.shutdown()
