"""Cross-check the recorded run, matrix and code references without rerunning timings."""
import argparse
from collections import Counter
from contextlib import closing
import importlib
import json
from pathlib import Path
import sqlite3
import statistics
from .engine import require
from .report import make, TITLE
from . import lab

def audit(folder):
    report=json.loads((folder/'evidence.json').read_text('utf8'))
    require(report['live_pair_tested'] is False,'UNSUPPORTED_CLAIM')
    matrix=json.loads((folder/'matrix.json').read_text('utf8'))
    require(make(report)==matrix,'STALE_MATRIX')
    html=(folder/(TITLE+'.html')).read_text('utf8')
    payload=json.loads(html.split('<script id="data" type="application/json">',1)[1].split('</script>',1)[0])
    require(payload['rows']==matrix,'STALE_HTML')
    with closing(sqlite3.connect((folder/'matrix.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
        require(db.execute('PRAGMA integrity_check').fetchone()==('ok',),'SQLITE_INTEGRITY')
        saved=list(db.execute('SELECT id,problem,algorithm,solution,code,method,scenario,metric,result,limitation,test,status,elapsed_s,evidence_json FROM matrix ORDER BY id'))
        require(len(saved)==25,'COUNT')
        for m,row in zip(matrix,saved):
            expect=tuple(m[k] for k in 'id problem algorithm solution code method scenario metric result limit test status elapsed_s'.split())
            require(row[:-1]==expect and json.loads(row[-1])==m['evidence'],'STALE_DB')
            require(callable(getattr(lab,m['test'])),'MISSING_TEST')
            for path in m['code'].split(' / '):
                mod,name=path.split('.')
                dep=importlib.import_module('heterosync.'+mod)
                require(callable(getattr(dep,name)),'MISSING_IMPLEMENTATION')
            require(m['status']=='PASS','FAILED_'+m['test'])
    v={m['id']:m['evidence'] for m in matrix}
    require(v[1]==dict(safe=16,blocked=24),'INTEGER_COUNT')
    samples=v[15]['samples_ms']
    require(len(samples)==30 and round(statistics.median(samples),3)==v[15]['median_ms']
            and round(sorted(samples)[28],3)==v[15]['p95_ms'],'LATENCIES')
    require(v[18]['events']==2000 and v[18]['peak_events']<=120,'RESOURCE_CAP')
    require(v[19]['crash_states']==[[0,'0'*20],[12,'0'*19+'1']],'CRASH')
    require([r['rows'] for r in v[23]['levels']]==[100,1000,10000],'SIZES')
    for r in v[23]['levels']:
        require(len(r['runs'])==3 and r['median_rows_s']==statistics.median(x['rows_s'] for x in r['runs']),'RUNS')
        require(all(x['events']==r['rows'] and x['peak_events']<=250 for x in r['runs']),'SCALING')
    require(v[25]==dict(matched=18,extra=1,different=1,missing=1),'RECONCILIATION')
    print('OK',len(matrix),dict(Counter(m['method'] for m in matrix)))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    audit(p.parse_args().folder)
