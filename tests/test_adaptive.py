"""Offline coverage for the bounded SQL grammar, scheduler and live counters."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from heterosync import adaptive, computed, live_desk, schema_sync, window_projection as window
from heterosync.engine import Stop
from heterosync.desk.control import Controller
from heterosync.schema_parallel import Cancelled, Part, divide, schedule

VIEW = """CREATE VIEW dbo.EntryLines AS SELECT dbo.Batches.season, dbo.Batches.posted,
 dbo.Moves.seq, dbo.Moves.account, dbo.Moves.plusVal, dbo.Moves.minusVal
 FROM dbo.Batches LEFT OUTER JOIN dbo.Moves ON dbo.Batches.batchId=dbo.Moves.parentId"""
OUTPUT = ['season','posted','seq','account','plusVal','minusVal']
FUNCTION = """CREATE FUNCTION dbo.SideA(
 -- The parameter order is part of the contract.
 @seq int, @account int, @batch int) RETURNS money AS BEGIN
 DECLARE @result money; DECLARE @a money; DECLARE @b money;
 SELECT @a=SUM(plusVal), @b=SUM(minusVal) FROM dbo.EntryLines
 WHERE account=@account AND seq<=@seq AND season=(
 SELECT season FROM dbo.Batches WHERE batchId=@batch) AND posted=1;
 SET @result=@a-@b; IF @result<0 SET @result=0; RETURN @result; END"""
CALL = '([dbo].[SideA]([seq],[account],[parentId]))'


def model():
    def table(oid,name,pk,**cols):
        return dict(id=oid,name=name,schema='dbo',pk=[pk],issues=[],indexes=[],rows=9000,
                    columns=[dict(name=k,type=v,computed=k=='balance') for k,v in cols.items()])
    t = table(1,'Moves','seq',seq='int',account='int',parentId='int',
              plusVal='money',minusVal='money',balance='money')
    h = table(2,'Batches','batchId',batchId='int',season='int',posted='bit')
    computed.analyze({1:t,2:h},[(1,6,'balance',False)],
                     [(1,6,3,'FN','dbo','SideA'),(3,0,1,'U','dbo','Moves')],'snapshot')
    return t,h


def recognize(t,h,fn=FUNCTION,view=VIEW,call=CALL,outputs=OUTPUT):
    f,v,base,head = [('dbo',x) for x in ('SideA','EntryLines','Moves','Batches')]
    return window.recognize(t,t['columns'][-1],call,{base:t,head:h},
                            {f:('FN',fn),v:('V',view)},{f:{head,v},v:{base,head}},{v:outputs})


def candidate():
    t,h = model()
    spec,pair = recognize(t,h)
    t['evaluation'].update(window=spec,balances={'balance':pair})
    return t


class ProjectionTests(TestCase):
    def test_closed_shape_and_order(self):
        t = candidate()
        sql = window.statement(t,[2,9])
        self.assertEqual(sql.count('SUM(CASE'),2)
        self.assertIn('PARTITION BY d.[account],h.[season]',sql)
        self.assertIn('LEFT JOIN [dbo].[Batches]',sql)
        self.assertIn('h.[posted]=1',sql)
        self.assertIn('IS NOT NULL',sql)
        self.assertLess(sql.index('ROWS UNBOUNDED PRECEDING'),sql.index(' WHERE '))
        self.assertIn('d.[balance]',sql)
        full = window.statement(t,ordered=True)
        self.assertNotIn('d.[balance]',full)
        self.assertTrue(full.endswith('ORDER BY d.[seq]'))
        self.assertNotIn('COALESCE',full)
        self.assertNotIn('CREATE ',full)

    def test_no_rewrite_for_semantic_changes(self):
        t,h = model()
        for fn in (None,FUNCTION+' SELECT 1',FUNCTION.replace('<=','<'),
                   FUNCTION.replace('posted=1','posted=0'),FUNCTION.replace('SUM','MAX'),
                   FUNCTION.replace('RETURNS money','RETURNS int'),
                   FUNCTION.replace('@a-@b','@a+@b'),FUNCTION.replace('@result<0','@result>0'),
                   FUNCTION.replace('seq<=@seq','seq<=@account')):
            with self.subTest(fn=fn),self.assertRaises(window.Unsupported):
                recognize(t,h,fn=fn)
        for kw in [dict(view=VIEW+' WHERE 1=0'),dict(outputs=OUTPUT[::-1]),
                   dict(view=VIEW.replace('parentId','account')),
                   dict(call=CALL.replace('[seq]','[account]')),dict(call=CALL+'; EXEC misc')]:
            with self.assertRaises(window.Unsupported):
                recognize(t,h,**kw)
        with self.assertRaises(window.Unsupported):
            recognize(t,dict(h,pk=[]))
        t['columns'][3]['type']='float'
        with self.assertRaises(window.Unsupported):
            recognize(t,h)

    def test_probe_requires_all_keys_and_matches_nulls_exactly(self):
        for rows,ok in [([(4,None,None),(7,1,1)],True), ([(4,None,0),(7,1,1)],False),
                        ([(4,None,None)],False), ([(4,0,0),(4,0,0)],False),
                        ([(4,0,0),(8,1,1)],False), ([],False)]:
            t = candidate()
            src = Mock()
            src.cursor.return_value.execute.side_effect = [[(4,),(7,)],rows]
            computed.activate(src,[t],Event(),Mock())
            self.assertEqual(t.get('useWindow',False),ok)
            self.assertEqual(computed.functions(t),[] if ok else ['dbo.SideA'])
            src.cursor.return_value.close.assert_called_once()

    def test_stop_before_probe(self):
        stop = Event()
        stop.set()
        src = Mock()
        with self.assertRaises(Cancelled):
            computed.activate(src,[candidate()],stop,Mock())
        src.cursor.assert_not_called()

    def test_never_split_a_window_and_fresh_verification_uses_native(self):
        t = dict(candidate(),useWindow=True,target='moves')
        self.assertEqual(divide(None,t,8),[Part(t)])
        with self.assertRaisesRegex(Stop,'SCHEMA_PARITY'):
            list(schema_sync.source_rows(None,t,32,Event(),Part(t,4,9)))
        with patch.object(schema_sync,'verify',return_value=dict(extra=0,missing=0,different=0,matched=2)) as verify:
            schema_sync.parity(None,None,[t],{1:'moves'},32,Event(),Mock(),True)
            self.assertFalse(verify.call_args.args[2]['useWindow'])
        self.assertTrue(t['useWindow'])

    def test_parallel_native_readback_can_split_again(self):
        t = dict(candidate(),useWindow=True,target='moves')
        src = Mock()
        src.execute.return_value.fetchone.return_value=(1,9000)
        with patch.object(schema_sync,'dispatch') as dispatch:
            schema_sync.parity(src,None,[t],{1:'moves'},32,Event(),Mock(),True,
                               pool=([Part(t)],4,None))
        parts=dispatch.call_args.args[0]
        self.assertGreater(len(parts),1)
        self.assertTrue(all(not p.table['useWindow'] for p in parts))
        self.assertIsNone(parts[0].low)
        self.assertIsNone(parts[-1].high)
        self.assertTrue(t['useWindow'])

    def test_profile(self):
        cfg = live_desk.defaults()
        self.assertEqual(live_desk.profile(cfg)['projectionMode'],'adaptive')
        self.assertEqual(live_desk.profile(dict(cfg,projectionMode='native'))['projectionMode'],'native')
        with self.assertRaisesRegex(Stop,'INPUT'):
            live_desk.profile(dict(cfg,projectionMode='unsafe'))


class SchedulingTests(TestCase):
    def test_cost_and_feedback_preserve_every_part(self):
        costly,light = model()
        costly['rows'],light['rows'] = 1700,8000
        src = Mock()
        src.execute.return_value.fetchone.return_value=(1,1700)
        self.assertEqual(schedule(src,[light,costly],2,Event())[0].table['id'],1)
        tasks = [Part(costly,None,9),Part(costly,9,None),Part(light)]
        q = adaptive.WorkQueue(tasks)
        q.observe(Part(light),1)
        first = q.take()
        q.observe(first,.05)
        self.assertEqual([first,q.take(),q.take()],[tasks[0],tasks[2],tasks[1]])
        self.assertFalse(q)

    def test_stall_recovery_and_phase_reset(self):
        rate = adaptive.PhaseRate(0)
        for n in range(1,201):
            rate.add(n/10,1)
        self.assertAlmostEqual(rate.metrics(20,500)['recentRate'],10,delta=.2)
        self.assertAlmostEqual(rate.metrics(20,500)['etaSeconds'],30,delta=1)
        self.assertIsNone(rate.metrics(20,200)['etaSeconds'])
        self.assertEqual(rate.metrics(36,500)['recentRate'],0)
        self.assertIsNone(rate.metrics(36,500)['etaSeconds'])
        rate.add(37,30)
        self.assertEqual(rate.metrics(37,500)['recentRate'],2)
        self.assertIsNone(adaptive.PhaseRate(38).metrics(38,500)['recentRate'])

    def test_cached_hints_are_optional_and_scoped(self):
        t = candidate()
        src = Mock()
        src.cursor.return_value.execute.return_value = [
            ('dbo','SideA',4,40000,208),('other','SideA',1,999999,105)]
        old = t['evaluation']['weight']
        computed.cost_hints(src,{1:t})
        self.assertEqual(t['evaluation']['costs'],[dict(name='dbo.SideA',cpuUs=10000,reads=52)])
        self.assertGreater(t['evaluation']['weight'],old)
        src.cursor.return_value.execute.side_effect=PermissionError()
        fresh = candidate()
        computed.cost_hints(src,{1:fresh})
        self.assertNotIn('costs',fresh['evaluation'])

    def test_poll_does_not_retain_an_old_burst(self):
        rate = adaptive.PhaseRate(0)
        rate.add(1,15000)
        rate.add(11,15)
        self.assertEqual(rate.metrics(17,18000)['recentRate'],1)
        self.assertIsNone(rate.metrics(17,18000)['etaSeconds'])

    def test_resume_telemetry_resets_and_drops_transient_fields(self):
        with TemporaryDirectory() as temp:
            ctrl = Controller(Path(temp)/'console.sqlite')
            job = dict(id='job',plan='hash',action='resume',estimatedRows=120,status='running')
            ctrl.active = job
            def run(cfg,secrets,plan,selection,action,stop,update):
                update(phase='recover',reusedRows=20,checkTable='sample',checkEstimate=50)
                update(checkRows=7)
                self.assertEqual(ctrl.rate.count,7)
                update(phase='repair',repairTotal=5)
                update(snapshot=5)
                update(phase='copy',workingTables=['example'],candidateFunctions=['fn'],
                       observedFunctions=['fn'],windowColumns=['balance'])
                self.assertEqual(ctrl.rate_total,95)
                self.assertEqual(ctrl.rate.count,0)
                update(snapshot=95)
                update(phase='compare',scanned=0)
                update(scanned=120)
                update(verified=120)
                self.assertEqual(ctrl.rate.count,120)
                self.assertIn('sampleSeconds',ctrl.status()['active'])
            with patch.object(live_desk,'execute_schema',run):
                ctrl.work(job,{}, {},[1])
            saved=ctrl.status()['history'][0]
            self.assertEqual(saved['status'],'done')
            for key in ('windowColumns','candidateFunctions','observedFunctions','workingTables','checkTable'):
                self.assertNotIn(key,saved)
            self.assertIsNone(ctrl.rate)

    def test_observation_limited_to_job_and_approved_functions(self):
        src = Mock()
        src.cursor.return_value.execute.return_value=[('dbo','SideA'),('other','unrelated')]
        observer = adaptive.WorkerObserver(src)
        self.assertEqual(observer.sample([0,12],['dbo.SideA']),['dbo.SideA'])
        self.assertEqual(src.cursor.return_value.execute.call_args.args[1:],(12,))
        self.assertEqual(observer.sample([],['dbo.SideA']),[])
        src.cursor.return_value.execute.side_effect=PermissionError()
        self.assertEqual(adaptive.WorkerObserver(src).sample([12],['dbo.SideA']),[])
