"""Publish one self-contained Arabic matrix plus JSON and an analysis database."""
import argparse
from html import escape
import json
from pathlib import Path
import sqlite3
from contextlib import closing

HERE=Path(__file__).resolve().parent
TITLE='HeteroSync-Matrix-AR'
KEYS='problem algorithm solution code method scenario metric limit'.split()

def make(report):
    cases=json.loads((HERE/'cases.json').read_text('utf8'))
    records=report['records']
    if len(cases)!=25 or [r['id'] for r in records]!=list(range(1,26)):
        raise ValueError('Expect each ID 1..25 exactly once')
    matrix=[]
    for case,rec in zip(cases,records):
        values=case.copy()
        template=values.pop(7)
        row=dict(zip(KEYS,values),**rec)
        ev=dict(row['evidence'])
        if 'levels' in ev:
            ev['rates']='، '.join(f"{v['median_rows_s']:,.0f}" for v in ev['levels'])
        if row['test']!='c%02d'%row['id']:
            raise ValueError('incorrect experiment identifier')
        row['result']=template.format(**ev) if row['status']=='PASS' else 'فشل الاختبار. راجع سجلّ القياس.'
        matrix.append(row)
    return matrix

def publish(folder):
    report=json.loads((folder/'evidence.json').read_text('utf8'))
    matrix=make(report)
    (folder/'matrix.json').write_text(json.dumps(matrix,ensure_ascii=False,indent=2),'utf8')
    path=folder/'matrix.sqlite'
    tmp=path.with_suffix('.tmp')
    with tmp.open('xb'):
        pass
    with closing(sqlite3.connect(tmp)) as db, db:
        db.execute("""CREATE TABLE matrix(
        id INTEGER PRIMARY KEY CHECK(id BETWEEN 1 AND 25),problem TEXT,algorithm TEXT,solution TEXT,
        code TEXT,method TEXT,scenario TEXT,metric TEXT,result TEXT,limitation TEXT,
        test TEXT UNIQUE,status TEXT CHECK(status IN ('PASS','FAIL')),elapsed_s REAL,evidence_json TEXT)""")
        for m in matrix:
            db.execute('INSERT INTO matrix VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
              [m[k] for k in 'id problem algorithm solution code method scenario metric result limit test status elapsed_s'.split()]
              +[json.dumps(m['evidence'],ensure_ascii=False)])
        db.execute('CREATE VIEW coverage AS SELECT method,status,count(*) AS cases FROM matrix GROUP BY method,status')
        db.execute('CREATE TABLE runtime(meta TEXT)')
        db.execute('INSERT INTO runtime VALUES(?)',(json.dumps({k:v for k,v in report.items() if k!='records'}),))
    tmp.replace(path)
    template=(HERE/'matrix.html').read_text('utf8').replace('__RELEASE__',escape(report['release']))
    payload=json.dumps(dict(rows=matrix,env={k:v for k,v in report.items() if k!='records'}),
                       ensure_ascii=False).replace('<','\\u003c')
    # Preserve all 25 visible rows in previews where scripts are disabled.
    cells=[]
    for r in matrix:
        fields=[r['test'].upper()+' / '+r['status']+' · '+r['problem']+' ('+r['method']+')',
                r['algorithm'], r['solution']+' · '+r['code'],r['scenario'],
                r['metric']+' · '+r['result']+' · '+r['limit']]
        cells.append('<tr>'+''.join('<td>'+escape(txt)+'</td>' for txt in fields)+'</tr>')
    body='<table><thead><tr><th>المشكلة</th><th>الخوارزمية</th><th>الحل</th><th>الاختبار</th><th>المقياس والنتيجة</th></tr></thead><tbody>'+''.join(cells)+'</tbody></table>'
    (folder/(TITLE+'.html')).write_text(template.replace('__PAYLOAD__',payload).replace('__STATIC__',body),'utf8')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path)
    publish(p.parse_args().directory)
