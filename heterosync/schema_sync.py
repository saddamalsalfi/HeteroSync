"""One-shot SQL Server snapshots and verified key-based refresh; never writes to the source."""
from contextlib import closing, contextmanager
from datetime import datetime
from itertools import chain
from decimal import Decimal
import hashlib
import sqlite3
import uuid

from .engine import Stop, require
from . import adaptive, computed, foreign_keys, group_projection, lookup_projection, stage_review, streams, window_projection
from .knowledge import provider
from .schema_parallel import (Cancelled, Part, check, dispatch, divide, integer_key, schedule)
from .schema_plan import (MARKER, PREFIX, compile_plan, constraints, create_sql, digest,
                          discover, ms, my, names_sql, order, projection)

MANIFEST = "(oid INT NOT NULL PRIMARY KEY, origin CHAR(64) NOT NULL, contract CHAR(64) NOT NULL, shape CHAR(64) NOT NULL) ENGINE=InnoDB"


def shape(c, name, aliases=None):
    c.execute('SHOW CREATE TABLE '+my(name))
    ddl = c.fetchone()[1]
    if aliases:
        # Windows servers lowercase table names. Only normalize staged identifiers.
        for stage, final in aliases.items():
            if stage in ddl:
                ddl = ddl.replace(my(stage), my(final))
    return digest(ddl)


def inventory(c):
    c.execute("SELECT table_name,table_type,engine FROM information_schema.tables WHERE table_schema=DATABASE()")
    return {name:(kind,engine) for name,kind,engine in c.fetchall()}


def target_state(c, tables, origin):
    """An existing database is never adopted merely because some names match."""
    current = inventory(c)
    if not current:
        return 'empty', [], {}
    if current.get(MARKER) != ('BASE TABLE','InnoDB'):
        group = stage_review.inspect(c,current,tables)
        if group:
            return 'staged', [], dict(existing=len(current),group=group)
        diff = {'existing':len(current)}
        if any(name.lower().startswith(PREFIX) for name in current):
            diff['stageNames'] = True
        return 'unmanaged', [], diff
    c.execute("""SELECT COUNT(*) FROM information_schema.triggers WHERE trigger_schema=DATABASE()""")
    if c.fetchone()[0]:
        return 'drift', [], {'triggers':True}
    c.execute("""SELECT COUNT(*) FROM information_schema.key_column_usage
                 WHERE referenced_table_schema=DATABASE() AND table_schema<>DATABASE()""")
    if c.fetchone()[0]:
        return 'drift', [], {'external':True}
    try:
        c.execute('SELECT oid,origin,contract,shape FROM '+my(MARKER)+' ORDER BY oid')
        saved = c.fetchall()
    except Exception as exc:
        if exc.args and exc.args[0]==1054:
            return 'unmanaged', [], {'existing':len(current)}
        raise
    wanted = {MARKER}
    selected = []
    changes = []
    for oid, server, contract, ddl in saved:
        t = tables.get(oid)
        if not t or server!=origin or contract!=t['contract']:
            changes.append(oid)
            continue
        name = t['target']
        wanted.add(name)
        if current.get(name)!=('BASE TABLE','InnoDB') or shape(c,name)!=ddl:
            changes.append(oid)
        selected.append(oid)
    if not selected or changes or wanted!=set(current):
        return 'drift', [], dict(changed=changes, unexpected=len(set(current)-wanted))
    return 'managed', selected, {}


def preview(src, dst, cfg):
    rules = provider.rules(cfg['src']['versionId'],cfg['dst']['versionId'])
    raw = discover(src)
    with closing(dst.cursor()) as c:
        c.execute('SELECT @@server_uuid,DATABASE(),@@lower_case_table_names,VERSION()')
        server, database, fold, version = c.fetchone()
        plan = compile_plan(raw, rules, lower=fold==1)
        tables = {t['id']:t for t in plan['tables']}
        computed.annotate(src,tables,cfg.get('computedMode','fresh'))
        origin = digest([plan['instance'],server,database])
        state, selected, diff = target_state(c,tables,origin)
    names = {i:t['target'] for i,t in tables.items()}
    for t in tables.values():
        if not t['issues']:
            t['ddl'] = ';\n'.join([create_sql(t,t['target']), *constraints(t,names)])+';'
    stamp = [origin,version,plan['reference'].get('sha256'),state,selected,
             [t['contract'] for t in tables.values()]]
    empty_plan = digest(stamp[:3]+['empty',[],stamp[-1]])
    if state=='staged':
        stamp.append(diff['group'])
    return dict(plan, mode='schema', origin=origin, plan=digest(stamp), state=state,emptyPlan=empty_plan,
                selected=selected, diff=diff, dst=version, counts={},
                position='managed' if state=='managed' else None)


