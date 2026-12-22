"""Directional semantic planning. Reference text is evidence, never executable SQL."""
from collections import defaultdict
import hashlib
import json
import re

from . import universal_sql as sql
from .connection_profiles import review_ids, FAMILIES
from . import universal_relations as relations
from .engine import Stop, require
from .knowledge import provider, store

NATIVE = ('postgresql', 'mysql', 'sqlserver', 'oracle', 'sqlite')
INTEGERS = {'tinyint': 8, 'smallint': 16, 'mediumint': 24, 'int': 32, 'integer': 32, 'bigint': 64}
TEXT = {'text', 'varchar', 'character varying', 'nvarchar', 'varchar2', 'nvarchar2', 'clob',
        'nclob', 'char', 'nchar', 'character', 'longtext', 'tinytext', 'mediumtext', 'ntext'}
BINARY = {'blob', 'bytea', 'raw', 'binary', 'varbinary', 'longblob', 'mediumblob', 'tinyblob'}
PROTECTED = {'journal', 'history', 'retention', 'hs_state', 'hs_parent', 'hs_child'}


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def resolved_version(version_id, driver, version):
    """Auto selects one registered major family, never a neighboring major or guessed build."""
    if version_id not in (-100, -200):
        return version_id
    family = FAMILIES.get(driver)
    if not family or version_id not in family[-1]:
        return version_id
    build = re.match(r'^(\d+)(?:\.|\s|$)', version)
    matches = [k for k, label in family[-1].items() if build and
               re.fullmatch(build[1] + r'(?:c|ai)?', label)]
    return matches[0] if len(matches) == 1 else version_id


def resolved_id(version_id, endpoint):
    return resolved_version(version_id,endpoint.driver,endpoint.version)


def evidence(cfg):
    snapshot, ref = store.current()
    require(snapshot is not None, 'U_REFERENCE')
    with store.connection(snapshot) as db:
        ids = {**store.version_ids(db), **review_ids(db)}
        s, t = (ids.get(cfg[k]['versionId']) for k in ('src', 'dst'))
        rules = provider._rules(db, s, t) if s and t else []
        domains = {}
        for vid, name, lo, hi in db.execute("""SELECT f.version_id,f.name,i.minimum,i.maximum
             FROM integer_domains i JOIN features f ON f.id=i.feature_id WHERE f.version_id IN (?,?)""", (s, t)):
            domains[vid, name.casefold()] = (int(lo), int(hi))
    index = defaultdict(list)
    for r in rules:
        index[r['src_name'].casefold(), r['dst_name'].casefold()].append(r)
    return dict(snapshot=ref, source=s, dest=t, index=index, domains=domains)


def base(raw):
    return re.sub(r'\s*\((?:\d+(?:\s*,\s*-?\d+)?|max)\)', '', raw.lower()).strip()


def kind(driver, col):
    name = base(col['type'])
    if name.removesuffix(' unsigned') in INTEGERS:
        return 'integer'
    if name in ('real','float','double','double precision','binary_double','binary_float'):
        return 'float'
    if name in ('time','time without time zone') and driver != 'mysql':
        if (col.get('scale') or 0)>6:
            return None
        return 'time'
    if name in ('money','smallmoney') and driver == 'sqlserver':
        return 'decimal'
    if name == 'image' and driver == 'sqlserver':
        return 'binary'
    if name == 'smalldatetime' and driver == 'sqlserver':
        return 'datetime'
    if name in ('decimal', 'numeric', 'number'):
        return 'decimal'
    if name in TEXT:
        return 'text'
    if name in BINARY:
        return 'binary'
    if name == 'date':
        return 'datetime' if driver == 'oracle' else 'date'
    if name == 'timestamp' and driver == 'sqlserver':
        return None
    if name in ('timestamp without time zone', 'timestamp', 'datetime', 'datetime2'):
        if (driver in ('oracle','sqlserver') and (col.get('scale') or 0)>6) or (
                driver=='oracle' and re.search(r'timestamp\([789]\)', col['type'])):
            return None  # Python datetime cannot verify sub-microsecond precision
        if driver == 'mysql' and name == 'timestamp':
            return None  # timezone-sensitive; do not label as a naive wall time
        return 'datetime'
    if name in ('bool', 'boolean') or (name == 'bit' and driver == 'sqlserver'):
        return 'boolean'
    return None


