"""Build a reporting layer on each server, then compare with the archive and evidence files."""
from collections import defaultdict
from contextlib import closing
from datetime import date
import csv
import json
import re
from . import live_mysql80 as live
from .engine import require
from .local_pair import OUT, DB, check, save, utc, content
from .population import (dataset, key, URL, DIGEST, PLAN, INDICATOR, END, transaction,
                         validate_source)

AGGREGATES = [
    """INSERT INTO wb_year(indicator_code,obs_year,economy_count,population_total)
       SELECT indicator_code,obs_year,COUNT(*),SUM(population)
       FROM v_population GROUP BY indicator_code,obs_year""",
    """INSERT INTO wb_region_year(indicator_code,obs_year,region_id,economy_count,population_total)
       SELECT indicator_code,obs_year,region_id,COUNT(*),SUM(population)
       FROM v_population GROUP BY indicator_code,obs_year,region_id""",
]


def read(name):
    return json.loads((OUT/name).read_text('utf8'))


def csv_rows(name):
    with (OUT/'benchmark'/name).open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def measures():
    result = []
    def add(code, method, decision, doc):
        result.append((OUT.name, code, method, decision, json.dumps(doc, ensure_ascii=False)))
    for item in read('lab/matrix.json'):
        require(item['status'] == 'PASS', 'LOCAL_RESULT')
        add(item['test'].upper(), item['method'], item['status'], item)
    for code, row in read('benchmark/scenarios.json').items():
        add(code, 'planner scenario', row[0], dict(evaluated=row[1], total=row[2]))
    raw = csv_rows('paired.csv')
    require(len(raw) == 180 and all(r['identical']=='True' for r in raw), 'DECISION_DRIFT')
    for row in csv_rows('summary.csv'):
        n, rate = row['columns'], row['change_pct']
        sub = [r for r in raw if r['columns']==n and r['change_pct']==rate]
        require(len(sub) == 30, 'PAIR_COUNT')
        add(f'B_{n}_{rate}', 'B0 vs B2', 'IDENTICAL', dict(pairs=len(sub), **row))
    run = read('live.json')
    add('LIVE_SMOKE', 'CDC / disposable', 'PASS', read('smoke.json'))
    add('LIVE_SNAPSHOT', 'CDC / WDI', 'PASS', run['snapshot'])
    add('LIVE_CHANGES', 'CDC / WDI', 'PASS',
        dict(incremental=run['incremental'], parity=run['parity']))
    require(len(result)==42, 'EXPERIMENT_COUNT')
    return sorted(result)


def reference(data):
    info = read('live.json')
    regions = {name: n for n, name in enumerate(sorted({v[0]['Region'] for v in data.values()}),1)}
    rows = {
        'wb_dataset': [(INDICATOR, 'World Bank / World Development Indicators: Population, total',
                        URL, 'CC BY 4.0', date(2026,12,16), DIGEST)],
        'wb_region': [(n, name) for name, n in regions.items()],
        'wb_economy': [(key(k), k, regions[meta['Region']], meta['IncomeGroup'] or None)
                       for k, (meta, _, _) in data.items()],
        'experiment_run': [(OUT.name, '0.5.0-local80', info['end_utc'], info['servers']['sqlserver'],
                            info['servers']['mysql'], info['plan'], INDICATOR)],
        'experiment_result': measures()
    }
    buckets = defaultdict(list)
    expected = []
    for code, (meta, name, series) in data.items():
        for y, value in sorted(series.items()):
            buckets[(y,)].append(value)
            buckets[(y, regions[meta['Region']])].append(value)
            prior = series.get(y-1)
            expected.append((code, name, meta['Region'], INDICATOR, y, value,
                             prior, value-prior if prior is not None else None))
    for table, n in [('wb_year',1),('wb_region_year',2)]:
        rows[table] = [(INDICATOR,*k,len(v),sum(v)) for k,v in sorted(buckets.items()) if len(k)==n]
    rows['v_population_growth'] = expected
    return rows


def statements(mysql):
    schema = re.sub(r'(?m)^--.*$', '', content('population.sql'))
    for stmt in re.split(r'(?im)^\s*GO\s*$', schema):
        stmt = stmt.strip()
        if mysql:
            stmt = stmt.replace('NVARCHAR(MAX)', 'LONGTEXT').replace('NVARCHAR(', 'VARCHAR(')
            stmt = stmt.replace('ISJSON(', 'JSON_VALID(').replace(' AS BIGINT)', ' AS SIGNED)')
            if stmt.startswith('CREATE TABLE'):
                stmt += ' ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin'
        yield stmt


