"""Read-only SQL Server discovery and an explicit MySQL replica contract."""
from collections import Counter
from contextlib import closing
import hashlib
import json
import re

from .engine import require
from .knowledge import provider

MARKER = '_hs_replica_v1'
PREFIX = '_hs_stage_'
ACTIONS = ('RESTRICT', 'CASCADE', 'SET NULL', None)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def ms(name):
    return '[' + name.replace(']', ']]') + ']'


def my(name):
    q = chr(96)
    return q + name.replace(q, q+q) + q


def valid(name):
    return 0 < len(name) <= 64 and not name.endswith(' ') and all(32 <= ord(c) <= 65535 for c in name)


def discover(db):
    """Only catalog queries, including partition estimates. No business rows or expressions."""
    with closing(db.cursor()) as c:
        server, database, dbid, visible, cdc = c.execute("""
          SELECT CONVERT(nvarchar(128),SERVERPROPERTY('ServerName')),DB_NAME(),DB_ID(),
                 HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','VIEW DEFINITION'),is_cdc_enabled
          FROM sys.databases WHERE database_id=DB_ID()""").fetchone()
        require(visible, 'SCHEMA_VISIBILITY')
        tables = {}
        for oid, schema, name, rows, checks, opaque in c.execute("""
          SELECT t.object_id,SCHEMA_NAME(t.schema_id),t.name,
            (SELECT SUM(p.rows) FROM sys.partitions p WHERE p.object_id=t.object_id AND p.index_id IN (0,1)),
            (SELECT COUNT(*) FROM sys.check_constraints k WHERE k.parent_object_id=t.object_id),
            CASE WHEN t.is_external=1 OR EXISTS (SELECT 1 FROM sys.security_predicates sp
                  WHERE sp.target_object_id=t.object_id) THEN 1 ELSE 0 END
          FROM sys.tables t WHERE t.is_ms_shipped=0 ORDER BY t.object_id"""):
            tables[oid] = dict(id=oid, schema=schema, name=name, rows=int(rows or 0),
                               checks=checks, issues=['policy'] if opaque else [], columns=[],
                               indexes=[], pk=[], fks=[])
        require(tables, 'SCHEMA_EMPTY')
        for r in c.execute("""
          SELECT c.object_id,c.name,COALESCE(b.name,'?'),c.max_length,c.precision,c.scale,
            c.is_nullable,c.is_identity,c.is_computed,c.default_object_id,c.collation_name,
            c.is_hidden,c.is_masked,c.encryption_type,u.is_user_defined
          FROM sys.columns c JOIN sys.tables t ON c.object_id=t.object_id
          JOIN sys.types u ON c.user_type_id=u.user_type_id
          LEFT JOIN sys.types b ON c.system_type_id=b.user_type_id
          WHERE t.is_ms_shipped=0 ORDER BY c.object_id,c.column_id"""):
            oid, name, typ, size, prec, scale, null, identity, computed, default, coll, hidden, mask, enc, udt = r
            tables[oid]['columns'].append(dict(name=name, type=typ.lower(), size=size, precision=prec,
                scale=scale, nullable=bool(null), identity=bool(identity), computed=bool(computed),
                default=bool(default), collation=coll, alias=bool(udt)))
            if hidden or mask or enc:
                tables[oid]['issues'].append('protected')
        indexes = {}
        for oid, iid, kind, pk, unique, filtered, disabled, name, desc, included in c.execute("""
          SELECT i.object_id,i.index_id,i.type,i.is_primary_key,i.is_unique,i.has_filter,i.is_disabled,
                 c.name,k.is_descending_key,k.is_included_column
          FROM sys.indexes i JOIN sys.index_columns k ON k.object_id=i.object_id AND k.index_id=i.index_id
          JOIN sys.columns c ON c.object_id=k.object_id AND c.column_id=k.column_id
          WHERE i.index_id>0 AND i.is_hypothetical=0
          ORDER BY i.object_id,i.index_id,k.key_ordinal,k.index_column_id"""):
            if oid not in tables:
                continue
            t = tables[oid]
            if (oid, iid) not in indexes:
                if kind not in (1, 2) or filtered or disabled:
                    t['issues'].append('index')
                idx = dict(id=iid, primary=bool(pk), unique=bool(unique), columns=[], include=[])
                indexes[oid, iid] = idx
                t['indexes'].append(idx)
            idx = indexes[oid, iid]
            if included:
                idx['include'].append(name)
            else:
                idx['columns'].append([name, bool(desc)])
                if pk:
                    t['pk'].append(name)
        keys = {}
        for fid, oid, parent, col, ref, delete, update, disabled, untrusted in c.execute("""
          SELECT f.object_id,f.parent_object_id,f.referenced_object_id,
            COL_NAME(k.parent_object_id,k.parent_column_id),COL_NAME(k.referenced_object_id,k.referenced_column_id),
            f.delete_referential_action,f.update_referential_action,f.is_disabled,f.is_not_trusted
          FROM sys.foreign_keys f JOIN sys.foreign_key_columns k ON f.object_id=k.constraint_object_id
          ORDER BY f.object_id,k.constraint_column_id"""):
            if oid not in tables:
                continue
            if fid not in keys:
                if disabled or parent not in tables or not ACTIONS[delete] or not ACTIONS[update]:
                    tables[oid]['issues'].append('foreign')
                keys[fid] = dict(id=fid, parent=parent, local=[], remote=[], delete=ACTIONS[delete],
                                 update=ACTIONS[update], untrusted=bool(untrusted))
                tables[oid]['fks'].append(keys[fid])
            keys[fid]['local'].append(col)
            keys[fid]['remote'].append(ref)
    return dict(instance=digest([server, database, dbid]), cdc=bool(cdc), tables=list(tables.values()))


