"""Name-independent lookup recognition, execution guards and fallback recovery."""
from threading import Event
from unittest import TestCase
from unittest.mock import Mock,patch

from heterosync import adaptive, computed, lookup_projection as lookup, schema_sync, stage_review
from heterosync.engine import Stop
from heterosync.schema_parallel import Part, divide, Cancelled


def routine(name,typ,yes,no,zero=False):
    def query(value,flag):
        return ('SELECT @result='+value+' FROM dbo.Book INNER JOIN dbo.Line ON Book.nr=Line.link '
                'WHERE Book.ref=@key AND classId=@kind'+(' AND '+flag+'=0' if zero else ''))
    return f"""CREATE FUNCTION [dbo].[{name}](@key int,@kind smallint,@mode bit)
    RETURNS {typ} AS BEGIN DECLARE @result {typ}
    IF @mode=1 {query(yes,'flagA')} ELSE {query(no,'flagB')}
    RETURN @result END"""


def fixture():
    def table(i,name,key,fields):
        cols=[dict(name=k,type=v,computed=False,size=32,collation='Latin1_General_CI_AS')
              for k,v in fields]
        return dict(id=i,name=name,schema='dbo',pk=[key],columns=cols,issues=[],rows=50000)
    t=table(1,'Orders','Id',[('Id','int'),('Price','money'),('Caption','varchar'),('Other','int')])
    for c in t['columns'][1:]:
        c['computed']=True
    t['evaluation']=dict(unknown=False,runtime=['Price','Caption','Other'],weight=50,
                         functions={'Price':['dbo.ReadPrice'],'Caption':['dbo.ReadText'],'Other':['dbo.Direct']})
    h=table(2,'Book','nr',[('nr','int'),('ref','int'),('classId','int'),('fee','money'),('discount','money')])
    d=table(3,'Line','seq',[('seq','int'),('link','int'),('flagA','money'),('flagB','money'),('label','varchar')])
    f,g=('dbo','ReadPrice'),('dbo','ReadText')
    modules={f:('FN',routine(f[1],'money','Book.fee','Book.discount')),
             g:('FN',routine(g[1],'varchar(32)','Line.label','Line.label',True))}
    cc=[(1,2,'Price',False,'([dbo].[ReadPrice]([Id],8,2))'),
        (1,3,'Caption',False,'([dbo].[ReadText]([Id],(8),(0)) collate Latin1_General_CI_AS)')]
    catalog={('dbo',r['name']):r for r in (h,d,t)}
    deps={fn:{('dbo','Book'),('dbo','Line')} for fn in modules}
    return {1:t,2:h,3:d},cc,{(1,2):f,(1,3):g},catalog,modules,deps


def candidate():
    args=fixture()
    lookup.inspect(*args)
    return args[0][1]


