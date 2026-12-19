"""Strict transactional applier shared by SQLite and MySQL. No driver required for local use."""
from __future__ import annotations

from collections import Counter
from contextlib import closing, suppress
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation, localcontext
import random
import re
import sqlite3
import time

TABLES = ('hs_parent', 'hs_child')
FIELDS = {
    name: ('id',) + (('parent_id',) if name == 'hs_child' else ())
    + ('label', 'amount', 'occurred', 'tick') for name in TABLES
}
ZERO = '0' * 20

class Stop(Exception):
    """Manual intervention required. Never retry a deterministic data error."""

def require(test, reason):
    if not test:
        raise Stop(reason)

def mark(n):
    require(type(n) is int and 0 <= n < 2**80, 'INVALID_POSITION')
    return f'{n:020x}'

def check_mark(s):
    require(isinstance(s, str) and re.fullmatch('[0-9a-f]{20}', s), 'INVALID_POSITION')
    return s

def money(value):
    require(isinstance(value, (int, Decimal, str)) and type(value) is not bool, 'DECIMAL_TYPE')
    try:
        with localcontext() as ctx:
            ctx.prec = 32
            n = Decimal(value)
            require(n.is_finite() and abs(n) < 10**15, 'DECIMAL_RANGE')
            rounded = n.quantize(Decimal('0.0001'))
            require(rounded == n, 'SCALE_LOSS')
            return format(rounded if n else abs(rounded), 'f')
    except (ValueError, InvalidOperation) as exc:
        raise Stop('INVALID_DECIMAL') from exc

def split_time(value):
    # UTC by contract. No implicit timezone or rounding. Keep the seventh digit.
    require(isinstance(value, str) and re.fullmatch(
        r'[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{7}', value), 'TIME_FORMAT')
    try:
        d = datetime.fromisoformat(value[:-1])
    except ValueError as exc:
        raise Stop('INVALID_DATE') from exc
    require(d.year >= 1000, 'TIME_RANGE')
    return d.isoformat(' ', timespec='microseconds'), int(value[-1])

def canonical(table, row):
    """Source tuple -> exact target tuple. Accept only the two declared profiles."""
    require(table in TABLES and len(row) == len(FIELDS[table])-1, 'SHAPE')
    *ids, label, amount, stamp = row
    for n in ids:
        require(type(n) is int and -(2**63) <= n < 2**63, 'BIGINT_RANGE')
    require(isinstance(label, str), 'INVALID_LABEL')
    try:
        require(len(label.encode('utf-16-le', 'strict')) <= 200, 'TEXT_WIDTH')
        require(label.encode('utf-8').decode('utf-8') == label, 'TEXT_ENCODING')
    except UnicodeError as exc:
        raise Stop('TEXT_ENCODING') from exc
    return (*ids, label, money(amount), *split_time(stamp))

def normalized(row):
    if row is None:
        return None
    *head, amount, when, tick = tuple(row)
    if isinstance(when, datetime):
        when = when.isoformat(' ', timespec='microseconds')
    require(type(tick) is int and 0 <= tick <= 9, 'TIME_TICK')
    return (*head, money(amount), when, tick)

@dataclass(frozen=True)
class Event:
    table: str
    seq: int
    before: tuple | None
    after: tuple | None

@dataclass(frozen=True)
class Commit:
    position: str
    events: tuple[Event, ...]

@dataclass(frozen=True)
class Window:
    previous: str
    end: str
    contract: str
    commits: tuple[Commit, ...]

def reduce_changes(events):
    """Check every before image and fold multiple writes to the same PK, within one commit."""
    chains, last = {}, {}
    for e in sorted(events, key=lambda x: x.seq):
        require(e.table in TABLES and e.seq >= 0, 'INVALID_EVENT')
        old = canonical(e.table, e.before) if e.before is not None else None
        new = canonical(e.table, e.after) if e.after is not None else None
        require(old or new, 'EMPTY_CHANGE')
        require(not old or not new or old[0] == new[0], 'KEY_CHANGE')
        k = (e.table, (old or new)[0])
        if k in chains:
            require(e.seq > last[k] and chains[k][1] == old, 'BROKEN_ROW_HISTORY')
            chains[k] = (chains[k][0], new)
        else:
            chains[k] = (old, new)
        last[k] = e.seq
    return chains

def priority(item):
    # Add/update parents, delete children, add/update children, then delete parents.
    (table, key), (_, after) = item
    return ((3 if after is None else 0) if table == TABLES[0]
            else (1 if after is None else 2), key)

def query(c, sql, args=(), mysql=False):
    return c.execute(sql.replace('?', '%s') if mysql else sql, args)

