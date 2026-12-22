"""Recognize a closed scalar lookup algebra. Never run SQL from module definitions."""
import re

from .schema_plan import ms, projection
from .window_projection import Tokens, Unsupported, need, plain

INTEGERS = ('int','smallint','bigint','tinyint')
VALUES = (*INTEGERS,'money','smallmoney','varchar')


def literal(s):
    wrapped = s.accept('(')
    raw = s.take()
    need(raw.isascii() and raw.isdigit() and len(raw)<=5 and int(raw)<=32767)
    if wrapped:
        s.expect(')')
    return int(raw)


def invocation(text):
    s = Tokens(text)
    outer = s.accept('(')
    fn = s.name()
    s.expect('(')
    key = s.ident()
    s.expect(',')
    kind = literal(s)
    s.expect(',')
    # Conversion to a SQL Server BIT parameter maps every non-zero integer to 1.
    mode = bool(literal(s))
    s.expect(')')
    collate = s.ident() if s.accept('COLLATE') else None
    if outer:
        s.expect(')')
    s.end()
    return fn,key,kind,mode,collate


def field(s):
    path = [s.ident()]
    while s.accept('.'):
        need(len(path)<3)
        path.append(s.ident())
    return tuple(path)


def branch(s,out,params):
    s.expect('SELECT')
    need(s.variable()==out)
    s.expect('=')
    value = field(s)
    s.expect('FROM')
    a = s.name()
    s.accept('INNER')
    s.expect('JOIN')
    b = s.name()
    need(a!=b and a[1]!=b[1])
    s.expect('ON')
    left = field(s)
    s.expect('=')
    right = field(s)
    s.expect('WHERE')
    ref = field(s)
    s.expect('=')
    need(s.variable()==params[0])
    s.expect('AND')
    kind = field(s)
    s.expect('=')
    need(s.variable()==params[1])
    zero = None
    if s.accept('AND'):
        zero = field(s)
        s.expect('= 0')
    s.accept(';')
    return (a,b,left,right,ref,kind),value,zero


def function(text,fn,col,mode):
    s = Tokens(text)
    s.start('FUNCTION',fn)
    s.expect('(')
    params = []
    for typ in ('INT','SMALLINT','BIT'):
        if params:
            s.expect(',')
        params.append(s.variable())
        s.expect(typ)
    typ = col['type']
    need(typ in VALUES)
    result = typ.upper()
    if typ=='varchar':
        need(1<=col['size']<=8000)
        result += ' ( '+str(col['size'])+' )'
    s.expect(') RETURNS '+result+' AS BEGIN DECLARE')
    out = s.variable()
    need(len({v.casefold() for v in [*params,out]})==4)
    s.expect(result)
    s.accept(';')
    s.expect('IF')
    need(s.variable()==params[2])
    s.expect('= 1')
    yes = branch(s,out,params)
    s.expect('ELSE')
    no = branch(s,out,params)
    need(yes[0]==no[0])
    s.expect('RETURN')
    need(s.variable()==out)
    s.accept(';')
    s.expect('END')
    s.end()
    return yes if mode else no


def recognize(t,col,expression,root,catalog,modules,deps):
    fn,key,kind,mode,collate = invocation(expression)
    need(fn==root and fn in modules and modules[fn][0]=='FN')
    need(not t['issues'] and t['pk']==[key] and not col.get('alias'))
    plain(t,[key],('int',))
    need(not collate or (col['type']=='varchar' and col['collation']==collate))
    (a,b,left,right,ref,selector),value,zero = function(modules[fn][1],fn,col,mode)
    need(deps.get(fn)=={a,b} and (t['schema'],t['name']) not in (a,b))
    need(all(x in catalog and not catalog[x]['issues'] for x in (a,b)))

    def resolve(path,types):
        matches = [(x,c) for x in (a,b) if path[:-1] in ((),x[1:],x)
                   for c in catalog[x]['columns'] if c['name']==path[-1]]
        need(len(matches)==1)
        relation,column = matches[0]
        plain(catalog[relation],[path[-1]],types)
        return relation,column

    header,_ = resolve(ref,('int',))
    detail = b if a==header else a
    need(resolve(selector,INTEGERS)[0]==header and ref[-1]!=selector[-1])
    sides = {resolve(f,('int',))[0]:f[-1] for f in (left,right)}
    need(set(sides)=={a,b} and catalog[header]['pk']==[sides[header]])
    owner,stored = resolve(value,(col['type'],))
    if zero:
        need(resolve(zero,(*INTEGERS,'money','smallmoney','decimal','numeric'))[0]==detail)
    spec = dict(key=key,header=list(header),detail=list(detail),parent=sides[header],
                link=sides[detail],ref=ref[-1],selector=selector[-1],kind=kind)
    measure = dict(header=owner==header,value=value[-1],zero=zero[-1] if zero else None,
                   type=col['type'])
    if col['type']=='varchar':
        need(0<stored['size']<=col['size'] and stored['collation'] and col['collation'])
        measure.update(size=col['size'],original=stored['collation'],collation=col['collation'])
    return spec,measure


