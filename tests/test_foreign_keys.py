"""Offline tests: FK grouping, bounded dispatch, retained DDL and metadata checks."""
from threading import Barrier,Event,Lock
from unittest import TestCase
from unittest.mock import Mock,patch

from heterosync import foreign_keys as fk, stage_review
from heterosync.engine import Stop
from heterosync.schema_parallel import Cancelled
from heterosync.schema_plan import constraints,my


def key(i,parent=1):
    return dict(id=i,parent=parent,local=['child'+str(i)],remote=['id'],
                delete='RESTRICT',update='RESTRICT')


def table(i,keys=(),rows=500):
    return dict(id=i,schema='dbo',name='Table'+str(i),columns=[dict(size=4)],
                fks=list(keys),rows=rows,pk=['id'])


def meta(i,child='c',parent='p'):
    return ('fk_hs_'+str(i),child,parent,'RESTRICT','RESTRICT',1,'child'+str(i),'id',1)


class ForeignKeyPlanning(TestCase):
    def test_single_alter_and_exact_pending_selection(self):
        t=table(2,[key(i) for i in range(1,20)])
        names={1:'p',2:'c'}
        sql,=constraints(t,names)
        self.assertEqual(sql.count('ALTER TABLE'),1)
        self.assertEqual(sql.count('ADD CONSTRAINT'),19)
        self.assertNotIn('foreign_key_checks',sql)
        batch,=fk.schedule([table(1),t],set(range(1,8)))
        sql,=constraints(t,names,batch.keys)
        self.assertEqual(sql.count('ADD CONSTRAINT'),12)
        self.assertNotIn(my('fk_hs_7'),sql)
        self.assertIn(my('fk_hs_8'),sql)
        self.assertEqual(list(constraints(t,names,[])),[])

    def test_composite_quoted_names_and_action_validation(self):
        k=dict(key(1),local=['a'+chr(96),'b'],remote=['x','y'],delete='SET NULL',update='CASCADE')
        sql,=constraints(table(2,[k]),{1:'from',2:'to'})
        self.assertIn(my('a'+chr(96)),sql)
        self.assertIn('ON DELETE SET NULL ON UPDATE CASCADE',sql)
        with self.assertRaisesRegex(Stop,'SCHEMA_FK'):
            list(constraints(table(2,[dict(k,delete='invalid')]),{1:'p',2:'c'}))

    def test_priority_and_footprints_for_shared_parents_cycles_and_self(self):
        a=table(1,[key(10,2)])
        b=table(2,[key(11,1)])
        big=table(3,[key(12,1)],50000)
        other=table(4,[key(13,4)])
        tasks=fk.schedule([a,b,big,other],set())
        self.assertEqual(tasks[0].table['id'],3)
        self.assertTrue(tasks[0].touches.isdisjoint(tasks[-1].touches))
        self.assertTrue(tasks[0].touches.intersection(tasks[2].touches))
        self.assertEqual(len(fk.schedule([a,b,big,other],{10,11})),2)

    def test_no_conflicting_overlap_and_bounded_parallelism(self):
        tasks=fk.schedule([table(1),table(2,[key(1)]),table(3,[key(2)]),
                           table(4,[key(3,4)])],set())
        barrier,lock=Barrier(2),Lock()
        held=set()
        seen=[]
        def run(b):
            with lock:
                self.assertTrue(held.isdisjoint(b.touches))
                held.update(b.touches)
                seen.append(b.table['id'])
                wait=len(seen)<=2
            if wait:
                barrier.wait(4)
            with lock:
                held.difference_update(b.touches)
            return 0
        fk.dispatch(tasks,2,Event(),run,Mock())
        self.assertEqual(set(seen[:2]),{2,4})
        self.assertEqual(seen[2],3)
        self.assertEqual(held,set())

    def test_cancellation_drains_started_work_but_does_not_submit_more(self):
        stop=Event()
        barrier=Barrier(2)
        finished=[]
        tasks=fk.schedule([table(i,[key(i,i)]) for i in range(1,5)],set())
        def run(b):
            barrier.wait(4)
            stop.set()
            finished.append(b.table['id'])
            return 0
        with self.assertRaises(Cancelled):
            fk.dispatch(tasks,2,stop,run,Mock())
        self.assertEqual(sorted(finished),[1,2])

    def test_failure_stops_new_dispatch(self):
        tasks=fk.schedule([table(i,[key(i,i)]) for i in range(1,4)],set())
        run=Mock(side_effect=Stop('SCHEMA_FK'))
        with self.assertRaisesRegex(Stop,'SCHEMA_FK'):
            fk.dispatch(tasks,1,Event(),run,Mock())
        run.assert_called_once()

    def test_no_wrong_database_or_disabled_checks(self):
        batch,=fk.schedule([table(1),table(2,[key(9)])],set())
        for identity in [('other','db',1,1,2),('s','other',1,1,2),('s','db',1,0,2),
                         ('s','db',None,1,2),('s','db',4,1,2)]:
            c=Mock()
            c.fetchone.return_value=identity
            with self.assertRaisesRegex(Stop,'SCHEMA_SESSION'):
                fk.execute_batch(c,('s','db',1),batch,{1:'p',2:'c'},Event())
            self.assertFalse(any('ALTER TABLE' in call.args[0] for call in c.execute.call_args_list))

    def test_only_explicit_lock_errors_retry(self):
        batch,=fk.schedule([table(1),table(2,[key(9)])],set())
        with patch.object(fk,'identity',return_value=(('s','db',1),2)):
            for code,count in [(1213,3),(1205,3),(2006,1),(2013,1),(2055,1),(1452,1)]:
                c,stop=Mock(),Mock()
                stop.is_set.return_value=False
                c.execute.side_effect=RuntimeError(code)
                with self.assertRaises(Stop if code!=1452 else RuntimeError) as raised:
                    fk.execute_batch(c,('s','db',1),batch,{1:'p',2:'c'},stop)
                self.assertEqual(c.execute.call_count,count)
                if code!=1452:
                    self.assertEqual(str(raised.exception),'FK_LOCK' if count==3 else 'FK_CONNECTION')


