"""Regression, boundary and driver-contract tests. Neither database server is required."""
import math
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from decimal import Decimal
from unittest.mock import patch
from heterosync import cdc, live
from heterosync.engine import (Stop, Event, Commit, Window, ZERO, mark, money, canonical, apply,
                           reduce_changes, retry, transient, reconcile, normalized)
from heterosync.lab import parent, child, bulk, snapshot, count, pos, exact
from heterosync.local import setup, writer, pump, drain, connect

P='hs_parent'
C='hs_child'
def raw(n):
    return n.to_bytes(10,'big')

class FakeCDC:
    """Emulates the two SQL Server TVFs, not their database implementation."""
    def __init__(self, rows=(), high=3, mins=(1,1,1,1)):
        self.rows=rows
        self.high=high
        self.mins=iter(mins)
        self.queries=[]

    def execute(self,sql,*params):
        self.queries.append((sql,params))
        if 'get_max_lsn' in sql:
            self.answer=raw(self.high),raw(int.from_bytes(params[0],'big')+1)
        elif 'get_min_lsn' in sql:
            self.answer=(raw(next(self.mins)),)
        else:
            table=C if C in sql else P
            return [(raw(n),raw(seq),op,*data) for n,seq,op,t,data in self.rows if t==table]
        return self

    def fetchone(self):
        return self.answer

class Boundaries(unittest.TestCase):
    def test_two_feeds_not_split(self):
        cur=FakeCDC([(1,1,2,P,parent()),(2,1,2,P,parent(2)),(2,2,2,C,child(1,2))])
        w=cdc.read(cur,ZERO,'fp',2)
        self.assertEqual(w.end,mark(1))
        self.assertEqual(len(w.commits),1)
        calls=[(q,args) for q,args in cur.queries if 'all update old' in q]
        self.assertEqual(len(calls),2)
        self.assertTrue(all(args==(raw(1),raw(3)) for _,args in calls))

    def test_idle_fence(self):
        self.assertEqual(cdc.read(FakeCDC(high=4),mark(4),'fp').commits,())

    def test_advance_past_unrelated_changes(self):
        w=cdc.read(FakeCDC(high=4),mark(1),'fp')
        self.assertEqual((w.end,w.commits),(mark(4),()))

    def test_retention_moves_mid_read(self):
        with self.assertRaisesRegex(Stop,'RETENTION'):
            cdc.read(FakeCDC(mins=(1,1,1,2)),ZERO,'fp')

    def test_unavailable(self):
        with self.assertRaisesRegex(Stop,'CDC_UNAVAILABLE'):
            cdc.read(FakeCDC(mins=(0,1)),ZERO,'fp')

    def test_rollback_lsn(self):
        with self.assertRaisesRegex(Stop,'SOURCE_REWIND'):
            cdc.read(FakeCDC(high=3),mark(4),'fp')

    def test_key_change(self):
        with self.assertRaisesRegex(Stop,'INCOMPLETE_IMAGE'):
            cdc.assemble(ZERO,mark(1),'x',[(mark(1),1,3,P,parent()),(mark(1),1,4,P,parent(2))],2)

    def test_broken_chain(self):
        with self.assertRaisesRegex(Stop,'HISTORY'):
            reduce_changes([Event(P,1,None,parent()),Event(P,2,parent(1,'other'),None)])

    def test_duplicate_image(self):
        with self.assertRaisesRegex(Stop,'DUPLICATE_IMAGE'):
            cdc.assemble(ZERO,mark(1),'x',[(mark(1),1,2,P,parent())]*2,5)

    def test_insufficient_buffer(self):
        with self.assertRaisesRegex(Stop,'OVERSIZE'):
            cdc.assemble(ZERO,mark(1),'x',[(mark(1),1,2,P,parent()),(mark(1),2,2,C,child())],1)

    def test_malformed_mark(self):
        for n in (-1,2**80,False):
            with self.assertRaises(Stop):
                mark(n)

    def test_unsupported_values(self):
        for n in (float('inf'),.1,'-Infinity',None,'NaN','1.00009','1e18'):
            with self.assertRaises(Stop):
                money(n)
        for stamp in ('0001-01-01 01:00:00.0000000','2026-02-29 00:00:00.0000000','2026-02-01'):
            with self.assertRaises(Stop):
                canonical(P,parent(stamp=stamp))
        for index in (2**63,-2**63-1,True,1.0):
            with self.assertRaises(Stop):
                canonical(P,parent(index))
        with self.assertRaises(Stop):
            canonical(P,parent(1,'\ud800'))

    def test_mysql_decimal_and_time(self):
        import datetime
        self.assertEqual(normalized((1,'اسم 1',Decimal('1.0'),datetime.datetime(2026,1,2,3,4,5,123456),7)),
                         canonical(P,parent()))

    def test_ordered_diff(self):
        self.assertEqual(reconcile([(1,2),(3,7)],[(2,9),(3,0),(4,0)]),
                         dict(matched=0,missing=1,extra=2,different=1))

    def test_repeatable_error_limit(self):
        hits=[]
        def fail():
            hits.append(1)
            raise ConnectionError()
        with self.assertRaises(ConnectionError):
            retry(fail,3,base=0)
        self.assertEqual(len(hits),3)
        self.assertFalse(transient(Stop('KEY_CONFLICT')))
        self.assertTrue(transient(Exception('08S01')))
        self.assertFalse(transient(Exception(1062)))

    def test_driver_settings(self):
        env={'HS_'+s+'_'+k:'test' for s in ['SRC','DST'] for k in ['USER','HOST','DB','PASSWORD','CA']}
        with patch.dict(os.environ,env,clear=True):
            self.assertIn('Encrypt=yes;TrustServerCertificate=no;',live.odbc_string())
            options=live.mysql_options()
            self.assertTrue(options['ssl_verify_cert'] and options['ssl_verify_identity'])
            self.assertFalse(options['local_infile'])
            os.environ['HS_SRC_HOST']='x;Encrypt=no'
            with self.assertRaises(Stop):
                live.odbc_string()

