"""Conditional aggregate projection: recognition, negative cases and transfer contracts."""
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from heterosync import adaptive, computed, group_projection as grouped, schema_sync
from heterosync.engine import Stop
from heterosync.schema_parallel import Part, divide
from heterosync.window_projection import Unsupported

MEAN = """CREATE FUNCTION dbo.PositiveMean(@id int) RETURNS real AS BEGIN
 DECLARE @result real;
 SELECT @result=AVG(Reading) FROM dbo.Eligible
 WHERE Batch=@id AND Reading>0 AND Enabled=1;
 IF @result IS NULL SET @result=0;
 RETURN @result; END"""
COUNT = """CREATE FUNCTION dbo.BandCount(@id int,@mode tinyint) RETURNS smallint AS BEGIN
 DECLARE @result smallint
 IF @mode=1 SELECT @result=COUNT(*) FROM dbo.Eligible
 WHERE Batch=@id AND Reading>=Cutoff AND Enabled=1
 ELSE SELECT @result=COUNT(*) FROM dbo.Eligible
 WHERE Batch=@id AND Reading<Cutoff AND Enabled=1
 IF @result IS NULL SET @result=0
 RETURN @result END"""
BASE = """CREATE VIEW dbo.ValuesByLot AS
 SELECT dbo.Samples.LotId AS Batch,dbo.Samples.Reading,dbo.Lots.Cutoff,dbo.Samples.Sensor
 FROM dbo.Samples INNER JOIN dbo.Lots ON dbo.Samples.LotId=dbo.Lots.Id"""
VIEW = """CREATE VIEW dbo.Eligible AS
 SELECT dbo.ValuesByLot.Batch,dbo.ValuesByLot.Reading,dbo.ValuesByLot.Cutoff,dbo.Sensors.Enabled
 FROM dbo.ValuesByLot LEFT OUTER JOIN dbo.Sensors ON dbo.ValuesByLot.Sensor=dbo.Sensors.Id"""
EXPRESSIONS = [('MeanValue','real','PositiveMean','[Id]'),
               ('Accepted','smallint','BandCount','[Id],(1)'),
               ('Rejected','smallint','BandCount','[Id],(2)')]


def model():
    def table(oid,name,**cols):
        return dict(id=oid,name=name,schema='dbo',pk=['Id'],issues=[],indexes=[],rows=10000,
                    columns=[dict(name=k,type=v,computed=False) for k,v in cols.items()])
    t=table(1,'Lots',Id='int',Cutoff='real')
    samples=table(2,'Samples',Id='int',LotId='int',Reading='real',Sensor='int')
    sensors=table(3,'Sensors',Id='int',Enabled='tinyint')
    catalog={('dbo',x['name']):x for x in (t,samples,sensors)}
    v,b,f,c=[('dbo',x) for x in ('Eligible','ValuesByLot','PositiveMean','BandCount')]
    modules={v:('V',VIEW),b:('V',BASE),f:('FN',MEAN),c:('FN',COUNT)}
    deps={v:{b,('dbo','Sensors')},b:{('dbo','Samples'),('dbo','Lots')},f:{v},c:{v}}
    types={v:dict(Batch='int',Reading='real',Cutoff='real',Enabled='tinyint'),
           b:dict(Batch='int',Reading='real',Cutoff='real',Sensor='int')}
    outputs={k:list(d) for k,d in types.items()}
    roots,cc={},[]
    for cid,(label,typ,fn,args) in enumerate(EXPRESSIONS,3):
        t['columns'].append(dict(name=label,type=typ,computed=True))
        roots[1,cid]=('dbo',fn)
        cc.append((1,cid,label,False,'([dbo].['+fn+']('+args+'))'))
    t['evaluation']=dict(runtime=[c[0] for c in EXPRESSIONS],unknown=False,weight=32,
                         functions={c[0]:['dbo.'+c[2]] for c in EXPRESSIONS})
    return ({1:t},cc,roots,catalog,modules,deps,outputs,types)


def candidate():
    inputs=model()
    grouped.inspect(*inputs)
    return inputs[0][1]


