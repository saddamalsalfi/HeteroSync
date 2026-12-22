"""Universal 2.0 offline regression suite: no live endpoints or credentials."""
from contextlib import closing
from decimal import Decimal
import datetime
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from heterosync import live_desk, universal as engine, universal_plan as plan
from heterosync.desk import files, provision
from heterosync.desk.control import Controller
from heterosync.engine import Stop
from heterosync.universal_sql import Endpoint
from tests.test_universal import evidence


class Contracts(unittest.TestCase):
    def test_exact_auto_only(self):
        def ep(d,v):
            return Endpoint(None,d,'',v,())
        self.assertEqual(plan.resolved_id(-200,ep('postgresql','16.14')),-216)
        self.assertEqual(plan.resolved_id(-200,ep('postgresql','160.14')),-200)
        self.assertEqual(plan.resolved_id(-100,ep('oracle','23.7.0')),-123)
        self.assertEqual(plan.resolved_id(-100,ep('oracle','19.2.1')),-119)
        self.assertEqual(plan.resolved_id(-200,ep('oracle','16.2')),-200)
        self.assertEqual(plan.resolved_id(-300,ep('odbc','16.2')),-300)

    def test_new_sql_types_and_exactness(self):
        src=Endpoint(None,'sqlserver','','',())
        dst=Endpoint(None,'postgresql','','',())
        for raw,result in [('smalldatetime','TIMESTAMP(6)'),('money','NUMERIC(19,4)'),
                           ('real','DOUBLE PRECISION'),('float','DOUBLE PRECISION'),
                           ('time','TIME(6)'),('image','BYTEA')]:
            col=dict(name='x',type=raw,precision=19,scale=4,key=0,nullable=False,generated=False)
            self.assertEqual(plan.proposed(src,dst,col,evidence()),result)
        self.assertIsNone(plan.kind('sqlserver',dict(type='time',scale=7)))
        for v in (float('nan'),float('inf'),2**60+1):
            with self.assertRaisesRegex(Stop,'U_PRECISION'):
                engine._value(v,dict(write='float'),'postgresql')
        self.assertEqual(engine._value(datetime.time(4,1),dict(write='text'),'sqlite'),'04:01:00.000000')
        self.assertEqual(engine._value(Decimal('500.2580'),dict(write='text'),'sqlite'),'500.2580')

    def test_database_name_guards(self):
        for name in ('db;DROP','../test','x y','master','pg"test','x\0','sys','template1'):
            with self.assertRaises(Stop):
                provision.validate(name,'postgresql')
        for name in ('../db.sqlite','foo.db?mode=rw','CON.db','a/other.db','file'):
            with self.assertRaises(Stop):
                provision.validate(name,'sqlite')


