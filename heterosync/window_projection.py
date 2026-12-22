"""Recognize one exact running-balance algebra; never execute catalog SQL text."""
import re
from contextlib import closing

from .schema_plan import ms, projection
from .schema_parallel import check


class Unsupported(ValueError):
    pass


def need(condition):
    if not condition:
        raise Unsupported()


class Tokens:
    """Closed grammar. Reject block comments, strings, hints, extra clauses and partial matches."""
    def __init__(self, text):
        need(text and len(text) <= 32768)
        # Replace single-line comments with whitespace, never merge tokens.
        text = re.sub(r'--[^\r\n]*', ' ', text)
        tokens = re.findall(r'\s+|\[[A-Za-z_]\w*\]|@?[A-Za-z_]\w*|<=|>=|\d+|.', text, re.ASCII)
        self.seq = iter(t for t in tokens if not t.isspace())
        self.token = next(self.seq, '')

    def take(self):
        value = self.token
        need(value)
        self.token = next(self.seq, '')
        return value

    def accept(self, word):
        if self.token.upper() == word:
            self.take()
            return True
        return False

    def expect(self, words):
        for word in words.split():
            need(self.accept(word))

    def ident(self):
        value = self.take().strip('[]')
        need(re.fullmatch(r'[A-Za-z_]\w*', value, re.ASCII))
        return value

    def variable(self):
        value = self.take()
        need(re.fullmatch(r'@[A-Za-z_]\w*', value, re.ASCII))
        return value

    def name(self):
        first = self.ident()
        return (first, self.ident()) if self.accept('.') else ('dbo', first)

    def start(self, kind, name):
        if self.accept('CREATE'):
            if self.accept('OR'):
                self.expect('ALTER')
        else:
            self.expect('ALTER')
        self.expect(kind)
        need(self.name() == name)

    def end(self):
        self.accept(';')
        need(not self.token)


def call(text):
    s = Tokens(text)
    outer = s.accept('(')
    function = s.name()
    s.expect('(')
    key = s.ident()
    s.expect(',')
    group = s.ident()
    s.expect(',')
    link = s.ident()
    s.expect(')')
    if outer:
        s.expect(')')
    s.end()
    return function, key, group, link


def aggregate(text, function, key, group):
    s = Tokens(text)
    s.start('FUNCTION', function)
    s.expect('(')
    params = []
    for i in range(3):
        if i:
            s.expect(',')
        params.append(s.variable())
        s.expect('INT')
    s.expect(') RETURNS MONEY AS BEGIN')
    variables = []
    for _ in range(3):
        s.expect('DECLARE')
        variables.append(s.variable())
        s.expect('MONEY')
        s.accept(';')
    out, left, right = variables
    need(len(set(v.lower() for v in params + variables)) == 6)
    s.expect('SELECT')
    values = {}
    for var in (left, right):
        if values:
            s.expect(',')
        need(s.variable() == var)
        s.expect('= SUM (')
        values[var] = s.ident()
        s.expect(')')
    s.expect('FROM')
    view = s.name()
    s.expect('WHERE')
    need(s.ident() == group)
    s.expect('=')
    need(s.variable() == params[1])
    s.expect('AND')
    need(s.ident() == key)
    s.expect('<=')
    need(s.variable() == params[0])
    s.expect('AND')
    period = s.ident()
    s.expect('= ( SELECT')
    need(s.ident() == period)
    s.expect('FROM')
    header = s.name()
    s.expect('WHERE')
    header_key = s.ident()
    s.expect('=')
    need(s.variable() == params[2])
    s.expect(') AND')
    flag = s.ident()
    s.expect('= 1')
    s.accept(';')
    s.expect('SET')
    need(s.variable() == out)
    s.expect('=')
    a = s.variable()
    s.expect('-')
    b = s.variable()
    need({a,b} == {left,right})
    s.accept(';')
    s.expect('IF')
    need(s.variable() == out)
    s.expect('< 0 SET')
    need(s.variable() == out)
    s.expect('= 0')
    s.accept(';')
    s.expect('RETURN')
    need(s.variable() == out)
    s.accept(';')
    s.expect('END')
    s.end()
    return view, header, header_key, period, flag, (values[a],values[b])


