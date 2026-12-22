"""Versioned, additive console extension to the project's 0.4 reference database."""
from contextlib import closing
from pathlib import Path
import hashlib
import json
import sqlite3

from heterosync.metadata import digest, source, version, record
from ..engine import require, Stop
from ..knowledge import provider
from ..connection_profiles import profiles

from ..paths import CATALOG, WORK_CATALOG, WORKSPACE as ROOT, ensure_writable

TEMPLATE = CATALOG.with_name('connectors.json')
# These describe adapters implemented in this project, not vendor certifications.
CONNECTORS = [
    ('SQL Server','2022','sqlserver',1433,['windows','local','tcp']),
    ('MySQL','8.0.43','mysql',3306,['pin','tls']),
    ('MySQL','8.4','mysql',3306,['tls']),
    ('SQLite','3','sqlite',None,['file']),
]
ROUTES = [('SQL Server','2022','MySQL','8.0.43','cdc'),
          ('SQL Server','2022','MySQL','8.4','cdc'),
          ('SQLite','3','SQLite','3','journal')]
DDL = [
    """CREATE TABLE IF NOT EXISTS desk_connectors(
         version_id INTEGER PRIMARY KEY REFERENCES database_versions(id),
         driver TEXT NOT NULL, default_port INTEGER CHECK(default_port BETWEEN 1 AND 65535),
         auth_modes TEXT NOT NULL, source_id INTEGER NOT NULL REFERENCES source_registry(id))""",
    """CREATE TABLE IF NOT EXISTS desk_routes(
         source_version INTEGER NOT NULL REFERENCES desk_connectors(version_id),
         target_version INTEGER NOT NULL REFERENCES desk_connectors(version_id),
         adapter TEXT NOT NULL CHECK(adapter IN ('cdc','journal')),
         source_id INTEGER NOT NULL REFERENCES source_registry(id),
         PRIMARY KEY(source_version,target_version))""",
]


def install(path=WORK_CATALOG):
    """Explicit migration only. No catalog changes on launching the web app."""
    ensure_writable(Path(path))
    report = json.loads(TEMPLATE.read_text('utf8'))
    builds = report['servers']
    require(builds['mysql']=='8.0.43' and builds['sqlserver'].startswith('16.')
            and report['database']=='db_heterosync', 'TEMPLATE')
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw',uri=True)) as db, db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE')
        require(db.execute('SELECT version FROM catalog_revisions ORDER BY id DESC LIMIT 1').fetchone()
                ==('0.4',), 'CATALOG_REVISION')
        for sql in DDL:
            db.execute(sql)
        mysql = db.execute("SELECT id FROM database_engines WHERE name='MySQL'").fetchone()[0]
        db.execute("""INSERT INTO database_versions(engine_id, version_label, scope)
                      VALUES(?,?,'connector template') ON CONFLICT(engine_id,version_label) DO NOTHING""",
                   (mysql,builds['mysql']))
        sid = source(db,'project-template','heterosync/reference/connectors.json',
                     report['as_of'],'template',hashlib.sha256(TEMPLATE.read_bytes()).hexdigest())
        record(db,'database_versions',version(db,'MySQL',builds['mysql']),'version_label',builds['mysql'],sid)
        for key,name,label in [('sqlserver','SQL Server','2022'),('mysql','MySQL',builds['mysql'])]:
            alias = 'hs-local-'+key
            vid = version(db,name,label)
            db.execute("""INSERT INTO database_instances(version_id,alias,db_name,build)
                          VALUES(?,?,?,?) ON CONFLICT(alias) DO NOTHING""",
                       (vid,alias,report['database'],builds[key]))
            rid, saved_vid, dbname, build = db.execute(
                'SELECT id,version_id,db_name,build FROM database_instances WHERE alias=?',(alias,)).fetchone()
            require((saved_vid,dbname,build)==(vid,report['database'],builds[key]),'INSTANCE_CONFLICT')
            for field,value in [('db_name',dbname),('build',build)]:
                record(db,'database_instances',rid,field,value,sid)
        policy = source(db,'project-policy','heterosync/desk/catalog.py#connectors-v1','2026-12-20',
                        'implemented',digest([CONNECTORS,ROUTES]))
        for name,label,driver,port,modes in CONNECTORS:
            vid=version(db,name,label)
            db.execute("""INSERT INTO desk_connectors VALUES(?,?,?,?,?)
                       ON CONFLICT(version_id) DO NOTHING""",
                       (vid,driver,port,json.dumps(modes),policy))
        for s,sv,d,dv,adapter in ROUTES:
            db.execute("""INSERT INTO desk_routes VALUES(?,?,?,?)
                       ON CONFLICT(source_version,target_version) DO NOTHING""",
                       (version(db,s,sv),version(db,d,dv),adapter,policy))
        require(not db.execute('PRAGMA foreign_key_check').fetchall()
                and db.execute('PRAGMA integrity_check').fetchone()==('ok',),'CATALOG_INVALID')
        changes = db.total_changes
    return changes


