"""Target-only server checks and explicit create-only provisioning."""
from contextlib import closing, contextmanager
from pathlib import Path
import re
import sqlite3

from . import catalog, files, connections
from .. import live_desk as live
from ..engine import Stop, require
from ..universal_plan import resolved_id


def normalize(data):
    require(data.get('side')=='dst' and isinstance(data.get('endpoint'),dict),'INPUT')
    meta=catalog.read()
    spec=catalog.connector(meta,data['endpoint'].get('versionId'))
    require(spec['driver'] in ('mysql','sqlserver','postgresql','sqlite'),'CREATE_UNSUPPORTED')
    opts=live.endpoint('dst',dict(data['endpoint'],db=''),listing=True,meta=meta)
    return spec,opts


def validate(name,driver):
    require(type(name) is str and name==name.strip() and name,'CREATE_NAME')
    stem=name
    if driver=='sqlite':
        require(Path(name).suffix.lower() in files.EXT,'CREATE_NAME')
        stem=Path(name).stem
        require(name==stem+Path(name).suffix and not re.fullmatch(r'(?i:con|prn|aux|nul|com\d|lpt\d)',stem),'CREATE_NAME')
    require(re.fullmatch(r'[^\W\d_]\w{0,62}',stem) and len(stem.encode('utf8'))<=63 and
            stem.lower() not in {'sys','postgres','template0','template1','mysql','master','msdb','tempdb',
                                 'model','information_schema','performance_schema'},'CREATE_NAME')
    return name


@contextmanager
def connection(spec,opts,secrets):
    driver=spec['driver']
    if driver=='sqlite':
        folder=files.DATA.resolve(strict=True)
        require(folder.parent==files.ROOT and folder.is_dir(),'FILE_PATH')
        yield None,sqlite3.sqlite_version,(str(folder),)
        return
    pwd=secrets.get('dst')
    if driver=='postgresql':
        try:
            import psycopg
        except ImportError:
            raise Stop('ADAPTER_MISSING') from None
        db=connections.postgres_connection(psycopg,opts,live.password(pwd),writing=True)
    elif driver=='mysql':
        db=live.target(opts,pwd,secrets.get('ca',''))
    else:
        db=live.source(opts,pwd)
    with closing(db),closing(db.cursor()) as cur:
        if driver=='postgresql':
            db.autocommit=True
            cur.execute("SELECT current_setting('server_version'),inet_server_addr()::text,inet_server_port(),current_user")
        elif driver=='mysql':
            cur.execute('SELECT VERSION(),@@server_uuid,CURRENT_USER()')
        else:
            cur.execute("SELECT CONVERT(varchar(128),SERVERPROPERTY('ProductVersion')), "
                        "CONVERT(nvarchar(128),SERVERPROPERTY('ServerName')), SUSER_SNAME()")
        version,*identity=cur.fetchone()
        if driver=='postgresql':
            if spec['label']!='Auto':
                require(version.split('.')[0]==spec['label'],'BUILD')
        else:
            live.check_build(spec,version)
        yield cur,version,tuple(identity)


def check(spec,opts,secrets):
    with connection(spec,opts,secrets) as (_,version,identity):
        return version,identity


def create(spec,opts,secrets,expected,name):
    d=spec['driver']
    name=validate(name,d)
    with connection(spec,opts,secrets) as (cur,ver,identity):
        require((ver,identity)==expected,'CREATE_RETEST')
        if d=='sqlite':
            path=files.DATA/name
            try:
                with path.open('xb'):
                    pass
            except FileExistsError:
                raise Stop('CREATE_EXISTS') from None
            with closing(files.connect(files.path(name),True)) as db:
                db.execute('PRAGMA user_version=0')
        else:
            quote={'mysql':chr(96),'sqlserver':'[','postgresql':'"'}[d]
            statement='CREATE DATABASE '+quote+name+(']' if quote=='[' else quote)
            if d=='mysql':
                statement+=' CHARACTER SET utf8mb4'
            try:
                cur.execute(statement)
            except Exception as exc:
                if getattr(exc,'sqlstate',None)=='42P04' or (exc.args and exc.args[0]==1007):
                    raise Stop('CREATE_EXISTS') from None
                raise Stop('CREATE_DENIED') from None
    return dict(database=name,created=True)
