"""Connection console regression checks. No real credentials, network database or writes."""
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import ssl
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from http.client import HTTPConnection

from heterosync.engine import Stop

HAS_DRIVERS = all(importlib.util.find_spec(k) for k in ('pyodbc','pymysql'))


class LocalPinTests(unittest.TestCase):
    def setUp(self):
        from heterosync import live_desk
        self.backend = live_desk
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {'LOCALAPPDATA': str(root)}))
        os.environ.pop('HS_LOCAL_PIN', None)
        self.pin = root / 'HeteroSync' / 'mysql-local.sha256'
        self.pin.parent.mkdir()
        self.enterContext(patch.object(live_desk, 'OUT', root))
        self.pem = root / 'mysql-local.pem'
        self.user_pem = self.pin.with_name('mysql-local.pem')

    def test_absent_pin_is_not_learned_from_pem(self):
        self.pem.write_text(ssl.DER_cert_to_PEM_cert(b'fixture'), 'ascii')
        with self.assertRaisesRegex(Stop, '^PIN_MISSING$'):
            self.backend.pinned_context()
        self.assertFalse(self.pin.exists())

    def test_user_pin_and_explicit_override(self):
        self.pin.write_text('AB' * 32 + '\n', 'ascii')
        self.assertEqual(self.backend.mysql_pin(), 'ab' * 32)
        os.environ['HS_LOCAL_PIN'] = 'cd' * 32
        self.assertEqual(self.backend.mysql_pin(), 'cd' * 32)
        for invalid in ('', 'no', 'ab' * 31, 'g' * 64):
            os.environ['HS_LOCAL_PIN'] = invalid
            with self.assertRaisesRegex(Stop, '^PIN_FORMAT$'):
                self.backend.mysql_pin()

    def test_missing_pem_and_wrong_pin_are_distinct(self):
        self.pin.write_text('ab' * 32, 'ascii')
        with self.assertRaisesRegex(Stop, '^PIN_CERT$'):
            self.backend.pinned_context()
        self.pem.write_text(ssl.DER_cert_to_PEM_cert(b'fixture'), 'ascii')
        with self.assertRaisesRegex(Stop, '^PIN$'):
            self.backend.pinned_context()

    def test_missing_workspace_reads_user_leaf_after_independent_pin_check(self):
        self.pin.write_text(hashlib.sha256(b'fixture').hexdigest(), 'ascii')
        pem = ssl.DER_cert_to_PEM_cert(b'fixture')
        self.user_pem.write_text(pem, encoding='utf-8-sig')
        with patch.object(ssl.SSLContext, 'load_verify_locations') as load:
            ctx = self.backend.pinned_context()
            load.assert_called_once_with(cadata=pem.strip())
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(ctx.pin, self.backend.mysql_pin())
        self.assertFalse(self.pem.exists())

    def test_malformed_or_wrong_workspace_never_uses_user_leaf(self):
        self.pin.write_text(hashlib.sha256(b'fixture').hexdigest(), 'ascii')
        self.user_pem.write_text(ssl.DER_cert_to_PEM_cert(b'fixture'), 'ascii')
        for text, code in [('broken', 'PIN_CERT'), (ssl.DER_cert_to_PEM_cert(b'wrong'), 'PIN')]:
            self.pem.write_text(text, 'ascii')
            with self.assertRaisesRegex(Stop, '^'+code+'$'):
                self.backend.pinned_context()
        self.pem.unlink()
        self.pem.mkdir()
        with self.assertRaisesRegex(Stop, '^PIN_CERT$'):
            self.backend.pinned_context()

    def test_user_leaf_does_not_bootstrap_or_override_trust(self):
        pem = ssl.DER_cert_to_PEM_cert(b'fixture')
        self.user_pem.write_text(pem, 'ascii')
        with self.assertRaisesRegex(Stop, '^PIN_MISSING$'):
            self.backend.pinned_context()
        self.pin.write_text('ab' * 32, 'ascii')
        with self.assertRaisesRegex(Stop, '^PIN$'):
            self.backend.pinned_context()
        for invalid in (pem + pem, pem + 'PRIVATE KEY', 'invalid'):
            self.user_pem.write_text(invalid, 'ascii')
            with self.assertRaisesRegex(Stop, '^PIN_CERT$'):
                self.backend.pinned_context()

    def test_workspace_leaf_wins_even_if_user_certificate_is_invalid(self):
        pem = ssl.DER_cert_to_PEM_cert(b'fixture')
        self.pem.write_text(pem, 'ascii')
        self.user_pem.write_text('broken', 'ascii')
        self.pin.write_text(hashlib.sha256(b'fixture').hexdigest(), 'ascii')
        with patch.object(ssl.SSLContext, 'load_verify_locations') as load:
            self.backend.pinned_context()
            load.assert_called_once_with(cadata=pem.strip())

    def test_wrong_peer_is_closed_before_driver_can_use_socket(self):
        ctx = self.backend._PinnedContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.pin = hashlib.sha256(b'expected').hexdigest()
        peer = Mock()
        with patch.object(ssl.SSLContext, 'wrap_socket', return_value=peer) as wrap:
            peer.getpeercert.return_value = b'unexpected'
            with self.assertRaisesRegex(Stop, '^PIN$'):
                ctx.wrap_socket(None)
            peer.close.assert_called_once()
            peer = wrap.return_value = Mock()
            peer.getpeercert.return_value = b'expected'
            self.assertIs(ctx.wrap_socket(None), peer)
            peer.close.assert_not_called()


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