def read(path=None, directory=False):
    """Read a consistent snapshot; the engine directory alone never authorizes transport."""
    try:
        with closing(sqlite3.connect((path or CATALOG).resolve().as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('BEGIN')
            revision = db.execute('SELECT version FROM catalog_revisions ORDER BY id DESC LIMIT 1').fetchone()
            require(revision and revision[0]=='0.4','CATALOG_REVISION')
            rows = db.execute("""SELECT c.version_id AS id,e.id AS engineId,e.name,v.version_label AS label,
                         c.driver,c.default_port AS port,c.auth_modes AS modes,
                         (SELECT count(*) FROM data_types t WHERE t.version_id=c.version_id) AS typeCount
                         FROM desk_connectors c JOIN database_versions v ON c.version_id=v.id
                         JOIN database_engines e ON e.id=v.engine_id ORDER BY e.name,v.version_label""")
            connectors = []
            for r in rows:
                item = dict(r)
                item['modes']=json.loads(item['modes'])
                valid = next((a for a in CONNECTORS if a[:2]==(item['name'],item['label'])),None)
                require(valid and valid[2]==item['driver'] and item['modes']
                        and set(item['modes'])<=set(valid[4]),'CATALOG_INVALID')
                connectors.append(item)
            by_id={c['id']:c for c in connectors}
            routes=[]
            for r in db.execute('SELECT source_version AS src,target_version AS dst,adapter FROM desk_routes'):
                s,d = by_id[r['src']],by_id[r['dst']]
                require((s['name'],s['label'],d['name'],d['label'],r['adapter']) in ROUTES,
                        'CATALOG_INVALID')
                routes.append(dict(r))
            instances={r['alias']:dict(r) for r in db.execute("""SELECT alias,version_id,db_name,build
                    FROM database_instances WHERE alias IN ('hs-local-sqlserver','hs-local-mysql')""")}
            result = dict(revision=revision[0],connectors=connectors,routes=routes,instances=instances,
                          connectionProfiles=profiles())
            if directory and not provider.directory(result):
                rows=db.execute("""SELECT e.id,e.name,e.model_list AS model,e.dialect,
                     group_concat(v.version_label, ', ') AS versions,
                     (SELECT count(*) FROM data_types t JOIN database_versions z
                      ON t.version_id=z.id WHERE z.engine_id=e.id) AS types
                     FROM database_engines e LEFT JOIN database_versions v ON v.engine_id=e.id
                     GROUP BY e.id ORDER BY e.name COLLATE NOCASE""")
                result['directory']=[dict(r) for r in rows]
            return result
    except (sqlite3.Error, ValueError, TypeError,KeyError) as exc:
        raise Stop('CATALOG_INVALID') from exc


def connector(catalog, vid):
    require(type(vid) is int,'VERSION')
    items = catalog.get('connectionProfiles', []) if vid < 0 else catalog['connectors']
    item=next((item for item in items if item['id']==vid),None)
    require(item is not None,'VERSION')
    return item


def declared_engine(engine_id):
    """An ODBC label is a user declaration, not a driver or transport authority."""
    require(type(engine_id) is int and 0 < engine_id <= 2147483647, 'VERSION')
    with closing(sqlite3.connect(CATALOG.resolve().as_uri()+'?mode=ro', uri=True)) as db:
        require(db.execute('SELECT 1 FROM database_engines WHERE id=?', (engine_id,)).fetchone(), 'VERSION')
    return engine_id


def route(catalog, src, dst):
    return next((r['adapter'] for r in catalog['routes'] if r['src']==src and r['dst']==dst), None)


if __name__ == '__main__':
    print('Catalog changes:',install())
    meta=read(WORK_CATALOG,directory=True)
    print('Engines:',len(meta['directory']),'connectors:',len(meta['connectors']),'routes:',len(meta['routes']))
