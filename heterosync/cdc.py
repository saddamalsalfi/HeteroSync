"""A bounded SQL Server 2022 CDC reader for the two lab capture instances."""
from __future__ import annotations
from collections import defaultdict
from .engine import TABLES, Event, Commit, Window, ZERO, require, check_mark

def projection(t):
    # Driver datetime conversion would otherwise lose the seventh digit.
    ids = 'id,parent_id,' if t == TABLES[1] else 'id,'
    return ids + """label,amount,CONVERT(varchar(19),occurred,120)+'.'+
        RIGHT('0000000'+CONVERT(varchar(7),DATEPART(nanosecond,occurred)/100),7)"""

def hexb(value):
    require(isinstance(value, (bytes,bytearray)) and len(value)==10, 'BAD_CDC_POSITION')
    return bytes(value).hex()

def bounds(pos,high,next_lsn,floors):
    check_mark(pos)
    require(check_mark(high) >= pos and high!=ZERO, 'SOURCE_REWIND')
    require(len(floors)==2 and all(check_mark(x)!=ZERO for x in floors), 'CDC_UNAVAILABLE')
    require(check_mark(next_lsn)>pos, 'NEXT_LSN')
    require(next_lsn >= max(floors), 'RETENTION_GAP')

def assemble(previous, high, contract, rows, cap):
    """(LSN, seqval, operation, table, source_tuple). Only accept complete transactions."""
    require(1 <= cap <= 100000, 'CAP')
    rows = sorted(rows, key=lambda x:(x[0],x[1],x[3],x[4][0],x[2]))
    for pos,seq,op,t,data in rows:
        require(check_mark(previous)<check_mark(pos)<=check_mark(high), 'WINDOW_RANGE')
        require(t in TABLES and op in (1,2,3,4), 'CDC_OPERATION')
    if len(rows)>cap:
        boundary = rows[cap][0]
        rows = [r for r in rows[:cap] if r[0] < boundary]
        require(rows,'OVERSIZE_TRANSACTION')
        high = rows[-1][0]
    groups = defaultdict(dict)
    for lsn,seq,op,t,data in rows:
        group = groups[lsn].setdefault((seq,t,data[0]),{})
        require(op not in group,'DUPLICATE_IMAGE')
        group[op] = data
    commits = []
    for lsn,events in groups.items():
        items = []
        for (seq,t,_),pair in events.items():
            require(set(pair) in ({1},{2},{3,4}), 'INCOMPLETE_IMAGE')
            items.append(Event(t,seq,pair.get(1,pair.get(3)),pair.get(2,pair.get(4))))
        commits.append(Commit(lsn,tuple(items)))
    return Window(previous,high,contract,tuple(commits))

def floors(c):
    return tuple(hexb(c.execute('SELECT sys.fn_cdc_get_min_lsn(?)','dbo_'+t).fetchone()[0])
                 for t in TABLES)

def read(c, previous, contract, cap=512):
    require(type(cap) is int and 1<=cap<=100000, 'CAP')
    base = bytes.fromhex(check_mark(previous))
    hi,lo = c.execute('SELECT sys.fn_cdc_get_max_lsn(),sys.fn_cdc_increment_lsn(?)',base).fetchone()
    high,first = hexb(hi),hexb(lo)
    bounds(previous,high,first,floors(c))
    if high==previous:
        return Window(previous,high,contract,())
    rows=[]
    for t in TABLES:
        # Each arm yields at most cap+1 images. Discard the entire boundary LSN on overflow.
        q = f"""SELECT TOP ({cap+1}) __$start_lsn,__$seqval,__$operation,{projection(t)}
            FROM cdc.fn_cdc_get_all_changes_dbo_{t}(?,?,'all update old')
            ORDER BY __$start_lsn,__$seqval,id,__$operation"""
        for row in c.execute(q,bytes(lo),bytes(hi)):
            rows.append((hexb(row[0]),int(hexb(row[1]),16),int(row[2]),t,tuple(row[3:])))
    bounds(previous,high,first,floors(c))
    return assemble(previous,high,contract,rows,cap)

def fence(c, token):
    """Lookup a newly written, retained, unique barrier, after the operator paused writers."""
    import uuid
    require(str(uuid.UUID(token))==token.lower(), 'BAD_GATE')
    rows = c.execute("""SELECT __$start_lsn FROM cdc.fn_cdc_get_all_changes_dbo_hs_gate(
       sys.fn_cdc_get_min_lsn(N'dbo_hs_gate'),sys.fn_cdc_get_max_lsn(),'all')
       WHERE token=? AND __$operation=2""",token).fetchall()
    require(len(rows)==1,'GATE_NOT_CAPTURED')
    return hexb(rows[0][0])
