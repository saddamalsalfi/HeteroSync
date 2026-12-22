"""Offline invariants for semantic planning, authorization and atomic transfers."""
from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from threading import Event
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from heterosync import live_desk as live, universal as engine, universal_plan as plan
from heterosync.universal_sql import Endpoint
from heterosync.engine import Stop
from heterosync.desk import files
from heterosync.desk.control import Controller


def evidence():
    return dict(snapshot=dict(version='test',sha256='a'), source=4, dest=4,
                domains={}, index=defaultdict(list))


class TransferTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()  # Match paths.WORKSPACE even when Windows TEMP is an alias.
        data = self.root/'databases'
        data.mkdir()
        for p in (patch.object(files,'ROOT',self.root), patch.object(files,'DATA',data),
                  patch.object(plan,'evidence',return_value=evidence())):
            p.start()
            self.addCleanup(p.stop)
        self.cfg = dict(live.defaults(), cap=2)
        for side in ['src','dst']:
            name = side+'.sqlite'
            self.cfg[side] = dict(versionId=4, db=name, mode='file')
            sqlite3.connect(data/name).close()
        self.cfg = live.profile(self.cfg)
        self.ctrl = Controller(self.root/'desk.db')
        self.sql('src', """CREATE TABLE items(id INTEGER PRIMARY KEY,label TEXT);
                 INSERT INTO items VALUES(1,'نص'),(2,NULL),(3,'é');""")

    def sql(self, side, statement):
        with closing(sqlite3.connect(files.path(self.cfg[side]['db']))) as db, db:
            db.executescript(statement)

    def rows(self, query='SELECT * FROM items ORDER BY id', side='dst'):
        with closing(sqlite3.connect(files.path(self.cfg[side]['db']))) as db:
            return db.execute(query).fetchall()

    def preview(self):
        return self.ctrl.call('universal-plan', {'config':self.cfg})

    def request(self, info):
        return dict(config=self.cfg, secrets={}, action='universal', plan=info['plan'], ticket=info['ticket'],
                    selection=[x['id'] for x in info['tables'] if not x.get('blocked')], paused=True,
                    approveTarget='dst.sqlite', reviewed=True, approveCreate=True, approveLocal=True)

    def run_transfer(self, info=None, **changes):
        data = dict(self.request(info or self.preview()), **changes)
        start = self.ctrl.call('start', data)
        self.ctrl.thread.join(10)
        record = self.ctrl.status()['history'][0]
        self.assertEqual(record['id'],start['id'])
        self.assertFalse(self.ctrl.thread.is_alive())
        return record

    def test_explicit_choice_and_replay(self):
        info = self.preview()
        self.assertTrue(info['tables'][0]['ddl'])
        self.assertFalse(self.rows('SELECT name FROM sqlite_schema'))
        for key, invalid in [('paused',False),('approveTarget','x'),('approveCreate',False),
                             ('approveLocal',False),('reviewed',False),('selection',[]),
                             ('selection',['not-a-table-id']),('action','once'),('ticket','other')]:
            with self.subTest(key=key):
                with self.assertRaises(Stop):
                    self.ctrl.call('start',dict(self.request(info),**{key:invalid}))
        record=self.run_transfer(info)
        self.assertTrue(record['published'])
        self.assertEqual((record['inserted'],record['verified'],record['batches']),(3,3,2))
        self.assertEqual(self.rows(),self.rows(side='src'))
        with self.assertRaisesRegex(Stop,'INSPECT'):
            self.ctrl.call('start',self.request(info))
        again=self.run_transfer()
        self.assertEqual((again['inserted'],again['updatedRows'],again['unchanged']),(0,0,3))

    def test_update_opt_in_no_deletion(self):
        self.sql('dst',"""CREATE TABLE items(id INTEGER PRIMARY KEY,label TEXT);
                          INSERT INTO items VALUES(3,'conflict'),(9,'keep');""")
        result=self.run_transfer()
        self.assertEqual(result['error'],'U_CONFLICT')
        self.assertFalse(result['published'])
        self.assertEqual(self.rows(),[(3,'conflict'),(9,'keep')])
        result=self.run_transfer(approveUpdates=True)
        self.assertEqual(result['updatedRows'],1)
        self.assertEqual(self.rows(),self.rows(side='src')+[(9,'keep')])

    def test_ddl_rollback_when_later_table_fails(self):
        self.sql('src',"CREATE TABLE z(id INTEGER PRIMARY KEY,n TEXT);INSERT INTO z VALUES(1,NULL);")
        self.sql('dst',"CREATE TABLE z(id INTEGER PRIMARY KEY,n TEXT NOT NULL)")
        record=self.run_transfer()
        self.assertEqual(record['error'],'U_VALUE')
        self.assertEqual(self.rows("SELECT name FROM sqlite_schema WHERE type='table'"),[('z',)])

    def test_stop_after_first_batch_rolls_back(self):
        info=self.preview()
        selection=plan.authorize(info,self.request(info))
        cancel=Event()
        def update(**kw):
            if 'snapshot' in kw:
                cancel.set()
        engine.execute(self.cfg,{},info['plan'],selection,cancel,update)
        self.assertTrue(cancel.is_set())
        self.assertFalse(self.rows('SELECT name FROM sqlite_schema'))

    def test_stale_schema_or_catalog_stops_before_writes(self):
        info=self.preview()
        self.sql('src','ALTER TABLE items ADD COLUMN extra INTEGER')
        self.assertEqual(self.run_transfer(info)['error'],'U_STALE')
        info=self.preview()
        plan.evidence.return_value['snapshot']['sha256']='new'
        self.assertEqual(self.run_transfer(info)['error'],'U_STALE')
        self.assertFalse(self.rows('SELECT name FROM sqlite_schema'))

    def test_target_trigger_and_keyless_table_blocked(self):
        self.sql('src','CREATE TABLE unkeyed(id INTEGER)')
        self.sql('dst',"""CREATE TABLE items(id INTEGER PRIMARY KEY,label TEXT);
                      CREATE TRIGGER t AFTER UPDATE ON items BEGIN SELECT 1; END;""")
        self.assertEqual({t.get('blocked') for t in self.preview()['tables']},{'U_UNSAFE','U_KEY'})

    def test_composite_key_and_quoted_identifiers(self):
        self.sql('src',"""CREATE TABLE "weird%""table"("key""a" INTEGER,b INTEGER,txt TEXT,PRIMARY KEY("key""a",b));
                      INSERT INTO "weird%""table" VALUES(2,3,'value');""")
        result=self.run_transfer()
        self.assertTrue(result['published'])
        self.assertEqual(self.rows('SELECT * FROM "weird%""table"'),[(2,3,'value')])

    def test_collation_collision_aborts(self):
        self.sql('src',"CREATE TABLE x(k TEXT PRIMARY KEY); INSERT INTO x VALUES('ABC')")
        self.sql('dst',"CREATE TABLE x(k TEXT COLLATE NOCASE PRIMARY KEY); INSERT INTO x VALUES('abc')")
        result=self.run_transfer(approveUpdates=True)
        self.assertEqual(result['error'],'U_COLLISION')
        self.assertEqual(self.rows('SELECT * FROM x'),[('abc',)])

    def test_disallow_implicit_multi_pair(self):
        with self.assertRaisesRegex(Stop,'SCHEMA_SINGLE'):
            engine.inspect(dict(self.cfg,links=[{}]),{})

    def test_verify_mismatch_undo(self):
        original = engine._lookup
        def broken(*args):
            rows = original(*args)
            return {} if rows else rows
        with patch.object(engine,'_lookup',side_effect=broken):
            self.assertEqual(self.run_transfer()['error'],'U_VERIFY')
        self.assertFalse(self.rows('SELECT name FROM sqlite_schema'))


