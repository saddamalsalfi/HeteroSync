"""No live endpoints: test the scheduler, boundaries and failure semantics."""
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from heterosync import live_desk
from heterosync.engine import Stop
from heterosync.schema_parallel import Cancelled, Part, dispatch, divide, schedule, validate_pair
from heterosync.schema_plan import digest, ms, my
from heterosync.schema_sync import merge_rows, transfer_part


def sample(oid=1,rows=100000,typ='bigint'):
    return dict(id=oid,rows=rows,columns=[dict(name='id',type=typ)],pk=['id'],
                name='table]',schema='dbo',target='sample')


class RangeTests(TestCase):
    def test_negative_and_sparse_extremes_including_out_of_range(self):
        src=Mock()
        src.execute.return_value.fetchone.return_value=(-2**63,2**63-1)
        parts=divide(src,sample(),4)
        self.assertEqual(len(parts),4)
        self.assertIsNone(parts[0].low)
        self.assertIsNone(parts[-1].high)
        for left,right in zip(parts,parts[1:]):
            self.assertEqual(left.high,right.low)
        for n in [-2**63,-1,0,1,2**63-1]:
            self.assertEqual(sum((p.low is None or p.low<=n) and
                                 (p.high is None or p.high>n) for p in parts),1)
        self.assertIn('FROM [dbo].[table]]]',src.execute.call_args.args[0])
        self.assertIn('[id]>=0',parts[2].predicate(ms))
        self.assertIn(my('id')+'<0',parts[1].predicate(my))

    def test_no_table_split_for_other_keys_or_small_tables(self):
        src=Mock()
        for table in [sample(rows=24999),sample(typ='varchar'),dict(sample(),pk=[]),
                      dict(sample(),pk=['id','name'])]:
            self.assertEqual(divide(src,table,8),[Part(table)])
        self.assertEqual(divide(src,sample(),1),[Part(sample())])
        src.execute.assert_not_called()

    def test_empty_single_or_short_span(self):
        src=Mock()
        for bounds,count in [((None,None),1),((1,1),1),((-1,1),3)]:
            src.execute.return_value.fetchone.return_value=bounds
            parts=divide(src,sample(),8)
            self.assertEqual(len(parts),count)
            if count==1:
                self.assertEqual(parts[0].predicate(ms),'')

    def test_largest_first_without_changing_manifest_order(self):
        tables=[sample(1,1),sample(2,900)]
        parts=schedule(None,tables,2,Event())
        self.assertEqual([p.table['id'] for p in parts],[2,1])
        self.assertEqual(tables[0]['id'],1)

    def test_pool_limits_and_legacy_profile(self):
        cfg=live_desk.defaults()
        self.assertGreater(cfg['workers'],1)
        for bad in (False,0,-1,9,'2',1.5):
            with self.assertRaisesRegex(Stop,'RANGE'):
                live_desk.profile(dict(cfg,workers=bad))
        cfg.pop('workers')
        self.assertEqual(live_desk.profile(cfg)['workers'],1)
        self.assertEqual(live_desk.upgrade_config(cfg,live_desk.catalog.read())['workers'],
                         live_desk.defaults()['workers'])

    def test_pair_check_rejects_another_target_before_any_writes(self):
        src,dst=Mock(),Mock()
        src.cursor.return_value.fetchone.return_value=('a','db',1)
        dst.cursor.return_value.fetchone.return_value=('uuid','scratch')
        origin=digest([digest(['a','db',1]),'uuid','scratch'])
        validate_pair(src,dst,origin)
        dst.cursor.return_value.fetchone.return_value=('uuid','other')
        with self.assertRaisesRegex(Stop,'REPLAN'):
            validate_pair(src,dst,origin)

    def test_full_ordered_row_comparison_includes_values_and_tails(self):
        a=[('a',0),(True,1),(None,3),(b'x',4),('tail',7)]
        b=[('',-1),('a',0),(1,1),('',3),(b'y',4),(1,5)]
        self.assertEqual(merge_rows(iter(a),iter(b),1),dict(matched=2,missing=1,extra=2,different=2))

    def test_counts_tables_only_when_every_part_completed(self):
        t=sample()
        seen=[]
        dispatch([Part(t,None,0),Part(t,0,None)],1,None,Event(),
                 lambda **kw:seen.append(kw),{1:'copy'},512,lambda part:{},None)
        self.assertEqual([(v['partsDone'],v['completed']) for v in seen if 'partsDone' in v],
                         [(0,0),(1,0),(2,1)])
        self.assertEqual(seen[-1],{'activeWorkers':0})

    def test_stopped_before_dispatch_and_failure_before_commit(self):
        stop=Event()
        stop.set()
        task=Mock()
        with self.assertRaises(Cancelled):
            dispatch([Part(sample())],1,None,stop,Mock(),{1:'copy'},512,task,None)
        task.assert_not_called()
        dst=Mock()
        with patch('heterosync.schema_sync.load'),self.assertRaises(Cancelled):
            transfer_part(Mock(),dst,Part(sample()),'private',500,stop,Mock())
        dst.rollback.assert_called_once()
        dst.commit.assert_not_called()

    def test_no_shared_connection_fallback(self):
        with self.assertRaisesRegex(Stop,'SCHEMA_SESSION'):
            dispatch([Part(sample()),Part(sample(2))],2,None,Event(),Mock(),{},128,Mock(),None)
