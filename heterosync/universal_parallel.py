"""Bounded read workers. The approved writer owns the destination transaction."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from queue import Empty, Full, Queue
from threading import Event

from . import universal_sql as sql
from .engine import Stop, require


def count(ep, schema, table):
    expr='COUNT_BIG(*)' if ep.driver=='sqlserver' else 'COUNT(*)'
    return int(ep.one('SELECT '+expr+' FROM '+ep.table(table,schema))[0])


def ranges(src, item, rows, workers):
    keys=[c for c in item['columns'] if c['key']]
    if (rows < 10000 or workers < 2 or len(keys)!=1 or keys[0]['read']!='integer'
            or src.driver=='odbc'):
        return []
    col=src.quote(keys[0]['src'])
    table=src.table(item['name'],item['schema'])
    lo,hi=src.one('SELECT MIN('+col+'),MAX('+col+') FROM '+table)
    if lo is None or hi is None or int(hi)<=int(lo):
        return []
    lo,hi=int(lo),int(hi)
    chunks=min(workers*2,hi-lo+1)
    # Non-overlapping inclusive ranges, endpoints obtained as integers, never user SQL.
    cuts=[lo+(hi-lo+1)*i//chunks for i in range(chunks+1)]
    return [f' WHERE {col} BETWEEN {a} AND {b-1}' for a,b in zip(cuts,cuts[1:])]


def read(cfg, secrets, src, statement, predicates, cap, cancel, convert, reader, update):
    """Never share a DBAPI handle or a LOB locator between threads."""
    stop=Event()
    workers=min(cfg['workers'],len(predicates))
    pipe=Queue(maxsize=workers)
    def send(batch):
        while not stop.is_set() and not cancel.is_set():
            try:
                pipe.put(batch,timeout=.1)
                return
            except Full:
                pass

    def worker(parts):
        with sql.session(cfg,secrets,'src') as peer:
            require(peer.identity==src.identity and peer.version==src.version, 'U_STALE')
            for where in parts:
                if stop.is_set() or cancel.is_set():
                    return
                with closing(reader(peer)) as cur:
                    cur.execute(statement+where)
                    while not stop.is_set() and not cancel.is_set():
                        raw=cur.fetchmany(cap)
                        if not raw:
                            break
                        send([convert(row) for row in raw])
                send(None)

    update(activeWorkers=workers,peakWorkers=workers,partsTotal=len(predicates),partsDone=0)
    with ThreadPoolExecutor(max_workers=workers,thread_name_prefix='hs-range') as pool:
        tasks=[pool.submit(worker,predicates[n::workers]) for n in range(workers)]
        try:
            done=0
            while done<len(predicates):
                if cancel.is_set():
                    raise Stop('U_STOP')
                for task in tasks:
                    if task.done():
                        task.result()
                try:
                    batch=pipe.get(timeout=.1)
                except Empty:
                    continue
                if batch is None:
                    done+=1
                    update(partsDone=done)
                else:
                    yield batch
            for task in tasks:
                task.result()
        finally:
            stop.set()
            update(activeWorkers=1)
