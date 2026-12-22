"""Batched, lock-aware InnoDB foreign key installation for private schema stages."""
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from dataclasses import dataclass
import time

from .engine import Stop, require
from .schema_parallel import MAX_WORKERS, check
from .schema_plan import constraints, fk_name, my


def inventory(c,tables,names):
    """Return exact plan key IDs, or None for any unknown, partial or external edge."""
    expected = {}
    for t in tables:
        for key in t['fks']:
            if key['parent'] not in names:
                continue
            name = fk_name(key)
            require(name not in expected,'SCHEMA_FK')
            expected[name] = (key['id'],[
                (names[t['id']],names[key['parent']],key['delete'],key['update'],i,a,b,1)
                for i,(a,b) in enumerate(zip(key['local'],key['remote'],strict=True),1)])
    c.execute("""
        SELECT r.constraint_name,r.table_name,r.referenced_table_name,r.delete_rule,r.update_rule,
               k.ordinal_position,k.column_name,k.referenced_column_name,
               (r.constraint_schema=DATABASE() AND r.unique_constraint_schema=DATABASE()
                AND k.referenced_table_schema=DATABASE() AND k.referenced_table_name=r.referenced_table_name)
        FROM information_schema.referential_constraints r
        LEFT JOIN information_schema.key_column_usage k
          ON k.constraint_schema=r.constraint_schema AND k.constraint_name=r.constraint_name
          AND k.table_name=r.table_name AND k.referenced_table_name IS NOT NULL
        WHERE r.constraint_schema=DATABASE() OR r.unique_constraint_schema=DATABASE()
        ORDER BY r.constraint_name,k.ordinal_position""")
    seen = defaultdict(list)
    for name,*row in c.fetchall():
        if name not in expected:
            return None
        seen[name].append(tuple(row))
    if any(rows!=expected[name][1] for name,rows in seen.items()):
        return None
    return sorted(expected[name][0] for name in seen)


def without_keys(ddl,t,names,installed):
    """Strip only metadata-verified constraints and exact auto-generated supporting indexes."""
    keyed = {fk_name(k):k for k in t['fks'] if k['id'] in installed}
    if not keyed:
        return ddl
    def cols(keys):
        return '('+','.join(map(my,keys))+')'
    indexes,clauses = set(),{}
    for label,key in keyed.items():
        indexes.add('  KEY '+my(label)+' '+cols(key['local']))
        base = ('  CONSTRAINT '+my(label)+' FOREIGN KEY '+cols(key['local'])+
                ' REFERENCES '+my(names[key['parent']])+' '+cols(key['remote']))
        # SHOW CREATE may omit an explicit RESTRICT (the InnoDB default).
        deletes = [' ON DELETE '+key['delete']]
        updates = [' ON UPDATE '+key['update']]
        if key['delete']=='RESTRICT':
            deletes.append('')
        if key['update']=='RESTRICT':
            updates.append('')
        for delete in deletes:
            for update in updates:
                clauses[base+delete+update] = label
    kept,found = [],set()
    for line in ddl.split('\n'):
        token = line.removesuffix(',')
        if token in indexes:
            indexes.remove(token)
        elif token in clauses:
            label = clauses[token]
            require(label not in found,'STAGE_DEFINITION')
            found.add(label)
        else:
            kept.append(line)
    require(found==set(keyed) and len(kept)>=3,'STAGE_DEFINITION')
    kept[-2] = kept[-2].removesuffix(',')
    return '\n'.join(kept)


@dataclass(frozen=True)
class Batch:
    table: dict
    keys: tuple
    touches: frozenset
    weight: int

    def detail(self,by):
        return dict(table=label(self.table),keys=[
            dict(name=fk_name(k),local=k['local'],parent=label(by[k['parent']]),remote=k['remote'])
            for k in self.keys])


def label(t):
    return t['schema']+'.'+t['name']


def schedule(tables,installed):
    """Reserve both endpoints, shared parents and adjacent children, including cycles."""
    neighbors = {t['id']:{t['id']} for t in tables}
    for t in tables:
        for k in t['fks']:
            require(k['parent'] in neighbors,'SCHEMA_DEPENDENCY')
            neighbors[t['id']].add(k['parent'])
            neighbors[k['parent']].add(t['id'])
    pending = []
    for t in tables:
        keys = tuple(k for k in t['fks'] if k['id'] not in installed)
        if keys:
            # Catalog estimates are ordering hints, not progress or correctness evidence.
            width = sum(4096 if c.get('size')==-1 else max(1,c.get('size',8)) for c in t['columns'])
            score = max(1,t['rows'])*(width+32*len(keys))
            pending.append(Batch(t,keys,frozenset(neighbors[t['id']]),score))
    return sorted(pending,key=lambda b:(-b.weight,b.table['id']))


def orphan_sql(t,key,names):
    """MySQL MATCH SIMPLE: any NULL component exempts the child row."""
    present = ' AND '.join('d.'+my(x)+' IS NOT NULL' for x in key['local'])
    join = ' AND '.join('p.'+my(b)+'=d.'+my(a) for a,b in zip(key['local'],key['remote'],strict=True))
    return ('SELECT 1 FROM '+my(names[t['id']])+' d WHERE '+present+
            ' AND NOT EXISTS (SELECT 1 FROM '+my(names[key['parent']])+' p WHERE '+join+') LIMIT 1')


