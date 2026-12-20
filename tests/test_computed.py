"""Regression coverage for projection-aware schema jobs. No network drivers required."""
from contextlib import closing
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from heterosync import computed, live_desk, schema_sync as sync, stage_review
from heterosync.engine import Stop
from heterosync.schema_parallel import Cancelled, Part, divide


def table():
    return dict(id=11,schema='school',name='Charges',rows=6000,pk=['k'],issues=[],
                columns=[dict(name='k',type='int',computed=False),
                         dict(name='total',type='int',computed=True)])


def digest(t,rows):
    with closing(computed.Evidence(t,Event())) as e:
        e.add(rows)
        return e.finish()


class ComputedTests(TestCase):
    def test_cycles_persisted_and_unresolved_dependencies(self):
        tables={11:table(),12:dict(table(),id=12)}
        computed.analyze(tables,[(11,2,'total',False),(12,3,'stored',True)],
                         [(11,2,13,'FN','a','first'),(13,0,14,'V','b','second'),
                          (14,0,13,'FN','a','first'),(14,0,12,'U','c','prices'),
                          (14,0,None,None,None,None)],'snapshot')
        self.assertEqual(tables[11]['evaluation']['modules'],['a.first','b.second'])
        self.assertEqual(tables[11]['evaluation']['references'],['c.prices'])
        self.assertTrue(tables[11]['evaluation']['unknown'])
        self.assertTrue(tables[11]['snapshotCheck'])
        self.assertFalse(tables[12]['snapshotCheck'])

    def test_ordinary_columns_bypass_extra_catalog_queries(self):
        src=Mock()
        computed.annotate(src,{11:dict(table(),columns=table()['columns'][:1])},'snapshot')
        src.cursor.assert_not_called()

    def test_fresh_mode_and_bad_inputs(self):
        cfg=live_desk.defaults()
        self.assertEqual(cfg['computedMode'],'snapshot')
        self.assertEqual(live_desk.profile(dict(cfg,computedMode='fresh'))['computedMode'],'fresh')
        with self.assertRaisesRegex(Stop,'INPUT'):
            live_desk.profile(dict(cfg,computedMode='none'))
        t=table()
        computed.analyze({11:t},[(11,2,'total',False)],[],'fresh')
        self.assertFalse(t['snapshotCheck'])

    def test_expensive_ranges_use_smaller_threshold(self):
        t=table()
        src=Mock()
        src.execute.return_value.fetchone.return_value=(1,6000)
        self.assertEqual(len(divide(src,t,4)),1)
        computed.analyze({11:t},[(11,2,'total',False)],[],'snapshot')
        self.assertEqual(len(divide(src,t,4)),4)
        self.assertEqual(len(divide(src,dict(t,pk=[]),4)),1)

    def test_empty_stage_bypasses_source_even_if_estimate_is_wrong(self):
        c=Mock()
        c.fetchone.return_value=None
        t=dict(table(),rows=0)
        with patch.object(stage_review,'verify_definition') as shape,patch.object(sync,'verify') as verify:
            empty,n=stage_review.recover(None,None,c,[t],{11:'empty'},{11},512,Event(),Mock())
            shape.assert_called_once()
            verify.assert_not_called()
            self.assertEqual((empty,n),({11},0))
            self.assertIn('LIMIT 1',c.execute.call_args.args[0])

    def test_nonempty_stage_must_still_be_verified(self):
        c=Mock()
        c.fetchone.return_value=(1,)
        with patch.object(stage_review,'verify_definition'),patch.object(sync,'verify',
             return_value=dict(matched=0,extra=1,missing=0,different=0)),self.assertRaisesRegex(Stop,'STAGE_CONFLICT'):
            stage_review.recover(None,None,c,[table()],{11:'existing'},{11},512,Event(),Mock())

    def test_early_small_fetch_respects_lower_user_cap(self):
        t=table()
        computed.analyze({11:t},[(11,2,'total',False)],[],'snapshot')
        for cap,expected in [(512,[8,64]),(2,[2,2])]:
            src=Mock()
            cur=src.cursor.return_value
            cur.fetchmany.side_effect=[[(1,4)],[]]
            self.assertEqual(list(sync.source_rows(src,t,cap,Event())),[[(1,4)]])
            self.assertEqual([call.args[0] for call in cur.fetchmany.call_args_list],expected)

    def test_unordered_duplicates_null_and_row_boundaries(self):
        t=dict(table(),pk=[])
        rows=[(1,None),(2,'a'),(2,'a')]
        self.assertEqual(digest(t,rows),digest(t,list(reversed(rows))))
        self.assertNotEqual(digest(t,rows),digest(t,rows[:2]))
        self.assertNotEqual(digest(t,[(1,'')]),digest(t,[(1,None)]))
        self.assertNotEqual(digest(t,[('ab','c')]),digest(t,[('a','bc')]))

    def test_ordered_evidence_and_range_binding(self):
        t=table()
        a=digest(t,[(1,3),(2,4)])
        b=digest(t,[(2,4),(1,3)])
        self.assertNotEqual(a,b)
        parts=[Part(t,None,9),Part(t,9,None)]
        bound=computed.attach(parts,{(11,None,9):a,(11,9,None):b})
        self.assertEqual([x.expected for x in bound],[a,b])
        whole=computed.attach(parts,{(11,None,None):a})
        self.assertEqual(whole,[Part(t,expected=a)])
        with self.assertRaisesRegex(Stop,'SCHEMA_PARITY'):
            computed.attach(parts,{(11,8,99):b})

    def test_snapshot_evidence_not_used_for_comparison(self):
        t=table()
        with self.assertRaisesRegex(Stop,'SCHEMA_PARITY'):
            sync.parity(None,None,[t],{11:'a'},3,Event(),Mock(),False,evidence={(11,None,None):digest(t,[])})

    def test_cancellation_and_resource_cleanup(self):
        stop=Event()
        with closing(computed.Evidence(dict(table(),pk=[]),stop)) as ev:
            stop.set()
            with self.assertRaises(Cancelled):
                ev.add([(1,2)])
