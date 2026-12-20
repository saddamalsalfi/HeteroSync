"""Offline tests for matching a failed staging run and strictly additive recovery."""
from pathlib import Path
from threading import Event
import tempfile
import unittest
from unittest.mock import Mock, patch

from heterosync import live_desk, schema_sync as sync, stage_review as review
from heterosync.desk.control import Controller
from heterosync.engine import Stop

GROUP='_hs_stage_0123456789abcdef_'
SPEC=('BASE TABLE','InnoDB')


def staged():
    return dict(plan='f'*64,emptyPlan='e'*64,mode='schema',state='staged',
                source='a',target='b',tables=[dict(id=i,pk=['id'],deps=[],issues=[]) for i in [1,2,3]],
                diff=dict(group=dict(prefix=GROUP,objects=[1,2])))


def prior():
    return dict(id='last',action='bootstrap',plan='e'*64,src='a',dst='b',total=3,
                adapter='schema',status='interrupted')


class StageReviewTests(unittest.TestCase):
    def test_only_one_exact_group_and_known_source_oids(self):
        current={GROUP+'2':SPEC,GROUP+'1':SPEC}
        self.assertEqual(review.classify(current,{1,2}),dict(prefix=GROUP,objects=[1,2]))
        for name in ['other',GROUP+'3',GROUP+'01',GROUP+'manifest',GROUP+'1 ',
                     '_hs_stage_1111111111111111_2']:
            self.assertIsNone(review.classify({**current,name:SPEC},{1,2}))
        for obj in [('VIEW',None),('BASE TABLE','MyISAM')]:
            self.assertIsNone(review.classify({GROUP+'1':obj},{1}))

    def test_active_owner_triggers_or_fk_block_recognition(self):
        cur=Mock()
        for row in [(0,0,0),(1,1,0),(1,0,1)]:
            cur.fetchone.return_value=row
            self.assertIsNone(review.inspect(cur,{GROUP+'1':SPEC},{1}))

    def test_legacy_approval_is_never_inferred_for_subset(self):
        self.assertEqual(review.previous_job([prior()],staged()),[1,2,3])
        for change in [dict(total=2),dict(plan='old'),dict(published=True),dict(adapter='cdc'),
                       dict(action='compare'),dict(status='done'),dict(stagePrefix='other')]:
            self.assertFalse(review.previous_job([dict(prior(),**change),prior()],staged()))

    def test_explicit_selection_is_preserved_on_retry(self):
        job=dict(prior(),total=2,approvedIds=[2,1],stagePrefix=GROUP,originalPlan='e'*64,
                 action='resume',plan='other',status='failed')
        self.assertEqual(review.previous_job([job],staged()),[1,2])
        self.assertFalse(review.previous_job([dict(job,approvedIds=[2,3])],staged()))

    def test_resume_has_separate_consent_and_fixed_scope(self):
        p=dict(staged(),selected=[1,2,3],knownStage=True)
        cmd=dict(action='resume',paused=True,approveTarget='b',approveResume=True,selection=[1,2,3])
        self.assertEqual(sync.authorize(p,cmd),[1,2,3])
        for change in [dict(action='bootstrap'),dict(approveResume=False),dict(paused=False),
                       dict(approveTarget='other'),dict(selection=[1,2])]:
            with self.assertRaises(Stop):
                sync.authorize(p,dict(cmd,**change))
        with self.assertRaises(Stop):
            sync.authorize(dict(p,knownStage=False),cmd)

    def test_preflight_guard_precedes_first_repair(self):
        p=staged()
        for t in p['tables']:
            t.update(name='source',schema='dbo',rows=3,columns=[])
        verify=[dict(matched=1,missing=2,extra=0,different=0),dict(matched=1,missing=0,extra=1,different=0)]
        dst=Mock()
        with patch.object(review,'verify_definition'),patch.object(sync,'verify',side_effect=verify), \
             self.assertRaisesRegex(Stop,'STAGE_CONFLICT'):
            review.recover(None,dst,Mock(),p['tables'],{1:'a',2:'b'},[1,2],10,Event(),Mock())
        dst.begin.assert_not_called()

    def test_stage_definition_mismatch_only_removes_own_temporary_probe(self):
        c=Mock()
        c.fetchone.side_effect=[('probe','CREATE TEMPORARY TABLE expected'),('original','CREATE TABLE other')]
        with patch.object(review,'create_sql',return_value='CREATE TEMPORARY TABLE probe'), \
             self.assertRaisesRegex(Stop,'STAGE_DEFINITION'):
            review.verify_definition(c,{},'original')
        last=c.execute.call_args.args[0]
        self.assertTrue(last.startswith('DROP TEMPORARY TABLE '))
        self.assertNotIn('original',last)

    def test_original_never_enters_new_table_cleanup(self):
        c=Mock()
        with self.assertRaisesRegex(Stop,'FAIL'):
            with sync.staging(c) as (new,fks):
                new.append('fresh')
                fks.append(('retained','fk_test'))
                c.fetchall.return_value=[]
                raise Stop('FAIL')
        drops=[call.args[0] for call in c.execute.call_args_list if call.args[0].startswith('DROP TABLE')]
        self.assertEqual(drops,['DROP TABLE '+sync.my('fresh')])

    def test_inspection_binds_to_local_history_not_client_claim(self):
        cfg=live_desk.defaults()
        cfg['src']['db']='a'
        cfg['dst']['db']='b'
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        ctrl=Controller(root/'test.sqlite')
        with patch.object(live_desk,'inspect_pair',side_effect=lambda *args:staged()):
            p=ctrl.inspect(cfg,{})
            self.assertFalse(p['knownStage'])
            ctrl.store(prior())
            p=ctrl.inspect(cfg,{})
        self.assertTrue(p['knownStage'])
        self.assertEqual(p['selected'],[1,2,3])
        cmd=dict(action='resume',plan=p['plan'],ticket=p['ticket'],approveResume=True,
                 approveTarget='b',selection=[1,2,3],paused=True)
        with patch.object(live_desk,'execute_schema') as run:
            ctrl.start(cmd,cfg,{})
            ctrl.thread.join(4)
            self.assertEqual(run.call_args.args[4],'resume')
        self.assertEqual(ctrl.status()['history'][0]['originalPlan'],'e'*64)
        with self.assertRaisesRegex(Stop,'INSPECT'):
            ctrl.start(cmd,cfg,{})
