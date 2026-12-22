"""Offline contract tests; none of these connect to a server or require a driver."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from heterosync import live_desk as app
from heterosync.desk import catalog, connections
from heterosync.desk.control import Controller
from heterosync.engine import Stop
from heterosync.knowledge import provider


def oracle(**kwargs):
    return dict(dict(versionId=-123, host='localhost', port=1521, user='reader',
                     db='FREEPDB1', mode='loopback'), **kwargs)


def pg(**kwargs):
    return dict(dict(versionId=-216, host='localhost', port=5432, user='reader',
                     db='hs_lab', mode='loopback'), **kwargs)


def dsn(**kwargs):
    return dict(dict(versionId=-300, db='Managed', mode='dsn', declaredEngine=817), **kwargs)


class ProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctrl = Controller(Path(tmp.name) / 'state.sqlite')

    def test_offline_available_without_changing_policy(self):
        with patch.object(provider.store, 'current', return_value=(None, {'state': 'offline'})):
            meta = self.ctrl.call('init', {})['catalog']
        added = meta['connectionProfiles']
        self.assertEqual({c['driver'] for c in added}, {'odbc', 'postgresql', 'oracle'})
        self.assertTrue(all(c['id'] < 0 and c['connectionOnly'] for c in added))
        self.assertEqual(len(added), len({c['id'] for c in added}))
        self.assertEqual(len(meta['routes']), 3)
        self.assertEqual(len(meta['directory']), 1238)
        self.assertEqual(catalog.connector(meta, -123)['label'], '23ai')
        self.assertEqual(catalog.connector(meta, -216)['port'], 5432)

    def test_two_pairs_roundtrip_without_passwords(self):
        cfg = dict(app.defaults(), name='Test', src=oracle(password='never-save'),
                   dst=pg(secret='never-save'), links=[dict(src='X', dst='Y', epoch='alt')])
        result = self.ctrl.call('save', dict(config=cfg))
        restored = self.ctrl.profiles()[result['id']]
        self.assertNotIn('never-save', json.dumps(restored))
        self.assertEqual([p['src']['db'] for p in app.pairs(restored)], ['FREEPDB1', 'X'])
        self.assertEqual(restored['dst']['versionId'], -216)

    def test_no_implicit_replication_or_mysql_fallthrough(self):
        with patch.object(app, 'target') as target:
            for a, b in ((oracle(), pg()), (pg(), oracle()), (dsn(), app.defaults()['dst'])):
                with self.assertRaisesRegex(Stop, 'NO_ROUTE'):
                    self.ctrl.call('inspect', dict(config=dict(app.defaults(), src=a, dst=b)))
            target.assert_not_called()

    def test_invalid_dsn_and_label_rejected(self):
        for bad in [dsn(db='Managed;PWD=x'), dsn(db='DRIVER=x'), dsn(db='../file'),
                    dsn(declaredEngine=999999), dsn(declaredEngine=True)]:
            with self.assertRaises(Stop):
                app.endpoint('src', bad)
        self.assertEqual(app.endpoint('src', dsn())['declaredEngine'], 817)

    def test_do_not_reuse_dsn_passwords(self):
        with self.assertRaisesRegex(Stop, 'DSN_SINGLE'):
            app.profile(dict(app.defaults(), src=dsn(mode='dsnlogin', user='test'),
                             links=[dict(src='other', dst='other', epoch='alt')]))

    def test_local_only_and_strict_parameters(self):
        for bad in [oracle(host='db.invalid'), pg(host='db.invalid'), pg(host='127.0.0.1,other'),
                    oracle(db='host/serv'), pg(db='host=other'), pg(db='postgresql://other'),
                    pg(port=70000), pg(mode='tcps'), oracle(mode='verify'), pg(versionId=-999)]:
            with self.assertRaises(Stop):
                app.endpoint('dst', bad)
        self.assertEqual(app.endpoint('src', oracle())['host'], '127.0.0.1')

    def test_reference_scopes_do_not_infer_from_similar_labels(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE versions(id, engine_id, label, scope);
            CREATE TABLE engines(id, name);
            INSERT INTO engines VALUES(757,'Oracle'),(817,'PostgreSQL');
            INSERT INTO versions VALUES(5,757,'19c','family'),(3,817,'16','family'),
              (6,757,'23ai','release'),(7,817,'17','family'),(8,817,'17','family');""")
        self.assertEqual(provider.review_ids(db), {-119: 5, -216: 3})
        with patch.object(provider, 'rules', side_effect=provider.MissingScope):
            with self.assertRaisesRegex(Stop, 'REFERENCE_SCOPE'):
                self.ctrl.call('reference-rules', dict(src=-123, dst=-216))


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.driver = Mock()
        self.conn = self.driver.connect.return_value
        self.cur = self.conn.cursor.return_value
        stub = patch.object(connections, 'import_module', return_value=self.driver)
        self.module = stub.start()
        self.addCleanup(stub.stop)

    def test_pg_browse_and_timeout(self):
        self.cur.fetchone.return_value = ('postgres', '16.4')
        self.cur.fetchall.return_value = [('test',), ('other',)]
        result = app.probe('src', pg(db=''), 'x', listing=True)
        self.assertEqual(result['databases'], ['test', 'other'])
        options = self.driver.connect.call_args.kwargs
        self.assertIn('default_transaction_read_only=on', options['options'])
        self.assertEqual(options['hostaddr'], '127.0.0.1')
        self.assertEqual(options['dbname'], 'postgres')
        self.assertIn('has_database_privilege', self.cur.execute.call_args.args[0])
        self.conn.close.assert_called_once()

    def test_pg_verified_tls_build_and_auto(self):
        self.cur.fetchone.return_value = ('mydb', '17.1')
        opts = pg(db='mydb', host='db.invalid', mode='verify')
        with self.assertRaisesRegex(Stop, 'BUILD'):
            app.probe('dst', opts, 'x')
        result = app.probe('dst', dict(opts, versionId=-200), 'x')
        self.assertEqual(result['version'], '17.1')
        self.assertEqual(self.driver.connect.call_args.kwargs['sslmode'], 'verify-full')

    def test_oracle_service_and_read_only(self):
        self.conn.version = '23.7.0.0'
        self.cur.fetchone.return_value = ('freepdb1', 'FREEPDB1')
        result = app.probe('dst', oracle(), 'x', listing=True)
        self.assertEqual(result['databases'], ['FREEPDB1'])
        self.assertEqual(self.driver.connect.call_args.kwargs['service_name'], 'FREEPDB1')
        self.assertEqual(self.cur.execute.call_args_list[0].args[0], 'SET TRANSACTION READ ONLY')
        self.assertIn('SYS_CONTEXT', self.cur.execute.call_args_list[1].args[0])
        self.conn.close.assert_called_once()

    def test_oracle_remote_tcps(self):
        self.conn.version = '19.3.0'
        self.cur.fetchone.return_value = ('a', 'a')
        with self.assertRaisesRegex(Stop, 'BUILD'):
            app.probe('src', oracle(host='db.invalid', mode='tcps'), 'x')
        args = self.driver.connect.call_args.kwargs
        self.assertEqual(args['protocol'], 'tcps')
        self.assertIs(args['ssl_server_dn_match'], True)
        self.assertEqual(args['retry_count'], 0)

    def test_registered_server_dsns_only(self):
        self.driver.dataSources.return_value = {'Managed': 'PG Unicode', 'file': 'Microsoft Excel',
                                                'unsafe;': 'other'}
        self.assertEqual(app.probe('src', dsn(), None, listing=True), {'databases': ['Managed']})
        with self.assertRaisesRegex(Stop, 'DSN'):
            app.probe('src', dsn(db='other'), None)
        self.driver.connect.assert_not_called()
        self.conn.getinfo.side_effect = ['PostgreSQL', '16']
        result = app.probe('dst', dsn(mode='dsnlogin', user='a}b'), 'x};y')
        self.assertEqual(result['engine'], 'PostgreSQL')
        self.driver.connect.assert_called_once_with('DSN=Managed;UID={a}}b};PWD={x}};y};',
                                                    readonly=True, autocommit=False, timeout=8)
        self.conn.cursor.assert_not_called()
        self.conn.close.assert_called_once()

    def test_driver_errors_and_missing_driver(self):
        self.driver.connect.side_effect = Exception('28000', 'private-data')
        with self.assertRaisesRegex(Stop, '^LOGIN$'):
            app.probe('src', pg(), 'x')
        self.module.side_effect = ImportError('private-data')
        with self.assertRaisesRegex(Stop, '^ADAPTER_MISSING$'):
            app.probe('src', oracle(), 'x')

    def test_close_on_query_error_and_redact(self):
        self.cur.execute.side_effect = Exception('private-data')
        with self.assertRaisesRegex(Stop, '^CONNECT$'):
            app.probe('src', pg(), 'x')
        self.cur.close.assert_called_once()
        self.conn.close.assert_called_once()
