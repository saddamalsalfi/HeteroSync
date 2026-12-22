"""Bounded work queue for independent schema reads and private staging writes."""
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from contextlib import closing
from dataclasses import dataclass
from multiprocessing import get_context
from time import monotonic

from . import adaptive
from .engine import Stop, require
from .schema_plan import digest, ms

MAX_WORKERS = 8
PART_ROWS = 25_000


class Cancelled(Exception):
    pass


def check(stop):
    if stop.is_set():
        raise Cancelled()


def integer_key(t):
    if len(t['pk'])==1:
        for col in t['columns']:
            if col['name']==t['pk'][0] and col['type'] in ('bigint','int','smallint','tinyint'):
                return col['name']
    return None


@dataclass(frozen=True)
class Part:
    table: dict
    low: int | None = None
    high: int | None = None
    expected: tuple | None = None
    preflight: bool = False

    def predicate(self, quote):
        if self.low is None and self.high is None:
            return ''
        col = quote(integer_key(self.table))
        # Boundaries are internal integers, never request strings. Do not parameterize
        # with a signed 32-bit ODBC value for very large BIGINT keys.
        terms = []
        if self.low is not None:
            terms.append(col+'>='+str(int(self.low)))
        if self.high is not None:
            terms.append(col+'<'+str(int(self.high)))
        return ' WHERE '+' AND '.join(terms)