def authorize(plan, data):
    require(data.get('paused') is True,'FREEZE')
    action = data.get('action')
    require((plan['state']=='empty' and action=='bootstrap') or
            (plan['state']=='staged' and action=='resume' and plan.get('knownStage') is True) or
            (plan['state']=='managed' and action in ('compare','once')), 'SCHEMA_STATE')
    if action=='resume':
        require(data.get('approveResume') is True,'SCHEMA_APPROVAL')
    require(action=='compare' or data.get('approveTarget')==plan['target'], 'SCHEMA_APPROVAL')
    rows = order(plan['tables'], data.get('selection'))
    if plan['state'] in ('managed','staged'):
        require(sorted(data['selection'])==plan['selected'], 'SCHEMA_SELECTION')
    if action=='once':
        require(any(t['pk'] for t in rows), 'SCHEMA_NO_KEY')
    return [t['id'] for t in rows]


def batches(cur, cap, stop):
    while True:
        check(stop)
        rows = cur.fetchmany(cap)
        if not rows:
            return
        yield rows


def source_rows(src, t, cap, stop, part=None, key=None):
    if t.get('useWindow') or t.get('useGroup') or t.get('useLookup'):
        # Do not reset a running total or repeat a full aggregation per range.
        render = group_projection.statement if t.get('useGroup') else window_projection.statement
        if t.get('useLookup'):
            render = lookup_projection.statement
        require(not part or (part.low is None and part.high is None),'SCHEMA_PARITY')
        check(stop)
        with streams.reader(src.cursor()) as c:
            c.execute(render(t,ordered=bool(key)))
            for rows in batches(c,cap,stop):
                if t.get('useLookup'):
                    require(all(row[-1]==0 for row in rows),'LOOKUP_CHANGED')
                    rows = [row[:-1] for row in rows]
                yield rows
        return
    fields = ','.join(projection(c) for c in t['columns'])
    suffix = part.predicate(ms) if part else ''
    if key:
        suffix += ' ORDER BY '+ms(key)
    with streams.reader(src.cursor()) as c:
        c.execute('SELECT '+fields+' FROM '+ms(t['schema'])+'.'+ms(t['name'])+suffix)
        if t.get('evaluation',{}).get('runtime'):
            # Let the first batch report progress early for costly projections.
            check(stop)
            first = c.fetchmany(min(8,cap))
            if not first:
                return
            yield first
            cap = min(64,cap)
        yield from batches(c,cap,stop)


def load(src, c, t, name, cap, stop, progress, part=None):
    capture = t.get('snapshotCheck')
    key = integer_key(t) if capture else None
    with closing(source_rows(src,t,cap,stop,part,key)) as blocks:
        if not capture:
            insert_batches(c,t,name,blocks,progress)
            return None
        with closing(computed.Evidence(t,stop)) as proof:
            insert_batches(c,t,name,blocks,progress,proof)
            return proof.finish()


def insert_batches(c,t,name,blocks,progress,proof=None):
    added = 0
    columns = names_sql(x['name'] for x in t['columns'])
    sql = ('INSERT INTO '+my(name)+' ('+columns+')').replace('%','%%')
    sql += ' VALUES ('+','.join(['%s']*len(t['columns']))+')'
    for rows in blocks:
        if proof is not None:
            proof.add(rows)
        c.executemany(sql,[tuple(row) for row in rows])
        added += len(rows)
        progress(snapshot=len(rows),batches=1)
    return added


