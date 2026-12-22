"""Connection and replication adapter for the local HeteroSync console."""
from contextlib import closing, contextmanager
from functools import partial
import hashlib
import os
from pathlib import Path
import re
import ssl
import threading
import time
import uuid

from . import cdc, live, live_mysql80, schema_sync
from .engine import TABLES, FIELDS, Stop, require, normalized, reconcile, retry, check_mark
from .paths import LOCAL_RUN as OUT
from .desk import catalog, connections, files

MACHINE = os.environ.get('COMPUTERNAME', 'localhost')
LOCAL = {'localhost', '127.0.0.1', MACHINE.lower()}
SYSTEM = {'sqlserver': {'master','model','msdb','tempdb'},
          'mysql': {'sys','information_schema','performance_schema','mysql'}}
ENV_LOCK = threading.Lock()
# Reuse the new profile's stream ID across calls, never across installations.
# Persisted profiles keep their own epoch when loaded by upgrade_config.
DEFAULT_EPOCH = str(uuid.uuid4())


def defaults(meta=None):
    meta=meta or catalog.read()
    def local_default(driver,host,user):
        observed=meta['instances'].get('hs-local-'+driver)
        require(observed,'CATALOG_INVALID')
        spec=catalog.connector(meta,observed['version_id'])
        return dict(host=host,port=spec['port'],db=observed['db_name'],user=user,
                    mode=spec['modes'][0],versionId=spec['id'])
    return dict(name='HeteroSync · Local', epoch=DEFAULT_EPOCH, scan='manual', cap=512, poll=5,
                workers=min(4,max(2,(os.cpu_count() or 4)//2)),computedMode='snapshot',projectionMode='adaptive',links=[],
                src=local_default('sqlserver',MACHINE,''),dst=local_default('mysql','localhost','hs_replica'))


def upgrade_config(data,meta):
    # Old profiles had an implicit driver on each side. Do not rewrite saved settings.
    initial=defaults(meta)
    result=dict(data,links=data.get('links',[]))
    result.setdefault('workers',initial['workers'])
    result.setdefault('computedMode',initial['computedMode'])
    result.setdefault('projectionMode',initial['projectionMode'])
    for side in ('src','dst'):
        opts=data.get(side)
        require(isinstance(opts,dict),'INPUT')
        result[side]=dict(opts)
        result[side].setdefault('versionId',initial[side]['versionId'])
    return result


def field(value, limit=128, optional=False):
    require(type(value) is str and not re.search(r'[\x00-\x1f\x7f]', value)
            and len(value) <= limit and (optional or value.strip()), 'INPUT')
    return value.strip()


def bounded(n, lo, hi):
    require(type(n) is int and lo <= n <= hi, 'RANGE')
    return n


def db_name(name, driver):
    value=field(name, {'sqlite':500,'sqlserver':128,'mysql':64,
                       'postgresql':63,'oracle':255,'odbc':32}[driver])
    require(value.lower() not in SYSTEM.get(driver,set()),'SYSTEM_DB')
    if driver=='sqlite':
        files.path(value)
    if driver in connections.PROBES:
        return connections.database(value, driver)
    return value


def endpoint(side, data, listing=False, meta=None):
    require(side in ('src','dst') and isinstance(data, dict), 'INPUT')
    meta=meta or catalog.read()
    spec=catalog.connector(meta,data.get('versionId',defaults(meta)[side]['versionId']))
    mode = data.get('mode')
    require(mode in spec['modes'], 'INPUT')
    driver = spec['driver']
    name = data.get('db')
    if listing and driver == 'postgresql' and not name:
        name = 'postgres'
    db = '' if listing and driver not in ('oracle','postgresql') else db_name(name,driver)
    if driver == 'odbc':
        user = '' if mode == 'dsn' or listing else field(data.get('user'))
        opts = dict(host='',port=None,user=user,mode=mode,db=db,versionId=spec['id'])
        if data.get('declaredEngine') is not None:
            opts['declaredEngine'] = catalog.declared_engine(data['declaredEngine'])
        return opts
    if spec['driver']=='sqlite':
        return dict(host='databases/',port=None,user='',mode='file',db=db,versionId=spec['id'])
    host = field(data.get('host'), 253)
    require(re.fullmatch(r'[A-Za-z0-9_.-]+', host), 'HOST')
    port = bounded(data.get('port'), 1, 65535)
    if mode == 'loopback':
        require(host.lower() in ('localhost','127.0.0.1'), 'LOOPBACK')
        host = '127.0.0.1'
    if mode in ('windows', 'local'):
        require(host.lower() in LOCAL, 'LOCAL_ONLY')
    if mode == 'pin':
        require(host.lower() in LOCAL and port == 3306, 'PIN_LOCAL')
    user = '' if mode=='windows' else field(data.get('user'))
    return dict(host=host, port=port, user=user, db=db, mode=mode,versionId=spec['id'])


def profile(data):
    """Explicit allow-list: passwords and temporary certificate input are never persisted."""
    require(isinstance(data, dict) and data.get('scan') in ('manual','agent'), 'INPUT')
    meta=catalog.read()
    cfg=dict(name=field(data.get('name'), 64), epoch=field(data.get('epoch')),
             scan=data['scan'], cap=bounded(data.get('cap'),1,100000),
             poll=bounded(data.get('poll'),1,3600),workers=bounded(data.get('workers',1),1,8),links=[],
             src=endpoint('src',data.get('src'),meta=meta),dst=endpoint('dst',data.get('dst'),meta=meta))
    cfg['computedMode']=data.get('computedMode','fresh')
    require(cfg['computedMode'] in ('fresh','snapshot'),'INPUT')
    cfg['projectionMode']=data.get('projectionMode','adaptive')
    require(cfg['projectionMode'] in ('adaptive','native'),'INPUT')
    extra=data.get('links',[])
    require(isinstance(extra,list) and len(extra)<32,'PAIR_LIMIT')
    drivers={s:catalog.connector(meta,cfg[s]['versionId'])['driver'] for s in ('src','dst')}
    require(not extra or all(cfg[s]['mode']!='dsnlogin' for s in drivers), 'DSN_SINGLE')
    seen={s:{cfg[s]['db'].casefold()} for s in drivers}
    epochs={cfg['epoch']}
    for row in extra:
        require(isinstance(row,dict),'INPUT')
        link={'epoch':field(row.get('epoch'))}
        require(link['epoch'] not in epochs,'DUPLICATE_EPOCH')
        epochs.add(link['epoch'])
        for s,driver in drivers.items():
            value=db_name(row.get(s),driver)
            require(value.casefold() not in seen[s],'DUPLICATE_DB')
            seen[s].add(value.casefold())
            link[s]=value
        cfg['links'].append(link)
    if drivers['src']==drivers['dst']=='sqlite':
        a,b=({files.path(n).resolve() for n in [cfg[s]['db'],*[r[s] for r in cfg['links']]]}
             for s in ('src','dst'))
        require(not a.intersection(b) and len(a)==len(b)==len(extra)+1,'DUPLICATE_DB')
    return cfg


def pairs(cfg):
    yield dict(cfg,links=[])
    for link in cfg['links']:
        yield dict(cfg,links=[],epoch=link['epoch'],src=dict(cfg['src'],db=link['src']),
                   dst=dict(cfg['dst'],db=link['dst']))


def route(cfg):
    meta=catalog.read()
    adapter=catalog.route(meta,cfg['src']['versionId'],cfg['dst']['versionId'])
    require(adapter,'NO_ROUTE')
    return adapter


def check_build(spec,build):
    label=spec['label']
    if spec['driver']=='sqlserver':
        require(label=='2022' and build.startswith('16.'),'BUILD')
    elif spec['driver']=='mysql':
        require('mariadb' not in build.lower() and
                (build==label or (label=='8.4' and build.startswith('8.4.'))),'BUILD')
    else:
        require(build.startswith(label+'.'),'BUILD')


def password(secret):
    require(isinstance(secret,str) and 0 < len(secret) <= 1024 and '\0' not in secret, 'PASSWORD')
    return secret


def source(opts, secret):
    import pyodbc
    def quote(value):
        return '{' + value.replace('}', '}}') + '}'
    local = opts['mode'] != 'tcp'
    server = 'lpc:'+MACHINE if local else f"tcp:{opts['host']},{opts['port']}"
    auth = ('Trusted_Connection=yes;' if opts['mode']=='windows' else
            'UID='+quote(opts['user'])+';PWD='+quote(password(secret))+';')
    # Only a local shared-memory session may use the machine's self-signed certificate.
    connect = ('DRIVER={ODBC Driver 18 for SQL Server};SERVER='+server+
               ';DATABASE='+quote(opts['db'] or 'master')+';'+auth+
               'Encrypt=yes;TrustServerCertificate='+('yes;' if local else 'no;'))
    db = pyodbc.connect(connect, autocommit=True, timeout=8)
    try:
        db.timeout = 60
        db.execute('SET NOCOUNT ON; SET XACT_ABORT ON; SET LOCK_TIMEOUT 10000')
        if local:
            transport = db.execute("SELECT CONVERT(varchar(40),CONNECTIONPROPERTY('net_transport'))").fetchone()[0]
            require(transport=='Shared memory', 'LOCAL_ONLY')
        return db
    except BaseException:
        db.close()
        raise


def _local_trust_dir():
    return Path(os.getenv('LOCALAPPDATA', Path.home())) / 'HeteroSync'


def mysql_pin():
    """Read an independently provisioned pin. Never learn it from the server or PEM."""
    value = os.getenv('HS_LOCAL_PIN')
    if value is None:
        try:
            value = (_local_trust_dir() / 'mysql-local.sha256').read_text('ascii')
        except FileNotFoundError as exc:
            raise Stop('PIN_MISSING') from exc
        except (OSError, UnicodeError) as exc:
            raise Stop('PIN_FORMAT') from exc
    value = value.strip().lower()
    require(re.fullmatch('[a-f0-9]{64}', value), 'PIN_FORMAT')
    return value


class _PinnedContext(ssl.SSLContext):
    """Check the peer before handing the TLS socket to PyMySQL for authentication."""
    def wrap_socket(self, *args, **kwargs):
        peer = super().wrap_socket(*args, **kwargs)
        try:
            require(hashlib.sha256(peer.getpeercert(True)).hexdigest() == self.pin, 'PIN')
        except Exception:
            peer.close()
            raise
        return peer


def _local_mysql_pem():
    """A configured workspace leaf takes precedence, including errors and mismatches."""
    workspace = OUT / 'mysql-local.pem'
    try:
        data = workspace.read_bytes()
    except FileNotFoundError:
        # Only absent workspace material may use the per-user public certificate.
        # A broken symlink, access error or malformed certificate is not absence.
        if workspace.is_symlink():
            raise
        data = (_local_trust_dir() / workspace.name).read_bytes()
    return data.removeprefix(b'\xef\xbb\xbf').decode('ascii').replace('\r\n','\n').strip()


def pinned_context():
    pin = mysql_pin()
    try:
        pem = _local_mysql_pem()
        require(pem.count('-----BEGIN CERTIFICATE-----') == 1 and
                pem.count('-----END CERTIFICATE-----') == 1 and 'PRIVATE KEY' not in pem,
                'PIN_CERT')
        require(hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest() == pin, 'PIN')
        ctx = _PinnedContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.pin = pin
        ctx.check_hostname = False
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
        ctx.load_verify_locations(cadata=pem)
        return ctx
    except (OSError, ValueError) as exc:
        raise Stop('PIN_CERT') from exc


def target(opts, secret, ca='', *, read_timeout=70):
    import pymysql
    from pymysql.constants import CLIENT

    class TLSConnection(pymysql.connections.Connection):
        def _request_authentication(self):
            require(self.ssl and self.server_capabilities & CLIENT.SSL, 'TLS_REQUIRED')
            super()._request_authentication()

    pinned = opts['mode']=='pin'
    if pinned:
        require(opts['host'].lower() in LOCAL and opts['port'] == 3306, 'PIN_LOCAL')
        ctx = pinned_context()
    else:
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        if ca:
            require(isinstance(ca,str) and len(ca)<=65000 and 'PRIVATE KEY' not in ca, 'CERT')
            ctx.load_verify_locations(cadata=ca)
    db = TLSConnection(host='127.0.0.1' if pinned else opts['host'], port=opts['port'],
                       user=opts['user'], password=password(secret), database=opts['db'] or None,
                       ssl=ctx, autocommit=True, charset='utf8mb4', local_infile=False,
                       connect_timeout=8, read_timeout=read_timeout, write_timeout=70)
    try:
        require(isinstance(db._sock,ssl.SSLSocket), 'TLS_REQUIRED')
        if pinned:
            require(hashlib.sha256(db._sock.getpeercert(True)).hexdigest()==ctx.pin, 'PIN')
        with closing(db.cursor()) as c:
            c.execute("SET SESSION sql_mode='STRICT_ALL_TABLES,NO_ENGINE_SUBSTITUTION'")
            c.execute("SET SESSION time_zone='+00:00'")
            c.execute('SET SESSION foreign_key_checks=1')
            c.execute('SET SESSION innodb_lock_wait_timeout=5')
        return db
    except BaseException:
        db.close()
        raise


def probe(side, data, secret, ca='', listing=False):
    meta=catalog.read()
    opts = endpoint(side,data,listing,meta)
    spec = catalog.connector(meta,opts['versionId'])
    if spec['driver']=='sqlite':
        if listing:
            return dict(databases=files.browse())
        result=files.probe(opts['db'])
        check_build(spec,result['version'])
        return result
    if spec.get('connectionOnly'):
        needs_secret = opts['mode']!='dsn' and not (listing and spec['driver']=='odbc')
        return connections.probe(spec,opts,password(secret) if needs_secret else None,listing)
    require(spec['driver'] in ('sqlserver','mysql'),'VERSION')
    sql=spec['driver']=='sqlserver'
    db = source(opts, secret) if sql else target(opts, secret, ca)
    with closing(db), closing(db.cursor()) as c:
        c.execute(("SELECT CONVERT(varchar(128),SERVERPROPERTY('ProductVersion')),DB_NAME()"
                   if sql else 'SELECT VERSION(),DATABASE()'))
        version,name=c.fetchone()
        check_build(spec,version)
        if listing:
            c.execute(("SELECT name FROM sys.databases WHERE database_id>4 AND state=0 "
                       "AND HAS_DBACCESS(name)=1 AND source_database_id IS NULL ORDER BY name")
                      if sql else 'SHOW DATABASES')
            return {'databases':[r[0] for r in c.fetchall() if r[0].lower() not in SYSTEM[spec['driver']]]}
        return dict(version=version, db=name)


@contextmanager
def bound_epoch(epoch):
    # Both existing adapters read HS_EPOCH. Serialize access in this dedicated process.
    with ENV_LOCK:
        old = os.environ.get('HS_EPOCH')
        os.environ['HS_EPOCH'] = epoch
        try:
            yield
        finally:
            if old is None:
                os.environ.pop('HS_EPOCH',None)
            else:
                os.environ['HS_EPOCH'] = old


@contextmanager
def servers(cfg, secrets):
    meta=catalog.read()
    require(catalog.route(meta,cfg['src']['versionId'],cfg['dst']['versionId'])=='cdc','NO_ROUTE')
    with closing(source(cfg['src'],secrets.get('src'))) as src, \
         closing(target(cfg['dst'],secrets.get('dst'),secrets.get('ca',''))) as dst:
        with closing(dst.cursor()) as c:
            c.execute('SELECT VERSION()')
            version = c.fetchone()[0]
            check_build(catalog.connector(meta,cfg['dst']['versionId']),version)
            check_build(catalog.connector(meta,cfg['src']['versionId']),src.execute(
                "SELECT CONVERT(varchar(128),SERVERPROPERTY('ProductVersion'))").fetchone()[0])
        yield src,dst,version


@contextmanager
def connected(cfg, secrets, approved=None, inspecting=False):
    with servers(cfg,secrets) as (src,dst,version):
        with closing(dst.cursor()) as c:
            c.execute("SELECT COUNT(*),COUNT(NULLIF(table_name,'_hs_replica_v1')) "
                      "FROM information_schema.tables WHERE table_schema=DATABASE() "
                      "AND table_name IN ('hs_parent','hs_child','hs_state','_hs_replica_v1')")
            prepared = tuple(c.fetchone())==(3,3)
        if inspecting and (not prepared or src.execute(
                "SELECT COUNT(*) FROM sys.tables WHERE schema_id=SCHEMA_ID('dbo') "
                "AND name IN ('hs_parent','hs_child','hs_gate')").fetchone()[0]!=3):
            yield src,dst,None,schema_sync.preview(src,dst,cfg),None
            return
        require(prepared, 'TARGET_SCHEMA')
        with bound_epoch(cfg['epoch']):
            yield cdc_pair(src,dst,version,approved)


def cdc_pair(src,dst,version,approved):
    require(src.execute("SELECT is_cdc_enabled FROM sys.databases WHERE database_id=DB_ID()").fetchone()[0],
            'NO_CDC')
    driver = live_mysql80 if version=='8.0.43' else live
    plan = driver.identify(src,dst)
    require(approved is None or plan==approved, 'REPLAN')
    with closing(dst.cursor()) as c:
        c.execute('SELECT pos,contract FROM hs_state WHERE slot=1')
        state = c.fetchone()
        if state:
            check_mark(state[0])
            require(state[1]==plan, 'CONTRACT')
    return src, dst, driver, plan, state


def execute_schema(cfg,secrets,plan,ids,action,stop,progress):
    def fk_sessions():
        # DDL may legitimately rebuild a large InnoDB table. Give it a separate
        # connection and budget without changing ordinary probes or copy sessions.
        return closing(target(cfg['dst'],secrets.get('dst'),secrets.get('ca',''),read_timeout=1800))
    with servers(cfg,secrets) as (src,dst,_):
        schema_sync.run(src,dst,cfg,plan,ids,action,stop,progress,partial(servers,cfg,secrets),fk_sessions)


def inspect_pair(cfg, secrets):
    if route(cfg)=='journal':
        return files.inspect(cfg)
    with connected(cfg, secrets, inspecting=True) as (src,dst,driver,plan,state), \
         closing(src.cursor()) as a, closing(dst.cursor()) as b:
        if driver is None:
            return dict(plan,src=a.execute("SELECT CONVERT(varchar(128),SERVERPROPERTY('ProductVersion'))").fetchone()[0])
        counts = {}
        for table in TABLES:
            a.execute('SELECT COUNT_BIG(*) FROM dbo.'+table)
            b.execute('SELECT COUNT(*) FROM '+table)
            counts[table] = [int(a.fetchone()[0]),int(b.fetchone()[0])]
        require(state or all(pair[1]==0 for pair in counts.values()), 'TARGET_NOT_EMPTY')
        b.execute('SELECT VERSION()')
        version = b.fetchone()[0]
        src_version = a.execute("SELECT CONVERT(varchar(128),SERVERPROPERTY('ProductVersion'))").fetchone()[0]
        if state:
            # Check retention coverage and LSN direction without loading row images.
            hi,nxt = a.execute('SELECT sys.fn_cdc_get_max_lsn(),sys.fn_cdc_increment_lsn(?)',
                               bytes.fromhex(state[0])).fetchone()
            cdc.bounds(state[0],cdc.hexb(hi),cdc.hexb(nxt),cdc.floors(a))
        return dict(plan=plan, counts=counts, position=state[0] if state else None,
                    src=src_version, dst=version)


def scan(src):
    with closing(src.cursor()) as c:
        c.execute("""DECLARE @rc int;
            EXEC @rc=sys.sp_cdc_scan @maxtrans=500,@maxscans=10,@continuous=0;
            IF @rc<>0 THROW 51000,'CDC scan failed',1;""")
        while c.nextset():
            pass


def first_copy(src, dst, driver, plan, cfg, stop, progress):
    # Only for a prepared, uninitialized & empty destination, with writers paused.
    with closing(dst.cursor()) as b:
        for table in ('hs_state',*TABLES):
            b.execute('SELECT 1 FROM '+table+' LIMIT 1')
            require(b.fetchone() is None,'TARGET_NOT_EMPTY')
    token = str(uuid.uuid4())
    src.execute('INSERT dbo.hs_gate(token) VALUES (?)', token)
    deadline = time.monotonic()+60
    while True:
        if stop.is_set():
            return
        if cfg['scan']=='manual':
            scan(src)
        if src.execute("SELECT COUNT(*) FROM cdc.dbo_hs_gate_CT WHERE token=?",token).fetchone()[0]:
            break
        require(time.monotonic()<deadline, 'GATE_NOT_CAPTURED')
        stop.wait(1)
    if stop.is_set():
        return
    progress(phase='copy')
    result = driver.bootstrap(src,dst,token,plan)
    progress(snapshot=result['snapshot'],position=result['checkpoint'],phase='compare')
    parity = driver.verify(src,dst,token,plan)
    progress(parity=parity)


def compare(src, dst, driver):
    """Read-only contents check, not a new CDC fence. Writers must be quiescent."""
    from . import streams
    result = {}
    with closing(src.cursor()) as a, closing(dst.cursor()) as b:
        a.execute('SET TRANSACTION ISOLATION LEVEL SERIALIZABLE; BEGIN TRANSACTION')
        try:
            b.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            b.execute('START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY')
            for table in TABLES:
                with streams.mysql_stream(dst) as stream:
                    stream.execute(f"SELECT {','.join(FIELDS[table])} FROM {table} ORDER BY id")
                    result[table] = reconcile(driver.source_rows(a,table),(normalized(r) for r in stream))
        finally:
            try:
                streams.rollback(dst)
            finally:
                a.execute('IF @@TRANCOUNT>0 ROLLBACK')
    return result


def execute(cfg,secrets,plan,action,stop,progress):
    """A cycle stops at its initial high-water mark. Cancellation is between transactions."""
    def cycle():
        if route(cfg)=='journal':
            return files.cycle(cfg,plan,action,stop,progress)
        with connected(cfg,secrets,plan) as (src,dst,driver,contract,state):
            if stop.is_set():
                return
            if action=='bootstrap':
                require(not state, 'TARGET_NOT_EMPTY')
                progress(phase='gate')
                return first_copy(src,dst,driver,contract,cfg,stop,progress)
            require(state, 'NEED_BOOTSTRAP')
            if action=='compare':
                progress(phase='compare',position=state[0])
                return progress(parity=compare(src,dst,driver))
            progress(phase='scan',position=state[0])
            if cfg['scan']=='manual':
                scan(src)
            high = cdc.hexb(src.execute('SELECT sys.fn_cdc_get_max_lsn()').fetchone()[0])
            require(high>=state[0], 'SOURCE_REWIND')
            pos = state[0]
            while pos<high and not stop.is_set():
                progress(phase='applying')
                out = driver.step(src,dst,contract,cfg['cap'])
                require(not out.get('idle') and out['checkpoint']>pos, 'NO_PROGRESS')
                pos = out['checkpoint']
                progress(position=pos,events=out.get('events',0),commits=out.get('commits',0),
                         batches=1)
            progress(cycles=1,phase='waiting')
    while not stop.is_set():
        retry(cycle, attempts=1 if action in ('compare','bootstrap') else 3)
        if action!='follow' or stop.wait(cfg['poll']):
            return
