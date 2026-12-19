"""Import a frozen World Bank series and measure a real snapshot plus historical CDC."""
from collections import defaultdict
from contextlib import closing, contextmanager
import csv
from datetime import datetime
import hashlib
import io
import os
import json
import re
import time
import zipfile

from . import live_mysql80 as live
from .engine import require
from .local_pair import OUT, EPOCH, DB, save, utc, gate, drain, check

DATA = OUT / 'SP.POP.TOTL.zip'
DIGEST = '49c4d1d14aca1ec98f91ae420efcf8294f47455226e6cc0fb1d3fd58daba68bd'
URL = 'https://api.worldbank.org/v2/en/indicator/SP.POP.TOTL?downloadformat=csv'
INDICATOR = 'SP.POP.TOTL'
PLAN = os.getenv('HS_LOCAL_PLAN', '')
CUTOFF, END = 2019, 2025


def key(code):
    # Stable positive base-27 key, independent of alphabetical ordering or release.
    require(re.fullmatch('[A-Z]{3}', code), 'BAD_ECONOMY_CODE')
    a, b, c = (ord(ch)-64 for ch in code)
    return (a * 27 + b) * 27 + c


def dataset():
    require(hashlib.sha256(DATA.read_bytes()).hexdigest() == DIGEST, 'DATA_HASH')
    with zipfile.ZipFile(DATA) as z:
        def infile(prefix):
            filename, = [f for f in z.namelist() if f.startswith(prefix)]
            return io.StringIO(z.read(filename).decode('utf-8-sig'), newline='')
        metadata = {r['Country Code']: r for r in csv.DictReader(infile('Metadata_Country_'))
                    if r['Region'].strip()}
        stream = infile('API_SP.POP.TOTL_')
        header = [next(stream) for _ in range(4)]
        require('2026-12-16' in header[2], 'RELEASE')
        series = {}
        for r in csv.DictReader(stream):
            code = r['Country Code']
            if code not in metadata:
                continue  # Exclude World, regions, lending/income groups and other aggregates.
            values = {int(y): int(v) for y, v in r.items() if y.isdigit() and v}
            require(code not in series and r['Indicator Code'] == INDICATOR
                    and min(values.values()) > 0 and min(values) >= 1960
                    and all(y in values for y in range(CUTOFF, END+1))
                    and max(values) == END, 'DATA_CONTRACT')
            series[code] = (r['Country Name'], values)
    require(set(series) == set(metadata) and len(series) == 217 and
            sum(len(v) for _, v in series.values()) == 14292, 'DATA_COUNTS')
    return {code: (metadata[code], *series[code]) for code in sorted(series)}


def stamp(year):
    # July 1 represents a midyear estimate, not a collection/publication timestamp.
    return datetime(year, 7, 1)


def records(data, last):
    parents = [(key(k), name, pop[last], stamp(last)) for k, (_, name, pop) in data.items()]
    children = [(key(k)*10000+y, key(k), INDICATOR, value, stamp(y))
                for k, (_, _, pop) in data.items() for y, value in sorted(pop.items()) if y <= last]
    return parents, children


@contextmanager
def transaction(db, mysql=False):
    with closing(db.cursor()) as c:
        c.execute('START TRANSACTION' if mysql else 'BEGIN TRANSACTION')
        try:
            yield c
            c.execute('COMMIT')
        except BaseException:
            if mysql:
                db.rollback()
            else:
                db.execute('IF @@TRANCOUNT>0 ROLLBACK')
            raise


def validate_source(src, data, last):
    parents, children = records(data, last)
    for sql, rows in [('SELECT id,label,amount,occurred FROM dbo.hs_parent ORDER BY id', parents),
                      ('SELECT id,parent_id,label,amount,occurred FROM dbo.hs_child ORDER BY id', children)]:
        actual = [tuple(r) for r in src.execute(sql)]
        require(actual == rows, 'SOURCE_VS_ZIP')
    return len(parents), len(children)