def row_digest(values):
    """Normalize driver representations without coercing strings, bytes or NULL to each other."""
    h = hashlib.sha256()
    for x in values:
        if x is None:
            data = b'N'
        elif isinstance(x, (bytes, bytearray, memoryview)):
            data = b'B'+bytes(x)
        elif isinstance(x, str):
            data = b'S'+x.encode()
        elif isinstance(x, datetime):
            data = b'T'+x.isoformat(timespec='microseconds').encode()
        elif isinstance(x, Decimal):
            data = b'D'+format(x,'f').encode()
        elif isinstance(x, float):
            data = b'F'+(x or 0.).hex().encode()
        else:
            data = b'I'+str(int(x)).encode()
        h.update(len(data).to_bytes(8,'big'))
        h.update(data)
    return h.digest()


def records(rows, positions, direction):
    for row in rows:
        fingerprint = row_digest(row)
        key = row_digest(row[i] for i in positions) if positions else fingerprint
        yield key, fingerprint, direction


def differences(blocks, positions):
    # A disk-backed, per-table multiset of digests only. Duplicate keyless rows matter.
    with closing(sqlite3.connect('')) as db:
        db.execute('CREATE TABLE counts(k BLOB, v BLOB, n INTEGER, PRIMARY KEY(k,v)) WITHOUT ROWID')
        total = 0
        for direction, rows in blocks:
            if direction==1:
                total += len(rows)
            db.executemany('INSERT INTO counts VALUES(?,?,?) ON CONFLICT(k,v) DO UPDATE SET n=n+excluded.n',
                           records(rows,positions,direction))
        missing, extra, changed = db.execute("""
            SELECT coalesce(sum(max(net,0)),0),coalesce(sum(max(-net,0)),0),coalesce(sum(pos-max(net,0)),0)
            FROM (SELECT sum(n) net,sum(max(n,0)) pos FROM counts GROUP BY k)""").fetchone()
        return dict(matched=total-missing-changed, missing=missing, extra=extra, different=changed)


def merge_rows(left,right,index):
    """Both inputs are uniquely ordered by the same exact integer key."""
    a,b = next(left,None),next(right,None)
    matched = missing = extra = different = 0
    while a is not None or b is not None:
        if b is None or (a is not None and a[index]<b[index]):
            missing += 1
            a = next(left,None)
        elif a is None or b[index]<a[index]:
            extra += 1
            b = next(right,None)
        else:
            if tuple(a)==tuple(b):
                matched += 1
            else:
                different += 1
            a,b = next(left,None),next(right,None)
    return dict(matched=matched,missing=missing,extra=extra,different=different)


def verify(src,dst,t,name,cap,stop,part=None,on_read=None,capture=None):
    if part is not None and part.expected is not None:
        # Read the actual MySQL rows after all writes, never infer from insert counts.
        key = integer_key(t)
        fields = names_sql(col['name'] for col in t['columns'])
        suffix = part.predicate(my)+(' ORDER BY '+my(key) if key else '')
        with streams.mysql_stream(dst) as stream, closing(computed.Evidence(t,stop)) as proof:
            stream.execute('SELECT '+fields+' FROM '+my(name)+suffix)
            for block in batches(stream,cap,stop):
                proof.add(block)
                if on_read is not None:
                    on_read(proof.count)
            require(proof.finish()==part.expected,'SCHEMA_PARITY')
            return dict(matched=proof.count,missing=0,extra=0,different=0)
    if capture is not None and t.get('snapshotCheck'):
        with closing(computed.Evidence(t,stop)) as proof:
            result = compare_rows(src,dst,t,name,cap,stop,part,on_read,proof)
            capture[computed.part_key(part or Part(t))] = proof.finish()
            return result
    return compare_rows(src,dst,t,name,cap,stop,part,on_read,None)


def target_pages(dst,t,name,key,part,cap,stop):
    """Release every buffered page before waiting for slow SQL Server rows.

    The full original half-open range is scanned, even for an empty source.
    A unique integer key permits strict seeks without offsets or sentinels.
    """
    columns = [c['name'] for c in t['columns']]
    index = columns.index(key)
    bounded = part.predicate(my)
    size = min(cap,16 if any(c.get('mysql') in ('LONGBLOB','LONGTEXT')
                            for c in t['columns']) else 1000)
    require(size>0,'RANGE')
    select = 'SELECT '+names_sql(columns)+' FROM '+my(name)+bounded
    order_by = ' ORDER BY '+my(key)+' LIMIT '+str(int(size))
    last = None
    while True:
        check(stop)
        seek = '' if last is None else (' AND ' if bounded else ' WHERE ')+my(key)+'>'+str(last)
        with streams.reader(dst.cursor()) as cursor:
            cursor.execute(select+seek+order_by)
            page = cursor.fetchall()
        check(stop)
        for row in page:
            value = int(row[index])
            require(last is None or value>last,'SCHEMA_PARITY')
            last = value
            yield row
        if len(page)<size:
            return