def limits(driver, col, vid, ref):
    name = base(col['type'])
    if (vid, name) in ref['domains']:
        return ref['domains'][vid, name]
    if driver == 'sqlite' and kind(driver, col) == 'integer':
        return -(2**63), 2**63 - 1
    if name == 'number' and col['scale'] == 0 and col['precision']:
        n = 10**col['precision'] - 1
        return -n, n
    simple = name.removesuffix(' unsigned')
    if simple not in INTEGERS:
        return None
    bits = INTEGERS[simple]
    unsigned = name.endswith(' unsigned') or (driver == 'sqlserver' and name == 'tinyint')
    return (0, 2**bits - 1) if unsigned else (-2**(bits-1), 2**(bits-1)-1)


def proposed(src, dst, col, ref):
    """Prefer a documented contained conversion, then use an explicit local contract."""
    family = kind(src.driver, col)
    d = dst.driver
    require(d in NATIVE and family, 'U_TYPE')
    name = base(col['type'])
    span = limits(src.driver, col, ref['source'], ref)
    if family == 'integer' or (family == 'decimal' and span):
        if d == 'oracle':
            return 'NUMBER(20,0)'
        choices = {'sqlite': ['integer'], 'mysql': ['smallint', 'int', 'bigint', 'bigint unsigned'],
                   'postgresql': ['smallint', 'integer', 'bigint'],
                   'sqlserver': ['smallint', 'int', 'bigint']}[d]
        valid = []
        for candidate in choices:
            lo, hi = limits(d, {'type': candidate}, ref['dest'], ref)
            if lo <= span[0] and span[1] <= hi:
                rules = ref['index'].get((name, candidate), [])
                valid.append((not any(r['risk'] == 'contained' for r in rules), candidate))
        if valid:
            return min(valid, key=lambda r: r[0])[1].upper()
        if d != 'sqlite':
            return 'DECIMAL(38,0)' if d != 'postgresql' else 'NUMERIC(38,0)'
        return 'INTEGER'  # runtime range check is still mandatory
    if family == 'decimal':
        if d=='sqlite':
            return 'TEXT'  # avoid NUMERIC affinity rounding
        p, s = col['precision'], col['scale']
        require(d != 'sqlite' and p and 0 < p <= 38 and s is not None and
                0 <= s <= min(p, 30 if d == 'mysql' else 38), 'U_TYPE')
        return {'oracle': 'NUMBER', 'postgresql': 'NUMERIC'}.get(d, 'DECIMAL') + f'({p},{s})'
    templates = {
        'text': ('TEXT', 'LONGTEXT', 'NVARCHAR(MAX)', 'CLOB', 'TEXT'),
        'keytext': ('TEXT', 'VARCHAR(191)', 'NVARCHAR(200)', 'VARCHAR2(200 CHAR)', 'TEXT'),
        'binary': ('BYTEA', 'LONGBLOB', 'VARBINARY(MAX)', 'BLOB', 'BLOB'),
        'date': ('DATE', 'DATE', 'DATE', 'DATE', 'TEXT'),
        'datetime': ('TIMESTAMP(6)', 'DATETIME(6)', 'DATETIME2(6)', 'TIMESTAMP(6)', 'TEXT'),
        'time': ('TIME(6)', 'VARCHAR(15)', 'TIME(6)', 'VARCHAR2(15)', 'TEXT'),
        'float': ('DOUBLE PRECISION', 'DOUBLE', 'FLOAT(53)', 'BINARY_DOUBLE', 'REAL'),
        'boolean': ('BOOLEAN', 'TINYINT', 'BIT', 'NUMBER(1,0)', 'INTEGER'),
    }
    return templates['keytext' if col['key'] and family == 'text' else family][NATIVE.index(d)]


