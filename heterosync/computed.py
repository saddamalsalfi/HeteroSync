"""Catalog-only cost hints and job-local evidence for expensive SQL Server projections."""
from collections import defaultdict
from contextlib import closing
from dataclasses import replace
import hashlib
import sqlite3

from .engine import require
from . import window_projection
from .schema_parallel import check, integer_key, Part


def annotate(src,tables,mode):
    """Hints are deliberately separate from the existing replica/approval fingerprints."""
    if not any(col.get('computed') for t in tables.values() for col in t['columns']):
        return
    with closing(src.cursor()) as c:
        computed = list(c.execute("""
            SELECT cc.object_id,cc.column_id,cc.name,cc.is_persisted,cc.definition
            FROM sys.computed_columns cc JOIN sys.tables t ON t.object_id=cc.object_id
            WHERE t.is_ms_shipped=0"""))
        # Follow only table-column → function/view and module → object edges.
        # Never evaluate expressions or return module source text to the UI.
        edges = list(c.execute("""
            SELECT DISTINCT d.referencing_id,d.referencing_minor_id,d.referenced_id,
                   RTRIM(o.type),SCHEMA_NAME(o.schema_id),o.name
            FROM sys.sql_expression_dependencies d
            JOIN sys.objects s ON s.object_id=d.referencing_id
            LEFT JOIN sys.objects o ON o.object_id=d.referenced_id
            WHERE s.is_ms_shipped=0 AND d.referencing_class=1 AND d.referenced_class=1
              AND (s.type IN ('FN','FS','IF','TF','FT','V')
                OR (s.type='U' AND d.referencing_minor_id>0))
              AND (d.referenced_id IS NULL OR d.referenced_id<>d.referencing_id)"""))
    analyze(tables,[tuple(r[:4]) for r in computed],edges,mode)
    window_projection.inspect(src,tables,computed,edges)
    cost_hints(src,tables)


def analyze(tables,computed,edges,mode):
    roots = defaultdict(list)
    graph = defaultdict(list)
    for parent,minor,child,kind,schema,name in edges:
        node = child,kind,(schema or '')+'.'+(name or '')
        if parent in tables:
            roots[parent,minor].append(node)
        else:
            graph[parent].append(node)
    for oid,cid,column,persisted in computed:
        t = tables.get(oid)
        if not t:
            continue
        info = t.setdefault('evaluation',dict(runtime=[],persisted=[],modules=[],references=[],unknown=False))
        info['persisted' if persisted else 'runtime'].append(column)
        stack = list(roots[oid,cid])
        if not persisted:
            info.setdefault('functions',{})[column] = sorted({
                name for _,kind,name in stack if kind in ('FN','FS','IF','TF','FT')
            })
        seen = set()
        while stack:
            node,kind,name = stack.pop()
            if node is None or not kind:
                info['unknown'] = True
                continue
            if node in seen:
                continue
            seen.add(node)
            if kind=='U':
                info['references'].append(name)
            elif kind in ('FN','FS','IF','TF','FT','V'):
                info['modules'].append(name)
                stack.extend(graph[node])
            else:
                info['unknown'] = True
    for t in tables.values():
        info = t.get('evaluation')
        if not info:
            continue
        for k in ('runtime','persisted','modules','references'):
            info[k] = sorted(set(info[k]))
        # Relative scheduling hints, not measured CPU or elapsed time.
        calls = sum(len(v) for v in info.get('functions',{}).values())
        recursive_read = t['schema']+'.'+t['name'] in info['references']
        info['weight'] = min(64,1+len(info['runtime'])+calls*(8 if recursive_read else 3))
        t['snapshotCheck'] = bool(info['runtime']) and mode=='snapshot'


