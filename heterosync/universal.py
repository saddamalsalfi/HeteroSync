"""Universal transfer 2.0: keyed reconciliation and verified keyless snapshots."""
from contextlib import closing
from collections import Counter
import hashlib
import math
import sqlite3
from . import universal_parallel as parallel, universal_relations as relations
from datetime import date, datetime, time
from decimal import Decimal
from uuid import uuid4

from .engine import Stop, require
from . import universal_plan as planner, universal_sql as sql


def inspect(cfg, secrets, include_keyless=False):
    require(not cfg['links'], 'SCHEMA_SINGLE')
    with sql.pair(cfg, secrets) as (src, dst):
        return planner.propose(cfg, src, dst, include_keyless)


def _value(value, col, driver):
    if value is None:
        require(col['nullable'] and not col['key'], 'U_VALUE')
        return None
    if hasattr(value, 'read'):  # Oracle LOB locator; materialize while its cursor is alive
        require(value.size() <= 16*1024*1024, 'U_VALUE')
        value = value.read()
    kind = col['write']
    if kind in ('integer','decimal','boolean'):
        require(type(value) in (int, bool, Decimal), 'U_VALUE')
        if type(value) is bool:
            value = int(value)
        if isinstance(value, Decimal):
            require(value.is_finite(), 'U_VALUE')
        if kind == 'boolean':
            require(value in (0,1), 'U_VALUE')
            return bool(value)
        if kind == 'integer':
            require(value == int(value), 'U_VALUE')
            value = int(value)
        else:
            value = Decimal(value)
            p, s = col['precision'], col['scale']
            if s is not None and p and p > 0:
                # Inspect digits directly: quantizing in the process decimal context can round.
                digits = value.as_tuple().digits
                shift = value.as_tuple().exponent + s
                require(not value or (len(digits)+shift <= p and
                        (shift >= 0 or not any(digits[shift:]))), 'U_VALUE')
        if col['bounds']:
            lo, hi = col['bounds']
            require(lo <= value <= hi, 'U_VALUE')
        return value
    if kind == 'float':
        require(type(value) in (int,float) and math.isfinite(value) and float(value)==value, 'U_PRECISION')
        return float(value)
    if kind == 'time':
        if isinstance(value,str):
            try:
                value=time.fromisoformat(value)
            except ValueError:
                raise Stop('U_PRECISION') from None
        require(type(value) is time and value.tzinfo is None,'U_PRECISION')
        return value
    if kind == 'text':
        if isinstance(value,time):
            require(value.tzinfo is None,'U_PRECISION')
            value=value.isoformat(timespec='microseconds')
        if isinstance(value,Decimal) and driver=='sqlite':
            require(value.is_finite(),'U_PRECISION')
            value=format(value,'f')
        if isinstance(value,date) and driver == 'sqlite':
            value = value.isoformat()
        require(type(value) is str and '\0' not in value and not (driver=='oracle' and value==''), 'U_VALUE')
        require(len(value.encode('utf8')) <= 16*1024*1024, 'U_VALUE')
        return value
    if kind == 'binary':
        require(isinstance(value,(bytes,bytearray,memoryview)) and len(value) <= 16*1024*1024, 'U_VALUE')
        return bytes(value)
    if isinstance(value,str):
        try:
            value = datetime.fromisoformat(value) if kind=='datetime' else date.fromisoformat(value)
        except ValueError:
            raise Stop('U_VALUE') from None
    if kind=='datetime' and type(value) is date:
        value = datetime.combine(value, time.min)
    require((kind=='date' and type(value) is date) or
            (kind=='datetime' and type(value) is datetime and value.tzinfo is None), 'U_VALUE')
    return value


def _convert(row, columns, driver):
    return tuple(_value(v, c, driver) for v, c in zip(row,columns,strict=True))


def _key(row, keys):
    return tuple(row[i] for i in keys)


