"""25 reproducible, independent experiments. Each starts with a fresh source and target."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from threading import Barrier
import argparse
from datetime import datetime, timezone
import json
import math
import os
import platform
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
from heterosync import benchmark as bm
from heterosync import mica
from . import local, cdc, __version__
from .engine import (ZERO,Stop,require,mark,split_time,canonical,apply,read_state,retry,money)
from .check_tls import experiment
from .profile import numeric_contract
from .local import setup,connect,writer,read_window,pump,drain,verify

STAMP = '2026-01-02 03:04:05.1234567'
ROOT = Path(__file__).resolve().parent.parent
def parent(i=1,label=None,amount='1.0000',stamp=STAMP):
    return (i,label if label is not None else f'اسم {i}',amount,stamp)

def child(i=1,p=1):
    return (i,p,f'تفصيل {i}','-2.0001',STAMP)

def add(db,*rows):
    for r in rows:
        db.execute('INSERT INTO hs_parent VALUES(?,?,?,?)' if len(r)==4 else
                   'INSERT INTO hs_child VALUES(?,?,?,?,?)',r)

def one(path,sql):
    with closing(connect(path)) as c:
        return c.execute(sql).fetchone()[0]

def pos(b):
    return one(b,'SELECT pos FROM hs_state')

def count(b):
    return one(b,'SELECT COUNT(*) FROM hs_parent')

def snapshot(a,b,cap=256):
    with closing(connect(a)) as s, closing(connect(b)) as t:
        return read_window(s,t,cap)

def exact(a,b,total):
    report=verify(a,b)
    require(sum(t['matched'] for t in report.values())==total and
            all(t[k]==0 for t in report.values() for k in ('different','missing','extra')), 'PARITY')
    return report

def reject(reason,fn):
    try:
        fn()
    except Stop as e:
        if str(e)==reason:
            return 1
        raise
    raise AssertionError('expected '+reason)

def bulk(a,n,group=40):
    for left in range(1,n+1,group):
        with writer(a) as db:
            db.executemany('INSERT INTO hs_parent VALUES(?,?,?,?)',
                           (parent(i) for i in range(left,min(n+1,left+group))))

def c01(a,b):
    numeric_contract()
    catalog=bm.ranges()
    totals=dict(safe=0,blocked=0)
    for typ,ends in [('tinyint',(0,255)),('smallint',(-32768,32767)),
                     ('int',(-2**31,2**31-1)),('bigint',(-2**63,2**63-1))]:
        for dst,width in zip(('tinyint','smallint','mediumint','int','bigint'),(1,2,3,4,8)):
            for signed in (True,False):
                try:
                    for endpoint in ends:
                        endpoint.to_bytes(width,'big',signed=signed)
                    safe=True
                except OverflowError:
                    safe=False
                result=mica.compare(dict(data_type=typ,is_nullable=0),
                    dict(data_type=dst,column_type=dst+('' if signed else ' unsigned'),is_nullable='NO'),catalog)
                require((not result if safe else any(x[0]=='BLOCK' for x in result)),'INTEGER_DOMAIN')
                totals['safe' if safe else 'blocked']+=1
    return totals

def c02(a,b):
    bulk(a,4,1)
    with closing(connect(a)) as c:
        c.execute('DELETE FROM journal WHERE tx=2')
    reject('JOURNAL_GAP',lambda:pump(a,b))
    with closing(connect(a)) as c:
        c.execute('BEGIN')
        c.execute('DELETE FROM journal WHERE tx<3')
        c.execute('UPDATE retention SET floor=3')
        c.commit()
    reject('RETENTION_GAP',lambda:pump(a,b))
    reject('RETENTION_GAP',lambda:cdc.bounds(mark(1),mark(9),mark(2),(mark(1),mark(3))))
    require(pos(b)==ZERO and count(b)==0,'GAP_SKIPPED')
    return dict(blocked_paths=3,writes=count(b),checkpoint=pos(b))

def c03(a,b):
    bulk(a,30)
    w=snapshot(a,b)
    with closing(connect(b)) as c:
        apply(c,w)
        ignores=sum(apply(c,w)['replayed'] for _ in range(10))
    exact(a,b,30)
    return dict(replays=ignores,duplicates=count(b)-30,rows=count(b))

def c04(a,b):
    with writer(a) as db:
        add(db,parent(),child())
    drain(a,b)
    with writer(a) as db:
        db.execute('DELETE FROM hs_child')
        db.execute('DELETE FROM hs_parent')
    out=drain(a,b)
    exact(a,b,0)
    require(out['events']==2,'DELETES')
    return dict(deleted=out['events'],remaining=count(b))

def c05(a,b):
    with writer(a) as db:
        add(db,parent())
        for i in range(1,51):
            db.execute('UPDATE hs_parent SET amount=? WHERE id=1',(str(i),))
    out=drain(a,b)
    exact(a,b,1)
    require(out['events']==51 and one(b,'SELECT amount FROM hs_parent')=='50.0000','UPDATE_COUNT')
    return dict(captured=out['events']-1,final_amount=one(b,'SELECT amount FROM hs_parent'))

def c06(a,b):
    with writer(a) as db:
        add(db,parent(),child())
    observations=[]
    def watch(stage,c):
        if stage=='before_commit':
            observations.append(one(b,'SELECT (SELECT count(*) FROM hs_parent)+(SELECT count(*) FROM hs_child)'))
    pump(a,b,hook=watch)
    exact(a,b,2)
    require(observations==[0],'DIRTY_READ')
    return dict(visible_before=observations[0],visible_after=one(b,'SELECT count(*) FROM hs_parent')+
                one(b,'SELECT count(*) FROM hs_child'))

def c07(a,b):
    bulk(a,8)
    def fault(stage,c):
        if stage=='row':
            c.execute('INSERT INTO hs_parent SELECT * FROM hs_parent')
    try:
        pump(a,b,hook=fault)
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError('constraint did not fire')
    require(count(b)==0 and pos(b)==ZERO,'PARTIAL_COMMIT')
    return dict(leaked_rows=count(b),pos=pos(b))

def c08(a,b):
    bulk(a,8)
    tries=[]
    w=snapshot(a,b)
    def drop(stage,c):
        if stage=='after_commit' and len(tries)==1:
            with closing(socket.socket()) as listener:
                listener.bind(('127.0.0.1',0))
                listener.listen()
                with socket.create_connection(listener.getsockname(),timeout=3) as client:
                    peer,_=listener.accept()
                    peer.close()
                    if client.recv(1)==b'':
                        raise ConnectionError('lost acknowledgement')
    def deliver():
        tries.append(1)
        with closing(connect(b)) as db:
            return apply(db,w,hook=drop)
    out=retry(deliver)
    exact(a,b,8)
    require(len(tries)==2 and out['replayed']==1,'NETWORK_REPLAY')
    return dict(attempts=len(tries),duplicates=count(b)-8,rows=count(b))

def c09(a,b):
    bulk(a,1)
    with closing(connect(b)) as c:
        c.execute('INSERT INTO hs_parent VALUES(?,?,?,?,?)',canonical('hs_parent',parent(1,'يدوي')))
    reject('KEY_CONFLICT',lambda:pump(a,b))
    require(one(b,'SELECT label FROM hs_parent')=='يدوي' and pos(b)==ZERO,'OVERWRITE')
    return dict(conflicts=1,overwrites=0)

def c10(a,b):
    with closing(connect(b)) as c:
        _,fp=read_state(c.cursor())
        w=cdc.assemble(ZERO,mark(1),fp,[(mark(1),1,2,'hs_child',child(2,77))],10)
        try:
            apply(c,w)
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError('FK not enforced')
    require(pos(b)==ZERO and one(b,'SELECT COUNT(*) FROM hs_child')==0,'ORPHAN')
    return dict(rejected=1,orphans=one(b,'SELECT COUNT(*) FROM hs_child'))

def c11(a,b):
    labels=['صنعاء','اليَمَن','بحث 🔬','أحمد','ا\u0654حمد','⚙️','معهد\u200f عربي','أ' * 100,'🌙'*50]
    with writer(a) as c:
        add(c,*(parent(i,t) for i,t in enumerate(labels)))
    drain(a,b)
    exact(a,b,len(labels))
    reject('TEXT_WIDTH',lambda:canonical('hs_parent',parent(99,'🌙'*51)))
    return dict(exact_labels=count(b),oversize_rejected=1)

def c12(a,b):
    stamps=[f'2024-02-29 23:59:59.999999{i}' for i in range(10)]
    stamps+=['1000-01-01 00:00:00.0000000','9999-12-31 23:59:59.9999999']
    with writer(a) as c:
        add(c,*(parent(i,stamp=t) for i,t in enumerate(stamps)))
    drain(a,b)
    with closing(connect(b)) as c:
        rebuilt=[s+str(n) for s,n in c.execute('SELECT occurred,tick FROM hs_parent ORDER BY id')]
    require(stamps==rebuilt,'TIME_ROUNDTRIP')
    reject('TIME_RANGE',lambda:split_time('0999-12-01 00:00:00.0000000'))
    return dict(exact=len(rebuilt),invalid_rejected=1)

def c13(a,b):
    parts=bm.sample(10)
    parts[1]['columns'].pop()
    parts[0]['columns'][1]['is_nullable']=1
    out=mica.analyze(parts,bm.ranges())
    codes=sorted({v[1] for row in out['checks'].values() for v in row['local']})
    require(codes==['NO_TARGET','NULL_LOSS'] and out['decision']=='BLOCK','MISSING_COLUMN')
    return dict(blocks=len(codes),reasons=codes)

def c14(a,b):
    bulk(a,2)
    with closing(connect(a)) as db:
        db.execute('ALTER TABLE hs_parent ADD COLUMN new_field TEXT')
    reject('REPLAN',lambda:pump(a,b))
    require(count(b)==0 and pos(b)==ZERO,'SCHEMA_ADVANCE')
    return dict(replans=1,writes=count(b))

def c15(a,b):
    samples=[]
    for i in range(30):
        with writer(a) as db:
            add(db,parent(i))
        t=time.perf_counter_ns()
        pump(a,b)
        samples.append(round((time.perf_counter_ns()-t)/1e6,5))
    exact(a,b,30)
    return dict(median_ms=round(statistics.median(samples),3),
                p95_ms=round(sorted(samples)[math.ceil(len(samples)*.95)-1],3),samples_ms=samples)

def c16(a,b):
    bulk(a,20)
    w=snapshot(a,b)
    barrier=Barrier(2,timeout=5)
    def contender(_):
        with closing(connect(b)) as db:
            barrier.wait()
            return apply(db,w)
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(contender,range(2)))
    require(sum(out.get('replayed',0) for out in results)==1,'WORKERS')
    exact(a,b,20)
    with writer(a) as db:
        db.execute("UPDATE hs_parent SET amount='4' WHERE id=1")
    with closing(connect(b)) as db:
        db.execute("UPDATE hs_parent SET amount='8.0000' WHERE id=1")
    reject('BEFORE_MISMATCH',lambda:pump(a,b))
    require(one(b,'SELECT amount FROM hs_parent WHERE id=1')=='8.0000','CONFLICT')
    return dict(workers=len(results),replays=1,concurrent_edits_blocked=1)

def c17(a,b):
    bulk(a,5)
    faults=[]
    with closing(connect(b)) as blocker:
        blocker.execute('BEGIN IMMEDIATE')
        def catch(exc):
            faults.append(exc.args[0])
            blocker.rollback()
        def inject(stage,c):
            if stage=='before_commit' and len(faults)==1:
                raise RuntimeError(1213,'injected deadlock victim')
        retry(lambda:pump(a,b,hook=inject,timeout=.003),on_retry=catch)
    exact(a,b,5)
    require(len(faults)==2 and faults[-1]==1213,'RETRY_COUNT')
    return dict(retries=len(faults),events=faults,final=count(b))

def c18(a,b):
    bulk(a,2000,40)
    tracemalloc.start()
    start=time.process_time()
    try:
        out=drain(a,b,120)
        cpu=round(time.process_time()-start,4)
        peak=tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    exact(a,b,2000)
    require(out['peak_events']<=120,'BATCH_LIMIT')
    return dict(cpu_s=cpu,peak_kib=round(peak/1024,1),**out)

def c19(a,b):
    bulk(a,12)
    cmd=("import sys,os; from heterosync.local import pump; "
         "pump(sys.argv[1],sys.argv[2],hook=lambda stage,c: os._exit(47) if stage==sys.argv[3] else None)")
    stages=[]
    for phase in ('before_commit','after_commit'):
        child_run=subprocess.run([sys.executable,'-c',cmd,str(a),str(b),phase],cwd=ROOT,timeout=20)
        require(child_run.returncode==47,'CHILD_EXIT')
        stages.append([count(b),pos(b)])
    require(stages==[[0,ZERO],[12,mark(1)]] and pump(a,b)=={},'CRASH_RECOVERY')
    exact(a,b,12)
    return dict(crash_states=stages,missing=0,duplicates=0)

def c20(a,b):
    with writer(a) as db:
        add(db,parent(1,'عَلِيّ'),parent(2,'علي'))
    reject('COLLATION_COLLISION',lambda:pump(a,b))
    require(count(b)==0 and pos(b)==ZERO,'COLLATION_COMMIT')
    return dict(collisions=1,writes=count(b))

def c21(a,b):
    amounts=['999999999999999.9999','-999999999999999.9999','0.0001','-0.0001','0.0000']
    with writer(a) as db:
        add(db,*(parent(i,amount=s) for i,s in enumerate(amounts)))
    pump(a,b)
    exact(a,b,len(amounts))
    with closing(connect(b)) as db:
        require([r[0] for r in db.execute('SELECT amount FROM hs_parent ORDER BY id')]==amounts,'DECIMAL')
    blocks=sum(reject(code,lambda:money(v)) for code,v in
               [('SCALE_LOSS','0.00001'),('DECIMAL_RANGE','1000000000000000'),('DECIMAL_RANGE','NaN')])
    return dict(exact=count(b),blocked=blocks)

def c22(a,b):
    with closing(connect(b)) as c:
        fp=read_state(c.cursor())[1]
        p,q=parent(),parent(1,'تعديل')
        rows=[(mark(2),2,4,'hs_parent',q),(mark(1),2,2,'hs_parent',p),
              (mark(1),1,2,'hs_child',child()),(mark(2),2,3,'hs_parent',p)]
        w=cdc.assemble(ZERO,mark(2),fp,rows,4)
        out=apply(c,w)
        require(out['commits']==2 and one(b,'SELECT label FROM hs_parent')=='تعديل','ORDER')
        require(one(b,'SELECT count(*) FROM hs_child')==1,'CHILD_ABSENT')
        reject('INCOMPLETE_IMAGE',lambda:cdc.assemble(ZERO,mark(2),fp,rows[:-1],4))
        reject('OVERSIZE_TRANSACTION',lambda:cdc.assemble(ZERO,mark(2),fp,rows,1))
    return dict(ordered_commits=out['commits'],complete_images=len(rows),blocked_bad_windows=2)

def c23(a,b):
    levels=[]
    for n in (100,1000,10000):
        runs=[]
        for k in range(3):
            src,dst=setup(a.parent/f'load_{n}_{k}')
            bulk(src,n,50)
            start=time.perf_counter()
            stats=drain(src,dst,250)
            elapsed=time.perf_counter()-start
            exact(src,dst,n)
            require(stats['peak_events']<=250 and stats['events']==n,'SCALE')
            runs.append(dict(rows_s=round(n/elapsed,2),seconds=round(elapsed,6),**stats))
        levels.append(dict(rows=n,median_rows_s=statistics.median(x['rows_s'] for x in runs),runs=runs))
    return dict(levels=levels)

def c24(a,b):
    out=experiment()
    require(out['valid'].startswith('TLS') and out['wrong_host']==out['untrusted']=='rejected','TLS')
    return out

def c25(a,b):
    bulk(a,20)
    drain(a,b)
    with closing(connect(b)) as c:
        c.execute('DELETE FROM hs_parent WHERE id=1')
        c.execute('UPDATE hs_parent SET tick=2 WHERE id=2')
        c.execute('INSERT INTO hs_parent VALUES(?,?,?,?,?)',canonical('hs_parent',parent(50)))
    require(count(b)==count(a),'SAME_TOTAL')
    result=verify(a,b)['hs_parent']
    require(result==dict(matched=18,missing=1,extra=1,different=1),'RECONCILIATION')
    return result

def collect():
    from .knowledge import provider
    _, reference, _ = provider.planning(bm.ranges(), include_rules=False)
    records=[]
    for number in range(1,26):
        name='c%02d'%number
        with tempfile.TemporaryDirectory() as d:
            paths=setup(d,number==20)
            start=time.perf_counter()
            try:
                evidence=globals()[name](*paths)
                status='PASS'
            except Exception as exc:
                evidence={'error':type(exc).__name__,'detail':str(exc)[:140]}
                status='FAIL'
            records.append(dict(id=number,test=name,status=status,
                elapsed_s=round(time.perf_counter()-start,5),evidence=evidence))
            print(name,status,str(evidence)[:125],flush=True)
    return dict(release=__version__,reference=reference,python=platform.python_version(),sqlite=sqlite3.sqlite_version,
                platform=platform.platform(),live_pair_tested=False,run_at_utc=datetime.now(timezone.utc).isoformat(),records=records)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    report=collect()
    (args.output/'evidence.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
    from .report import publish
    publish(args.output)
    sys.exit(int(any(row['status']!='PASS' for row in report['records'])))