def mapping(c):
    typ, n, p, s = (c[k] for k in ('type','size','precision','scale'))
    if typ in ('decimal', 'numeric'):
        return f'DECIMAL({p},{s})' if 0 <= s <= min(30, p) and 1 <= p <= 38 else None
    if typ in ('char','nchar','varchar','nvarchar'):
        width = n // 2 if typ.startswith('n') else n
        return f'VARCHAR({width})' if 0 < width <= 768 else 'LONGTEXT'
    if typ in ('binary','varbinary'):
        return f'VARBINARY({n})' if 0 < n <= 3072 else 'LONGBLOB'
    if typ in ('datetime2','datetimeoffset','time','date'):
        # Preserve year 0001, offset and the seventh fractional digit, including in keys.
        return 'VARCHAR(40)'
    return {'bigint':'BIGINT', 'int':'INT', 'smallint':'SMALLINT', 'tinyint':'TINYINT UNSIGNED',
            'bit':'TINYINT UNSIGNED', 'float':'DOUBLE', 'real':'DOUBLE',
            'money':'DECIMAL(19,4)', 'smallmoney':'DECIMAL(10,4)', 'datetime':'DATETIME(3)',
            'smalldatetime':'DATETIME', 'timestamp':'BINARY(8)', 'rowversion':'BINARY(8)',
            'uniqueidentifier':'CHAR(36)', 'xml':'LONGTEXT', 'text':'LONGTEXT',
            'ntext':'LONGTEXT', 'image':'LONGBLOB'}.get(typ)


def projection(c, prefix=''):
    col = prefix+ms(c['name'])
    typ = c['type']
    if typ in ('datetime2','datetimeoffset','time','date'):
        return 'CONVERT(varchar(40),'+col+',126)'
    if typ in ('money','smallmoney'):
        return 'CONVERT(decimal(19,4),'+col+')'
    if typ in ('text','varchar','char','xml','ntext'):
        return 'CONVERT(nvarchar(max),'+col+')'
    if typ == 'uniqueidentifier':
        return 'CONVERT(char(36),'+col+')'
    if typ == 'datetime':
        return 'CONVERT(datetime2(3),'+col+')'
    return col