def _lookup(dst, cur, item, keys, wanted):
    cols = item['columns']
    names = [dst.statement(dst.quote(c['dst'])) for c in cols]
    table = dst.statement(dst.table(item['target'], item['owner']))
    params = [v for key in wanted for v in key]
    if len(keys)==1:
        where = names[keys[0]]+' IN ('+','.join(dst.bind(i) for i in range(len(params)))+')'
    else:
        where = ' OR '.join('('+' AND '.join(names[k]+'='+dst.bind(n*len(keys)+i)
                          for i,k in enumerate(keys))+')' for n in range(len(wanted)))
    cur.execute('SELECT '+','.join(names)+' FROM '+table+' WHERE '+where,tuple(params))
    found = {}
    for raw in cur:
        row = _convert(raw, cols, dst.driver)
        key = _key(row,keys)
        require(key in wanted and key not in found, 'U_COLLISION')
        found[key] = row
    return found


def _apply(dst, cur, item, keys, wanted, current, updates):
    names = [dst.statement(dst.quote(c['dst'])) for c in item['columns']]
    table = dst.statement(dst.table(item['target'],item['owner']))
    nonkeys = [i for i in range(len(names)) if i not in keys]
    inserts, changes = [], []
    for key, row in wanted.items():
        if key not in current:
            inserts.append(row)
        elif current[key] != row:
            require(updates, 'U_CONFLICT')
            changes.append(tuple(row[i] for i in nonkeys) + key)
    if inserts:
        marks = ','.join(dst.bind(i) for i in range(len(names)))
        cur.executemany('INSERT INTO '+table+' ('+','.join(names)+') VALUES ('+marks+')', inserts)
    if changes:
        assignment = ','.join(names[k]+'='+dst.bind(i) for i,k in enumerate(nonkeys))
        where = ' AND '.join(names[k]+'='+dst.bind(len(nonkeys)+i) for i,k in enumerate(keys))
        cur.executemany('UPDATE '+table+' SET '+assignment+' WHERE '+where,changes)
    return len(inserts),len(changes)


def _reader(src):
    if src.driver=='postgresql':
        return src.db.cursor(name='hs_'+uuid4().hex)
    if src.driver=='mysql':
        from pymysql.cursors import SSCursor
        return src.db.cursor(SSCursor)
    return src.db.cursor()


def _check(cancel):
    if cancel.is_set():
        raise Stop('U_STOP')


def _select(ep, item, side):
    source = side=='src'
    owner, name = (item['schema'],item['name']) if source else (item['owner'],item['target'])
    return ('SELECT '+','.join(ep.quote(c[side]) for c in item['columns'])+' FROM '+ep.table(name,owner))


def _serial(ep, statement, cap, cancel, convert):
    with closing(_reader(ep)) as reader:
        reader.execute(statement)
        while True:
            _check(cancel)
            batch=reader.fetchmany(cap)
            if not batch:
                return
            yield [convert(r) for r in batch]