class InstalledKeyTests(TestCase):
    def test_external_or_changed_or_unknown_key_blocks_resume(self):
        c=Mock()
        tables=[table(1),table(2,[key(10)])]
        names={1:'p',2:'c'}
        c.fetchall.return_value=[meta(10)]
        self.assertEqual(fk.inventory(c,tables,names),[10])
        for row in [meta(11),meta(10,'wrong'),meta(10,parent='other'),
                    (*meta(10)[:-1],0),(*meta(10)[:3],'CASCADE',*meta(10)[4:])]:
            c.fetchall.return_value=[row]
            self.assertIsNone(fk.inventory(c,tables,names))

    def test_composite_order_and_missing_component_rejected(self):
        c=Mock()
        tables=[table(1),table(2,[dict(key(10),local=['child10','extra'],remote=['id','z'])])]
        names={1:'p',2:'c'}
        first=meta(10)
        second=(*first[:5],2,'extra','z',1)
        for rows,expected in [([first,second],[10]),([second,first],None),([first],None)]:
            c.fetchall.return_value=rows
            self.assertEqual(fk.inventory(c,tables,names),expected)
        sql=fk.orphan_sql(tables[1],tables[1]['fks'][0],names)
        self.assertEqual(sql.count(' IS NOT NULL'),2)
        self.assertIn('NOT EXISTS',sql)

    def test_canonical_definition_strips_only_verified_supporting_ddl(self):
        t=table(2,[key(10)])
        ddl='CREATE TABLE '+my('c')+' (\n  '+my('child10')+' int'
        end='\n) ENGINE=InnoDB'
        index='  KEY '+my('fk_hs_10')+' ('+my('child10')+')'
        clause=('  CONSTRAINT '+my('fk_hs_10')+' FOREIGN KEY ('+my('child10')+
                ') REFERENCES '+my('p')+' ('+my('id')+')')
        full=ddl+',\n'+index+',\n'+clause+end
        self.assertEqual(fk.without_keys(full,t,{1:'p'},[10]),ddl+end)
        rogue=full.replace(index,index.replace('child10','wrong'))
        self.assertNotEqual(fk.without_keys(rogue,t,{1:'p'},[10]),ddl+end)
        with self.assertRaisesRegex(Stop,'STAGE_DEFINITION'):
            fk.without_keys(full.replace('REFERENCES','BAD'),t,{1:'p'},[10])

    def test_partial_legacy_history_requires_explicit_binding(self):
        group=dict(prefix='group',objects=[1,2],installed=[10])
        plan=dict(source='s',target='d',tables=[table(1),table(2,[key(10)])],
                  emptyPlan='abc',diff=dict(group=group))
        job=dict(src='s',dst='d',action='resume',adapter='schema',status='interrupted',
                 stagePrefix='group',originalPlan='abc',total=2,approvedIds=[1,2])
        self.assertEqual(stage_review.previous_job([job],plan),[1,2])
        for k in ('stagePrefix','approvedIds'):
            self.assertFalse(stage_review.previous_job([{a:v for a,v in job.items() if a!=k}],plan))
        group['objects']=[1]
        self.assertFalse(stage_review.previous_job([job],plan))

    def test_no_inserts_on_constrained_stage_drift(self):
        c=Mock()
        dst=Mock()
        with patch.object(stage_review,'verify_definition'),patch('heterosync.schema_sync.verify',
             return_value=dict(extra=0,different=0,matched=4,missing=1)),self.assertRaisesRegex(Stop,'STAGE_CONFLICT'):
            stage_review.recover(None,dst,c,[table(1,[key(1,1)])],{1:'c'},{1},128,Event(),Mock(),installed=[1])
        dst.begin.assert_not_called()

    def test_existing_orphan_blocks_ddl(self):
        c=Mock()
        c.fetchone.return_value=(1,)
        factory=Mock()
        with patch.object(fk,'identity',return_value=(('s','db',1),1)),self.assertRaisesRegex(Stop,'SCHEMA_FK'):
            fk.install(c,[table(1),table(2,[key(1),key(2)])],{1:'p',2:'c'},[1],4,factory,Event(),Mock())
        factory.assert_not_called()

    def test_failed_legacy_run_after_part_of_a_child_table(self):
        from heterosync import schema_sync as sync
        prefix='_hs_stage_0123456789abcdef_'
        p,c=prefix+'1',prefix+'2'
        tables={1:table(1),2:table(2,[key(i) for i in range(1,20)])}
        current={name:('BASE TABLE','InnoDB') for name in (p,c)}
        cur=Mock()
        def preview(fks):
            cur.fetchone.side_effect=[(1,0,len(fks)),(p,'ddl1'),(c,'ddl2')]
            cur.fetchall.return_value=fks
            with patch.object(sync,'inventory',return_value=current):
                return sync.target_state(cur,tables,'origin')
        keys=[meta(i,c,p) for i in range(1,4)]
        state,selection,diff=preview(keys)
        self.assertEqual(state,'staged')
        self.assertFalse(selection)
        self.assertEqual(diff['group']['installed'],[1,2,3])
        job=dict(src='s',dst='d',action='bootstrap',adapter='schema',status='failed',
                 stagePrefix=prefix,originalPlan='ok',total=2,approvedIds=[1,2])
        plan=dict(source='s',target='d',diff=diff,tables=list(tables.values()),emptyPlan='ok')
        self.assertEqual(stage_review.previous_job([job],plan),[1,2])
        batch,=fk.schedule(list(tables.values()),set(diff['group']['installed']))
        self.assertEqual([k['id'] for k in batch.keys],list(range(4,20)))
        state,_,blocked=preview(keys+[meta(4,c,'external')])
        self.assertEqual(state,'unmanaged')
        self.assertTrue(blocked['stageNames'])
        self.assertNotIn('group',blocked)

    def test_existing_keys_rechecked_even_when_no_ddl_remains(self):
        cur=Mock()
        cur.fetchone.return_value=None
        factory=Mock()
        state={}
        with patch.object(fk,'identity',return_value=(('s','db',1),1)), \
             patch.object(fk,'inventory',return_value=[1]):
            fk.install(cur,[table(1),table(2,[key(1)])],{1:'p',2:'c'},[1],4,factory,Event(),state.update)
        self.assertEqual((state['fkDone'],state['fkReused'],state['fkBatches']),(1,1,0))
        self.assertIn('NOT EXISTS',cur.execute.call_args.args[0])
        factory.assert_not_called()