def current(c, table, key, mysql):
    cols = ','.join(FIELDS[table])
    query(c, f'SELECT {cols} FROM {table} WHERE id=?' + (' FOR UPDATE' if mysql else ''), (key,), mysql)
    return normalized(c.fetchone())

def write_row(c, table, key, old, new, mysql):
    fields = FIELDS[table]
    if old == new:
        return
    if new is None:
        query(c, f'DELETE FROM {table} WHERE id=?', (key,), mysql)
    else:
        if table == TABLES[0]:
            query(c, 'SELECT id FROM hs_parent WHERE label=? AND id<>?' +
                  (' FOR UPDATE' if mysql else ''), (new[1], key), mysql)
            require(c.fetchone() is None, 'COLLATION_COLLISION')
        if old is None:
            sql = f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})"
            query(c, sql, new, mysql)
        else:
            assigns = ','.join(f'{k}=?' for k in fields[1:])
            query(c, f'UPDATE {table} SET {assigns} WHERE id=?', new[1:] + (key,), mysql)
    require(current(c, table, key, mysql) == new, 'READBACK_MISMATCH')

def read_state(c, lock=False):
    c.execute('SELECT pos,contract FROM hs_state WHERE slot=1'+(' FOR UPDATE' if lock else ''))
    state = c.fetchone()
    require(state is not None, 'NEED_BOOTSTRAP')
    return tuple(state)

def apply(conn, window, *, mysql=False, hook=None):
    """One bounded window per target transaction. A replay at the same checkpoint is a no-op."""
    require(check_mark(window.previous) <= check_mark(window.end), 'BACKWARD_WINDOW')
    last = window.previous
    for tx in window.commits:
        require(last < check_mark(tx.position) <= window.end and tx.events, 'COMMIT_ORDER')
        last = tx.position
    stats = Counter()
    with closing(conn.cursor()) as c:
        try:
            c.execute('START TRANSACTION' if mysql else 'BEGIN IMMEDIATE')
            pos, contract = read_state(c, mysql)
            require(window.contract == contract, 'REPLAN')
            if pos == window.end:
                conn.rollback()
                return {'replayed': 1}
            require(pos == window.previous, 'STALE_WINDOW')
            for tx in window.commits:
                changes = reduce_changes(tx.events)
                for (table, key), (old, new) in sorted(changes.items()):
                    existing = current(c, table, key, mysql)
                    require(old == existing, 'KEY_CONFLICT' if old is None else 'BEFORE_MISMATCH')
                for (table, key), (old, new) in sorted(changes.items(), key=priority):
                    write_row(c, table, key, old, new, mysql)
                    stats['changed_keys'] += int(old != new)
                    if hook:
                        hook('row', c)
                stats['events'] += len(tx.events)
                stats['commits'] += 1
            if hook:
                hook('before_checkpoint', c)
            query(c, 'UPDATE hs_state SET pos=? WHERE slot=1 AND pos=?',
                  (window.end, pos), mysql)
            require(c.rowcount == 1, 'STALE_WINDOW')
            if hook:
                hook('before_commit', c)
            conn.commit()
            if hook:
                hook('after_commit', c)
            return dict(stats)
        except BaseException:
            with suppress(Exception):
                conn.rollback()
            raise

def transient(exc):
    if isinstance(exc, Stop):
        return False
    if isinstance(exc, sqlite3.OperationalError):
        return 'locked' in str(exc).lower() or 'busy' in str(exc).lower()
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    code = exc.args[0] if exc.args else ''
    return code in (1205, 1213, 2006, 2013, 2003, '40001', 'HYT00', 'HYT01') or str(code).startswith('08')

def retry(call, attempts=5, base=.02, on_retry=None):
    require(1 <= attempts <= 20 and base >= 0, 'RETRY_LIMIT')
    for n in range(attempts):
        try:
            return call()
        except Exception as exc:
            if not transient(exc) or n+1 == attempts:
                raise
            if on_retry:
                on_retry(exc)
            time.sleep(random.uniform(.5, 1) * min(2, base * 2**n))

def reconcile(expected, actual):
    """Merge-join two sorted, unique, canonical row streams in constant extra space."""
    a,b = iter(expected), iter(actual)
    x,y = next(a,None),next(b,None)
    result = dict(missing=0, extra=0, different=0, matched=0)
    while x is not None or y is not None:
        if y is None or (x is not None and x[0] < y[0]):
            result['missing'] += 1
            x = next(a,None)
        elif x is None or y[0] < x[0]:
            result['extra'] += 1
            y = next(b,None)
        else:
            result['matched' if x == y else 'different'] += 1
            x,y = next(a,None), next(b,None)
    return result
