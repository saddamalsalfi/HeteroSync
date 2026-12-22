"""Isolated end-to-end transfer test. Uses a fresh PostgreSQL container and disposable SQLite files."""
import secrets
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from heterosync import live_desk
from heterosync.desk import files
from heterosync.desk.control import Controller
from scripts.postgres_lab import lab


def transfer(api, source, target, password, update=False):
    cfg = dict(live_desk.defaults(), src=source, dst=target, cap=73)
    def args():
        return dict(config=cfg, secrets={k:password for k in ('src','dst') if cfg[k]['versionId']==-216})
    plan = api.call('universal-plan', args())
    t, = plan['tables']
    assert not t.get('blocked'), t.get('blocked')
    assert not t['local'] and len(plan['rules']) == 2
    job = api.call('start', dict(**args(), action='universal', selection=[t['id']],
                   ticket=plan['ticket'], plan=plan['plan'], paused=True, reviewed=True,
                   approveTarget=target['db'], approveCreate=True, approveUpdates=update))
    api.thread.join(90)
    record = api.status()['history'][0]
    assert record['id'] == job['id'] and record['published'], record.get('error')
    print(source['db'], '->', target['db'], 'rules', sorted(r['id'] for r in plan['rules']),
          'inserted', record['inserted'], 'updated', record['updatedRows'], 'verified', record['verified'])
    return record


def main():
    password = secrets.token_urlsafe(24)
    with lab(password, 0, transfer=True) as port, tempfile.TemporaryDirectory(dir=files.DATA) as folder:
        db = Controller(Path(folder)/'console.db')
        pg = dict(versionId=-216,mode='loopback',host='127.0.0.1',port=port,db='hs_transfer',user='hs_writer')
        a, b = (Path(folder)/p for p in ('sample.sqlite','roundtrip.sqlite'))
        def endpoint(p):
            return dict(versionId=4,mode='file',db=p.relative_to(files.DATA).as_posix())
        with closing(sqlite3.connect(a)) as s, closing(sqlite3.connect(b)) as d:
            s.execute('CREATE TABLE sample (id INTEGER PRIMARY KEY, label TEXT)')
            s.executemany('INSERT INTO sample VALUES(?,?)', [(i,None if i%11==0 else 'مرحبا 🌍 '+str(i))
                                                           for i in range(1001)])
            s.commit()
            first = transfer(db,endpoint(a),pg,password)
            assert first['inserted']==1001
            second = transfer(db,endpoint(a),pg,password)
            assert second['snapshot']==0 and second['unchanged']==1001
            s.execute("UPDATE sample SET label='updated' WHERE id=19")
            s.commit()
            third = transfer(db,endpoint(a),pg,password,True)
            assert third['updatedRows']==1 and third['inserted']==0
            transfer(db,pg,endpoint(b),password)
            query = 'SELECT * FROM sample ORDER BY id'
            assert s.execute(query).fetchall()==d.execute(query).fetchall()
            print('PASS: 1001 exact rows; round trip, nulls, Unicode, replay, keyed update')


if __name__ == '__main__':
    main()
