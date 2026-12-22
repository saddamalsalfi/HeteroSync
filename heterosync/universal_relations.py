"""Read physical keys and indexes; compile portable definitions from structured identifiers only."""
from collections import defaultdict
from contextlib import closing
import hashlib
import json


# FK projection: child, identifier, ordinal, column, parent, referenced column,
# delete/update actions, unsupported. Index: table, identifier, ordinal, column,
# unique, descending, unsupported. PK indexes are supplied by CREATE TABLE.
QUERIES = {
'sqlserver': ("""
 SELECT t.name,f.name,k.constraint_column_id,a.name,p.name,b.name,
        f.delete_referential_action_desc,f.update_referential_action_desc,
        CASE WHEN f.is_disabled=1 OR p.schema_id<>t.schema_id THEN 1 ELSE 0 END
 FROM sys.foreign_keys f JOIN sys.foreign_key_columns k ON k.constraint_object_id=f.object_id
 JOIN sys.tables t ON t.object_id=f.parent_object_id JOIN sys.tables p ON p.object_id=f.referenced_object_id
 JOIN sys.columns a ON a.object_id=t.object_id AND a.column_id=k.parent_column_id
 JOIN sys.columns b ON b.object_id=p.object_id AND b.column_id=k.referenced_column_id
 WHERE t.schema_id=SCHEMA_ID('dbo')""", """
 SELECT t.name,i.name,k.key_ordinal,c.name,i.is_unique,k.is_descending_key,
        CASE WHEN i.is_disabled=1 OR i.has_filter=1 OR i.type NOT IN (1,2)
             OR k.is_included_column=1 OR k.key_ordinal=0 THEN 1 ELSE 0 END
 FROM sys.indexes i JOIN sys.tables t ON t.object_id=i.object_id
 JOIN sys.index_columns k ON k.object_id=i.object_id AND k.index_id=i.index_id
 JOIN sys.columns c ON c.object_id=t.object_id AND c.column_id=k.column_id
 WHERE t.schema_id=SCHEMA_ID('dbo') AND i.is_primary_key=0 AND i.index_id>0 AND i.is_hypothetical=0"""),
'postgresql': ("""
 SELECT t.relname,f.conname,g.n,a.attname,p.relname,b.attname,f.confdeltype,f.confupdtype,
        p.relnamespace<>t.relnamespace OR f.confmatchtype<>'s' OR f.condeferrable
 FROM pg_constraint f JOIN pg_class t ON f.conrelid=t.oid JOIN pg_class p ON f.confrelid=p.oid
 CROSS JOIN LATERAL generate_subscripts(f.conkey,1) AS g(n)
 JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=f.conkey[g.n]
 JOIN pg_attribute b ON b.attrelid=p.oid AND b.attnum=f.confkey[g.n]
 WHERE f.contype='f' AND t.relnamespace='public'::regnamespace""", """
 SELECT t.relname,i.relname,g.n+1,a.attname,k.indisunique,(k.indoption[g.n]&1)<>0,
        k.indpred IS NOT NULL OR k.indexprs IS NOT NULL OR NOT k.indisvalid
        OR m.amname<>'btree' OR k.indnatts<>k.indnkeyatts OR NOT op.opcdefault
        OR k.indcollation[g.n]<>a.attcollation
 FROM pg_index k JOIN pg_class t ON t.oid=k.indrelid JOIN pg_class i ON i.oid=k.indexrelid
 JOIN pg_am m ON m.oid=i.relam CROSS JOIN LATERAL generate_series(0,k.indnkeyatts-1) AS g(n)
 LEFT JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=k.indkey[g.n]
 LEFT JOIN pg_opclass op ON op.oid=k.indclass[g.n]
 WHERE NOT k.indisprimary AND t.relnamespace='public'::regnamespace"""),
'mysql': ("""
 SELECT k.table_name,k.constraint_name,k.ordinal_position,k.column_name,k.referenced_table_name,
        k.referenced_column_name,r.delete_rule,r.update_rule,k.referenced_table_schema<>DATABASE()
 FROM information_schema.key_column_usage k JOIN information_schema.referential_constraints r
 ON r.constraint_schema=k.constraint_schema AND r.constraint_name=k.constraint_name AND r.table_name=k.table_name
 WHERE k.table_schema=DATABASE() AND k.referenced_table_name IS NOT NULL""", """
 SELECT table_name,index_name,seq_in_index,column_name,non_unique=0,collation='D',
        sub_part IS NOT NULL OR index_type<>'BTREE' OR is_visible<>'YES' OR column_name IS NULL
 FROM information_schema.statistics WHERE table_schema=DATABASE() AND index_name<>'PRIMARY'"""),
'oracle': ("""
 SELECT f.table_name,f.constraint_name,a.position,a.column_name,p.table_name,b.column_name,
        f.delete_rule,'NO ACTION',CASE WHEN f.status<>'ENABLED' OR f.r_owner<>USER OR f.deferrable='DEFERRABLE'
                                      OR p.table_name IS NULL THEN 1 ELSE 0 END
 FROM user_constraints f JOIN user_cons_columns a ON f.constraint_name=a.constraint_name
 LEFT JOIN user_constraints p ON p.constraint_name=f.r_constraint_name
 LEFT JOIN user_cons_columns b ON b.constraint_name=p.constraint_name AND b.position=a.position
 WHERE f.constraint_type='R'""", """
 SELECT i.table_name,i.index_name,c.column_position,c.column_name,
        CASE WHEN i.uniqueness='UNIQUE' THEN 1 ELSE 0 END,CASE WHEN c.descend='DESC' THEN 1 ELSE 0 END,
        CASE WHEN i.index_type<>'NORMAL' OR i.status<>'VALID' THEN 1 ELSE 0 END
 FROM user_indexes i JOIN user_ind_columns c ON c.index_name=i.index_name
 WHERE NOT EXISTS (SELECT 1 FROM user_constraints p WHERE p.constraint_type='P' AND p.index_name=i.index_name)""")
}