def compare_rows(src,dst,t,name,cap,stop,part,on_read,proof):
    fields = [x['name'] for x in t['columns']]
    key = integer_key(t)
    def source_blocks():
        read = 0
        with closing(source_rows(src,t,cap,stop,part,key)) as source:
            for block in source:
                if proof is not None:
                    proof.add(block)
                read += len(block)
                if on_read is not None:
                    on_read(read)
                yield block
    if key:
        part = part or Part(t)
        with closing(source_blocks()) as left, closing(target_pages(dst,t,name,key,part,cap,stop)) as right:
            return merge_rows(chain.from_iterable(left),right,fields.index(key))

    # Keyless/composite comparison consumes the source fully before opening
    # the target stream. Own the outer generator even if digesting fails.
    def blocks():
        with closing(source_blocks()) as source:
            for rows in source:
                yield 1,rows
        with streams.mysql_stream(dst) as stream:
            stream.execute('SELECT '+names_sql(fields)+' FROM '+my(name))
            for rows in batches(stream,cap,stop):
                yield -1,rows
    with closing(blocks()) as inputs:
        return differences(inputs,[fields.index(k) for k in t['pk']])


def parity(src,dst,tables,names,cap,stop,progress,strict,pool=None,evidence=None):
    progress(phase='compare',completed=0,scanned=0)
    result = {}
    tasks,workers,session = pool or ([Part(t) for t in tables],1,None)
    if evidence:
        require(strict,'SCHEMA_PARITY')
        tasks = computed.attach(tasks,evidence)
        progress(snapshotChecks=len({k[0] for k in evidence}))
    # Fresh verification must remain an independent read of the original UDFs.
    reads = []
    for part in tasks:
        if part.expected is None and any(part.table.get(k) for k in ('useWindow','useGroup','useLookup')):
            check(stop)
            require(part.low is None and part.high is None,'SCHEMA_PARITY')
            reads.extend(divide(src,dict(part.table,useWindow=False,useGroup=False,useLookup=False),workers))
        else:
            reads.append(part)
    tasks = reads
    def local(part):
        t = part.table
        scanned = 0
        def on_read(n):
            nonlocal scanned
            progress(scanned=n-scanned)
            scanned = n
        return verify(src,dst,t,names[t['id']],cap,stop,part,on_read=on_read)
    def receive(part,row):
        t = part.table
        totals = result.setdefault(t['target'],dict.fromkeys(row,0))
        for k,n in row.items():
            totals[k] += n
        progress(verified=row['matched']+row['missing']+row['different'])
        if strict and (row['extra'] or row['missing'] or row['different']):
            raise Stop('SCHEMA_PARITY' if t['pk'] else 'SCHEMA_SNAPSHOT')
    dispatch(tasks,workers,session,stop,progress,names,cap,local,receive,
             observe=adaptive.WorkerObserver(src))
    return result


@contextmanager
def staging(c):
    # Only drop names created by this invocation, never a pre-existing object.
    created, foreign_keys = [], []
    try:
        yield created, foreign_keys
    finally:
        for table, name in reversed(foreign_keys):
            c.execute('ALTER TABLE '+my(table)+' DROP FOREIGN KEY '+my(name))
            if table not in created:
                # A recovered table's generated FK index can outlive its constraint.
                # The verified pre-copy definition contains only PRIMARY and ix_*.
                c.execute('SHOW INDEX FROM '+my(table))
                if any(row[2]==name for row in c.fetchall()):
                    c.execute('ALTER TABLE '+my(table)+' DROP INDEX '+my(name))
        if created:
            c.execute('DROP TABLE '+names_sql(created))


def transfer_part(src,dst,part,name,cap,stop,progress):
    with closing(dst.cursor()) as writer:
        dst.begin()
        try:
            proof = load(src,writer,part.table,name,cap,stop,progress,part)
            check(stop)
            dst.commit()
            return proof
        except BaseException:
            streams.rollback(dst)
            raise


