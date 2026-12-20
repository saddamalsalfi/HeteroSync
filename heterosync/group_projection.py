"""Closed, metadata-bound rewrites for keyed, conditional AVG / COUNT scalar UDFs."""
from .schema_plan import ms, projection
from .window_projection import Tokens, Unsupported, need, plain

INTEGER = ('tinyint','smallint','int','bigint')
VALUE = (*INTEGER,'decimal','numeric','real','money','smallmoney')


def invocation(text):
    """Direct invocation only: fn(pk) or fn(pk, constant selector)."""
    s = Tokens(text)
    outer = s.accept('(')
    fn = s.name()
    s.expect('(')
    key = s.ident()
    selector = None
    if s.accept(','):
        wrapped = s.accept('(')
        selector = s.take()
        need(selector in ('1','2'))
        if wrapped:
            s.expect(')')
    s.expect(')')
    if outer:
        s.expect(')')
    s.end()
    return fn,key,selector


def read_query(s, variable, param, operation):
    s.expect('SELECT')
    need(s.variable() == variable)
    if operation == 'average':
        s.expect('= AVG (')
        value = s.ident()
        s.expect(')')
    else:
        s.expect('= COUNT ( * )')
    s.expect('FROM')
    view = s.name()
    s.expect('WHERE')
    group = s.ident()
    s.expect('=')
    need(s.variable() == param)
    s.expect('AND')
    score = s.ident()
    threshold = None
    if operation == 'average':
        need(value == score)
        s.expect('> 0')
    else:
        s.expect('>=' if operation=='atLeast' else '<')
        threshold = s.ident()
    s.expect('AND')
    flag = s.ident()
    s.expect('= 1')
    s.accept(';')
    return view,group,score,flag,threshold


def function(text,fn,selector,typ):
    """Accept the complete definition, including the two count branches and NULL policy."""
    s = Tokens(text)
    s.start('FUNCTION',fn)
    s.expect('(')
    param = s.variable()
    s.expect('INT')
    variables = [param]
    if selector is not None:
        s.expect(',')
        mode = s.variable()
        variables.append(mode)
        s.expect('TINYINT')
        need(typ in ('smallint','int','bigint'))
    else:
        need(typ in ('real','int','bigint'))
    s.expect(') RETURNS '+typ.upper()+' AS BEGIN DECLARE')
    out = s.variable()
    variables.append(out)
    need(len(set(x.casefold() for x in variables))==len(variables))
    s.expect(typ.upper())
    s.accept(';')
    if selector is None:
        operation = 'average'
        query = read_query(s,out,param,operation)
    else:
        s.expect('IF')
        need(s.variable()==mode)
        s.expect('= 1')
        query = read_query(s,out,param,'atLeast')
        s.expect('ELSE')
        need(read_query(s,out,param,'below')==query)
        operation = 'atLeast' if selector=='1' else 'below'
    s.expect('IF')
    need(s.variable()==out)
    s.expect('IS NULL SET')
    need(s.variable()==out)
    s.expect('= 0')
    s.accept(';')
    s.expect('RETURN')
    need(s.variable()==out)
    s.accept(';')
    s.expect('END')
    s.end()
    return query,operation


def view_columns(view,catalog,modules,deps,outputs,types,ancestors=()):
    """Only deterministic column projections and equijoins, including nested views.
    Query the actual view rather than reconstructing its join cardinality.
    """
    need(view not in ancestors and len(ancestors)<6)
    need(view in modules and modules[view][0]=='V')
    s = Tokens(modules[view][1])
    s.start('VIEW',view)
    s.expect('AS SELECT')
    columns = {}
    def field():
        relation = s.name()
        s.expect('.')
        return relation,s.ident()
    while True:
        relation,col = field()
        label = s.ident() if s.accept('AS') else col
        need(label not in columns)
        columns[label] = relation,col
        if not s.accept(','):
            break
    need(list(columns)==outputs.get(view))
    s.expect('FROM')
    relations = {s.name()}
    joined = []
    while s.token not in ('',';'):
        if s.accept('LEFT'):
            s.accept('OUTER')
        else:
            s.accept('INNER')
        s.expect('JOIN')
        relation = s.name()
        need(relation not in relations)
        relations.add(relation)
        s.expect('ON')
        joined.append(field())
        s.expect('=')
        joined.append(field())
    s.end()
    need(deps.get(view)==relations)
    fields = {}
    for relation in relations:
        if relation in catalog:
            table = catalog[relation]
            need(not {'protected','policy'}.intersection(table['issues']))
            fields[relation] = {c['name']:c['type'] for c in table['columns']
                                if not c['computed'] and not c.get('alias')}
        else:
            fields[relation] = view_columns(relation,catalog,modules,deps,outputs,types,ancestors+(view,))
    for relation,col in joined:
        need(col in fields.get(relation,{}))
    available = {}
    for label,(relation,col) in columns.items():
        actual = fields.get(relation,{}).get(col)
        if actual and actual==types.get(view,{}).get(label):
            available[label] = actual
    return available