def _sqlite(ep):
    fks, indexes = [], []
    for table, in ep.db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        for i,n,parent,c,remote,onupdate,ondelete,_ in ep.db.execute(
                "SELECT * FROM pragma_foreign_key_list(?)",(table,)):
            fks.append((table,str(i),n,c,parent,remote,ondelete,onupdate,not remote))
        for _,name,unique,origin,partial in ep.db.execute("SELECT * FROM pragma_index_list(?)",(table,)):
            if origin=='pk':
                continue
            for n,_,col,desc,coll,key in ep.db.execute("SELECT * FROM pragma_index_xinfo(?)",(name,)):
                if key:
                    indexes.append((table,name,n,col,unique,desc,partial or not col or coll!='BINARY'))
    return fks,indexes


def _action(value):
    return {'a':'NO ACTION','r':'RESTRICT','c':'CASCADE','n':'SET NULL','d':'SET DEFAULT'}.get(
        value,str(value).replace('_',' ').upper())


def discover(ep):
    if ep.driver=='sqlite':
        fks, indexes = _sqlite(ep)
    elif ep.driver in QUERIES:
        with closing(ep.db.cursor()) as cur:
            def read(query):
                cur.execute(query)
                return [tuple(r) for r in cur.fetchall()]
            fks,indexes = map(read,QUERIES[ep.driver])
    else:
        return []
    result=[]
    for kind, rows in [('index',indexes),('fk',fks)]:
        groups=defaultdict(list)
        for row in rows:
            groups[row[:2]].append(row)
        for (table,name),group in sorted(groups.items()):
            group.sort(key=lambda r:r[2])
            first=group[0]
            part=dict(kind=kind,table=table,name=name,cols=[r[3] for r in group],
                      unsupported=any(bool(r[-1]) or not r[3] for r in group))
            if kind=='fk':
                part.update(parent=first[4],remote=[r[5] for r in group],
                            delete=_action(first[6]),update=_action(first[7]))
            else:
                part.update(unique=bool(first[4]),descending=[bool(r[5]) for r in group])
            result.append(part)
    return result


def _identity(obj):
    return {k:v for k,v in obj.items() if k not in ('name','unsupported')}


