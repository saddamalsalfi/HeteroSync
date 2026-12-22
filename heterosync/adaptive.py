"""Scheduling, low-frequency diagnostics and rolling telemetry for schema jobs."""
from collections import Counter, deque
from contextlib import closing
from math import ceil
from time import monotonic


def weight(t):
    info = t.get('evaluation',{})
    cost = info.get('weight',1)
    if t.get('useWindow') or t.get('useGroup') or t.get('useLookup'):
        # One set-based pass, plus any remaining scalar functions.
        optimized = info['lookups' if t.get('useLookup') else 'aggregates' if t.get('useGroup') else 'balances']
        cost = 2 + 3*max(0,len(info['runtime'])-len(optimized))
    return cost


class WorkQueue:
    """Re-prioritize waiting ranges using observed wall time, without changing coverage."""
    def __init__(self,tasks):
        self.pending = deque(tasks)
        self.sizes = Counter(p.table['id'] for p in tasks)
        self.seconds = {}
        self.unit = None

    def __bool__(self):
        return bool(self.pending)

    def estimate(self,p):
        t = p.table
        units = 1 if p.expected is not None else weight(t)
        return units*max(t['rows'],1)/self.sizes[t['id']]

    def score(self,p):
        return self.seconds.get(p.table['id'],self.estimate(p)*(self.unit or 1))

    def take(self):
        return self.pending.popleft()

    def observe(self,p,elapsed):
        if not self.pending or elapsed < .01:
            return
        oid = p.table['id']
        if self.unit is None:
            self.unit = elapsed/self.estimate(p)
        if self.sizes[oid] > 1:
            self.seconds[oid] = (self.seconds.get(oid,elapsed)+elapsed)/2
            self.pending = deque(sorted(self.pending,key=self.score,reverse=True))


def labels(tables):
    from .computed import functions
    candidates, columns, grouped, joined = set(),set(),set(),set()
    for t in tables:
        candidates.update(functions(t))
        if t.get('useWindow'):
            columns.update(t['evaluation']['balances'])
        if t.get('useGroup'):
            grouped.update(t['evaluation']['aggregates'])
        if t.get('useLookup'):
            joined.update(t['evaluation']['lookups'])
    return dict(candidateFunctions=sorted(candidates)[:16],windowColumns=sorted(columns)[:16],
                groupColumns=sorted(grouped)[:16],lookupColumns=sorted(joined)[:16])


class WorkerObserver:
    """Only job-owned SPIDs, no query text, data or global function statistics."""
    def __init__(self,src):
        self.src = src
        self.next = 0
        self.last = set()

    def sample(self,ids,allowed):
        ids = sorted(i for i in ids if i)
        allowed = set(allowed)
        if not ids or not allowed or self.src is None:
            self.last.clear()
        elif monotonic() >= self.next:
            self.next = monotonic()+2
            try:
                with closing(self.src.cursor()) as c:
                    rows = c.execute("""
                        SELECT OBJECT_SCHEMA_NAME(q.objectid),OBJECT_NAME(q.objectid)
                        FROM sys.dm_exec_requests r CROSS APPLY sys.dm_exec_sql_text(r.sql_handle) q
                        WHERE r.database_id=DB_ID() AND q.dbid=DB_ID()
                          AND r.session_id IN ("""+','.join('?' for _ in ids)+')',*ids)
                    self.last = {s+'.'+n for s,n in rows if s and n}
            except Exception:
                # Optional DMV access. Restricted accounts keep static hints.
                self.src = None
                self.last.clear()
        return sorted(self.last & allowed)


class PhaseRate:
    """Monotonic, phase-local, bounded history; no stale ETA while a fetch stalls."""
    window = 15

    def __init__(self,now):
        self.points = deque([(now,0)])
        self.count = 0
        self.last = now
        self.start = now

    def add(self,now,n):
        if n <= 0:
            return
        self.count += n
        self.last = now
        # Keep one cumulative observation per quarter second plus the origin.
        if len(self.points)>1 and int(now*4)==int(self.points[-1][0]*4):
            self.points.pop()
        self.points.append((now,self.count))
        self.trim(now)

    def trim(self,now):
        while len(self.points)>1 and self.points[1][0] <= now-self.window:
            self.points.popleft()

    def metrics(self,now,total):
        self.trim(now)
        rate = eta = None
        if now-self.start >= 2:
            start,count = self.points[0]
            span = min(self.window,now-start)
            if now-self.last >= self.window:
                rate = 0
            elif span >= 1:
                rate = (self.count-count)/span
            if rate and total>self.count and now-self.start>=5 and now-self.last<5:
                eta = ceil((total-self.count)/rate)
        return dict(recentRate=round(rate,1) if rate is not None else None,etaSeconds=eta,
                    sampleSeconds=min(self.window,int(now-self.start)))
