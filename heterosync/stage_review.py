"""Read-only classification of an interrupted schema snapshot. Names never grant ownership."""
import re
from contextlib import closing
import sqlite3
import uuid

from .engine import require
from .adaptive import labels
from .schema_parallel import check, Part
from .schema_plan import PREFIX, create_sql, digest, my, names_sql


def classify(current, tables):
    """Accept a single unambiguous set of pre-constraint staging names, or nothing."""
    if not current:
        return None
    prefix = None
    ids = []
    for name,kind in current.items():
        if kind!=('BASE TABLE','InnoDB'):
            return None
        m = re.fullmatch('('+re.escape(PREFIX)+r'[0-9a-f]{16}_)([1-9][0-9]{0,9})',name)
        if not m or (prefix and m[1]!=prefix):
            return None
        prefix = m[1]
        oid = int(m[2])
        if oid not in tables:
            return None
        ids.append(oid)
    return dict(prefix=prefix,objects=sorted(ids))


def inspect(cursor,current,tables):
    group = classify(current,tables)
    if not group:
        return None
    cursor.execute("""SELECT
        IS_USED_LOCK(CONCAT('hs:',LEFT(SHA2(DATABASE(),256),48))) IS NULL OR
        IS_USED_LOCK(CONCAT('hs:',LEFT(SHA2(DATABASE(),256),48)))=CONNECTION_ID(),
        (SELECT COUNT(*) FROM information_schema.triggers WHERE trigger_schema=DATABASE()),
        (SELECT COUNT(*) FROM information_schema.referential_constraints
         WHERE constraint_schema=DATABASE() OR unique_constraint_schema=DATABASE())""")
    unlocked,triggers,foreign = cursor.fetchone()
    if not unlocked or triggers or foreign:
        return None
    definitions = []
    for name in sorted(current):
        cursor.execute('SHOW CREATE TABLE '+my(name))
        definitions.append(digest(cursor.fetchone()[1]))
    return dict(group,signature=digest(definitions))


def previous_job(history,plan):
    """Old versions wrote the plan and approved table count before the first DDL."""
    for job in history:
        if (job.get('src'),job.get('dst'))!=(plan['source'],plan['target']):
            continue
        group = plan['diff']['group']
        if (job.get('adapter')!='schema' or job.get('action') not in ('bootstrap','resume')
                or job.get('status') not in ('interrupted','failed','stopped')
                or job.get('published') or job.get('stagePrefix',group['prefix'])!=group['prefix']
                or job.get('originalPlan',job.get('plan'))!=plan['emptyPlan']):
            return []
        # Legacy history did not record selected IDs. Never guess a subset.
        all_ids = {t['id'] for t in plan['tables']}
        approved = job.get('approvedIds', sorted(all_ids))
        if (len(approved)!=job.get('total') or len(set(approved))!=len(approved)
                or not set(group['objects'])<=set(approved)<=all_ids):
            return []
        return sorted(approved)
    return []


def verify_definition(c,t,name):
    """Compare canonical server DDL with a session-private reconstruction, not just names."""
    probe = '_hs_check_'+uuid.uuid4().hex
    c.execute(create_sql(t,probe,temporary=True))
    try:
        c.execute('SHOW CREATE TABLE '+my(probe))
        expected = c.fetchone()[1].replace('CREATE TEMPORARY TABLE ','CREATE TABLE ',1)
        expected = expected.replace(my(probe),my(name),1)
        c.execute('SHOW CREATE TABLE '+my(name))
        require(c.fetchone()[1]==expected,'STAGE_DEFINITION')
    finally:
        c.execute('DROP TEMPORARY TABLE '+my(probe))


def absent_batches(src,dst,t,name,cap,stop):
    """Only unmatched source occurrences, including duplicate rows without a key."""
    from pymysql.cursors import SSCursor
    from .schema_sync import batches, row_digest, source_rows
    with closing(sqlite3.connect('')) as counts:
        counts.execute('CREATE TABLE seen(h BLOB PRIMARY KEY,n INTEGER NOT NULL) WITHOUT ROWID')
        with closing(dst.cursor(SSCursor)) as cur:
            fields = names_sql(col['name'] for col in t['columns'])
            cur.execute('SELECT '+fields+' FROM '+my(name))
            for rows in batches(cur,cap,stop):
                counts.executemany('INSERT INTO seen VALUES(?,1) ON CONFLICT(h) DO UPDATE SET n=n+1',
                                   ((row_digest(row),) for row in rows))
        for rows in source_rows(src,t,cap,stop):
            missing = []
            for row in rows:
                cur = counts.execute('UPDATE seen SET n=n-1 WHERE h=? AND n>0',(row_digest(row),))
                if not cur.rowcount:
                    missing.append(row)
            if missing:
                yield missing
        require(not counts.execute('SELECT 1 FROM seen WHERE n>0 LIMIT 1').fetchone(),'STAGE_CONFLICT')


def recover(src,dst,c,tables,names,objects,cap,stop,progress,evidence=None):
    """Finish every preflight before the first business-row INSERT. Never replace existing rows."""
    from .schema_sync import insert_batches, verify
    evidence = {} if evidence is None else evidence
    originals = [t for t in tables if t['id'] in objects]
    require(len(originals)==len(objects),'REPLAN')
    progress(phase='recover',completed=0,checking=len(objects))
    matches = 0
    empty = set()
    incomplete = []
    for i,t in enumerate(originals,1):
        check(stop)
        name = names[t['id']]
        progress(checkTable=t['schema']+'.'+t['name'],checkRows=0,checkEstimate=t['rows'],
                 checkComputed=t.get('evaluation',{}).get('runtime',[]),**labels([t]))
        verify_definition(c,t,name)
        check(stop)
        # No retained values to validate in an empty stage. Do not evaluate
        # potentially expensive source computed columns just to count holes.
        c.execute('SELECT 1 FROM '+my(name)+' LIMIT 1')
        if c.fetchone() is None:
            empty.add(t['id'])
        else:
            counts = verify(src,dst,t,name,cap,stop,on_read=lambda n:progress(checkRows=n),
                            capture=evidence)
            require(not counts['extra'] and not counts['different'],'STAGE_CONFLICT')
            matches += counts['matched']
            if counts['missing']:
                incomplete.append((t,counts['missing']))
        progress(completed=i,reusedRows=matches,reusedTables=i-len(incomplete)-len(empty),
                 deferredEmpty=len(empty))
    check(stop)
    for t,missing in incomplete:
        check(stop)
        name = names[t['id']]
        progress(phase='repair',repairTotal=missing,workingTables=[t['schema']+'.'+t['name']],**labels([t]))
        dst.begin()
        try:
            rows = absent_batches(src,dst,t,name,cap,stop)
            with closing(rows):
                added = insert_batches(c,t,name,rows,progress)
            require(added==missing,'STAGE_CONFLICT')
            proof = evidence.get((t['id'],None,None))
            result = verify(src,dst,t,name,cap,stop,part=Part(t,expected=proof))
            require(not any(result[k] for k in ('missing','extra','different')),'STAGE_CONFLICT')
            check(stop)
            dst.commit()
        except BaseException:
            dst.rollback()
            raise
    progress(workingTables=[],candidateFunctions=[],windowColumns=[],groupColumns=[])
    return empty,sum(n for _,n in incomplete)