def cost_hints(src,tables):
    """Optional averages from this database's plan cache, never a job attribution."""
    eligible = [t for t in tables.values() if functions(t)]
    if not eligible:
        return
    try:
        with closing(src.cursor()) as c:
            stats = {s+'.'+f:(int(cpu)//n,int(reads)//n) for s,f,n,cpu,reads in c.execute("""
                SELECT OBJECT_SCHEMA_NAME(object_id),OBJECT_NAME(object_id),
                       SUM(execution_count),SUM(total_worker_time),SUM(total_logical_reads)
                FROM sys.dm_exec_function_stats
                WHERE database_id=DB_ID() AND execution_count>0 GROUP BY object_id""")
                     if s and f and n}
    except Exception:
        # VIEW SERVER PERFORMANCE STATE is optional; preserve catalog-only weights.
        return
    for t in eligible:
        e = t['evaluation']
        costs = [dict(name=name,cpuUs=stats[name][0],reads=stats[name][1])
                 for name in functions(t) if name in stats]
        if costs:
            e['costs'] = sorted(costs,key=lambda r:-r['cpuUs'])
            e['weight'] = min(64,e['weight']+sum(r['cpuUs'] for r in costs)//1000)


def activate(src,tables,stop,progress):
    """Only after authorization and plan revalidation. Never write during this check."""
    accepted = grouped = joined = rejected = samples = 0
    for t in tables:
        e = t.get('evaluation',{})
        t.pop('useWindow',None)
        t.pop('useGroup',None)
        t.pop('useLookup',None)
        lookup = bool(e.get('lookups'))
        group = bool(e.get('aggregates'))
        if not (lookup or group or e.get('balances')):
            continue
        check(stop)
        progress(phase='probe',workingTables=[t['schema']+'.'+t['name']],
                 candidateFunctions=functions(t),windowColumns=[],groupColumns=[],lookupColumns=[])
        try:
            n = window_projection.probe(src,t,stop,grouped=group,lookup=lookup)
        except Exception as exc:
            # Driver errors in this optional SELECT may indicate missing SELECT
            # permissions on a dependency. Do not suppress cancellation or bugs.
            import pyodbc
            if not isinstance(exc,pyodbc.Error):
                raise
            n = 0
        check(stop)
        if n:
            t['useLookup' if lookup else 'useGroup' if group else 'useWindow'] = True
            joined += int(lookup)
            grouped += int(group)
            accepted += int(not (lookup or group))
            samples += n
        else:
            rejected += 1
        progress(windowTables=accepted,groupTables=grouped,lookupTables=joined,nativeFallbacks=rejected,probeRows=samples)
    if accepted or grouped or joined or rejected:
        progress(workingTables=[],candidateFunctions=[],windowColumns=[],groupColumns=[],lookupColumns=[])


def functions(t):
    e = t.get('evaluation',{})
    projected = e.get('balances',{}) if t.get('useWindow') else {}
    if t.get('useGroup'):
        projected = e['aggregates']
    if t.get('useLookup'):
        projected = e['lookups']
    return sorted({f for col,items in e.get('functions',{}).items()
                   if col not in projected for f in items})


class Evidence:
    """Per-range count and fingerprint. No values are retained beyond a fetch block."""
    def __init__(self,table,stop):
        self.stop = stop
        self.count = 0
        self.sha = hashlib.sha256()
        self.db = None
        if not integer_key(table):
            # Order is not portable for character/composite keys. Sort fixed-size
            # digests in a private temporary database; duplicates remain distinct.
            self.db = sqlite3.connect('')
            self.db.execute('CREATE TABLE rows_seen(h BLOB NOT NULL)')
            self.db.execute('CREATE INDEX sorted_digest ON rows_seen(h)')

    def add(self,rows):
        from .schema_sync import row_digest
        check(self.stop)
        self.count += len(rows)
        if self.db is None:
            for row in rows:
                self.sha.update(row_digest(row))
        else:
            self.db.executemany('INSERT INTO rows_seen VALUES(?)',((row_digest(r),) for r in rows))

    def finish(self):
        check(self.stop)
        if self.db is not None:
            for i,(value,) in enumerate(self.db.execute('SELECT h FROM rows_seen ORDER BY h')):
                if i%1024==0:
                    check(self.stop)
                self.sha.update(value)
        return self.count,self.sha.digest()

    def close(self):
        if self.db is not None:
            self.db.close()


def part_key(part):
    return part.table['id'],part.low,part.high


def attach(tasks,evidence):
    """A preflight reading may cover the entire table even when copying was split."""
    whole = set()
    used = set()
    result = []
    for part in tasks:
        oid = part.table['id']
        if oid in whole:
            continue
        if (oid,None,None) in evidence:
            part = Part(part.table)
            whole.add(oid)
        key = part_key(part)
        if key in evidence:
            part = replace(part,expected=evidence[key])
            used.add(key)
        result.append(part)
    require(used==set(evidence),'SCHEMA_PARITY')
    return result