class LookupCases(TestCase):
    def test_combines_only_compatible_columns_and_preserves_native(self):
        t=candidate()
        self.assertEqual(set(t['evaluation']['lookups']),{'Price','Caption'})
        t['useLookup']=True
        sql=lookup.statement(t,ordered=True)
        self.assertEqual(sql.count('GROUP BY'),1)
        self.assertIn('LEFT JOIN',sql)
        self.assertIn('MAX(h.[fee])',sql)  # 2 becomes BIT 1
        self.assertIn('WHEN l.[flagB]=0 THEN l.[label]',sql)
        self.assertIn('d.[Other]',sql)
        self.assertNotIn('d.[Price]',sql)
        self.assertNotIn('d.[Caption]',sql)
        self.assertIn('COUNT_BIG(',sql)
        self.assertIn('MIN(h.[nr])<>MAX(h.[nr])',sql)
        self.assertTrue(sql.endswith('ORDER BY d.[Id]'))
        self.assertEqual(computed.functions(t),['dbo.Direct'])
        self.assertEqual(adaptive.labels([t])['lookupColumns'],['Caption','Price'])
        self.assertLess(adaptive.weight(t),50)
        self.assertEqual(divide(None,t,4),[Part(t)])
        sample=lookup.statement(t,[10,11])
        self.assertIn('d.[Price]',sample)
        self.assertIn('d.[Caption]',sample)
        self.assertNotIn('d.[Other]',sample)
        self.assertTrue(sample.endswith('IN (?,?)'))

    def test_rejects_mismatched_dependencies_types_and_extra_statements(self):
        for case in ('unresolved','stored','extra','unsafe','alias','wrong_kind','wrong_ref','overflow',
                     'extra_dep','protected','computed','nonunique','unknown','foreign','join'):
            args=fixture()
            ts,cc,roots,catalog,modules,deps=args
            f=roots[1,2]
            body=modules[f][1]
            if case=='unresolved':deps[f]=set()
            if case=='stored':cc[0]=(*cc[0][:3],True,cc[0][4])
            if case=='extra':body+='; SELECT 1'
            if case=='unsafe':body=body.replace('RETURN','SET @result=0 RETURN')
            if case=='alias':ts[2]['columns'][3]['alias']=True
            if case=='wrong_kind':body=body.replace('classId=@kind','classId=@key')
            if case=='wrong_ref':body=body.replace('Book.ref=@key','Book.ref=@kind')
            if case=='overflow':cc[0]=(*cc[0][:4],cc[0][4].replace(',8,',',32768,'))
            if case=='extra_dep':deps[f].add(('dbo','View'))
            if case=='protected':ts[3]['issues']=['protected']
            if case=='computed':ts[2]['columns'][3]['computed']=True
            if case=='nonunique':ts[2]['pk']=[]
            if case=='unknown':ts[1]['evaluation']['unknown']=True
            if case=='foreign':ts[1]['pk']=['Other']
            if case=='join':body=body.replace('INNER JOIN','LEFT JOIN')
            modules[f]=('FN',body)
            lookup.inspect(*args)
            self.assertNotIn('Price',ts[1]['evaluation'].get('lookups',{}),case)

    def test_ambiguous_or_truncated_column_does_not_qualify(self):
        for case in ('type','width','selector','collation','shadow'):
            args=fixture()
            ts,cc,roots,_,modules,_=args
            if case=='type':ts[3]['columns'][-1]['type']='nvarchar'
            if case=='width':ts[3]['columns'][-1]['size']=40
            if case=='selector':cc[1]=(*cc[1][:4],cc[1][4].replace('(8)','(7)'))
            if case=='collation':cc[1]=(*cc[1][:4],cc[1][4].replace('Latin1','Other'))
            if case=='shadow':ts[2]['columns'].append(dict(name='flagB',type='int',computed=False))
            lookup.inspect(*args)
            self.assertNotIn('Caption',ts[1]['evaluation'].get('lookups',{}),case)

    def test_authorized_probe_fails_closed(self):
        for code,collision,keys,rows,ok in [
            (1,0,[(5,)],[(5,7,7,None,None)],True),
            (1,0,[(5,)],[(5,7,7,None,'')],False),
            (1,0,[(5,)],[(6,7,7,None,None)],False),
            (1,0,[],[],False),(0,0,[],[],False),(1,1,[],[],False)]:
            src=Mock()
            cur=src.cursor.return_value
            cur.fetchone.side_effect=[(code,),(collision,)]
            cur.execute.side_effect=[None,None,keys,rows]
            t=candidate()
            stats={}
            computed.activate(src,[t],Event(),stats.update)
            self.assertEqual(bool(t.get('useLookup')),ok)
            self.assertEqual(stats['lookupTables'],int(ok))
            self.assertEqual(stats['nativeFallbacks'],int(not ok))

    def test_drift_after_probe_aborts_and_fresh_read_is_native(self):
        t=dict(candidate(),useLookup=True,target='orders')
        cur=Mock()
        cur.cursor.return_value.fetchmany.side_effect=[[(5,2,None,9,0)],[(8,3,None,7,1)]]
        blocks=schema_sync.source_rows(cur,t,128,Event(),key='Id')
        self.assertEqual(next(blocks),[(5,2,None,9)])
        with self.assertRaisesRegex(Stop,'LOOKUP_CHANGED'):
            next(blocks)
        with self.assertRaisesRegex(Stop,'SCHEMA_PARITY'):
            list(schema_sync.source_rows(None,t,128,Event(),Part(t,1,9)))
        with patch.object(schema_sync,'verify',return_value=dict(matched=1,extra=0,missing=0,different=0)) as check:
            schema_sync.parity(cur,None,[t],{1:'orders'},128,Event(),Mock(),True)
            self.assertFalse(check.call_args.args[2]['useLookup'])
        self.assertTrue(t['useLookup'])

    def test_preflight_ranges_are_independent_and_bound_to_evidence(self):
        t=dict(candidate(),snapshotCheck=True)
        parts=[Part(t,None,10),Part(t,10,None)]
        pool=parts,2,Mock()
        events=[]
        evidence={}
        def fake(tasks,workers,session,stop,report,names,cap,local,receive):
            for part in reversed(tasks):
                self.assertTrue(part.preflight)
                report(scanned=10,completed=1)
                receive(part,(dict(matched=10,missing=0,extra=0,different=0),
                              {computed.part_key(part):(10,b'proof')}))
        with patch.object(stage_review,'dispatch',fake):
            counts=stage_review.check_ranges(pool,t,{1:'copy'},512,Event(),
                                              lambda **k:events.append(k),evidence)
        self.assertEqual(counts['matched'],20)
        self.assertEqual(events[-1]['checkRows'],20)
        self.assertFalse(any('completed' in e for e in events))
        self.assertTrue(all(p.expected for p in computed.attach(parts,evidence)))
        for flag in ('useWindow','useGroup','useLookup'):
            self.assertIsNone(stage_review.check_ranges(pool,dict(t,**{flag:True}),{},32,Event(),Mock(),{}))
        with patch.object(stage_review,'dispatch',side_effect=Cancelled()),self.assertRaises(Cancelled):
            stage_review.check_ranges(pool,t,{},32,Event(),Mock(),{})
