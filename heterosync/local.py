"""On-disk, two-database harness. SQLite triggers capture only committed changes."""
from __future__ import annotations
from contextlib import closing, contextmanager
import hashlib
import json
import sqlite3
import unicodedata
import uuid
from pathlib import Path
from .engine import (TABLES, FIELDS, Commit, Event, Window, ZERO, require,
                     mark, canonical, normalized, reconcile, apply, read_state)

def folded(s):
    return ''.join(c for c in unicodedata.normalize('NFD',s.casefold())
                   if unicodedata.category(c) != 'Mn')

def compare_text(x, y):
    return (folded(x) > folded(y)) - (folded(x) < folded(y))

def connect(path, timeout=2):
    db = sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw', uri=True,
                         timeout=timeout, isolation_level=None)
    db.create_collation('LAB_AI_CI', compare_text)
    db.execute('PRAGMA foreign_keys=ON')
    return db

def shape(db):
    records = db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY 1,2")
    return list(records)

def fingerprint(src,dst):
    identity=src.execute('SELECT stream FROM retention WHERE slot=1').fetchone()[0]
    return hashlib.sha256(json.dumps([shape(src),shape(dst),identity,'0.5.0']).encode()).hexdigest()

def setup(root, insensitive=False):
    root = Path(root)
    root.mkdir(parents=True,exist_ok=True)
    src,dst = (root / f'{name}.sqlite' for name in ('source','target'))
    for path in [src,dst]:
        with path.open('xb'):
            pass
    with closing(connect(src)) as a, closing(connect(dst)) as b:
        a.executescript("""
          CREATE TABLE journal(seq INTEGER PRIMARY KEY AUTOINCREMENT, tx INTEGER NOT NULL,
             entity TEXT NOT NULL, oldrow TEXT, newrow TEXT);
          CREATE INDEX journal_by_tx ON journal(tx,seq);
          CREATE TABLE history(id INTEGER PRIMARY KEY AUTOINCREMENT, images INTEGER NOT NULL DEFAULT 0);
          CREATE TABLE retention(slot INTEGER PRIMARY KEY, floor INTEGER NOT NULL, stream TEXT NOT NULL);

        """)
        a.execute('INSERT INTO retention VALUES (1,1,?)',(uuid.uuid4().hex,))
        b.execute("CREATE TABLE hs_state(slot INTEGER PRIMARY KEY, pos TEXT NOT NULL, contract TEXT NOT NULL)")
        for t in TABLES:
            columns = 'id INTEGER PRIMARY KEY,'
            if t == 'hs_child':
                columns += 'parent_id INTEGER NOT NULL REFERENCES hs_parent(id),'
            columns += 'label TEXT NOT NULL'
            if t == 'hs_parent':
                suffix = ' COLLATE LAB_AI_CI UNIQUE' if insensitive else ' UNIQUE'
            else:
                suffix = ''
            tail = ',amount TEXT NOT NULL,occurred TEXT NOT NULL'
            a.execute(f'CREATE TABLE {t}({columns}{(" UNIQUE" if t==TABLES[0] else "")}{tail})')
            b.execute(f'CREATE TABLE {t}({columns}{suffix}{tail},tick INTEGER NOT NULL CHECK(tick BETWEEN 0 AND 9))')
            def arr(side):
                return 'json_array('+','.join(side+'.'+k for k in FIELDS[t][:-1])+')'
            for op in ('INSERT','UPDATE','DELETE'):
                old = arr('OLD') if op != 'INSERT' else 'NULL'
                new = arr('NEW') if op != 'DELETE' else 'NULL'
                a.execute(f"""CREATE TRIGGER log_{t}_{op} AFTER {op} ON {t}
                    BEGIN INSERT INTO journal(tx,entity,oldrow,newrow)
                    VALUES(hs_tx(),'{t}',{old},{new}); END""")
        b.execute("INSERT INTO hs_state VALUES (1,?,?)",(ZERO,fingerprint(a,b)))
    return src,dst

@contextmanager
def writer(src):
    with closing(connect(src)) as a:
        a.execute('BEGIN IMMEDIATE')
        tx = a.execute('INSERT INTO history DEFAULT VALUES').lastrowid
        a.create_function('hs_tx',0,lambda:tx)
        try:
            yield a
            a.execute('UPDATE history SET images=(SELECT COUNT(*) FROM journal WHERE tx=?) WHERE id=?',(tx,tx))
            a.commit()
        except BaseException:
            a.rollback()
            raise

def read_window(a,b,cap=256):
    require(1 <= cap <= 100000, 'CAP')
    pos, contract = read_state(b.cursor())
    a.execute('BEGIN')
    try:
        require(fingerprint(a,b)==contract, 'REPLAN')
        n = int(pos,16)
        floor = a.execute('SELECT floor FROM retention WHERE slot=1').fetchone()[0]
        require(n+1 >= floor, 'RETENTION_GAP')
        high = a.execute('SELECT COALESCE(MAX(id),0) FROM history').fetchone()[0]
        require(high >= n, 'SOURCE_REWIND')
        rows = a.execute("""SELECT tx,seq,entity,oldrow,newrow FROM journal
            WHERE tx>? ORDER BY tx,seq LIMIT ?""",(n,cap+1)).fetchall()
        if len(rows) > cap:
            high = rows[-1][0]-1
            rows = [row for row in rows if row[0] <= high]
            require(rows, 'OVERSIZE_TRANSACTION')
        # A valid floor alone cannot reveal an accidental hole in retained journal rows.
        expected=a.execute("SELECT COUNT(*),COALESCE(SUM(images),0) FROM history WHERE id>? AND id<=?",
                           (n,high)).fetchone()
        require(expected==(high-n,len(rows)), 'JOURNAL_GAP')
        grouped = {}
        for tx,seq,t,old,new in rows:
            grouped.setdefault(tx,[]).append(Event(t,seq,tuple(json.loads(old)) if old else None,
                                                 tuple(json.loads(new)) if new else None))
        return Window(pos,mark(high),contract,tuple(Commit(mark(tx),tuple(ev)) for tx,ev in grouped.items()))
    finally:
        a.rollback()

def pump(src,dst,cap=256,hook=None,timeout=2):
    with closing(connect(src)) as a, closing(connect(dst,timeout)) as b:
        w = read_window(a,b,cap)
        return apply(b,w,hook=hook) if w.previous!=w.end else {}

def drain(src,dst,cap=256):
    batches,peak,total = 0,0,0
    while True:
        out = pump(src,dst,cap)
        if not out:
            return dict(batches=batches,peak_events=peak,events=total)
        batches += 1
        peak = max(peak,out.get('events',0))
        total += out.get('events',0)

def verify(src,dst):
    with closing(connect(src)) as a, closing(connect(dst)) as b:
        a.execute('BEGIN')
        b.execute('BEGIN')
        return {t:reconcile((canonical(t,r) for r in a.execute(f'SELECT * FROM {t} ORDER BY id')),
                            (normalized(r) for r in b.execute(f'SELECT * FROM {t} ORDER BY id')))
                for t in TABLES}