def new_table(src, dst, table, ref):
    require(dst.driver in NATIVE, 'U_PREPARE')
    columns = []
    pieces = []
    for name in [table['name'], *(c['name'] for c in table['columns'])]:
        if dst.driver == 'postgresql':
            require(len(name.encode('utf-8')) <= 63, 'U_NAME')
        elif dst.driver == 'mysql':
            require(len(name) <= 64 and name == name.rstrip(), 'U_NAME')
        elif dst.driver == 'oracle':
            require(len(name.encode('utf-8')) <= 128, 'U_NAME')
        elif dst.driver == 'sqlserver':
            require(len(name.encode('utf-16-le')) <= 256 and not name.startswith('#'), 'U_NAME')
    for c in table['columns']:
        decl = proposed(src, dst, c, ref)
        p = re.search(r'\((\d+),(\d+)\)', decl)
        col = dict(c, type=decl.lower().replace('(200 char)', ''), generated=False,
                   precision=int(p[1]) if p else None, scale=int(p[2]) if p else None)
        columns.append(col)
        pieces.append(dst.quote(c['name']) + ' ' + decl + (' NOT NULL' if c['key'] or not c['nullable'] else ''))
    keys = sorted((c for c in columns if c['key']), key=lambda c:c['key'])
    if keys:
        pieces.append('PRIMARY KEY (' + ', '.join(dst.quote(c['name']) for c in keys) + ')')
    name = table['name']
    statement = 'CREATE TABLE ' + dst.table(name) + ' (\n  ' + ',\n  '.join(pieces) + '\n)'
    if dst.driver == 'mysql':
        statement += ' ENGINE=InnoDB DEFAULT CHARSET=utf8mb4'
    return dict(schema=dst.schema, name=name, columns=columns, unsafe=False), statement


def match_column(src, dst, a, b, ref):
    x, y = kind(src.driver, a), kind(dst.driver, b)
    require(x and y and not b['generated'], 'U_TYPE')
    require(x == y or (x in ('integer','decimal','boolean') and y in ('integer','decimal'))
            or (x == 'date' and y == 'datetime')
            or (x == 'time' and y == 'text')
            or (dst.driver == 'sqlite' and y == 'text' and x in ('date','datetime','decimal')), 'U_TYPE')
    if x == 'float':
        narrow = ((dst.driver=='postgresql' and base(b['type'])=='real')
                  or base(b['type']) in ('binary_float',)
                  or (dst.driver=='mysql' and base(b['type'])=='float')
                  or (dst.driver=='sqlserver' and (base(b['type'])=='real' or (b.get('precision') or 53)<53)))
        require(not narrow, 'U_PRECISION')
    require(not a['key'] or x in ('integer','decimal','text'), 'U_KEY')
    require(a['key'] == b['key'], 'U_KEY')
    pair = (base(a['type']), base(b['type']))
    rules = ref['index'].get(pair, [])
    require(all(r['risk'] in ('contained', 'range-check', 'conditional') for r in rules), 'U_RISK')
    domain = limits(dst.driver, b, ref['dest'], ref)
    return dict(src=a['name'], dst=b['name'], sourceType=a['type'], targetType=b['type'],
                read=x, write=y, key=a['key'], nullable=b['nullable'], bounds=domain,
                risk=('finite-binary64' if x=='float' else 'exact-text' if x!=y and y=='text'
                      else 'range-check' if domain else 'read-back'),
                precision=b['precision'], scale=b['scale'], rules=[r['id'] for r in rules])