def _actions(dst, obj):
    text=''
    for op in ('delete','update'):
        action=obj[op]
        if action=='NO ACTION':
            continue
        if action not in ('CASCADE','SET NULL','SET DEFAULT','RESTRICT'):
            return None
        if (dst.driver=='oracle' and (op=='update' or action not in ('CASCADE','SET NULL'))) or (
            dst.driver=='mysql' and action=='SET DEFAULT') or (
            dst.driver=='sqlserver' and action=='RESTRICT'):
            return None
        text+=' ON '+op.upper()+' '+action
    return text


def plan(src,dst,tables):
    source,target=discover(src),discover(dst)
    by_name={t['name']:t for t in tables if not t.get('blocked')}
    results=[]
    remaining=list(target)
    for obj in source:
        t=by_name.get(obj['table'])
        parent=by_name.get(obj.get('parent'))
        fk=obj['kind']=='fk'
        part=dict(kind=obj['kind'],table=obj['table'],name=obj['name'],parent=obj.get('parent'),
                  owner=t['id'] if t else None,requires=parent['id'] if parent else None,
                  status='unsupported')
        results.append(part)
        if obj['unsupported'] or not t or (fk and not parent) or dst.driver=='odbc':
            continue
        names={c['src']:c['dst'] for c in t['columns']}
        if any(n not in names for n in obj['cols']):
            continue
        model=dict(obj,table=t['target'],cols=[names[n] for n in obj['cols']])
        if fk:
            remote={c['src']:c['dst'] for c in parent['columns']}
            if any(n not in remote for n in obj['remote']):
                continue
            model.update(parent=parent['target'],remote=[remote[n] for n in obj['remote']])
        existing=next((r for r in remaining if not r['unsupported'] and _identity(r)==_identity(model)),None)
        if existing is not None:
            remaining.remove(existing)
            part.update(status='present')
            continue
        # Retain distinct physical indexes even if they share an identical key list.
        digest=hashlib.sha256(json.dumps([_identity(model),obj['name']],sort_keys=True).encode()).hexdigest()[:20]
        tag=dst.quote('hs_'+obj['kind']+'_'+digest)
        qtable=dst.table(t['target'],t['owner'])
        if fk:
            actions=_actions(dst,model)
            if actions is None:
                continue
            parent_keys=[c['dst'] for c in sorted(parent['columns'],key=lambda c:c['key']) if c['key']]
            unique=any(i['kind']=='index' and i['unique'] and not i['unsupported'] and
                       i['table']==obj['parent'] and i['cols']==obj['remote'] for i in source)
            if model['remote']!=parent_keys and not unique:
                continue
            clause=('CONSTRAINT '+tag+' FOREIGN KEY ('+', '.join(map(dst.quote,model['cols']))+
                    ') REFERENCES '+dst.table(model['parent'],'' if dst.driver=='sqlite' else parent['owner'])+
                    ' ('+', '.join(map(dst.quote,model['remote']))+')'+actions)
            if dst.driver=='sqlite':
                if t['ddl']:
                    part.update(status='inline',ddl=clause)
                continue
            statement='ALTER TABLE '+qtable+' ADD '+clause
        else:
            if dst.driver in ('sqlserver','mysql','oracle') and any(
                    c['dst'] in model['cols'] and c['targetType'] in (
                        'nvarchar(max)','varbinary(max)','longtext','longblob','clob','blob')
                    for c in t['columns']):
                continue
            columns=', '.join(dst.quote(n)+(' DESC' if d else '') for n,d in zip(model['cols'],model['descending']))
            if dst.driver=='sqlite':
                qtable=dst.quote(t['target'])
            statement='CREATE '+('UNIQUE ' if model['unique'] else '')+'INDEX '+tag+' ON '+qtable+' ('+columns+')'
        part.update(status='ready',ddl=statement)
    return results,source,target


def selected(info, ids):
    ids=set(ids)
    return [p for p in info['structures'] if p['owner'] in ids and
            (p['kind']!='fk' or p['requires'] in ids)]


def create_sql(item, parts):
    clauses=[p['ddl'] for p in parts if p['owner']==item['id'] and p['status']=='inline']
    if not clauses:
        return item['ddl']
    return item['ddl'].rsplit('\n)',1)[0]+',\n  '+',\n  '.join(clauses)+'\n)'
