"""Offline regressions for schema review, approval and verified publication."""
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from heterosync import live_desk as live, schema_plan as plan, schema_sync as sync
from heterosync.desk.control import Controller
from heterosync.engine import Stop


def column(typ='int',name='id',**changes):
    data=dict(name=name,type=typ,size=4,precision=10,scale=0,nullable=False)
    return dict(data,**changes)


def raw(oid=1,name='Items',cols=None):
    return dict(id=oid,name=name,schema='dbo',rows=3,issues=[],columns=cols or [column()],
                indexes=[dict(primary=True,unique=True,id=1,columns=[['id',False]])],pk=['id'],fks=[])


def compile_tables(*tables):
    return plan.compile_plan({'tables':tables},{'reference':{},'rules':[]})['tables']


def stub():
    return dict(mode='schema',plan='f'*64,state='empty',selected=[],position=None,
                tables=[dict(id=1,deps=[],issues=[],pk=['id']),dict(id=2,deps=[1],issues=[],pk=[])])


class SchemaPlanTests(unittest.TestCase):
    def test_identifier_quoting_and_no_raw_type_interpolation(self):
        self.assertEqual(plan.ms('a]b'),'[a]]b]')
        self.assertEqual(plan.my('a'+chr(96)+'b'),chr(96)+'a'+chr(96)*2+'b'+chr(96))
        good,bad=compile_tables(raw(),raw(2,'Other',[column('custom')]))
        self.assertIn('PRIMARY KEY',plan.create_sql(good,'ok'))
        self.assertIn('type',bad['issues'])
        with self.assertRaisesRegex(Stop,'BLOCKED'):
            plan.order([good,bad],[2])

    def test_collisions_reserved_names_and_oversize(self):
        rows=compile_tables(raw(),raw(2,'items'),raw(3,plan.MARKER),raw(4,'X'*65))
        self.assertEqual([x['issues'] for x in rows],[['collision'],['collision'],['name'],['name']])

    def test_representations_and_precision(self):
        for typ,expected in [('tinyint','TINYINT UNSIGNED'),('money','DECIMAL(19,4)'),
                            ('datetime2','VARCHAR(40)'),('timestamp','BINARY(8)'),('image','LONGBLOB')]:
            self.assertEqual(plan.mapping(column(typ)),expected)
        self.assertEqual(plan.mapping(column('nvarchar',size=60)),'VARCHAR(30)')
        self.assertEqual(plan.mapping(column('varbinary',size=-1)),'LONGBLOB')
        self.assertIsNone(plan.mapping(column('decimal',precision=38,scale=31)))
        self.assertIn('126',plan.projection(column('datetimeoffset')))

    def test_estimates_not_bound_but_types_are(self):
        a=compile_tables(raw())[0]
        b=compile_tables(dict(raw(),rows=20))[0]
        c=compile_tables(raw(cols=[column('bigint')]))[0]
        self.assertEqual(a['contract'],b['contract'])
        self.assertNotEqual(a['contract'],c['contract'])

    def test_dependency_selection_and_cycles(self):
        tables=stub()['tables']
        for invalid in [[],[True],[2,2],[3],['1'],None]:
            with self.assertRaisesRegex(Stop,'SELECTION'):
                plan.order(tables,invalid)
        with self.assertRaisesRegex(Stop,'DEPENDENCY'):
            plan.order(tables,[2])
        self.assertEqual(plan.order(tables,[2,1]),tables)
        tables[0]['deps']=[2]
        self.assertEqual(plan.order(tables,[2,1]),tables)

    def test_foreign_key_second_pass(self):
        t=raw()
        t['fks']=[dict(id=7,parent=2,local=['a','b'],remote=['c','d'],delete='RESTRICT',update='CASCADE')]
        sql,=plan.constraints(t,{1:'left',2:'right'})
        self.assertIn('ON DELETE RESTRICT ON UPDATE CASCADE',sql)
        self.assertIn(plan.names_sql(['c','d']),sql)

    def test_reference_is_evidence_not_sql(self):
        rule=dict(id=9,src_name='int',dst_name='INT',strategy='not executable')
        data=plan.compile_plan(dict(tables=[raw()]),dict(reference={},rules=[rule]))
        t=data['tables'][0]
        self.assertEqual(t['columns'][0]['rules'],[9])
        self.assertNotIn(rule['strategy'],plan.create_sql(t,'ok'))

    def test_multiset_key_and_null_semantics(self):
        blocks=[(1,[(1,'a'),(2,None),(3,'x')]),(-1,[(1,'a'),(2,''),(4,'x')])]
        self.assertEqual(sync.differences(blocks,[0]),dict(matched=1,missing=1,extra=1,different=1))
        blocks=[(1,[(1,),(1,),(0,)]),(-1,[(True,),(False,)])]
        self.assertEqual(sync.differences(blocks,[]),dict(matched=2,missing=1,extra=0,different=0))
        self.assertEqual(len({sync.row_digest([x]) for x in ('',b'',None,0,Decimal('0.00'))}),5)

    def test_unmanaged_empty_and_trigger_states(self):
        c=Mock()
        for names,state in [([], 'empty'),([('existing','BASE TABLE','InnoDB')],'unmanaged'),
                            ([(plan.MARKER,'BASE TABLE','InnoDB')],'drift')]:
            c.fetchall.return_value=names
            c.fetchone.return_value=(1,)
            self.assertEqual(sync.target_state(c,{},'a')[0],state)

    def test_stage_cleanup_only_owns_recorded_objects(self):
        c=Mock()
        with self.assertRaises(RuntimeError):
            with sync.staging(c) as (owned,fks):
                owned.extend(['s1','s2'])
                fks.append(('s2','key7'))
                raise RuntimeError()
        commands=[call.args[0] for call in c.execute.call_args_list]
        self.assertIn('DROP FOREIGN KEY',commands[0])
        self.assertEqual(commands[1],'DROP TABLE '+plan.names_sql(['s1','s2']))

    def test_empty_destination_bypasses_legacy_driver(self):
        cfg=live.defaults()
        src,dst=Mock(),Mock()
        dst.cursor.return_value.fetchone.return_value=(0,0)
        src.cursor.return_value.execute.return_value.fetchone.return_value=('16.0',)
        @contextmanager
        def opened(*args):
            yield src,dst,'8.0.43'
        with patch.object(live,'servers',opened),patch.object(sync,'preview',return_value=stub()), \
             patch.object(live,'cdc_pair') as cdc:
            self.assertEqual(live.inspect_pair(cfg,{})['mode'],'schema')
            cdc.assert_not_called()
            with self.assertRaisesRegex(Stop,'TARGET_SCHEMA'),live.connected(cfg,{}):
                self.fail()

    def test_dedicated_pair_preserves_cdc(self):
        cfg=live.defaults()
        src,dst=Mock(),Mock()
        dst.cursor.return_value.fetchone.return_value=(3,3)
        src.execute.return_value.fetchone.return_value=(3,)
        @contextmanager
        def opened(*args):
            yield src,dst,'8.0.43'
        with patch.object(live,'servers',opened),patch.object(live,'cdc_pair',return_value='cdc'), \
             live.connected(cfg,{},inspecting=True) as got:
            self.assertEqual(got,'cdc')


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.cfg=live.defaults()
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.ctrl=Controller(root/'test.sqlite')
        self.p=stub()
        with patch.object(live,'inspect_pair',return_value=self.p):
            ticket=self.ctrl.inspect(self.cfg,{})
        self.command=dict(action='bootstrap',config=self.cfg,selection=[2,1],paused=True,
                          plan=ticket['plan'],ticket=ticket['ticket'],approveTarget=self.cfg['dst']['db'])

    def test_no_implicit_approval(self):
        for invalid,reason in [({'selection':[2]},'DEPENDENCY'),({'paused':False},'FREEZE'),
                               ({'approveTarget':'other'},'APPROVAL'),({'action':'follow'},'STATE'),
                               ({'plan':'0'*64},'INSPECT'),({'selection':[]},'SELECTION')]:
            with self.assertRaisesRegex(Stop,reason):
                self.ctrl.call('start',dict(self.command,**invalid))
        self.assertFalse(self.ctrl.status()['history'])

    def test_sends_only_approved_selection_and_ticket_expires(self):
        with patch.object(live,'execute_schema') as execute:
            self.ctrl.call('start',self.command)
            self.ctrl.thread.join(4)
            self.assertEqual(execute.call_args.args[3],[1,2])
            self.assertEqual(self.ctrl.status()['history'][0]['adapter'],'schema')
            with self.assertRaisesRegex(Stop,'INSPECT'):
                self.ctrl.call('start',self.command)

    def test_managed_refresh_is_fixed_and_requires_key(self):
        p=dict(self.p,state='managed',selected=[1,2],target=self.cfg['dst']['db'])
        with self.assertRaisesRegex(Stop,'SELECTION'):
            sync.authorize(p,dict(self.command,action='once',selection=[1]))
        p['tables'][0]['pk']=[]
        with self.assertRaisesRegex(Stop,'NO_KEY'):
            sync.authorize(p,dict(self.command,action='once'))
        self.assertEqual(sync.authorize(p,dict(self.command,action='compare',approveTarget=None)),[1,2])

    def test_multi_pair_cannot_mix_schema_jobs(self):
        cfg=dict(self.cfg,links=[dict(src='a',dst='b',epoch='c')])
        with patch.object(live,'inspect_pair',return_value=self.p),self.assertRaisesRegex(Stop,'SCHEMA_SINGLE'):
            self.ctrl.inspect(cfg,{})
