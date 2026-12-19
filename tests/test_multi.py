"""Offline tests for catalog validation, multi-pair profiles and execution."""
from contextlib import closing
import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from heterosync import local
from heterosync.desk import catalog, files
from heterosync.engine import Stop
from heterosync.lab import add, parent


class CatalogTests(unittest.TestCase):
    def test_catalog_idempotent_and_observed_version_is_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'catalog.sqlite'
            shutil.copyfile(catalog.CATALOG,p)
            self.assertEqual(catalog.install(p),0)
            info=catalog.read(p,True)
            self.assertEqual(info['revision'],'0.4')
            self.assertEqual(len(info['directory']),1238)
            mysql={c['label']:c for c in info['connectors'] if c['name']=='MySQL'}
            self.assertNotEqual(mysql['8.4']['id'],mysql['8.0.43']['id'])
            self.assertEqual(info['instances']['hs-local-mysql']['version_id'],mysql['8.0.43']['id'])
            with closing(sqlite3.connect(p)) as db:
                self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
                db.execute("UPDATE desk_connectors SET default_port=5533 WHERE driver='mysql'")
                db.commit()
            self.assertEqual(catalog.connector(catalog.read(p),mysql['8.4']['id'])['port'],5533)

    def test_missing_catalog_not_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'missing.sqlite'
            with self.assertRaisesRegex(Stop,'CATALOG_INVALID'):
                catalog.read(p)
            self.assertFalse(p.exists())


@unittest.skipUnless(all(importlib.util.find_spec(m) for m in ('pyodbc','pymysql')),'Live drivers')
class GroupTests(unittest.TestCase):
    def setUp(self):
        from heterosync.desk.control import Controller
        from heterosync import live_desk as db
        self.backend=db
        self.cfg=db.defaults()
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctrl=Controller(Path(tmp.name)/'state.sqlite')
        self.link=dict(src='a',dst='b',epoch='second')
        self.cfg['links']=[self.link]

    def test_no_implicit_routes_or_version_fallback(self):
        cfg=self.cfg
        cfg['src']=dict(cfg['dst'],db='one')
        with self.assertRaisesRegex(Stop,'NO_ROUTE'):
            self.ctrl.call('inspect',dict(config=cfg))
        cfg['dst']['versionId']=999999
        with self.assertRaisesRegex(Stop,'VERSION'):
            self.backend.profile(cfg)

    def test_validate_version_and_modes(self):
        mysql84=next(c for c in catalog.read()['connectors'] if c['label']=='8.4')
        with self.assertRaisesRegex(Stop,'BUILD'):
            self.backend.check_build(mysql84,'8.0.43')
        with self.assertRaisesRegex(Stop,'INPUT'):
            self.backend.endpoint('dst',dict(self.cfg['dst'],versionId=mysql84['id'],mode='pin'))

    def test_mapping_bound_to_approval(self):
        def inspect(cfg,secret):
            return dict(plan=cfg['epoch'],position='0'*20,counts={'hs_child':[2,2]})
        with patch.object(self.backend,'inspect_pair',inspect):
            info=self.ctrl.call('inspect',dict(config=self.cfg))
        self.assertEqual(info['counts']['hs_child'],[4,4])
        self.link['dst']='unexpected'
        with self.assertRaisesRegex(Stop,'INSPECT'):
            self.ctrl.call('start',dict(info,action='once',config=self.cfg))

    def test_no_duplicates_and_limit(self):
        for key,value,error in [('dst','DB_HETEROSYNC','DUPLICATE_DB'),
                                ('src','db_heterosync','DUPLICATE_DB'),
                                ('epoch',self.cfg['epoch'],'DUPLICATE_EPOCH')]:
            with self.assertRaisesRegex(Stop,error):
                self.backend.profile(dict(self.cfg,links=[dict(self.link,**{key:value})]))
        with self.assertRaisesRegex(Stop,'PAIR_LIMIT'):
            self.backend.profile(dict(self.cfg,links=[self.link]*32))

    def test_preflight_rejects_mixed_state(self):
        with patch.object(self.backend,'inspect_pair',side_effect=[
                dict(plan='a',position='0'*20),dict(plan='b',position=None)]):
            with self.assertRaisesRegex(Stop,'MIXED_STATE'):
                self.ctrl.call('inspect',dict(config=self.cfg))
        self.assertIsNone(self.ctrl.ticket)

    def test_legacy_profile_and_no_extra_secrets(self):
        legacy={k:v for k,v in self.cfg.items() if k!='links'}
        for side in ('src','dst'):
            legacy[side].pop('versionId')
        with closing(self.ctrl.db()) as conn, conn:
            conn.execute("UPDATE profiles SET config=?",(json.dumps(legacy),))
        saved=self.ctrl.profiles()['local']
        self.assertEqual(saved,self.backend.defaults())
        self.link['password']='not-persisted'
        self.ctrl.call('save',dict(id='local',config=self.cfg))
        self.assertNotIn('not-persisted',json.dumps(self.ctrl.profiles()))

    def test_two_journals_and_failure_isolation(self):
        with tempfile.TemporaryDirectory(dir=catalog.ROOT) as td, patch.object(files,'DATA',Path(td)):
            paths=[local.setup(Path(td)/str(i)) for i in range(3)]
            for i,(a,b) in enumerate(paths):
                with local.writer(a) as db:
                    add(db,parent(i+1,'row'))
            spec=next(c for c in catalog.read()['connectors'] if c['driver']=='sqlite')
            cfg=self.cfg
            for side,f in [('src','source'),('dst','target')]:
                cfg[side]=dict(db=f'0/{f}.sqlite',mode='file',versionId=spec['id'])
            cfg['links']=[dict(src=f'{i}/source.sqlite',dst=f'{i}/target.sqlite',epoch=str(i))
                          for i in [1,2]]
            info=self.ctrl.call('inspect',dict(config=cfg))
            with closing(local.connect(paths[1][1])) as db:
                db.execute("UPDATE hs_state SET contract='changed'")
            self.ctrl.call('start',dict(info,action='once',config=cfg))
            self.ctrl.thread.join(10)
            result=self.ctrl.status()['history'][0]
            self.assertEqual(result['status'],'failed')
            self.assertEqual(result['events'],1)
            self.assertEqual([i['status'] for i in result['items']],['done','failed','queued'])
            self.assertEqual(local.verify(*paths[0])['hs_parent']['matched'],1)
            self.assertEqual(local.verify(*paths[2])['hs_parent']['missing'],1)
            with self.assertRaisesRegex(Stop,'FILE_PATH'):
                files.path('../heterosync/reference/catalog.sqlite')