class Engine2(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()  # Match paths.WORKSPACE even when Windows TEMP is an alias.
        self.data=self.root/'databases'
        self.data.mkdir()
        for p in (patch.object(files,'ROOT',self.root),patch.object(files,'DATA',self.data),
                  patch.object(plan,'evidence',return_value=evidence())):
            p.start()
            self.addCleanup(p.stop)
        self.cfg=live_desk.defaults()
        for side in ('src','dst'):
            self.cfg[side]=dict(db=side+'.sqlite',versionId=4,mode='file')
            sqlite3.connect(self.data/(side+'.sqlite')).close()
        self.ctrl=Controller(self.root/'jobs.db')
        self.run_sql('src',"""CREATE TABLE a(id INTEGER PRIMARY KEY, v TEXT);
                            INSERT INTO a VALUES (1,'first'),(2,'second');
                            CREATE TABLE b(id INTEGER PRIMARY KEY, v TEXT);
                            INSERT INTO b VALUES (3,'third');""")

    def run_sql(self,side,sql):
        with closing(sqlite3.connect(self.data/(side+'.sqlite'))) as db:
            db.executescript(sql)

    def fetch(self,sql):
        with closing(sqlite3.connect(self.data/'dst.sqlite')) as db:
            return db.execute(sql).fetchall()

    def inspect(self):
        return self.ctrl.call('universal-plan',dict(config=self.cfg,includeKeyless=True))

    def execute(self,info=None,**options):
        info=info or self.inspect()
        args=dict(config=self.cfg,action='universal',plan=info['plan'],ticket=info['ticket'],
                  selection=[t['id'] for t in info['tables'] if not t.get('blocked')],
                  paused=True,approveTarget='dst.sqlite',approveCreate=True,approveKeyless=True,
                  approveLocal=True,reviewed=True)
        args.update(options)
        run=self.ctrl.call('start',args)
        self.ctrl.thread.join(20)
        result=self.ctrl.status()['history'][0]
        self.assertEqual(run['id'],result['id'])
        return result

    def test_coverage_partial_vs_full(self):
        info=self.inspect()
        first=self.execute(info,selection=[info['tables'][0]['id']])
        self.assertEqual(first['status'],'partial')
        self.assertEqual(first['coverage']['rows'],3)
        self.assertEqual(first['coverage']['verifiedRows'],2)
        self.assertEqual(first['coverage']['excluded'],{'notSelected':1})
        second=self.execute()
        self.assertEqual(second['status'],'full')
        self.assertEqual(second['coverage']['verifiedColumns'],4)
        self.assertEqual(second['coverage']['matchedColumns'],0)
        self.assertEqual(second['coverage']['rules'],0)
        self.run_sql('dst',"INSERT INTO b VALUES(9,'extra')")
        self.assertEqual(self.execute()['status'],'partial')

    def test_keyless_preserves_multiset_and_refuses_drift(self):
        self.run_sql('src',"CREATE TABLE bag(s TEXT); INSERT INTO bag VALUES(NULL),('a'),('a'),('b');")
        with self.assertRaisesRegex(Stop,'U_APPROVAL'):
            self.execute(approveKeyless=False)
        self.assertEqual(self.execute()['status'],'full')
        self.assertEqual(self.execute()['inserted'],0)
        self.run_sql('dst',"UPDATE bag SET s='b' WHERE rowid=2")
        changed=self.execute(approveUpdates=True)
        self.assertEqual((changed['status'],changed['error']),('failed','U_KEYLESS'))
        self.assertEqual(self.fetch("SELECT count(*) FROM bag WHERE s='b'"),[(2,)])

    def stop_after_commit(self):
        store=self.ctrl.store
        def stop(record):
            store(record)
            if record.get('checkpointIds'):
                self.ctrl.cancel.set()
        with patch.object(self.ctrl,'store',side_effect=stop):
            record=self.execute(durable=True)
        self.assertEqual(record['status'],'stopped')
        self.assertEqual(len(record['checkpointIds']),1)
        self.assertEqual(self.fetch('SELECT count(*) FROM a'),[(2,)])
        self.assertEqual(self.fetch('SELECT count(*) FROM b'),[(0,)])
        self.ctrl=Controller(self.root/'jobs.db')
        return record

    def test_resume_across_restart_with_reverification(self):
        prior=self.stop_after_commit()
        info=self.inspect()
        self.assertEqual(info['recovery']['id'],prior['id'])
        with self.assertRaisesRegex(Stop,'U_CHANGED'):
            self.execute(info,durable=True,resumeFrom='wrong')
        job=self.execute(info,durable=True,resumeFrom=prior['id'])
        self.assertEqual((job['resumed'],job['inserted'],job['verified'],job['status']),(1,1,3,'full'))
        self.assertNotIn('recovery',self.inspect())

    def test_resume_cannot_trust_changed_rows(self):
        prior=self.stop_after_commit()
        self.run_sql('dst',"UPDATE a SET v='drift' WHERE id=1")
        record=self.execute(durable=True,resumeFrom=prior['id'])
        self.assertEqual(record['status'],'failed')
        self.assertEqual(record['error'],'U_VERIFY')
        self.assertEqual(self.fetch('SELECT count(*) FROM b'),[(0,)])

    def test_unapproved_structure_marks_partial(self):
        self.run_sql('src','CREATE INDEX ix ON a(v DESC);')
        self.assertEqual(self.execute()['status'],'partial')
        job=self.execute(approveRelations=True)
        self.assertEqual(job['status'],'full')
        self.assertEqual(job['coverage']['indexesApplied'],1)

    def test_fk_and_duplicate_secondary_index_definitions(self):
        self.run_sql('src',"""CREATE INDEX ix1 ON a(v DESC);CREATE INDEX ix2 ON a(v DESC);
                 CREATE TABLE children(id INTEGER PRIMARY KEY,parent INTEGER REFERENCES a(id) ON DELETE CASCADE);
                 INSERT INTO children VALUES(11,1);""")
        first=self.execute(approveRelations=True)
        self.assertEqual(first['status'],'full')
        self.assertEqual(len(self.fetch("PRAGMA index_list('a')")),2)
        self.assertEqual(self.fetch("PRAGMA foreign_key_list('children')")[0][6],'CASCADE')
        self.assertEqual(self.execute(approveRelations=True)['inserted'],0)
        self.assertEqual(len(self.fetch("PRAGMA index_list('a')")),2)

    def test_invalid_fk_fails_and_rolls_back(self):
        self.run_sql('src',"""CREATE TABLE child(id INTEGER PRIMARY KEY,parent INTEGER REFERENCES a(id));
                             INSERT INTO child VALUES(15,8);""")
        job=self.execute(approveRelations=True)
        self.assertEqual(job['status'],'failed')
        self.assertFalse(self.fetch("SELECT * FROM sqlite_schema"))

    def test_empty_database_server_test_create_and_no_overwrite(self):
        args=dict(side='dst',endpoint=dict(self.cfg['dst'],db=''))
        name='new.sqlite'
        with self.assertRaises(Stop):
            self.ctrl.call('server-test',dict(args,side='src'))
        token=self.ctrl.call('server-test',args)
        data=dict(args,ticket=token['ticket'],database=name,confirmName=name)
        self.assertTrue(self.ctrl.call('create-database',data)['created'])
        with self.assertRaisesRegex(Stop,'CREATE_RETEST'):
            self.ctrl.call('create-database',data)
        token=self.ctrl.call('server-test',args)
        with self.assertRaisesRegex(Stop,'CREATE_EXISTS'):
            self.ctrl.call('create-database',dict(data,ticket=token['ticket']))

    def test_expired_token_blocks_creation(self):
        args=dict(side='dst',endpoint=dict(self.cfg['dst'],db=''))
        token=self.ctrl.call('server-test',args)
        with patch('heterosync.desk.control.time.monotonic',return_value=10**14):
            with self.assertRaisesRegex(Stop,'CREATE_RETEST'):
                self.ctrl.call('create-database',dict(args,ticket=token['ticket'],database='d.db',confirmName='d.db'))
        self.assertFalse((self.data/'d.db').exists())

    def test_parallel_range_replay(self):
        self.cfg['workers']=3
        self.run_sql('src',"""WITH RECURSIVE seq(i) AS (VALUES(-10000) UNION ALL
                 SELECT i+1 FROM seq WHERE i<0) INSERT INTO b SELECT i,'value' FROM seq;""")
        result=self.execute()
        self.assertEqual((result['status'],result.get('peakWorkers'),result['verified']),('full',3,10004))
        self.assertEqual(self.execute()['inserted'],0)