def identity(c):
    c.execute("""SELECT @@server_uuid,DATABASE(),IS_USED_LOCK(CONCAT('hs:',LEFT(SHA2(DATABASE(),256),48))),
                 @@SESSION.foreign_key_checks,CONNECTION_ID()""")
    server,db,owner,checks,connection = c.fetchone()
    require(server and db and owner is not None and checks==1,'SCHEMA_SESSION')
    return (server,db,owner),connection


def execute_batch(c,owner,batch,names,stop):
    check(stop)
    require(identity(c)[0]==owner,'SCHEMA_SESSION')
    sql, = constraints(batch.table,names,batch.keys)
    for retry in range(3):
        check(stop)
        try:
            c.execute(sql)
            return retry
        except Exception as exc:
            # Only confirmed lock failures of an atomic ALTER are retryable.
            # A disconnect has an unknown outcome; recover by inspecting live metadata.
            if isinstance(exc,(ConnectionError,TimeoutError)) or (exc.args and exc.args[0] in (2006,2013,2055)):
                raise Stop('FK_CONNECTION') from exc
            if not exc.args or exc.args[0] not in (1205,1213):
                raise
            if retry==2:
                raise Stop('FK_LOCK') from exc
            stop.wait(.2*(2**retry))
            check(stop)
            require(identity(c)[0]==owner,'SCHEMA_SESSION')


def dispatch(pending,workers,stop,run,report):
    """Never queue a conflicting batch. Drain every in-flight ALTER before returning."""
    require(type(workers) is int and 1<=workers<=MAX_WORKERS,'RANGE')
    pending = list(pending)
    live = {}
    if not pending:
        return
    failure = None
    with ThreadPoolExecutor(max_workers=min(workers,len(pending)),thread_name_prefix='hs-fk') as pool:
        while pending or live:
            busy = set().union(*(b.touches for b in live.values()))
            while pending and len(live)<workers and not stop.is_set() and failure is None:
                index = next((i for i,b in enumerate(pending) if busy.isdisjoint(b.touches)),None)
                if index is None:
                    break
                batch = pending.pop(index)
                busy.update(batch.touches)
                live[pool.submit(run,batch)] = batch
            if not live:
                break
            report(tuple(live.values()),None,0)
            ready,_ = wait(live,return_when=FIRST_COMPLETED)
            for future in ready:
                batch = live.pop(future)
                try:
                    retries = future.result()
                except Exception as exc:
                    if failure is None:
                        failure = exc
                else:
                    report(tuple(live.values()),batch,retries)
    if failure is not None:
        raise failure
    check(stop)
    require(not pending,'SCHEMA_FK')


def install(c,tables,names,installed,workers,factory,stop,progress):
    """Only the coordinator owns the advisory lock, progress and publication."""
    check(stop)
    by = {t['id']:t for t in tables}
    expected = sorted(k['id'] for t in tables for k in t['fks'])
    require(len(set(expected))==len(expected) and set(installed)<=set(expected),'SCHEMA_FK')
    owner,connection = identity(c)
    require(owner[2]==connection,'SCHEMA_SESSION')
    pending = schedule(tables,set(installed))
    done = reused = retries = peak = batches = 0
    total = len(expected)
    started = {}
    progress(phase='constraints',completed=0,partsDone=0,partsTotal=0,
             fkTotal=total,fkDone=0,fkReused=0,fkBatches=0,fkBatchTotal=len(pending),
             fkRetries=0,fkPeak=0,fkActive=[],workingTables=[],activeWorkers=0)
    try:
        # Do not assume that an existing constraint was created with FK checks enabled.
        for t in tables:
            for k in t['fks']:
                if k['id'] not in installed:
                    continue
                check(stop)
                item = Batch(t,(k,),frozenset(),0).detail(by)
                progress(fkActive=[dict(item,review=True,since=time.time())],activeWorkers=1)
                c.execute(orphan_sql(t,k,names))
                require(c.fetchone() is None,'SCHEMA_FK')
                reused += 1
                done += 1
                progress(fkDone=done,fkReused=reused)
        progress(completed=len(tables)-len(pending),fkActive=[],activeWorkers=0)

        def report(active,finished,attempts):
            nonlocal done,retries,peak,batches
            if finished:
                done += len(finished.keys)
                batches += 1
                retries += attempts
            peak = max(peak,len(active))
            details = [dict(b.detail(by),since=started.setdefault(b.table['id'],time.time()))
                       for b in active]
            progress(fkActive=details,activeWorkers=len(active),peakWorkers=peak,fkPeak=peak,
                     completed=len(tables)-len(pending)+batches,fkDone=done,
                     fkBatches=batches,fkRetries=retries)

        def run(batch):
            check(stop)
            with factory() as db,closing(db.cursor()) as cursor:
                cursor.execute('SET SESSION lock_wait_timeout=15')
                return execute_batch(cursor,owner,batch,names,stop)

        if factory:
            dispatch(pending,workers,stop,run,report)
        else:
            # Synchronous embedded API: the coordinator cursor must stay on this thread.
            for batch in pending:
                check(stop)
                report((batch,),None,0)
                report((),batch,execute_batch(c,owner,batch,names,stop))
        check(stop)
        require(done==total and identity(c)[0]==owner,'SCHEMA_SESSION')
        require(inventory(c,tables,names)==expected,'SCHEMA_FK')
    finally:
        progress(fkActive=[],activeWorkers=0)