def verify_tables(cur, ref):
    counts = {}
    for t, expected in ref.items():
        order = dict(wb_year='1,2', wb_region_year='1,2,3', experiment_result='1,2',
                     v_population_growth='1,5').get(t,'1')
        cur.execute(f'SELECT * FROM {t} ORDER BY {order}')
        # The two collations do not order all punctuation the same way.
        actual = sorted(tuple(r) for r in cur.fetchall())
        require(len(actual)==len(expected), 'COUNT_' + t)
        for i,(row,original) in enumerate(zip(actual,expected)):
            require(row==original, 'MISMATCH_' + t + '_' + str(i))
        counts[t] = len(actual)
    cur.execute('SELECT COUNT(*) FROM v_population')
    counts['v_population'] = cur.fetchone()[0]
    require(counts['v_population']==len(ref['v_population_growth']), 'VIEW_COUNT')
    return counts


def pair_check(src, dst, data):
    run = read('live.json')
    require(live.identify(src,dst) == PLAN == run['plan'], 'PLAN_CHANGED')
    sizes = validate_source(src, data, END)
    parity = check(src, dst, PLAN, run['final_gate'], sizes)
    require(parity == run['parity'], 'PARITY_CHANGED')
    return parity


def publish(src, dst, env):
    data = dataset()
    pair_check(src, dst, data)
    ref = reference(data)
    # Do not replace any existing reporting tables or views.
    for mysql, db in [(False,src),(True,dst)]:
        with closing(db.cursor()) as c:
            schema = 'DATABASE()' if mysql else "'dbo'"
            c.execute('SELECT table_name FROM information_schema.tables WHERE table_schema='+schema)
            existing = {row[0].lower() for row in c.fetchall()}
            require(not existing.intersection(set(ref)|{'v_population'}), 'REPORT_EXISTS')
    for mysql, db in [(False,src),(True,dst)]:
        flavor = 'mysql' if mysql else 'sqlserver'
        ddl = list(statements(mysql))
        sep = ';\n\n' if mysql else '\nGO\n\n'
        path = OUT / ('reporting-' + flavor + '.sql')
        path.write_text(sep.join(ddl) + sep, 'utf8')
        with closing(db.cursor()) as c:
            for stmt in ddl:
                c.execute(stmt)
        # MySQL DDL autocommits. Only the following data phase is transactional.
        with transaction(db, mysql) as c:
            for table in ['wb_dataset','wb_region','wb_economy','experiment_run','experiment_result']:
                rows = ref[table]
                placeholders = ','.join(['%s' if mysql else '?'] * len(rows[0]))
                c.executemany(f'INSERT INTO {table} VALUES ({placeholders})', rows)
            for stmt in AGGREGATES:
                c.execute(stmt)
            counts = verify_tables(c, ref)
        print(flavor, counts, flush=True)


def verify_all(src, dst, env):
    data = dataset()
    parity = pair_check(src, dst, data)
    ref = reference(data)
    results = dict(verified_utc=utc(), database=DB, plan=PLAN, servers=env, parity=parity,
                   archive_match=True, checks={})
    run = read('live.json')
    before = bytes.fromhex(run['snapshot']['checkpoint'])
    after = bytes.fromhex(run['final_gate_lsn'])
    images = {}
    for table in ('hs_parent','hs_child'):
        query = f"""SELECT __$operation,COUNT(*) FROM cdc.dbo_{table}_CT
                    WHERE __$start_lsn > ? AND __$start_lsn <= ? GROUP BY __$operation"""
        images[table] = {r[0]:r[1] for r in src.execute(query,before,after)}
    require(images == {'hs_parent':{3:1302,4:1302}, 'hs_child':{2:1302}}, 'CDC_WINDOW')
    results['cdc_images_by_operation'] = images
    for mysql, db in [(False,src),(True,dst)]:
        with closing(db.cursor()) as c:
            counts = verify_tables(c, ref)
            schema = 'DATABASE()' if mysql else "'dbo'"
            if mysql:
                c.execute("""SELECT table_type,COUNT(*) FROM information_schema.tables
                             WHERE table_schema=DATABASE() GROUP BY table_type""")
            else:
                # CDC creates dbo.systranschemas. Count user objects, not MS-shipped tables.
                c.execute("""SELECT CASE WHEN type='U' THEN 'BASE TABLE' ELSE 'VIEW' END,COUNT(*)
                    FROM sys.objects WHERE schema_id=SCHEMA_ID('dbo') AND type IN ('U','V')
                    AND is_ms_shipped=0 GROUP BY type""")
            objects = {r[0]:r[1] for r in c.fetchall()}
            c.execute(f"""SELECT COUNT(*) FROM information_schema.table_constraints
                WHERE table_schema={schema} AND constraint_type='FOREIGN KEY'""")
            fk = c.fetchone()[0]
            require(fk==8 and objects=={'BASE TABLE':10,'VIEW':2}, 'OBJECTS')
            c.execute('SELECT population_total FROM wb_year WHERE obs_year=2025')
            latest = c.fetchone()[0]
            results['checks']['mysql' if mysql else 'sqlserver'] = dict(
                objects=objects, foreign_keys=fk, matches=counts, sum_2025=latest)
    require(results['checks']['sqlserver']==results['checks']['mysql'], 'REPORT_DIFFERENCE')
    if not (OUT/'verified.json').exists():
        save('verified.json', results)
    print(json.dumps(results, ensure_ascii=False, indent=2))