class SemanticTests(unittest.TestCase):
    def test_reference_mandatory(self):
        with patch.object(plan.store,'current',return_value=(None,{})):
            with self.assertRaisesRegex(Stop,'U_REFERENCE'):
                plan.evidence(live.defaults())

    def test_all_twenty_directed_native_plans(self):
        def ep(name):
            return Endpoint(None,name,'owner','version',(name,),chr(96) if name=='mysql'
                            else '[' if name=='sqlserver' else '"')
        for a in plan.NATIVE:
            for b in plan.NATIVE:
                if a==b:
                    continue
                with self.subTest(direction=(a,b)):
                    columns=[dict(name='id',type='integer',key=1,nullable=False,precision=None,scale=None,generated=False),
                             dict(name='value',type='varchar',key=0,nullable=True,precision=None,scale=None,generated=False)]
                    src, dst = ep(a), ep(b)
                    target,statement = plan.new_table(src,dst,dict(name='data',columns=columns),evidence())
                    self.assertIn('PRIMARY KEY',statement)
                    for c,t in zip(columns,target['columns']):
                        self.assertEqual(plan.match_column(src,dst,c,t,evidence())['rules'],[])

    def test_directional_rule_and_runtime_domain(self):
        ref=evidence()
        ref['dest']=3
        ref['domains'][3,'smallint']=(-8,7)
        ref['index']['integer','smallint']=[{'id':9,'risk':'range-check'}]
        a=Endpoint(None,'sqlite','main','3',())
        b=Endpoint(None,'postgresql','public','16',())
        src=dict(name='i',type='integer',key=1,generated=False,nullable=False,precision=None,scale=None)
        dst=dict(src,type='smallint')
        contract=plan.match_column(a,b,src,dst,ref)
        self.assertEqual(contract['rules'],[9])
        self.assertEqual(engine._value(7,contract,b.driver),7)
        with self.assertRaisesRegex(Stop,'U_VALUE'):
            engine._value(8,contract,b.driver)
        self.assertFalse(plan.match_column(b,a,dst,src,ref)['rules'])
        ref['index']['integer','smallint'][0]['risk']='lossy'
        with self.assertRaisesRegex(Stop,'U_RISK'):
            plan.match_column(a,b,src,dst,ref)

    def test_no_decimal_rounding_text_truncation_or_oracle_empty_string(self):
        col=dict(write='decimal',scale=2,precision=5,bounds=None)
        self.assertEqual(engine._value(Decimal('999.9900'),col,'mysql'),Decimal('999.99'))
        for value in [Decimal('0.005'),Decimal('1000'),0.2]:
            with self.assertRaisesRegex(Stop,'U_VALUE'):
                engine._value(value,col,'mysql')
        for s in ('','x\0y'):
            with self.assertRaisesRegex(Stop,'U_VALUE'):
                engine._value(s,dict(write='text'),'oracle')

    def test_odbc_needs_prepared_destination(self):
        with self.assertRaisesRegex(Stop,'U_PREPARE'):
            plan.new_table(None,Endpoint(None,'odbc','','',()),{},evidence())

    def test_bind_syntax_and_quoting(self):
        for d,q,bind in [('oracle','"',':3'),('postgresql','"','%s'),('mysql',chr(96),'%s'),
                         ('sqlserver','[','?'),('odbc','"','?')]:
            ep=Endpoint(None,d,'','',(),q)
            self.assertEqual(ep.bind(2),bind)
            close=']' if q=='[' else q
            self.assertEqual(ep.quote('a'+close+'b'),q+'a'+close*2+'b'+close)