def bootstrap(src,dst,c,plan,tables,cap,stop,progress,pool=None,fk_sessions=None):
    group = plan['diff']['group'] if plan.get('state')=='staged' else {}
    prefix = group.get('prefix') or PREFIX+uuid.uuid4().hex[:16]+'_'
    objects = set(group.get('objects',[]))
    installed = group.get('installed',[])
    progress(stagePrefix=prefix)
    names = {t['id']:prefix+str(t['id']) for t in tables}
    aliases = {names[t['id']]:t['target'] for t in tables}
    with staging(c) as (created, _):
        tasks,workers,session = pool or ([Part(t) for t in tables],1,None)
        finished,empty,rechecked = set(),set(),set()
        evidence = {}
        if objects:
            empty,added = stage_review.recover(src,dst,c,tables,names,objects,cap,stop,progress,
                                              evidence,installed,pool)
            finished = objects-set(empty)
            tasks = [part for part in tasks if part.table['id'] not in finished]
        progress(phase='copy',completed=len(finished))
        ready = {names[i] for i in objects}
        def prepare(part):
            t = part.table
            name = names[t['id']]
            if objects and t['id'] in empty and name not in rechecked:
                # Recheck once per table, before the first range is dispatched.
                c.execute('SELECT 1 FROM '+my(name)+' LIMIT 1')
                require(c.fetchone() is None,'STAGE_CONFLICT')
                rechecked.add(name)
            if name not in ready:
                c.execute(create_sql(t,name))
                created.append(name)
                ready.add(name)
        def local(part):
            return transfer_part(src,dst,part,names[part.table['id']],cap,stop,progress)
        def remember(part,value):
            if value is not None:
                evidence[computed.part_key(part)] = value
        def copy_progress(**values):
            if 'completed' in values:
                values['completed'] += len(finished)
            progress(**values)
        if tasks:
            dispatch(tasks,workers,session,stop,copy_progress,names,cap,local,remember,prepare,
                     observe=adaptive.WorkerObserver(src))
        # From this boundary on, full stages survive interruption. Never drop or
        # re-add a successful constraint merely because another batch failed.
        created.clear()
        foreign_keys.install(c,tables,names,installed,workers,fk_sessions,stop,progress)
        result = parity(src,dst,tables,names,cap,stop,progress,True,pool,evidence)
        if objects:
            recovered = sum(result[t['target']]['matched'] for t in tables if t['id'] in empty)
            progress(restoredTables=len(objects),repairedRows=added+recovered)
        progress(phase='publish')
        marker = prefix+'manifest'
        c.execute('CREATE TABLE '+my(marker)+' '+MANIFEST)
        created.append(marker)
        for t in tables:
            check(stop)
            ddl = shape(c,names[t['id']],aliases)
            c.execute('INSERT INTO '+my(marker)+' VALUES (%s,%s,%s,%s)',
                      (t['id'],plan['origin'],t['contract'],ddl))
        aliases[marker] = MARKER
        require(set(inventory(c))==set(names.values())|{marker}, 'REPLAN')
        check(stop)
        c.execute('RENAME TABLE '+', '.join(my(a)+' TO '+my(b) for a,b in aliases.items()))
        created.clear()
        progress(parity=result,commits=1,cycles=1,published=True)


def change(c,t,stage,remove):
    live = my(t['target'])
    join = ' AND '.join('d.'+my(k)+'=s.'+my(k) for k in t['pk'])
    key = my(t['pk'][0])
    if remove:
        c.execute('DELETE d FROM '+live+' d LEFT JOIN '+my(stage)+' s ON '+join+' WHERE s.'+key+' IS NULL')
        return c.rowcount
    fields = [col['name'] for col in t['columns']]
    values = [my(k) for k in fields if k not in t['pk']]
    count = 0
    if values:
        assignments = ','.join('d.'+v+'=s.'+v for v in values)
        different = ' OR '.join('NOT (d.'+v+' <=> s.'+v+')' for v in values)
        c.execute('UPDATE '+live+' d JOIN '+my(stage)+' s ON '+join+' SET '+assignments+' WHERE '+different)
        count += c.rowcount
    c.execute('INSERT INTO '+live+' ('+names_sql(fields)+') SELECT '+','.join('s.'+my(f) for f in fields)+
              ' FROM '+my(stage)+' s LEFT JOIN '+live+' d ON '+join+' WHERE d.'+key+' IS NULL')
    return count+c.rowcount