def recognize(t,column,expression,root,catalog,modules,deps,outputs,types):
    fn,key,selector = invocation(expression)
    need(fn==root and fn in modules and modules[fn][0]=='FN')
    need(not t['issues'] and t['pk']==[key] and not column.get('alias'))
    plain(t,(key,),('int',))
    query,op = function(modules[fn][1],fn,selector,column['type'])
    view,group,score,flag,threshold = query
    need(deps.get(fn)=={view})
    cols = view_columns(view,catalog,modules,deps,outputs,types)
    need(cols.get(group)=='int' and cols.get(flag) in (*INTEGER,'bit'))
    need(cols.get(score) in VALUE and len({group,score,flag})==3)
    if threshold:
        need(cols.get(threshold) in VALUE and threshold not in (group,score,flag))
    return dict(key=key,view=list(view),group=group,score=score,flag=flag,
                real=cols[score]=='real'),dict(op=op,threshold=threshold,type=column['type'])


def inspect(tables,computed,roots,catalog,modules,deps,outputs,types):
    for oid,cid,col,stored,expr in computed:
        if stored or (oid,cid) not in roots:
            continue
        t = tables[oid]
        e = t['evaluation']
        if e['unknown'] or e.get('balances'):
            continue
        column = next((c for c in t['columns'] if c['name']==col),None)
        try:
            need(column)
            spec,measure = recognize(t,column,expr,roots[oid,cid],catalog,modules,deps,outputs,types)
        except Unsupported:
            continue
        # Never combine different views, keys, metrics or filters in one pass.
        if e.setdefault('group',spec)==spec:
            e.setdefault('aggregates',{})[col] = measure


def precision_guard(t):
    """A bounded-exponent sum of positive REALs fits SQL Server's double accumulator.

    Check this separately: SQL Server can evaluate a scalar UDF in an unused
    CASE branch for every row. Never leave the native average in the copy query.
    """
    e = t['evaluation']
    spec = e['group']
    if not spec['real'] or not any(m['op']=='average' for m in e['aggregates'].values()):
        return None
    score = 'v.'+ms(spec['score'])
    view = '.'.join(map(ms,spec['view']))
    # 24 mantissa bits + <=11 exponent steps + <=16 bits of accumulation < 53.
    # One exceptional group disables this optimization for the table.
    # Avoid a TOP row goal: with nested views it can drive repeated index scans.
    return ('SELECT COUNT_BIG(*) FROM (SELECT v.'+ms(spec['group'])+
            ' FROM '+view+' v WHERE v.'+ms(spec['flag'])+
            '=1 AND '+score+'>0 GROUP BY v.'+ms(spec['group'])+
            ' HAVING COUNT_BIG(*)>65536 OR MAX('+score+')>CONVERT(float,MIN('+score+'))*1024) AS risks')


def statement(t, sample=None, ordered=False):
    """One grouped input; preserve the exact view, threshold, row multiplicity and types."""
    e = t['evaluation']
    spec,aggregates = e['group'],e['aggregates']
    name = ms(t['schema'])+'.'+ms(t['name'])
    key = 'd.'+ms(spec['key'])
    view = '.'.join(map(ms,spec['view']))
    grouping = 'v.'+ms(spec['group'])
    score = 'v.'+ms(spec['score'])
    positive = 'CASE WHEN '+score+'>0 THEN '+score+' END'
    fields = [grouping+' AS [hs_group]']
    outputs = [key] if sample is not None else []
    expressions = {}
    for col in t['columns']:
        label = col['name']
        if label not in aggregates:
            if sample is None:
                outputs.append(projection(col,'d.'))
            continue
        measure = aggregates[label]
        op = measure['op']
        if op=='average':
            expr = 'AVG('+positive+')'
        else:
            compare = {'atLeast':'>=','below':'<'}[op]
            expr = 'COUNT(CASE WHEN '+score+compare+'v.'+ms(measure['threshold'])+' THEN 1 END)'
        if expr not in expressions:
            alias = ms('hs_a'+str(len(expressions)))
            fields.append(expr+' AS '+alias)
            expressions[expr] = 'g.'+alias
        typ = measure['type']
        need(typ in ('real','int','bigint','smallint'))
        value = 'CONVERT('+typ+',ISNULL('+expressions[expr]+',0))'
        if sample is not None:
            outputs.append(projection(col,'d.'))
        outputs.append(value)
    inner = ('SELECT '+','.join(fields)+' FROM '+view+' v WHERE v.'+ms(spec['flag'])+
             '=1 GROUP BY '+grouping)
    sql = ('SELECT '+','.join(outputs)+' FROM '+name+' d LEFT JOIN ('+inner+
           ') g ON g.[hs_group]='+key)
    if sample is not None:
        sql += ' WHERE '+key+' IN ('+','.join('?' for _ in sample)+')'
    if ordered:
        sql += ' ORDER BY '+key
    return sql