def divide(src,t,workers):
    key = integer_key(t)
    if t.get('useWindow') or t.get('useGroup') or t.get('useLookup'):
        return [Part(t)]
    weighted = min(8,max(1,adaptive.weight(t)//4))
    threshold = 4096//weighted if t.get('evaluation',{}).get('runtime') else PART_ROWS
    if workers==1 or not key or t['rows']<threshold:
        return [Part(t)]
    col = ms(key)
    lo,hi = src.execute('SELECT MIN('+col+'),MAX('+col+') FROM '+
                        ms(t['schema'])+'.'+ms(t['name'])).fetchone()
    if lo is None or lo==hi:
        return [Part(t)]
    span = int(hi)-int(lo)+1
    count = min(span,workers*(8 if weighted>1 else 4),max(workers,(int(t['rows'])+threshold-1)//threshold))
    # Open outer bounds also catch unexpected target rows beyond the source extrema.
    edges = [None]+[int(lo)+span*i//count for i in range(1,count)]+[None]
    return [Part(t,a,b) for a,b in zip(edges,edges[1:])]


def schedule(src,tables,workers,stop):
    require(type(workers) is int and 1<=workers<=MAX_WORKERS,'RANGE')
    tasks = []
    for t in tables:
        check(stop)
        parts = divide(src,t,workers)
        tasks.extend((adaptive.weight(t)*t['rows']/len(parts),part) for part in parts)
    return [part for _,part in sorted(tasks,key=lambda x:-x[0])]


def validate_pair(src,dst,origin):
    with closing(src.cursor()) as a, closing(dst.cursor()) as b:
        a.execute("SELECT CONVERT(nvarchar(128),SERVERPROPERTY('ServerName')),DB_NAME(),DB_ID()")
        instance = digest(list(a.fetchone()))
        b.execute('SELECT @@server_uuid,DATABASE()')
        require(digest([instance,*b.fetchone()])==origin, 'REPLAN')


# Process globals exist in spawned workers only. No connection, cursor, row, or
# password is included in the task list, progress messages or returned values.
_state = None


def _initialize(factory,origin,token,counters):
    global _state
    _state = dict(factory=factory,origin=origin,token=token,counters=counters,pair=None)


def _execute(part,name,cap,writing):
    from .schema_sync import transfer_part, verify
    from .desk.control import error_code
    s = _state
    token,counters = s['token'],s['counters']
    slot = None
    def progress(snapshot=0,batches=0):
        with counters.get_lock():
            counters[0] += snapshot
            counters[1] += batches
    with counters.get_lock():
        counters[2] += 1
        counters[3] = max(counters[3],counters[2])
    try:
        check(token)
        if s['pair'] is None:
            from contextlib import ExitStack
            from multiprocessing.util import Finalize
            import pyodbc
            pyodbc.pooling = False
            with ExitStack() as stack:
                src,dst,_ = stack.enter_context(s['factory']())
                validate_pair(src,dst,s['origin'])
                if not writing:
                    with closing(dst.cursor()) as reader:
                        reader.execute('START TRANSACTION READ ONLY')
                Finalize(None,stack.pop_all().close,exitpriority=10)
                s['pair'] = src,dst
        src,dst = s['pair']
        check(token)
        if part.expected is None and part.table.get('evaluation',{}).get('functions'):
            if 'spid' not in s:
                s['spid'] = src.execute('SELECT @@SPID').fetchone()[0]
            with counters.get_lock():
                slot = next(i for i in range(4,len(counters)) if not counters[i])
                counters[slot] = s['spid']
        if writing:
            return transfer_part(src,dst,part,name,cap,token,progress)
        else:
            scanned = 0
            def on_read(n):
                nonlocal scanned
                progress(snapshot=n-scanned)
                scanned = n
            if part.preflight:
                # Only fixed-size range evidence and counts leave this worker.
                evidence = {}
                row = verify(src,dst,part.table,name,cap,token,part,on_read=on_read,capture=evidence)
                return row,evidence
            return verify(src,dst,part.table,name,cap,token,part,on_read=on_read)
    except Cancelled:
        raise
    except Exception as exc:
        # Never pickle driver tracebacks or SQL with row data back to the parent.
        code = error_code(exc)
        if exc.args and exc.args[0] in (1062,1071,1118,1264,1265,1366,1406):
            code = 'SCHEMA_VALUE'
        raise Stop(code) from None
    finally:
        with counters.get_lock():
            if slot is not None:
                counters[slot] = 0
            counters[2] -= 1


def dispatch(tasks,workers,session,stop,progress,names,cap,local,receive,prepare=None,observe=None):
    """One outstanding task per process. Only the coordinator creates staging tables."""
    slots = min(workers,len(tasks))
    require(1<=slots<=MAX_WORKERS,'RANGE')
    pending = adaptive.WorkQueue(tasks)
    remaining = Counter(part.table['id'] for part in tasks)
    done = complete = 0
    progress(partsTotal=len(tasks),partsDone=0,completed=0,activeWorkers=0)
    def running(parts,ids=()):
        labels = sorted({p.table['schema']+'.'+p.table['name'] for p in parts})
        hints = adaptive.labels(p.table for p in parts if p.expected is None)
        current = observe.sample(ids,hints['candidateFunctions']) if observe else []
        progress(workingTables=labels,observedFunctions=current,**hints)
    def finish(part,row):
        nonlocal done,complete
        check(stop)
        if receive:
            receive(part,row)
        done += 1
        oid = part.table['id']
        remaining[oid] -= 1
        complete += int(remaining[oid]==0)
        progress(partsDone=done,completed=complete)
    try:
        if slots==1:
            progress(activeWorkers=1,peakWorkers=1)
            for part in tasks:
                check(stop)
                running([part])
                if prepare:
                    prepare(part)
                finish(part,local(part))
            return
        require(session and session[0] is not None,'SCHEMA_SESSION')
        ctx = get_context('spawn')
        token = ctx.Event()
        counts = ctx.Array('q',4+slots)
        sent_rows = sent_batches = 0
        def flush():
            nonlocal sent_rows,sent_batches
            rows,batches,active,peak = counts[:4]
            changes = dict(activeWorkers=active,peakWorkers=peak)
            if rows!=sent_rows:
                if prepare:
                    changes.update(snapshot=rows-sent_rows,batches=batches-sent_batches)
                else:
                    changes.update(scanned=rows-sent_rows)
                sent_rows,sent_batches = rows,batches
            progress(**changes)
        with ProcessPoolExecutor(max_workers=slots,mp_context=ctx,initializer=_initialize,
                                 initargs=(*session,token,counts)) as pool:
            live,started = {},{}
            try:
                while live or pending:
                    check(stop)
                    while pending and len(live)<slots:
                        check(stop)
                        part = pending.take()
                        if prepare:
                            prepare(part)
                        job = pool.submit(_execute,part,names[part.table['id']],cap,prepare is not None)
                        live[job] = part
                        started[job] = monotonic()
                    running(live.values(),counts[4:])
                    ready,_ = wait(live,timeout=0.15,return_when=FIRST_COMPLETED)
                    flush()
                    for job in ready:
                        part = live.pop(job)
                        pending.observe(part,monotonic()-started.pop(job))
                        finish(part,job.result())
                require(done==len(tasks),'SCHEMA_PARITY')
            finally:
                # Signal at batch boundaries and join before the staging owner cleans up.
                token.set()
                for job in live:
                    job.cancel()
    finally:
        progress(workingTables=[],candidateFunctions=[],windowColumns=[],groupColumns=[],lookupColumns=[],observedFunctions=[])
        progress(activeWorkers=0)