def _scan(src, dst, item, opts, cap, cancel, update, verify, cfg, secrets, rows):
    cols = item['columns']
    keys = [i for i,c in enumerate(cols) if c['key']]
    cap = min(cap, 250, 800//len(keys))
    if any(c['write']=='binary' for c in cols):
        cap=min(cap,16)
    require(cap > 0, 'U_KEY')
    statement=_select(src,item,'src')
    def convert(row):
        return _convert(row,cols,dst.driver)
    ranges=[] if verify else parallel.ranges(src,item,rows,cfg['workers'])
    batches=(parallel.read(cfg,secrets,src,statement,ranges,cap,cancel,convert,_reader,update)
             if ranges else _serial(src,statement,cap,cancel,convert))
    added = changed = checked = 0
    with closing(batches),closing(dst.db.cursor()) as writer:
        for batch in batches:
            _check(cancel)
            wanted = {}
            for row in batch:
                key = _key(row, keys)
                require(key not in wanted, 'U_COLLISION')
                wanted[key] = row
            current = _lookup(dst, writer, item, keys, wanted)
            if verify:
                require(current == wanted, 'U_VERIFY')
                update(verified=len(batch))
            else:
                n, m = _apply(dst, writer, item, keys, wanted, current, opts['updates'])
                added += n
                changed += m
                update(snapshot=n+m, scanned=len(batch), batches=1)
            checked += len(batch)
    require(checked==rows, 'U_CHANGED')
    return added, changed, checked


def _row_digest(row):
    def canonical(v):
        if isinstance(v,Decimal):
            text=format(v,'f')
            return ('decimal',text.rstrip('0').rstrip('.') if '.' in text else text) if v else ('decimal','0')
        if isinstance(v,float) and not v:
            return 0.0
        return v
    return hashlib.sha256(repr(tuple(map(canonical,row))).encode('utf8')).digest()


def _keyless(src,dst,item,cap,cancel,update,verify,rows):
    """No synthesized identity or destructive refresh. Compare multiplicities, not row order."""
    cols=item['columns']
    def convert(row):
        return _convert(row,cols,dst.driver)
    cap=min(16 if any(c['write']=='binary' for c in cols) else 250,cap)
    if not verify:
        existing=parallel.count(dst,item['owner'],item['target'])
        if existing:
            require(existing==rows,'U_KEYLESS')
            return 0
        table=dst.statement(dst.table(item['target'],item['owner']))
        names=','.join(dst.statement(dst.quote(c['dst'])) for c in cols)
        stmt='INSERT INTO '+table+' ('+names+') VALUES ('+','.join(dst.bind(i) for i in range(len(cols)))+')'
        added=0
        with closing(dst.db.cursor()) as cur,closing(_serial(src,_select(src,item,'src'),cap,cancel,convert)) as batches:
            for batch in batches:
                cur.executemany(stmt,batch)
                update(snapshot=len(batch),scanned=len(batch),batches=1)
                added+=len(batch)
        require(added==rows,'U_CHANGED')
        return added

    # SQLite's unnamed temporary database spills hashes and counts only, never source rows.
    with closing(sqlite3.connect('')) as bag:
        bag.execute("CREATE TABLE bag(h BLOB PRIMARY KEY,n INTEGER NOT NULL) WITHOUT ROWID")
        for side,ep,sign in [('src',src,1),('dst',dst,-1)]:
            count=0
            with closing(_serial(ep,_select(ep,item,side),cap,cancel,convert)) as batches:
                for batch in batches:
                    counts=Counter(map(_row_digest,batch))
                    bag.executemany("INSERT INTO bag VALUES(?,?) ON CONFLICT(h) DO UPDATE SET n=n+excluded.n",
                                    ((h,sign*n) for h,n in counts.items()))
                    count+=len(batch)
            require(count==rows,'U_KEYLESS')
        require(not bag.execute("SELECT 1 FROM bag WHERE n<>0 LIMIT 1").fetchone(),'U_KEYLESS')
    update(verified=rows)


def _coverage(info,chosen,counts):
    cols=[c for t in chosen for c in t['columns']]
    selected={t['id'] for t in chosen}
    omitted=Counter(t.get('blocked','notSelected') for t in info['tables'] if t['id'] not in selected)
    return dict(tables=len(info['tables']), selected=len(chosen), completed=0,
                columns=sum(t['width'] for t in info['tables']),selectedColumns=len(cols),verifiedColumns=0,
                rows=sum(counts.values()), selectedRows=sum(counts[t['id']] for t in chosen),
                verifiedRows=0, extraRows=0, keyless=sum(t['keyless'] for t in chosen),
                rules=len({r for c in cols for r in c['rules']}),matchedColumns=sum(bool(c['rules']) for c in cols),
                excluded=dict(omitted), scopeKnown=bool(info['sourceScope'] and info['targetScope']),
                indexes=sum(p['kind']=='index' for p in info['structures']),
                foreignKeys=sum(p['kind']=='fk' for p in info['structures']),
                indexesApplied=0, foreignKeysApplied=0, structureKnown=not info['odbc'])


def _finish_objects(dst,parts,audit,opts,cancel,update):
    update(phase='constraints',activeWorkers=1)
    for kind,field in [('index','indexesApplied'),('fk','foreignKeysApplied')]:
        for obj in parts:
            _check(cancel)
            if obj['kind']!=kind or obj['status']=='unsupported':
                continue
            if obj['status']!='present' and not opts['relations']:
                continue
            if obj['status']=='ready':
                try:
                    with closing(dst.db.cursor()) as cur:
                        cur.execute(obj['ddl'])
                except Exception:
                    raise Stop('U_RELATION') from None
            audit[field]+=1
            update(coverage=dict(audit))
    if dst.driver=='sqlite' and opts['relations']:
        require(not dst.db.execute('PRAGMA foreign_key_check').fetchone(),'U_RELATION')


def execute(cfg, secrets, expected, opts, cancel, update):
    """Default: atomic data commit. Opt-in recovery: one commit per verified table."""
    try:
        with sql.pair(cfg, secrets, True) as (src, dst):
            info = planner.propose(cfg, src, dst, opts['keyless'])
            require(info['plan']==expected, 'U_STALE')
            by_id = {t['id']:t for t in info['tables'] if not t.get('blocked')}
            chosen = [by_id[i] for i in opts['ids']]
            parts=relations.selected(info,opts['ids'])
            update(phase='audit',activeWorkers=1)
            counts={}
            for t in info['tables']:
                _check(cancel)
                counts[t['id']]=parallel.count(src,t['schema'],t['name'])
            audit=_coverage(info,chosen,counts)
            update(coverage=dict(audit),estimatedRows=audit['selectedRows'])
            if opts['relations'] and dst.driver=='sqlite' and not opts['durable']:
                dst.db.execute('PRAGMA defer_foreign_keys=ON')
            created=0
            for item in chosen:
                _check(cancel)
                if item['ddl']:
                    require(item['id'] not in opts['resume'],'U_CHANGED')
                    with closing(dst.db.cursor()) as cur:
                        cur.execute(relations.create_sql(item,parts if opts['relations'] else []))
                    created+=1
                    update(created=created)
            added=changed=verified=0
            saved=[]
            for index,item in enumerate(chosen,1):
                _check(cancel)
                size=counts[item['id']]
                resume=item['id'] in opts['resume']
                update(phase='copy',partsTotal=0,partsDone=0,workingTables=[item['name']],activeWorkers=1,peakWorkers=1)
                if not resume:
                    if item['keyless']:
                        added+=_keyless(src,dst,item,cfg['cap'],cancel,update,False,size)
                    else:
                        n,m,_=_scan(src,dst,item,opts,cfg['cap'],cancel,update,False,cfg,secrets,size)
                        added+=n
                        changed+=m
                update(phase='compare',inserted=added,updatedRows=changed)
                if item['keyless']:
                    _keyless(src,dst,item,cfg['cap'],cancel,update,True,size)
                else:
                    _scan(src,dst,item,opts,cfg['cap'],cancel,update,True,cfg,secrets,size)
                actual=parallel.count(dst,item['owner'],item['target'])
                require(actual>=size,'U_VERIFY')
                audit['extraRows']+=actual-size
                verified+=size
                audit.update(verifiedRows=verified,completed=index,
                             verifiedColumns=audit['verifiedColumns']+len(item['columns']))
                _check(cancel)
                if opts['durable']:
                    dst.db.commit()
                    saved.append(item['id'])
                    update(checkpointIds=list(saved),commits=1,checkpointRows=verified)
                    if dst.driver=='sqlite':
                        dst.db.execute('BEGIN IMMEDIATE')
                update(completed=index,coverage=dict(audit))
            _check(cancel)
            if info['implicitDDL'] and opts['relations'] and any(p['status']=='ready' for p in parts):
                dst.db.commit()
                update(dataCommitted=True,commits=1)
            _finish_objects(dst,parts,audit,opts,cancel,update)
            _check(cancel)
            dst.db.commit()
            complete=(audit['completed']==audit['tables'] and audit['verifiedRows']==audit['rows'] and
                      audit['verifiedColumns']==audit['columns'] and not audit['extraRows'] and
                      audit['structureKnown'] and audit['indexesApplied']==audit['indexes'] and
                      audit['foreignKeysApplied']==audit['foreignKeys'])
            update(published=True,cycles=1,commits=1,activeWorkers=0,unchanged=verified-added-changed,
                   coverage=dict(audit),fullyCompleted=complete)
    except Stop as exc:
        if str(exc)!='U_STOP':
            raise
    finally:
        update(activeWorkers=0)