class Rollback(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.a,self.b=setup(self.tmp.name)

    def test_wrong_source(self):
        other,_=setup(self.a.parent/'other')
        bulk(other,1)
        with self.assertRaisesRegex(Stop,'REPLAN'):
            pump(other,self.b)
        self.assertEqual(pos(self.b), ZERO)

    def test_hole_with_valid_retention_floor(self):
        bulk(self.a,4,1)
        with closing(connect(self.a)) as db:
            db.execute('DELETE FROM journal WHERE tx=3')
        with self.assertRaisesRegex(Stop,'JOURNAL_GAP'):
            drain(self.a,self.b,2)
        # The next observed commit is 4. Its missing predecessor invalidates this whole window.
        self.assertEqual((pos(self.b),count(self.b)),(ZERO,0))

    def test_unknown_commit_ids(self):
        bulk(self.a,3)
        w=snapshot(self.a,self.b)
        with closing(connect(self.b)) as c:
            with self.assertRaisesRegex(Stop,'STALE'):
                apply(c,Window(mark(1),mark(2),w.contract,()))
            with self.assertRaisesRegex(Stop,'ORDER'):
                apply(c,Window(ZERO,mark(2),w.contract,w.commits*2))
        self.assertEqual(pos(self.b),ZERO)

    def test_query_limit(self):
        bulk(self.a,4,2)
        with self.assertRaisesRegex(Stop,'OVERSIZE'):
            pump(self.a,self.b,1)
        self.assertEqual(pos(self.b),ZERO)
        self.assertEqual(drain(self.a,self.b,3)['batches'],2)
        exact(self.a,self.b,4)

    def test_source_rollback(self):
        with self.assertRaises(ValueError):
            with writer(self.a) as db:
                db.execute('INSERT INTO hs_parent VALUES(?,?,?,?)',parent())
                raise ValueError()
        self.assertEqual(pump(self.a,self.b),{})

    def test_reread_detects_target_mutation(self):
        bulk(self.a,1)
        w=snapshot(self.a,self.b)
        with closing(connect(self.b)) as c:
            c.execute("CREATE TRIGGER corrupt AFTER INSERT ON hs_parent BEGIN UPDATE hs_parent SET tick=5; END")
            with self.assertRaisesRegex(Stop,'READBACK'):
                apply(c,w)
        self.assertEqual(count(self.b),0)
        self.assertEqual(pos(self.b),ZERO)

    def test_changed_target_stops(self):
        with closing(connect(self.b)) as c:
            c.execute('ALTER TABLE hs_child ADD COLUMN x TEXT')
        with self.assertRaisesRegex(Stop,'REPLAN'):
            pump(self.a,self.b)

    def test_net_zero(self):
        with writer(self.a) as c:
            c.execute('INSERT INTO hs_parent VALUES(?,?,?,?)',parent())
            c.execute('DELETE FROM hs_parent')
        self.assertEqual(pump(self.a,self.b)['changed_keys'],0)
        self.assertEqual(pos(self.b),mark(1))

    def test_key_move_fk(self):
        with writer(self.a) as c:
            c.execute('INSERT INTO hs_parent VALUES(?,?,?,?)',parent())
            c.execute('INSERT INTO hs_child VALUES(?,?,?,?,?)',child())
        with writer(self.a) as c:
            c.execute('INSERT INTO hs_parent VALUES(?,?,?,?)',parent(2))
            c.execute('UPDATE hs_child SET parent_id=2')
            c.execute('DELETE FROM hs_parent WHERE id=1')
        drain(self.a,self.b)
        exact(self.a,self.b,2)

    def test_precommit_error(self):
        bulk(self.a,3)
        def abort(stage,c):
            if stage=='before_commit':
                raise TimeoutError()
        with self.assertRaises(TimeoutError):
            pump(self.a,self.b,hook=abort)
        self.assertEqual((count(self.b),pos(self.b)),(0,ZERO))

    def test_mysql_parameter_path_emulated(self):
        # Exercise parameter conversion and locking SQL. No MySQL server involved.
        bulk(self.a,3)
        w=snapshot(self.a,self.b)
        class Cursor:
            def __init__(self,c):
                self.c=c
            def execute(self,sql,args=()):
                self.c.execute(sql.replace('START TRANSACTION','BEGIN IMMEDIATE')
                    .replace(' FOR UPDATE','').replace('%s','?'),args)
                self.rowcount=self.c.rowcount
            def fetchone(self):
                return self.c.fetchone()
            def close(self):
                self.c.close()
        with closing(connect(self.b)) as c:
            class Target:
                def cursor(self):
                    return Cursor(c.cursor())
                def commit(self):
                    c.commit()
                def rollback(self):
                    c.rollback()
            apply(Target(),w,mysql=True)
        exact(self.a,self.b,3)

if __name__=='__main__':
    unittest.main()