def validate_view(text, view, header, detail, header_key, link, fields, stored):
    s = Tokens(text)
    s.start('VIEW', view)
    s.expect('AS SELECT')
    sources = {}
    while True:
        source = s.name()
        s.expect('.')
        col = s.ident()
        need(source in (header,detail) and col not in sources)
        sources[col] = source
        if not s.accept(','):
            break
    # A stale view with mismatched output labels must not be rewritten.
    need(list(sources) == stored)
    need(all(sources.get(col) == parent for col,parent in fields))
    s.expect('FROM')
    need(s.name() == header)
    if s.accept('LEFT'):
        s.accept('OUTER')
    else:
        s.accept('INNER')
    s.expect('JOIN')
    need(s.name() == detail)
    s.expect('ON')
    need(s.name() == header)
    s.expect('.')
    need(s.ident() == header_key)
    s.expect('=')
    need(s.name() == detail)
    s.expect('.')
    need(s.ident() == link)
    s.end()


def plain(table, names, types):
    cols = {c['name']:c for c in table['columns']}
    for name in names:
        c = cols.get(name)
        need(c and not c['computed'] and not c.get('alias') and c['type'] in types)


def recognize(t, column, expression, catalog, modules, dependencies, outputs):
    fn, key, group, link = call(expression)
    detail = t['schema'],t['name']
    need(not t['issues'] and t['pk'] == [key] and len({key,group,link}) == 3)
    need(column['type'] == 'money' and not column.get('alias'))
    plain(t, (key,group,link), ('int',))
    need(fn in modules and modules[fn][0] == 'FN')
    view, header, parent, period, flag, amounts = aggregate(modules[fn][1],fn,key,group)
    need(view in modules and modules[view][0] == 'V')
    need(header in catalog and header != detail)
    h = catalog[header]
    need(not h['issues'] and h['pk'] == [parent])
    need(dependencies.get(fn) == {view,header} and dependencies.get(view) == {detail,header})
    plain(t, amounts, ('money',))
    plain(h, (parent,), ('int',))
    plain(h, (period,), ('smallint','int','tinyint','bigint'))
    plain(h, (flag,), ('bit','int','smallint','tinyint'))
    fields = [(n,detail) for n in (key,group,*amounts)] + [(period,header),(flag,header)]
    validate_view(modules[view][1],view,header,detail,parent,link,fields,outputs.get(view))
    return dict(key=key,group=group,link=link,header=list(header),parent=parent,
                period=period,flag=flag), list(amounts)


def inspect(src, tables, computed, edges):
    """Load metadata only for direct scalar functions and their direct views."""
    candidates = {(oid,cid):expr for oid,cid,_,stored,expr in computed
                  if not stored and oid in tables and len(tables[oid]['pk']) == 1}
    roots = {(oid,cid):(schema,name) for oid,cid,obj,kind,schema,name in edges
             if (oid,cid) in candidates and kind == 'FN'}
    if not roots:
        return
    names = {obj:(schema,name) for _,_,obj,kind,schema,name in edges if kind in ('FN','V')}
    used = set(roots.values())
    ids = {i for i,n in names.items() if n in used}
    # Include bounded nested view dependencies needed to validate grouped reads.
    for _ in range(6):
        more = {obj for oid,_,obj,kind,_,_ in edges if oid in ids and kind == 'V'}-ids
        if not more:
            break
        ids.update(more)
    deps = {}
    for oid,_,_,_,schema,name in edges:
        if oid in ids:
            deps.setdefault(names[oid],set()).add((schema,name))
    modules, outputs, types = {}, {}, {}
    with closing(src.cursor()) as c:
        wanted = sorted(ids)
        for start in range(0,len(wanted),256):
            chunk = wanted[start:start+256]
            params = ','.join('?' for _ in chunk)
            for obj,kind,text in c.execute("""
                SELECT m.object_id,RTRIM(o.type),m.definition
                FROM sys.sql_modules m JOIN sys.objects o ON o.object_id=m.object_id
                WHERE m.object_id IN ("""+params+""") AND m.execute_as_principal_id IS NULL
                  AND m.uses_ansi_nulls=1 AND DATALENGTH(m.definition)<=65536""",*chunk):
                modules[names[obj]] = kind,text
            for obj,name,typ in c.execute("""
                SELECT c.object_id,c.name,TYPE_NAME(c.user_type_id)
                FROM sys.columns c JOIN sys.views v ON v.object_id=c.object_id
                WHERE c.object_id IN ("""+params+") ORDER BY c.object_id,c.column_id",*chunk):
                outputs.setdefault(names[obj],[]).append(name)
                types.setdefault(names[obj],{})[name] = typ
    catalog = {(t['schema'],t['name']):t for t in tables.values()}
    for oid,cid,col,stored,expr in computed:
        if stored or (oid,cid) not in roots or tables[oid]['evaluation']['unknown']:
            continue
        t = tables[oid]
        column = next((c for c in t['columns'] if c['name']==col),None)
        try:
            need(column and call(expr)[0] == roots[oid,cid])
            spec, amounts = recognize(t,column,expr,catalog,modules,deps,outputs)
        except Unsupported:
            continue
        info = t['evaluation']
        # Only one common partition/order per table. Leave unrelated expressions native.
        if info.setdefault('window',spec) != spec:
            continue
        info.setdefault('balances',{})[col] = amounts
        keys = [spec['group'],spec['key']]
        if not any([c[0] for c in i['columns'][:2]] == keys for i in t['indexes']):
            info['suggestIndex'] = keys
    from . import group_projection
    group_projection.inspect(tables,computed,roots,catalog,modules,deps,outputs,types)
    from . import lookup_projection
    lookup_projection.inspect(tables,computed,roots,catalog,modules,deps)