def propose(cfg, src, dst, include_keyless=False):
    resolved = {side:dict(cfg[side],versionId=resolved_id(cfg[side]['versionId'],ep))
                for side,ep in [('src',src),('dst',dst)]}
    ref = evidence(resolved)
    tables, targets = sql.discover(src), sql.discover(dst)
    by_name = defaultdict(list)
    for t in targets:
        by_name[t['name'].casefold()].append(t)
    seen = defaultdict(int)
    for t in tables:
        seen[t['name'].casefold()] += 1
    result = []
    referenced = set()
    for table in tables:
        name = table['name'].casefold()
        item = dict(id=digest(table), name=table['name'], schema=table['schema'], columns=[], ddl='')
        item['width'] = len(table['columns'])
        item['keyless'] = not any(c['key'] for c in table['columns'])
        result.append(item)
        try:
            require(name not in PROTECTED and not name.startswith(('sqlite_', '__hs_', '_hs_')), 'U_PROTECTED')
            require(seen[name] == 1 and len(by_name[name]) <= 1, 'U_NAME')
            key_positions = sorted(c['key'] for c in table['columns'] if c['key'])
            require((include_keyless or key_positions) and len(key_positions) <= 32 and key_positions == list(range(1, len(key_positions)+1)), 'U_KEY')
            if by_name[name]:
                target = by_name[name][0]
            else:
                target, item['ddl'] = new_table(src, dst, table, ref)
            require(not target['unsafe'], 'U_UNSAFE')
            cols = {c['name'].casefold(): c for c in target['columns']}
            names = {c['name'].casefold() for c in table['columns']}
            require(len(cols) == len(target['columns']) and len(names) == len(table['columns'])
                    and names == set(cols), 'U_COLUMNS')
            item['target'] = target['name']
            item['owner'] = target['schema']
            item['columns'] = [match_column(src,dst,c,cols[c['name'].casefold()],ref) for c in table['columns']]
            item['local'] = any(not c['rules'] for c in item['columns'])
            referenced.update(n for c in item['columns'] for n in c['rules'])
        except Stop as exc:
            item['blocked'] = str(exc)
            item['ddl'] = ''
    rules = [r for rows in ref['index'].values() for r in rows if r['id'] in referenced]
    info = dict(mode='universal', adapter='universal', source=cfg['src']['db'], target=cfg['dst']['db'],
                src=src.version, dst=dst.version, tables=result, rules=rules, reference=ref['snapshot'],
                sourceScope=ref['source'], targetScope=ref['dest'], implicitDDL=dst.driver in ('oracle','mysql'),
                odbc='odbc' in (src.driver, dst.driver))
    structures, source_shape, target_shape = relations.plan(src, dst, result)
    info.update(version='2.0', includeKeyless=include_keyless, structures=structures,
                resolved={k:v['versionId'] for k,v in resolved.items()},
                recoveryKey=digest([src.identity,dst.identity,src.version,dst.version,
                                    tables,source_shape,ref['snapshot'],resolved,include_keyless]))
    info['plan'] = digest([info, src.identity, dst.identity, tables, targets, target_shape])
    return info


def authorize(info, data):
    require(data.get('action') == 'universal' and data.get('paused') is True and
            data.get('approveTarget') == info['target'] and data.get('reviewed') is True, 'U_APPROVAL')
    ids = data.get('selection')
    require(isinstance(ids,list) and 0 < len(ids) <= 512 and all(type(i) is str for i in ids)
            and len(ids) == len(set(ids)), 'U_SELECTION')
    available = {t['id']:t for t in info['tables'] if not t.get('blocked')}
    require(all(i in available for i in ids), 'U_SELECTION')
    if any(available[i]['local'] for i in ids):
        require(data.get('approveLocal') is True, 'U_APPROVAL')
    if any(available[i]['ddl'] for i in ids):
        require(data.get('approveCreate') is True, 'U_APPROVAL')
    if info['odbc']:
        require(data.get('approveOdbc') is True, 'U_APPROVAL')
    if any(available[i]['keyless'] for i in ids):
        require(data.get('approveKeyless') is True, 'U_APPROVAL')
    return dict(ids=ids, updates=data.get('approveUpdates') is True,
                keyless=info['includeKeyless'], relations=data.get('approveRelations') is True,
                durable=data.get('durable') is True, resume=[])
