"""No servers or optional drivers required for cursor-lifetime tests."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from heterosync import live_desk, schema_sync as sync, streams
from heterosync.desk.control import Controller, error_code
from heterosync.engine import Stop
from heterosync.schema_parallel import Cancelled, Part


def table():
    return dict(id=3,name='ledger',schema='dbo',pk=['seq'],
                columns=[dict(name='payload',type='varchar'),dict(name='seq',type='bigint')])


class PagedReadTests(TestCase):
    def setUp(self):
        self.t=table()
        self.db=self.enterContext(closing(sqlite3.connect(':memory:')))
        self.db.execute('CREATE TABLE ledger(payload TEXT,seq INTEGER PRIMARY KEY)')
        self.rows=[(None,-2**63),('a',-13),('b',0),('c',17),('d',2**63-1)]
        self.db.executemany('INSERT INTO ledger VALUES(?,?)',self.rows)

    def pages(self,part,cap=2):
        return list(sync.target_pages(self.db,self.t,'ledger','seq',part,cap,Event()))

    def test_sparse_extremes_and_half_open_ranges(self):
        for cap in (1,2,5,20):
            self.assertEqual(self.pages(Part(self.t),cap),self.rows)
        self.assertEqual(self.pages(Part(self.t,-13,18),1),self.rows[1:4])
        self.assertEqual(self.pages(Part(self.t,18,500)),[])
        self.assertEqual(self.pages(Part(self.t,0)),self.rows[2:])
        self.assertEqual(self.pages(Part(self.t,None,0)),self.rows[:2])

    def test_unmatched_tail_and_empty_source(self):
        src=Mock()
        src.cursor.return_value.fetchmany.side_effect=[[('other',-13),('b',0)],[('new',1)],[]]
        self.assertEqual(sync.verify(src,self.db,self.t,'ledger',2,Event()),
                         dict(matched=1,missing=1,extra=3,different=1))
        src.cursor.return_value.fetchmany.side_effect=[[]]
        self.assertEqual(sync.verify(src,self.db,self.t,'ledger',1,Event())['extra'],5)

    def test_stall_occurs_with_no_live_target_reader(self):
        dst,src=Mock(),Mock()
        live=[]
        def cursor():
            r=Mock()
            actual=self.db.cursor()
            live.append(r)
            r.execute.side_effect=actual.execute
            r.fetchall.side_effect=actual.fetchall
            def close():
                live.remove(r)
                actual.close()
            r.close.side_effect=close
            return r
        dst.cursor.side_effect=cursor
        src.cursor.return_value.fetchmany.side_effect=[[x] for x in self.rows]+[[]]
        result=sync.verify(src,dst,self.t,'ledger',2,Event(),on_read=lambda n:self.assertFalse(live))
        self.assertEqual(result['matched'],5)
        self.assertEqual(dst.cursor.call_count,3)
        self.assertFalse(live)

    def test_non_advancing_page_aborts(self):
        dst=Mock()
        dst.cursor.return_value.fetchall.return_value=[('a',3)]
        with self.assertRaisesRegex(Stop,'SCHEMA_PARITY'):
            list(sync.target_pages(dst,self.t,'ledger','seq',Part(self.t),1,Event()))

    def test_cancel_before_query_and_at_page_boundary(self):
        dst,stop=Mock(),Event()
        dst.cursor.return_value.fetchall.return_value=[('a',1)]
        it=sync.target_pages(dst,self.t,'ledger','seq',Part(self.t),1,stop)
        self.assertEqual(next(it),('a',1))
        stop.set()
        with self.assertRaises(Cancelled):
            next(it)
        with self.assertRaises(Cancelled):
            next(sync.target_pages(dst,self.t,'ledger','seq',Part(self.t),1,stop))
        dst.cursor.assert_called_once_with()

    def test_close_source_before_parent_even_with_live_traceback(self):
        src,dst=Mock(),Mock()
        src.cursor.return_value.fetchmany.return_value=[('a',1)]
        dst.cursor.return_value.execute.side_effect=RuntimeError(2013)
        try:
            sync.verify(src,dst,self.t,'ledger',1,Event())
            self.fail('failed page was accepted')
        except RuntimeError as exc:
            self.assertEqual(error_code(exc),'MYSQL_LOST')
            src.cursor.return_value.close.assert_called_once_with()
            dst.cursor.return_value.close.assert_called_once_with()

    def test_copy_failure_and_digest_failure_release_odbc(self):
        for snapshot in (True,False):
            src,writer=Mock(),Mock()
            src.cursor.return_value.fetchmany.return_value=[('a',1)]
            writer.executemany.side_effect=RuntimeError('write')
            try:
                sync.load(src,writer,dict(self.t,snapshotCheck=snapshot),'ledger',1,Event(),Mock())
            except RuntimeError:
                src.cursor.return_value.close.assert_called_once_with()
            else:
                self.fail('write error lost')
        src=Mock()
        src.cursor.return_value.fetchmany.return_value=[('a',1)]
        with patch.object(sync,'row_digest',side_effect=RuntimeError('digest')):
            try:
                sync.verify(src,None,dict(self.t,pk=[]),'ledger',1,Event())
            except RuntimeError:
                src.cursor.return_value.close.assert_called_once_with()
            else:
                self.fail('digest error lost')


class CleanupTests(TestCase):
    def test_dead_socket_does_not_drain_or_rollback(self):
        db=Mock(open=False)
        result=SimpleNamespace(connection=db,unbuffered_active=True)
        cur=Mock(connection=db,_result=result)
        db._result=result
        with self.assertRaisesRegex(RuntimeError,'2013'):
            with streams.reader(cur,mysql=db):
                raise RuntimeError(2013)
        streams.rollback(db)
        db.rollback.assert_not_called()
        cur.close.assert_not_called()
        self.assertFalse(result.unbuffered_active)
        self.assertIsNone(cur.connection)
        self.assertIsNone(result.connection)

    def test_secondary_close_failure_does_not_replace_cancel(self):
        db=Mock(open=True)
        result=SimpleNamespace(connection=db,unbuffered_active=True)
        db._result=result
        cur=Mock(connection=db,_result=result)
        def disconnected():
            db.open=False
            raise RuntimeError(2013)
        cur.close.side_effect=disconnected
        with self.assertRaises(Cancelled):
            with streams.reader(cur,mysql=db):
                raise Cancelled()
        self.assertFalse(result.unbuffered_active)
        self.assertIsNone(cur.connection)

    def test_close_alone_is_not_silenced(self):
        cur=Mock()
        cur.close.side_effect=RuntimeError('close')
        with self.assertRaisesRegex(RuntimeError,'close'):
            with streams.reader(cur):
                pass
        with self.assertRaisesRegex(RuntimeError,'read'):
            with streams.reader(cur):
                raise RuntimeError('read')

    def test_error_codes_and_history_preserve_only_position(self):
        for n in [2006,2013,2055]:
            self.assertEqual(error_code(RuntimeError(n,'private')),'MYSQL_LOST')
        self.assertEqual(error_code(RuntimeError('HYT00','private')),'ODBC_TIMEOUT')
        folder=self.enterContext(tempfile.TemporaryDirectory())
        ctrl=Controller(Path(folder)/'desk.sqlite')
        job=dict(id='sample',action='resume',adapter='schema',plan='sample',status='running')
        def fail(cfg,secrets,plan,ids,action,stop,progress):
            progress(phase='recover',completed=375,checking=492)
            progress(checkTable='private',checkRows=88)
            raise RuntimeError(2013,'private')
        with patch.object(live_desk,'execute_schema',fail):
            ctrl.work(job,{}, {},[3])
        self.assertEqual(job['error'],'MYSQL_LOST')
        self.assertEqual((job['failedCheck'],job['failedCheckRows']),(376,88))
        self.assertNotIn('private',str(ctrl.status()['history']))