class GroupProjectionTests(TestCase):
    def test_three_measures_one_group_and_no_original_calls_in_counts(self):
        t=candidate()
        self.assertEqual(list(t['evaluation']['aggregates']),['MeanValue','Accepted','Rejected'])
        sql=grouped.statement(t,ordered=True)
        self.assertEqual(sql.count(' GROUP BY '),1)
        self.assertEqual(sql.count('FROM [dbo].[Eligible]'),1)
        self.assertIn('LEFT JOIN',sql)
        self.assertIn('AVG(CASE WHEN v.[Reading]>0 THEN v.[Reading] END)',sql)
        self.assertIn('COUNT(CASE WHEN v.[Reading]>=v.[Cutoff] THEN 1 END)',sql)
        self.assertIn('COUNT(CASE WHEN v.[Reading]<v.[Cutoff] THEN 1 END)',sql)
        self.assertIn('CONVERT(smallint,ISNULL(',sql)
        self.assertNotIn('d.[MeanValue]',sql)
        self.assertIn('HAVING COUNT_BIG(*)>65536',grouped.precision_guard(t))
        self.assertNotIn('d.[Accepted]',sql)
        self.assertNotIn('dbo.BandCount',sql)
        self.assertTrue(sql.endswith('ORDER BY d.[Id]'))
        self.assertIn('WHERE d.[Id] IN (?,?)',grouped.statement(t,[1,9]))

    def test_definition_changes_are_not_inferred(self):
        for text in (COUNT.replace('COUNT(*)','COUNT(Reading)'),COUNT.replace('>=','>'),
                     COUNT.replace('Enabled=1','Enabled=0',1),COUNT.replace('<Cutoff','<=Cutoff'),
                     COUNT.replace('@mode=1','@mode=2'),COUNT.replace('@result=0','@result=1'),
                     COUNT.replace('Reading<Cutoff','Reading<Batch'),COUNT+'; SELECT 1'):
            with self.subTest(text=text),self.assertRaises(Unsupported):
                grouped.function(text,('dbo','BandCount'),'1','smallint')
        for text in (MEAN.replace('AVG','SUM'),MEAN.replace('Reading>0','Reading>=0'),
                     MEAN.replace('Batch=@id','Batch=Batch'),MEAN.replace('real','float')):
            with self.assertRaises(Unsupported):
                grouped.function(text,('dbo','PositiveMean'),None,'real')
        for text in ('dbo.F(Id,3)','dbo.F(Id, @value)','dbo.F(Id,2) + 1','dbo.F(Id, (1)); SELECT 1'):
            with self.assertRaises(Unsupported):
                grouped.invocation(text)

    def test_reject_mismatched_metadata_and_opaque_views(self):
        for scenario in ('key','protected','unknown','cycle','outputs','types','extra','filtered','opaque'):
            args=model()
            ts,_,_,catalog,modules,deps,outputs,types=args
            v=('dbo','Eligible')
            if scenario=='key':ts[1]['pk']=['Cutoff']
            if scenario=='protected':catalog['dbo','Samples']['issues']=['protected']
            if scenario=='unknown':ts[1]['evaluation']['unknown']=True
            if scenario=='cycle':deps[v]={v}
            if scenario=='outputs':outputs[v].reverse()
            if scenario=='types':types[v]['Batch']='varchar'
            if scenario=='extra':deps[v].add(('dbo','Other'))
            if scenario=='filtered':modules[v]=('V',VIEW+' WHERE Enabled=1')
            if scenario=='opaque':modules[v]=('V',None)
            grouped.inspect(*args)
            self.assertNotIn('aggregates',ts[1]['evaluation'],scenario)

    def test_unrelated_expression_stays_native(self):
        args=model()
        args[4]['dbo','PositiveMean']=('FN',MEAN.replace('AVG','MAX'))
        grouped.inspect(*args)
        t=dict(args[0][1],useGroup=True)
        self.assertEqual(computed.functions(t),['dbo.PositiveMean'])
        self.assertIn('d.[MeanValue]',grouped.statement(t))
        self.assertEqual(adaptive.labels([t])['groupColumns'],['Accepted','Rejected'])

    def test_probe_and_fallback_are_per_table(self):
        t=candidate()
        for results,ok in [([(7,1.5,1.5,2,2,0,0)],True),
                           ([(7,1.5,1.51,2,2,0,0)],False),
                           ([(7,1.5,1.5,2,2,0,1)],False), ([(7,0,0)],False),([],False)]:
            src=Mock()
            src.cursor.return_value.execute.side_effect=[Mock(fetchone=lambda:(0,)),[(7,)],results]
            history=[]
            computed.activate(src,[t],Event(),lambda **kw:history.append(kw))
            self.assertEqual(t.get('useGroup',False),ok)
            self.assertEqual(history[-2]['groupTables'],int(ok))
            self.assertEqual(history[-2]['nativeFallbacks'],int(not ok))
            self.assertEqual(history[-2]['windowTables'],0)
            self.assertEqual(bool(computed.functions(t)),not ok)
            self.assertFalse(t.get('useWindow'))

    def test_precision_guard_rejects_before_sampling(self):
        t=candidate()
        src=Mock()
        src.cursor.return_value.execute.return_value.fetchone.return_value=(1,)
        computed.activate(src,[t],Event(),Mock())
        self.assertNotIn('useGroup',t)
        src.cursor.return_value.execute.assert_called_once()
        self.assertIn('CONVERT(float,MIN(',src.cursor.return_value.execute.call_args.args[0])
        del t['evaluation']['aggregates']['MeanValue']
        self.assertIsNone(grouped.precision_guard(t))

    def test_whole_table_streaming_and_independent_verification(self):
        t=dict(candidate(),useGroup=True,target='lots')
        self.assertEqual(divide(None,t,4),[Part(t)])
        self.assertLess(adaptive.weight(t),t['evaluation']['weight'])
        with self.assertRaisesRegex(Stop,'SCHEMA_PARITY'):
            list(schema_sync.source_rows(None,t,64,Event(),Part(t,5,None)))
        src=Mock()
        src.cursor.return_value.fetchmany.side_effect=[[(1,40,30,2,1)],[]]
        self.assertEqual(list(schema_sync.source_rows(src,t,9,Event(),key='Id')), [[(1,40,30,2,1)]])
        self.assertIn('GROUP BY',src.cursor.return_value.execute.call_args.args[0])
        with patch.object(schema_sync,'verify',return_value=dict(matched=1,missing=0,extra=0,different=0)) as verify:
            schema_sync.parity(src,None,[t],{1:'lots'},64,Event(),Mock(),True)
            self.assertFalse(verify.call_args.args[2]['useGroup'])
        self.assertTrue(t['useGroup'])