def statement(t, sample=None, ordered=False):
    """One whole-table window. Filter sample keys ONLY outside the window."""
    e = t['evaluation']
    spec, balances = e['window'],e['balances']
    name = ms(t['schema'])+'.'+ms(t['name'])
    header = '.'.join(map(ms,spec['header']))
    key = 'd.'+ms(spec['key'])
    group = 'd.'+ms(spec['group'])
    period = 'h.'+ms(spec['period'])
    active = 'h.'+ms(spec['flag'])+'=1 AND '+group+' IS NOT NULL AND '+period+' IS NOT NULL'
    frame = ' OVER (PARTITION BY '+group+','+period+' ORDER BY '+key+' ROWS UNBOUNDED PRECEDING)'
    sums = {}
    fields = [key+' AS [hs_id]']
    for pair in balances.values():
        for amount in pair:
            if amount not in sums:
                alias = ms('hs_sum_'+str(len(sums)))
                sums[amount] = 'w.'+alias
                fields.append('SUM(CASE WHEN '+active+' THEN d.'+ms(amount)+' END)'+frame+' AS '+alias)
    inner = ('SELECT '+','.join(fields)+' FROM '+name+' d LEFT JOIN '+header+
             ' h ON h.'+ms(spec['parent'])+'=d.'+ms(spec['link']))
    outputs = []
    for col in t['columns']:
        field = col['name']
        if field not in balances:
            if sample is None:
                outputs.append(projection(col,'d.'))
            continue
        a,b = balances[field]
        diff = '('+sums[a]+'-'+sums[b]+')'
        value = 'CONVERT(decimal(19,4),CASE WHEN '+diff+'<0 THEN 0 ELSE '+diff+' END)'
        if sample is not None:
            outputs.append(projection(col,'d.'))
        outputs.append(value)
    if sample is not None:
        outputs.insert(0,key)
    sql = ('SELECT '+','.join(outputs)+' FROM '+name+' d JOIN ('+inner+') w ON w.[hs_id]='+key)
    if sample is not None:
        sql += ' WHERE '+key+' IN ('+','.join('?' for _ in sample)+')'
    if ordered:
        sql += ' ORDER BY '+key
    return sql


def probe(src,t,stop,grouped=False,lookup=False):
    """Validate native vs. projected values at deterministic, spread-out actual keys."""
    from . import group_projection, lookup_projection
    if lookup:
        render,kind,measures = lookup_projection.statement,'lookup','lookups'
    elif grouped:
        render,kind,measures = group_projection.statement,'group','aggregates'
    else:
        render,kind,measures = statement,'window','balances'
    spec = t['evaluation'][kind]
    width = len(t['evaluation'][measures])
    key = ms(spec['key'])
    name = ms(t['schema'])+'.'+ms(t['name'])
    check(stop)
    with closing(src.cursor()) as c:
        if lookup and not lookup_projection.guard(c,t):
            return 0
        check(stop)
        guard = group_projection.precision_guard(t) if grouped else None
        if guard:
            if c.execute(guard).fetchone()[0]!=0:
                return 0
            check(stop)
        keys = [r[0] for r in c.execute(
            'SELECT k FROM (SELECT '+key+' k,ROW_NUMBER() OVER(ORDER BY '+key+') rn,'
            'COUNT_BIG(*) OVER() n FROM '+name+') s WHERE rn IN (1,2,n/8+1,n/4+1,n/2+1,3*n/4+1,7*n/8+1,n-1,n)')]
        if not keys:
            return 0
        check(stop)
        seen = set()
        for row in c.execute(render(t,keys),*keys):
            check(stop)
            if len(row)!=1+2*width or row[0] in seen or any(
                    a != b for a,b in zip(row[1::2],row[2::2],strict=True)):
                return 0
            seen.add(row[0])
        return len(keys) if seen == set(keys) else 0
