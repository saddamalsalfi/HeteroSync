"""Synthetic integration exercise. Only a newly-created disposable lab and temporary files."""
import sys
from contextlib import closing
from pathlib import Path
import tempfile
import secrets
import sqlite3

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from heterosync import live_desk
from heterosync.desk import files
from heterosync.desk.control import Controller
from scripts.postgres_lab import lab


def main():
    password=secrets.token_urlsafe(24)
    with lab(password,0,transfer=True) as port, tempfile.TemporaryDirectory(dir=files.DATA) as tmp:
        folder=Path(tmp)
        ctl=Controller(folder/'console.db')
        pg=dict(mode='loopback',host='127.0.0.1',port=port,db='',user='hs_writer',versionId=-200)
        args=dict(side='dst',endpoint=pg,secrets=dict(dst=password))
        server=ctl.call('server-test',args)
        dbname='hs_new_lab'
        assert ctl.call('create-database',dict(args,ticket=server['ticket'],database=dbname,
                                               confirmName=dbname))['created']
        pg=dict(pg,db=dbname)
        print('Server test without database:',server['version'],'created',dbname)
        a,b=folder/'a.sqlite',folder/'b.sqlite'
        def local(p):
            return dict(mode='file',versionId=4,db=p.relative_to(files.DATA).as_posix())
        sqlite3.connect(b).close()
        with closing(sqlite3.connect(a)) as db:
            db.executescript("""
            CREATE TABLE parent (id INTEGER PRIMARY KEY, label TEXT);
            CREATE TABLE sample (id INTEGER PRIMARY KEY, pid INTEGER REFERENCES parent(id),
                                 reading REAL, label TEXT);
            CREATE INDEX sample_idx ON sample(pid, label DESC);
            CREATE TABLE notes (line TEXT);
            INSERT INTO notes VALUES ('نص'),('نص'),(NULL);
            INSERT INTO parent VALUES(1,'أصل');
            """)
            db.executemany('INSERT INTO sample VALUES(?,?,?,?)',
                           ((i,1,i/16,'test 🌎 '+str(i)) for i in range(-5000,7001)))
            db.commit()

        def transfer(src,dst,relation=True,durable=False):
            cfg=dict(live_desk.defaults(),src=src,dst=dst,cap=220,workers=4)
            def params():
                return dict(config=cfg,secrets={k:password for k in ('src','dst') if cfg[k]['versionId']==-200})
            info=ctl.call('universal-plan',dict(**params(),includeKeyless=True))
            assert 3 in (info['sourceScope'],info['targetScope'])
            assert len(info['tables'])==3 and not any(t.get('blocked') for t in info['tables'])
            assert len(info['structures'])==2, [(p['kind'],p['status']) for p in info['structures']]
            job=ctl.call('start',dict(**params(),ticket=info['ticket'],plan=info['plan'],action='universal',
                         selection=[t['id'] for t in info['tables']],approveTarget=dst['db'],reviewed=True,
                         approveRelations=relation,approveCreate=True,approveLocal=True,approveKeyless=True,
                         durable=durable,paused=True))
            ctl.thread.join(120)
            j=ctl.status()['history'][0]
            assert j['id']==job['id'] and j['published'], (j.get('error'),j['status'],j.get('verified'))
            audit=j['coverage']
            print('scope',info['sourceScope'],'->',info['targetScope'],'status',j['status'],
                  'verified',j['verified'],'inserted',j['inserted'],'workers',j['peakWorkers'],
                  'indexes',audit['indexesApplied'],'FK',audit['foreignKeysApplied'],'checkpoints',len(j['checkpointIds']))
            assert j['verified']==12005 and j['peakWorkers']==4
            assert j['status']=='full' and audit['indexesApplied']==audit['foreignKeysApplied']==1
            return j

        assert transfer(local(a),pg,durable=True)['inserted']==12005
        assert transfer(local(a),pg)['inserted']==0
        assert transfer(pg,local(b))['inserted']==12005
        with closing(sqlite3.connect(a)) as src,closing(sqlite3.connect(b)) as dst:
            for name in ('parent','sample','notes'):
                q='SELECT * FROM '+name+' ORDER BY 1'
                assert src.execute(q).fetchall()==dst.execute(q).fetchall()
            assert dst.execute('PRAGMA foreign_key_list(sample)').fetchall()
            assert dst.execute('PRAGMA index_list(sample)').fetchall()
        print('PASS: keyless duplicates and NULL, parallel ranges, relations, exact round trip, replay')


if __name__=='__main__':
    main()