def load(src, dst, env):
    data = dataset()
    plan = live.identify(src, dst)
    require(plan == PLAN and not (OUT/'live.json').exists(), 'CHECK_PLAN_OR_EVIDENCE')
    with closing(dst.cursor()) as b:
        for t in ('hs_parent', 'hs_child', 'hs_state'):
            b.execute(f'SELECT COUNT(*) FROM {t}')
            require(b.fetchone()[0] == 0, 'TARGET_NOT_EMPTY')
        for t in ('hs_parent', 'hs_child', 'hs_gate'):
            require(src.execute(f'SELECT COUNT(*) FROM dbo.{t}').fetchone()[0] == 0,
                    'SOURCE_NOT_EMPTY')
    result = dict(start_utc=utc(), database=DB, epoch=EPOCH, plan=plan, servers=env,
                  source=URL, dataset_sha256=DIGEST, release='2026-12-16',
                  series=INDICATOR, period=[1960, END], cutoff=CUTOFF,
                  blank_values_skipped=217*66-14292, cap=512)
    parents, children = records(data, CUTOFF)
    start = time.perf_counter()
    with transaction(src) as c:
        c.executemany('INSERT dbo.hs_parent(id,label,amount,occurred) VALUES(?,?,?,?)', parents)
        c.executemany('INSERT dbo.hs_child(id,parent_id,label,amount,occurred) VALUES(?,?,?,?,?)',
                      children)
    result['seed_sql_s'] = round(time.perf_counter()-start, 5)
    sizes = validate_source(src, data, CUTOFF)
    token, lsn = gate(src)
    start = time.perf_counter()
    snapshot = live.bootstrap(src, dst, token, plan)
    snapshot['seconds'] = round(time.perf_counter()-start, 5)
    require(snapshot['snapshot'] == sum(sizes) and snapshot['checkpoint'] == lsn, 'SNAPSHOT')
    snapshot['parity'] = check(src, dst, plan, token, sizes)
    result['snapshot'] = snapshot
    print('Snapshot verified', sizes, snapshot['seconds'], flush=True)
    save('snapshot.json', result)

    # Each commit adds a new annual observation and advances each economy's latest value.
    start = time.perf_counter()
    commits = 0
    for y in range(CUTOFF+1, END+1):
        rows = [(key(k)*10000+y, key(k), INDICATOR, pop[y], stamp(y))
                for k, (_, _, pop) in data.items()]
        for offset in range(0, len(rows), 100):
            part = rows[offset:offset+100]
            with transaction(src) as c:
                c.executemany('INSERT dbo.hs_child(id,parent_id,label,amount,occurred) '
                              'VALUES(?,?,?,?,?)', part)
                c.executemany('UPDATE dbo.hs_parent SET amount=?,occurred=? WHERE id=?',
                              [(v, date, parent) for _, parent, _, v, date in part])
            commits += 1
    result['incremental_sql_s'] = round(time.perf_counter()-start, 5)
    start = time.perf_counter()
    token, lsn = gate(src)
    result['scan_and_fence_s'] = round(time.perf_counter()-start, 5)
    result.update(final_gate=token, final_gate_lsn=lsn)
    start = time.perf_counter()
    cycles = drain(src, dst, plan, lsn, result['cap'])
    seconds = round(time.perf_counter()-start, 5)
    events = sum(r.get('events', 0) for r in cycles)
    require(events == 2*len(data)*(END-CUTOFF) and
            sum(r.get('commits', 0) for r in cycles) == commits, 'CDC_TOTAL')
    result['incremental'] = dict(events=events, commits=commits, seconds=seconds,
                                 events_per_s=round(events/seconds, 2), batches=cycles)
    sizes = validate_source(src, data, END)
    result['parity'] = check(src, dst, plan, token, sizes)
    result['end_utc'] = utc()
    save('live.json', result)
    print('CDC', events, 'events;', len(cycles), 'batches;', seconds, 's')
    print('Final', result['parity'])


def report(src, dst, env):
    from .population_report import publish
    publish(src, dst, env)


def verify(src, dst, env):
    from .population_report import verify_all
    verify_all(src, dst, env)