def compile_plan(raw, rules, lower=False):
    tables = {t['id']:t for t in raw['tables']}
    nodes = {}
    for t in tables.values():
        name = t['name'] if t['schema'].casefold() == 'dbo' else t['schema']+'__'+t['name']
        t['target'] = name.lower() if lower else name
        if not valid(name) or re.search(r'[/\\.]+', name) or name.lower().startswith((PREFIX, '_hs_replica_')):
            t['issues'].append('name')
        cols = t['columns']
        if (not cols or len(cols)>1017 or any(not valid(c['name']) for c in cols)
                or len({c['name'].casefold() for c in cols}) != len(cols)):
            t['issues'].append('name')
        for i,c in enumerate(cols):
            out = mapping(c)
            if not out:
                t['issues'].append('type')
            c['mysql'] = out
            nodes[f"{t['id']}:{i}"] = dict(s=dict(data_type=c['type'],is_user_defined=c.get('alias')),
                t=dict(data_type=(out or '').split('(')[0], column_type=out))
        by_name = {c['name']:c for c in cols}
        for idx in t['indexes']:
            widths = [by_name[n]['mysql'] or '' for n,_ in idx['columns']]
            if len(widths)>16 or any(x in ('LONGTEXT','LONGBLOB') for x in widths):
                t['issues'].append('index')
        t['deps'] = sorted({f['parent'] for f in t['fks']})
    names = Counter(t['target'].casefold() for t in tables.values())
    matched = provider.match(nodes, rules['rules'])
    for t in tables.values():
        if names[t['target'].casefold()] > 1:
            t['issues'].append('collision')
        for i,c in enumerate(t['columns']):
            c['rules'] = matched['fields'][f"{t['id']}:{i}"]
        for f in t['fks']:
            parent = tables.get(f['parent'])
            if not parent or not any(x['unique'] and [n for n,_ in x['columns']]==f['remote']
                                     for x in parent['indexes']):
                t['issues'].append('foreign')
        t['issues'] = sorted(set(t['issues']))
        t['contract'] = digest({k:v for k,v in t.items() if k!='rows'})
    return dict(raw, reference=rules['reference'], rules=matched['rules'])


def order(tables, ids):
    """Parents first where possible. Defer all constraints until after the initial load."""
    lookup = {t['id']:t for t in tables}
    require(type(ids) is list and ids and all(type(i) is int and i in lookup for i in ids)
            and len(ids)==len(set(ids)), 'SCHEMA_SELECTION')
    pending = set(ids)
    require(all(not lookup[i]['issues'] for i in ids), 'SCHEMA_BLOCKED')
    require(all(pending.issuperset(lookup[i]['deps']) for i in ids), 'SCHEMA_DEPENDENCY')
    result = []
    while pending:
        ready = sorted(i for i in pending if not pending.intersection(lookup[i]['deps']))
        for i in ready or [min(pending)]:
            pending.remove(i)
            result.append(lookup[i])
    return result


def names_sql(names):
    return ', '.join(my(n) for n in names)


def create_sql(t, name, temporary=False):
    fields = [my(c['name'])+' '+c['mysql']+(' NULL' if c['nullable'] else ' NOT NULL')
              for c in t['columns']]
    for i in t['indexes']:
        label = 'PRIMARY KEY' if i['primary'] else ('UNIQUE ' if i['unique'] else '')+'KEY '+my('ix_'+str(i['id']))
        cols = ', '.join(my(n)+(' DESC' if desc else '') for n,desc in i['columns'])
        fields.append(label+' ('+cols+')')
    return ('CREATE '+('TEMPORARY ' if temporary else '')+'TABLE '+my(name)+' (\n  '+
            ',\n  '.join(fields)+'\n) ENGINE=InnoDB ROW_FORMAT=DYNAMIC DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin')


def fk_name(key):
    return 'fk_hs_'+str(key['id'])


def constraint_clause(k,names):
    require(k['delete'] in ACTIONS[:3] and k['update'] in ACTIONS[:3],'SCHEMA_FK')
    return ('ADD CONSTRAINT '+my(fk_name(k))+' FOREIGN KEY ('+names_sql(k['local'])+
            ') REFERENCES '+my(names[k['parent']])+' ('+names_sql(k['remote'])+
            ') ON DELETE '+k['delete']+' ON UPDATE '+k['update'])


def constraints(t,names,keys=None):
    """One atomic MySQL ALTER per child. An empty group needs no DDL."""
    keys = t['fks'] if keys is None else keys
    if keys:
        yield ('ALTER TABLE '+my(names[t['id']])+' '+
               ', '.join(constraint_clause(k,names) for k in keys))