def managed(src,dst,c,tables,action,cap,stop,progress):
    names = {t['id']:t['target'] for t in tables}
    refresh = action=='once'
    stages = {}
    evidence = {}
    keyed = [t for t in tables if t['pk']]
    if refresh:
        progress(phase='copy',completed=0)
        for i,t in enumerate(tables,1):
            check(stop)
            progress(workingTables=[t['schema']+'.'+t['name']],**adaptive.labels([t]))
            if t['pk']:
                name = PREFIX+uuid.uuid4().hex
                c.execute(create_sql(t,name,temporary=True))
                stages[t['id']] = name
                proof = load(src,c,t,name,cap,stop,progress)
                if proof is not None:
                    evidence[t['id'],None,None] = proof
            else:
                # Never silently refresh keyless tables, even through cascading FK operations.
                r = verify(src,dst,t,t['target'],cap,stop,capture=evidence)
                require(not any(r[k] for k in ('missing','extra','different')), 'SCHEMA_SNAPSHOT')
            progress(completed=i)
    c.execute('START TRANSACTION' if refresh else 'START TRANSACTION READ ONLY')
    try:
        events = 0
        if refresh:
            progress(phase='applying',workingTables=[],candidateFunctions=[],windowColumns=[],groupColumns=[])
            for remove in (True,False):
                for t in reversed(keyed) if remove else keyed:
                    check(stop)
                    events += change(c,t,stages[t['id']],remove)
        result = parity(src,dst,tables,names,cap,stop,progress,refresh,evidence=evidence)
        check(stop)
        dst.commit()
        progress(parity=result,commits=int(refresh),events=events,cycles=1,published=refresh)
    except BaseException:
        streams.rollback(dst)
        raise
    # The caller closes this dedicated connection, releasing all temporary tables.


def run(src,dst,cfg,expected,ids,action,stop,progress,sessions=None,fk_sessions=None):
    with closing(dst.cursor()) as c:
        c.execute("SELECT GET_LOCK(CONCAT('hs:',LEFT(SHA2(DATABASE(),256),48)),0)")
        require(c.fetchone()[0]==1,'BUSY')
        plan = preview(src,dst,cfg)
        require(plan['plan']==expected,'REPLAN')
        plan['target'] = cfg['dst']['db']
        require((action=='bootstrap' and plan['state']=='empty') or
                (action=='resume' and plan['state']=='staged'
                 and set(plan['diff']['group']['objects']).issubset(ids)) or
                (action in ('compare','once') and plan['state']=='managed'
                 and sorted(ids)==plan['selected']), 'REPLAN')
        tables = order(plan['tables'],ids)
        cap = min(cfg['cap'],1000)
        workers = cfg.get('workers',1) if action!='once' else 1
        try:
            if action!='compare' and cfg.get('projectionMode','adaptive')=='adaptive':
                computed.activate(src,tables,stop,progress)
            pool = None
            if workers!=1:
                tasks = schedule(src,tables,workers,stop)
                pool = tasks,workers,(sessions,plan['origin'])
            if action in ('bootstrap','resume'):
                if fk_sessions is None and sessions:
                    @contextmanager
                    def fk_sessions():
                        with sessions() as (_,connection,_version):
                            yield connection
                bootstrap(src,dst,c,plan,tables,cap,stop,progress,pool,fk_sessions)
            elif action=='compare' and pool:
                names = {t['id']:t['target'] for t in tables}
                result = parity(src,dst,tables,names,cap,stop,progress,False,pool)
                progress(parity=result,cycles=1)
            else:
                managed(src,dst,c,tables,action,cap,stop,progress)
        except Cancelled:
            return
        except Exception as exc:
            if exc.args and exc.args[0] in (1451,1452,1215,3780,1822,1005,1824):
                raise Stop('SCHEMA_FK') from exc
            if exc.args and exc.args[0] in (1062,1071,1118,1264,1265,1366,1406):
                raise Stop('SCHEMA_VALUE') from exc
            raise
        # Lock is released on closing this job's connection.