def inspect(tables,computed,roots,catalog,modules,deps):
    for oid,cid,name,persisted,expr in computed:
        if persisted or (oid,cid) not in roots:
            continue
        t = tables[oid]
        e = t['evaluation']
        if e['unknown'] or e.get('balances') or e.get('aggregates'):
            continue
        col = next((c for c in t['columns'] if c['name']==name),None)
        try:
            need(col)
            spec,measure = recognize(t,col,expr,roots[oid,cid],catalog,modules,deps)
        except Unsupported:
            continue
        if e.setdefault('lookup',spec)==spec:
            e.setdefault('lookups',{})[name] = measure


def relation(name):
    return '.'.join(map(ms,name))


def grouped(t):
    """Collapse only identical header repetitions or a single eligible detail.

    MAX is a carrier, never a tie breaker. A predicate on the detail affects
    only its own measure; another measure may still require all joined rows.
    """
    e = t['evaluation']
    spec = e['lookup']
    ref = 'h.'+ms(spec['ref'])
    parent = 'h.'+ms(spec['parent'])
    fields = [ref+' AS hs_ref']
    conflicts = []
    for i,m in enumerate(e['lookups'].values()):
        pred = 'l.'+ms(m['zero'])+'=0' if m['zero'] else None
        def eligible(expr):
            return 'CASE WHEN '+pred+' THEN '+expr+' END' if pred else expr
        if m['header']:
            ident = eligible(parent)
            conflicts.append('MIN('+ident+')<>MAX('+ident+')')
        else:
            conflicts.append('COUNT_BIG('+eligible('1')+')>1')
        field = ('h.' if m['header'] else 'l.')+ms(m['value'])
        fields.append('MAX('+eligible(field)+') AS hs_v'+str(i))
    fields.append('CASE WHEN '+' OR '.join(conflicts)+' THEN 1 ELSE 0 END AS hs_conflict')
    return (' FROM '+relation([t['schema'],t['name']])+' d LEFT JOIN (SELECT '+','.join(fields)+
            ' FROM '+relation(spec['header'])+' h INNER JOIN '+relation(spec['detail'])+
            ' l ON '+parent+'=l.'+ms(spec['link'])+' WHERE h.'+ms(spec['selector'])+
            '='+str(int(spec['kind']))+' GROUP BY '+ref+') g ON g.hs_ref=d.'+ms(spec['key']))


def guard(c,t):
    for m in t['evaluation']['lookups'].values():
        if m['type']=='varchar':
            # Local variables use the database collation. Never cross code pages.
            c.execute("""SELECT CASE WHEN COLLATIONPROPERTY(?, 'CodePage')=
                      COLLATIONPROPERTY(CAST(DATABASEPROPERTYEX(DB_NAME(),'Collation') AS sysname),'CodePage')
                      AND COLLATIONPROPERTY(?, 'CodePage')=COLLATIONPROPERTY(?, 'CodePage')
                      THEN 1 ELSE 0 END""",m['original'],m['collation'],m['original'])
            if c.fetchone()[0]!=1:
                return False
    c.execute('SELECT COUNT_BIG(*)'+grouped(t)+' WHERE g.hs_conflict=1')
    return c.fetchone()[0]==0


def statement(t,sample=None,ordered=False):
    e = t['evaluation']
    key = 'd.'+ms(e['lookup']['key'])
    values = {}
    for i,(label,m) in enumerate(e['lookups'].items()):
        value = 'g.hs_v'+str(i)
        if m['type']=='varchar':
            # SQL Server expects an unquoted collation name here.
            need(re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,127}',m['collation']))
            value = ('CONVERT(nvarchar(max),CONVERT(varchar('+str(int(m['size']))+'),'+value+
                     ' COLLATE DATABASE_DEFAULT) COLLATE '+m['collation']+')')
        elif m['type'] in ('money','smallmoney'):
            value = 'CONVERT(decimal(19,4),'+value+')'
        values[label] = value
    outputs = [key] if sample is not None else []
    for col in t['columns']:
        label = col['name']
        if label in values:
            if sample is not None:
                outputs.append(projection(col,'d.'))
            outputs.append(values[label])
        elif sample is None:
            outputs.append(projection(col,'d.'))
    if sample is None:
        # Recheck cardinality in the actual query, not only at probe time.
        outputs.append('ISNULL(g.hs_conflict,0)')
    sql = 'SELECT '+','.join(outputs)+grouped(t)
    if sample is not None:
        sql += ' WHERE '+key+' IN ('+','.join('?' for _ in sample)+')'
    if ordered:
        sql += ' ORDER BY '+key
    return sql
