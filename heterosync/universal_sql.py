"""DB-API transports and physical schema discovery. No SQL comes from the browser or UDMSR."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from decimal import Decimal
from importlib import import_module
import re
import sqlite3

from . import streams
from .desk import catalog, connections, files
from .engine import Stop, require


@dataclass
class Endpoint:
    db: object
    driver: str
    schema: str
    version: str
    identity: tuple
    quote_char: str = '"'

    def quote(self, name):
        q = self.quote_char
        end = ']' if q == '[' else q
        require(isinstance(name, str) and name and not re.search(r'[\x00-\x1f\x7f]', name), 'U_NAME')
        return q + name.replace(end, end + end) + end

    def table(self, name, schema=None):
        owner = self.schema if schema is None else schema
        return (self.quote(owner) + '.' if owner else '') + self.quote(name)

    def bind(self, index):
        if self.driver == 'oracle':
            return ':' + str(index + 1)
        return '%s' if self.driver in ('mysql', 'postgresql') else '?'

    def statement(self, text):
        # Parametrized Psycopg/PyMySQL queries treat literal percent signs as special.
        return text.replace('%', '%%') if self.driver in ('mysql', 'postgresql') else text

    def one(self, sql):
        with closing(self.db.cursor()) as cur:
            cur.execute(sql)
            return tuple(cur.fetchone())


def _oracle_numbers(cursor, metadata):
    driver = import_module('oracledb')
    if metadata.type_code is driver.DB_TYPE_NUMBER:
        return cursor.var(Decimal, arraysize=cursor.arraysize)


def _open(spec, opts, secret, ca, writing):
    from . import live_desk as live
    driver = spec['driver']
    if driver == 'sqlite':
        return files.connect(files.path(opts['db']), writing)
    if driver == 'mysql':
        return live.target(opts, secret, ca)
    if driver == 'sqlserver':
        return live.source(opts, secret)
    try:
        module = import_module(spec['module'])
    except (ImportError, OSError):
        raise Stop('ADAPTER_MISSING') from None
    pwd = None if opts['mode'] == 'dsn' else live.password(secret)
    if driver == 'postgresql':
        return connections.postgres_connection(module, opts, pwd, writing)
    if driver == 'oracle':
        return connections.oracle_connection(module, opts, pwd)
    require(driver == 'odbc', 'NO_ROUTE')
    return connections.odbc_connection(module, opts, pwd, writing)


def _identify(db, spec, opts, writing):
    from . import live_desk as live
    d = spec['driver']
    ep = Endpoint(db, d, '', '', ())
    if d == 'sqlite':
        st = files.path(opts['db']).stat()
        ep.schema, ep.version = 'main', sqlite3.sqlite_version
        ep.identity = ('sqlite', str(st.st_dev), str(st.st_ino))
        if not writing:
            db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN IMMEDIATE' if writing else 'BEGIN')
    elif d == 'postgresql':
        ep.schema = 'public'
        ep.version, dbname, host, port = ep.one(
            "SELECT current_setting('server_version'),current_database(),inet_server_addr()::text,inet_server_port()")
        ep.identity = (d, host, port, dbname)
    elif d == 'mysql':
        ep.quote_char = chr(96)
        ep.version, ep.schema, uid = ep.one('SELECT VERSION(),DATABASE(),@@server_uuid')
        ep.identity = (d, uid, ep.schema)
        db.autocommit(False)
        if not writing:
            with closing(db.cursor()) as c:
                c.execute('START TRANSACTION READ ONLY')
    elif d == 'sqlserver':
        ep.schema, ep.quote_char = 'dbo', '['
        ep.version, host, name = ep.one("SELECT CONVERT(varchar(128),SERVERPROPERTY('ProductVersion')),"
                                        "CONVERT(nvarchar(128),SERVERPROPERTY('ServerName')),DB_NAME()")
        ep.identity = (d, host, name)
        db.autocommit = False
    elif d == 'oracle':
        db.call_timeout = 60000
        if not writing:
            with closing(db.cursor()) as c:
                c.execute('SET TRANSACTION READ ONLY')
        ep.version = db.version
        ep.schema, host, dbname, container = ep.one(
            "SELECT USER,SYS_CONTEXT('USERENV','SERVER_HOST'),SYS_CONTEXT('USERENV','DB_UNIQUE_NAME'),"
            "SYS_CONTEXT('USERENV','CON_NAME') FROM dual")
        ep.identity = (d, host, dbname, container, ep.schema)
        require(ep.schema.upper() not in ('SYS', 'SYSTEM', 'PDBADMIN'), 'SYSTEM_DB')
        db.outputtypehandler = _oracle_numbers
    else:
        import pyodbc
        ep.version = db.getinfo(pyodbc.SQL_DBMS_VER)
        ep.quote_char = db.getinfo(pyodbc.SQL_IDENTIFIER_QUOTE_CHAR)
        require(ep.quote_char in ('"', '[', chr(96)), 'U_ODBC')
        ep.identity = (d, db.getinfo(pyodbc.SQL_DBMS_NAME), db.getinfo(pyodbc.SQL_SERVER_NAME),
                       db.getinfo(pyodbc.SQL_DATABASE_NAME), db.getinfo(pyodbc.SQL_USER_NAME))
        if writing:
            require(not db.autocommit and db.getinfo(pyodbc.SQL_TXN_CAPABLE) in (1, 2, 3, 4), 'U_ODBC')
    if spec.get('connectionOnly'):
        if spec['label'] != 'Auto':
            major = re.match(r'\d+', spec['label']).group()
            require(re.match(r'^'+major+r'(?:\.|\s|$)', ep.version), 'BUILD')
    else:
        live.check_build(spec, ep.version)
    return ep


@contextmanager
def session(cfg, secrets, side, write=False):
    opts = cfg[side]
    spec = catalog.connector(catalog.read(), opts['versionId'])
    require(not write or side=='dst', 'INPUT')
    with closing(_open(spec, opts, secrets.get(side), secrets.get('ca', ''), write)) as db:
        try:
            yield _identify(db, spec, opts, write)
        finally:
            streams.rollback(db)


@contextmanager
def pair(cfg, secrets, writing=False):
    with session(cfg,secrets,'src') as source, session(cfg,secrets,'dst',writing) as target:
        require(source.identity != target.identity, 'DUPLICATE_DB')
        yield source, target


# Each row: table, column, base type, nullable, precision, scale, primary ordinal,
# generated/write-protected, storage, unsafe target. Only ordinary user tables.
DISCOVERY = {
    'postgresql': """
        SELECT t.relname,a.attname,format_type(a.atttypid,NULL),NOT a.attnotnull,
               c.numeric_precision,c.numeric_scale,COALESCE(array_position(k.conkey,a.attnum),0),
               (a.attidentity<>'' OR a.attgenerated<>'' OR c.column_default LIKE 'nextval(%'),
               'table', (t.relrowsecurity OR EXISTS (SELECT 1 FROM pg_trigger tr WHERE tr.tgrelid=t.oid AND NOT tr.tgisinternal)),
               concat_ws(':',a.atttypmod,a.attcollation,a.attidentity,a.attgenerated)
        FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
        JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum>0 AND NOT a.attisdropped
        JOIN information_schema.columns c ON c.table_schema=n.nspname AND c.table_name=t.relname AND c.column_name=a.attname
        LEFT JOIN pg_constraint k ON k.conrelid=t.oid AND k.contype='p'
        WHERE n.nspname='public' AND t.relkind='r' AND NOT t.relispartition
        ORDER BY t.relname,a.attnum""",
    'mysql': """
        SELECT c.table_name,c.column_name,CONCAT(c.data_type,IF(c.column_type LIKE '%unsigned%',' unsigned','')),
               c.is_nullable='YES',c.numeric_precision,c.numeric_scale,COALESCE(k.ordinal_position,0),
               (c.extra REGEXP 'auto_increment|VIRTUAL GENERATED|STORED GENERATED|on update'),
               t.engine, EXISTS (SELECT 1 FROM information_schema.triggers tr
                           WHERE tr.event_object_schema=c.table_schema AND tr.event_object_table=c.table_name),
               CONCAT_WS(':',c.column_type,c.collation_name,c.extra)
        FROM information_schema.columns c
        JOIN information_schema.tables t ON c.table_schema=t.table_schema AND c.table_name=t.table_name
        LEFT JOIN information_schema.key_column_usage k ON k.table_schema=c.table_schema AND k.table_name=c.table_name
          AND k.column_name=c.column_name AND k.constraint_name='PRIMARY'
        WHERE c.table_schema=DATABASE() AND t.table_type='BASE TABLE'
        ORDER BY c.table_name,c.ordinal_position""",
    'sqlserver': """
        SELECT t.name,c.name,TYPE_NAME(c.user_type_id),c.is_nullable,c.precision,c.scale,ISNULL(pk.key_ordinal,0),
               CASE WHEN c.is_identity=1 OR c.is_computed=1 OR c.generated_always_type<>0
                         OR c.system_type_id=189 THEN 1 ELSE 0 END,'table',
               CASE WHEN EXISTS (SELECT 1 FROM sys.triggers tr WHERE tr.parent_id=t.object_id AND tr.is_disabled=0)
                         OR t.temporal_type<>0 THEN 1 ELSE 0 END,
               CONCAT(c.max_length,':',c.collation_name,':',c.is_identity,':',c.is_computed)
        FROM sys.tables t JOIN sys.columns c ON t.object_id=c.object_id
        LEFT JOIN (SELECT ic.object_id,ic.column_id,ic.key_ordinal FROM sys.index_columns ic
                   JOIN sys.indexes i ON i.object_id=ic.object_id AND i.index_id=ic.index_id WHERE i.is_primary_key=1) pk
        ON pk.object_id=c.object_id AND pk.column_id=c.column_id
        WHERE t.schema_id=SCHEMA_ID('dbo') AND t.is_ms_shipped=0 ORDER BY t.name,c.column_id""",
    'oracle': """
        SELECT c.table_name,c.column_name,c.data_type,CASE c.nullable WHEN 'Y' THEN 1 ELSE 0 END,
               c.data_precision,c.data_scale,NVL(k.position,0),
               CASE WHEN c.identity_column='YES' OR c.virtual_column='YES' THEN 1 ELSE 0 END,'table',
               CASE WHEN EXISTS(SELECT 1 FROM user_triggers tr WHERE tr.table_name=c.table_name
                    AND tr.status='ENABLED') OR t.temporary='Y' THEN 1 ELSE 0 END,
               c.data_length || ':' || c.char_length || ':' || c.char_used || ':' || c.collation
        FROM user_tab_cols c JOIN user_tables t ON t.table_name=c.table_name
        LEFT JOIN (SELECT a.table_name,a.column_name,a.position FROM user_cons_columns a
                     JOIN user_constraints b ON b.constraint_name=a.constraint_name
                     WHERE b.constraint_type='P' AND b.status='ENABLED' AND b.validated='VALIDATED') k
          ON k.table_name=c.table_name AND k.column_name=c.column_name
        WHERE c.hidden_column='NO' AND t.nested='NO' AND t.secondary='N'
        ORDER BY c.table_name,c.column_id""",
}


def _sqlite(ep):
    db = ep.db
    triggers = {r[0] for r in db.execute("SELECT tbl_name FROM sqlite_schema WHERE type='trigger'")}
    for owner, table, kind, *_ in db.execute('PRAGMA main.table_list'):
        if owner != 'main' or kind != 'table' or table.lower().startswith('sqlite_'):
            continue
        for _, name, declared, nn, _, key, gen in db.execute(
                "SELECT * FROM pragma_table_xinfo(?, 'main') ORDER BY cid", (table,)):
            yield table, name, declared, not nn and not key, None, None, key, gen, 'table', table in triggers


def _odbc(ep):
    with closing(ep.db.cursor()) as c:
        tables = [(r.table_schem or '', r.table_name) for r in c.tables(tableType='TABLE')
                  if r.table_type.strip().upper() == 'TABLE' and (r.table_schem or '').casefold()
                  not in {'sys', 'system', 'pg_catalog', 'information_schema', 'mysql'}]
        for owner, name in tables:
            args = {'table': name, 'schema': owner or None}
            keys = {r.column_name: r.key_seq for r in c.primaryKeys(**args)
                    if (r.table_schem or '') == owner and r.table_name == name}
            for r in c.columns(**args):
                if (r.table_schem or '') == owner and r.table_name == name:
                    yield (name, r.column_name, r.type_name, r.nullable, r.column_size,
                           r.decimal_digits, keys.get(r.column_name, 0), False, 'odbc', False, owner)


def discover(ep):
    def rows():
        if ep.driver == 'sqlite':
            yield from _sqlite(ep)
        elif ep.driver == 'odbc':
            yield from _odbc(ep)
        else:
            with closing(ep.db.cursor()) as cur:
                cur.execute(DISCOVERY[ep.driver])
                yield from cur
    tables = {}
    for row in rows():
        name, col, raw, nullable, precision, scale, key, gen, storage, unsafe = row[:10]
        owner = row[10] if ep.driver == 'odbc' else ep.schema
        shape = str(row[10]) if len(row)>10 and ep.driver!='odbc' else ''
        def number(x):
            return int(x) if x is not None else None
        item = tables.setdefault((owner, name), dict(name=name, schema=owner, columns=[],
                                 unsafe=bool(unsafe) or (ep.driver == 'mysql' and storage != 'InnoDB')))
        item['columns'].append(dict(name=col, type=(raw or '').lower().strip(), nullable=bool(nullable),
                                    precision=number(precision), scale=number(scale),
                                    key=int(key), generated=bool(gen), shape=shape))
    return [tables[k] for k in sorted(tables)]
