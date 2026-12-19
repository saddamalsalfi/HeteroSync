"""One-shot local 8.0.43 replication run. No credentials in files or arguments."""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import getpass
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import ssl
import sys
import time
import uuid

import pymysql
import pyodbc

from . import cdc, live_mysql80 as live
from .engine import Stop, require, read_state

from .paths import PACKAGE, LOCAL_RUN as OUT

DB = 'db_heterosync'
EPOCH = os.getenv('HS_LOCAL_EPOCH', '')
PIN = os.getenv('HS_LOCAL_PIN', '').strip().lower()


def utc():
    return datetime.now(timezone.utc).isoformat()


def save(name, result):
    with (OUT / name).open('x', encoding='utf8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)
        f.write('\n')


def content(path):
    return (PACKAGE / 'sql/replication' / path).read_text('utf-8-sig')


@contextmanager
def local_pair():
    # Only use the local SQL Server Shared Memory provider, not TCP or named pipes.
    machine = os.getenv('COMPUTERNAME', '').upper()
    expected = os.getenv('HS_LOCAL_HOST', '').upper()
    expected_uuid = os.getenv('HS_LOCAL_UUID', '').lower()
    user = os.getenv('HS_LOCAL_USER', '').strip()
    require(machine == expected and re.fullmatch('[A-Z0-9_-]+', machine), 'LOCAL_HOST_ONLY')
    require(re.fullmatch('[a-f0-9]{64}', PIN) and EPOCH and user and
            re.fullmatch('[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}', expected_uuid), 'LOCAL_SETTINGS')
    src = pyodbc.connect('DRIVER={ODBC Driver 18 for SQL Server};Server=lpc:' + machine + ';'
                         'Database=master;Trusted_Connection=yes;Encrypt=yes;'
                         'TrustServerCertificate=yes;', autocommit=True, timeout=8)
    with closing(src):
        src.timeout = 90
        info = tuple(src.execute("""SELECT net_transport, encrypt_option, @@SERVERNAME,
          CONVERT(varchar(128),SERVERPROPERTY('ProductVersion'))
          FROM sys.dm_exec_connections WHERE session_id=@@SPID""").fetchone())
        require(info[:2] == ('Shared memory','TRUE') and info[2].upper() == machine
                and info[3].startswith('16.'), 'SOURCE_ID')
        # Pin the local mysqld leaf (auto-generated CN, no localhost SAN).
        pem = (OUT / 'mysql-local.pem').read_text('ascii')
        require(pem.count('BEGIN CERTIFICATE') == 1 and
                hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest() == PIN, 'LOCAL_PIN')
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.check_hostname = False
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
        tls.load_verify_locations(cadata=pem)
        password = os.getenv('MYSQL_PASSWORD') or getpass.getpass('MySQL local password: ')
        dst = pymysql.connect(host='127.0.0.1', port=3306, user=user, password=password,
                              ssl=tls, charset='utf8mb4', autocommit=True, local_infile=False,
                              connect_timeout=8, read_timeout=90, write_timeout=90)
        with closing(dst), closing(dst.cursor()) as c:
            require(isinstance(dst._sock, ssl.SSLSocket) and
                    hashlib.sha256(dst._sock.getpeercert(True)).hexdigest() == PIN, 'MYSQL_TLS')
            c.execute('SELECT VERSION(), @@hostname, @@server_uuid')
            version, host, server_id = c.fetchone()
            require(version == '8.0.43' and host.upper() == machine and
                    server_id.lower() == expected_uuid, 'TARGET_ID')
            c.execute("SET SESSION sql_mode='STRICT_ALL_TABLES,NO_ENGINE_SUBSTITUTION'")
            c.execute("SET SESSION time_zone='+00:00'")
            c.execute('SET SESSION foreign_key_checks=1')
            c.execute('SET SESSION innodb_lock_wait_timeout=5')
            src.execute('SET NOCOUNT ON; SET XACT_ABORT ON; SET LOCK_TIMEOUT 15000')
            yield src, dst, dict(sqlserver=info[3], mysql=version, sql_transport=info[0],
                                 sql_encrypted=info[1], mysql_tls=dst._sock.version(),
                                 mysql_leaf_sha256=PIN, cdc='manual sys.sp_cdc_scan')


def select_db(src, dst, name):
    require(name == DB or re.fullmatch('hs_smoke_[a-f0-9]{16}', name), 'BAD_DB')
    src.execute(f'USE [{name}]')
    dst.select_db(name)
    os.environ['HS_EPOCH'] = EPOCH if name == DB else name


def create(src, dst, name, owned):
    require(name == DB or re.fullmatch('hs_smoke_[a-f0-9]{16}', name), 'BAD_DB')
    with closing(dst.cursor()) as b:
        b.execute('SELECT schema_name FROM information_schema.schemata WHERE schema_name=%s', (name,))
        require(b.fetchone() is None and src.execute('SELECT DB_ID(?)', name).fetchone()[0]
                is None, 'PAIR_ALREADY_EXISTS')
        src.execute(f'CREATE DATABASE [{name}]')
        owned.add('sql')
        b.execute(f'CREATE DATABASE {name} CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci')
        owned.add('mysql')
    select_db(src, dst, name)
    schema(src, dst)


def batches(src, text):
    with closing(src.cursor()) as c:
        for part in re.split(r'(?im)^\s*GO\s*$', text):
            if re.sub(r'(?m)--.*$', '', part).strip():
                c.execute(part)
                while c.nextset():
                    pass


def schema(src, dst):
    with closing(dst.cursor()) as b:
        b.execute('SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()')
        require(b.fetchone()[0] == 0 and src.execute(
            "SELECT COUNT(*) FROM sys.tables WHERE schema_id=SCHEMA_ID('dbo')").fetchone()[0]
            == 0, 'SCHEMA_NOT_EMPTY')
        batches(src, content('source.sql'))
        for part in content('target.sql').split(';'):
            if part.strip():
                b.execute(part)
    if src.execute('SELECT DB_NAME()').fetchone()[0] == DB:
        population_indexes(src, dst)


def population_indexes(src, dst):
    with closing(dst.cursor()) as b:
        b.execute('SELECT DATABASE(),(SELECT COUNT(*) FROM hs_state)')
        require(b.fetchone() == (DB, 0) and tuple(src.execute(
            'SELECT DB_NAME(),(SELECT COUNT(*) FROM hs_child)').fetchone()) == (DB, 0),
            'INDEX_BEFORE_SNAPSHOT_ONLY')
        sql = 'CREATE UNIQUE INDEX ux_child_economy_time ON hs_child(parent_id,occurred)'
        src.execute(sql)
        b.execute(sql)


def gate(src):
    token = src.execute(content('gate.sql')).fetchone()[0]
    # Agent is stopped on this machine. Scan just the selected DB, never start global jobs.
    with closing(src.cursor()) as c:
        for i in range(4):
            batches(src, """DECLARE @rc int;
                EXEC @rc=sys.sp_cdc_scan @maxtrans=500,@maxscans=10,@continuous=0;
                IF @rc <> 0 THROW 51000, 'CDC scan failed', 1;""")
            if c.execute('SELECT COUNT(*) FROM cdc.dbo_hs_gate_CT WHERE token=?', token).fetchone()[0]:
                return token, cdc.fence(c, token)
    raise Stop('MANUAL_SCAN_TIMEOUT')


def check(src, dst, plan, token, sizes):
    require(live.identify(src, dst) == plan, 'REPLAN')
    parity = live.verify(src, dst, token, plan)
    for t, n in zip(('hs_parent', 'hs_child'), sizes):
        require(parity[t] == dict(missing=0, extra=0, different=0, matched=n), 'PARITY_' + t)
    return parity


def drain(src, dst, plan, final, cap=512):
    cycles = []
    with closing(dst.cursor()) as c:
        while read_state(c)[0] < final:
            start = time.perf_counter()
            row = live.step(src, dst, plan, cap)
            require(not row.get('idle') and len(cycles) < 200, 'NO_PROGRESS')
            cycles.append(dict(**row, ms=round(1000*(time.perf_counter()-start), 3)))
    return cycles


def smoke(src, dst, env):
    name = 'hs_smoke_' + uuid.uuid4().hex[:16]
    owned = set()
    try:
        create(src, dst, name, owned)
        plan = live.identify(src, dst)
        initial, _ = gate(src)
        snapshot = live.bootstrap(src, dst, initial, plan)
        check(src, dst, plan, initial, (0, 0))
        batches(src, content('smoke.sql'))
        token, final = gate(src)
        cycles = drain(src, dst, plan, final)
        report = check(src, dst, plan, token, (1, 1))
        with closing(dst.cursor()) as b:
            b.execute('SELECT p.id,c.id,c.parent_id,c.amount,c.label FROM hs_parent p '
                      'JOIN hs_child c ON c.parent_id=p.id')
            row = tuple(map(str, b.fetchone()))
            require(row == ('3','2','3','1.9900','باحث'), 'SMOKE_VALUES')
    finally:
        # No operation on the persistent pair: both names are generated here and must be new.
        require(re.fullmatch('hs_smoke_[a-f0-9]{16}', name), 'NOT_DISPOSABLE')
        if 'mysql' in owned:
            with closing(dst.cursor()) as b:
                b.execute(f'DROP DATABASE {name}')
        if 'sql' in owned:
            src.execute('USE master')
            src.execute(f'DROP DATABASE [{name}]')
    with closing(dst.cursor()) as b:
        b.execute('SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name=%s', (name,))
        require(b.fetchone()[0] == 0 and src.execute('SELECT DB_ID(?)', name).fetchone()[0]
                is None, 'SMOKE_CLEANUP')
    result = dict(utc=utc(), servers=env, disposable_pair_removed=True,
                  snapshot=snapshot, cycles=cycles, parity=report, child_join=row)
    save('smoke.json', result)
    print(json.dumps(result, ensure_ascii=False))


def inspect(src, dst, path):
    spec = importlib.util.spec_from_file_location('heterosync.probe', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    plan = module.identify(src, dst)
    print('OK SQL Server 16 / MySQL 8.0.43 plan=' + plan)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare','smoke','inspect','load','report','verify'])
    parser.add_argument('file', type=Path, nargs='?', default=PACKAGE / 'live_mysql80.py')
    args = parser.parse_args()
    with local_pair() as (src, dst, env):
        if args.action == 'prepare':
            create(src, dst, DB, set())
            print('Created both databases', DB, env, flush=True)
            print('plan=' + live.identify(src, dst))
        elif args.action == 'smoke':
            smoke(src, dst, env)
        else:
            select_db(src, dst, DB)
            if args.action == 'inspect':
                inspect(src, dst, args.file)
            else:
                from . import population
                getattr(population, args.action)(src, dst, env)


if __name__ == '__main__':
    try:
        main()
    except Stop as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
