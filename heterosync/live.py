"""Opt-in SQL Server CDC -> MySQL. Dedicated two-table schema, one-way ownership."""
from __future__ import annotations
import argparse
from contextlib import closing, contextmanager
import hashlib
import json
import os
import re
import sys
import time
from . import cdc
from .profile import numeric_contract
from .engine import (TABLES, FIELDS, require, Stop, canonical, write_row, read_state,
                     normalized, reconcile, retry, apply, current)

def setting(key):
    value = os.environ.get('HS_'+key)
    require(value and '\0' not in value, 'NEED_HS_'+key)
    return value

def odbc_string():
    host = setting('SRC_HOST')
    require(re.fullmatch(r'[a-zA-Z0-9_.-]+',host),'HOST')
    def encode(v):
        return '{'+v.replace('}','}}')+'}'
    port = int(os.getenv('HS_SRC_PORT','1433'))
    return ('DRIVER={ODBC Driver 18 for SQL Server};'
            f'SERVER=tcp:{host},{port};DATABASE='+encode(setting('SRC_DB'))+
            ';UID='+encode(setting('SRC_USER'))+';PWD='+encode(setting('SRC_PASSWORD'))+
            ';Encrypt=yes;TrustServerCertificate=no;')

def mysql_options():
    return dict(host=setting('DST_HOST'),port=int(os.getenv('HS_DST_PORT','3306')),
                user=setting('DST_USER'),password=setting('DST_PASSWORD'),database=setting('DST_DB'),
                ssl_ca=setting('DST_CA'),ssl_verify_cert=True,ssl_verify_identity=True,
                connect_timeout=10,read_timeout=45,write_timeout=45,
                autocommit=True,charset='utf8mb4',local_infile=False)

@contextmanager
def connections():
    import pyodbc
    import pymysql
    with closing(pyodbc.connect(odbc_string(),autocommit=True,timeout=10)) as src:
        src.timeout = 45
        with closing(pymysql.connect(**mysql_options())) as dst:
            with closing(dst.cursor()) as c:
                c.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
                status = c.fetchone()
                require(status and status[1], 'TLS_REQUIRED')
                c.execute("SET SESSION sql_mode='STRICT_ALL_TABLES,NO_ENGINE_SUBSTITUTION'")
                c.execute('SET SESSION foreign_key_checks=1')
                c.execute('SET SESSION innodb_lock_wait_timeout=5')
            yield src,dst

def identify(src,dst):
    """Pin identity, source columns, capture instances, constraints and destination DDL."""
    with closing(src.cursor()) as a, closing(dst.cursor()) as b:
        source = tuple(a.execute("""SELECT CONVERT(varchar(128),SERVERPROPERTY('ProductVersion')),
            @@SERVERNAME,DB_NAME(),DB_ID(),HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','VIEW DEFINITION')""").fetchone())
        require(source[0].startswith('16.') and source[4]==1,'SOURCE_VERSION_OR_VISIBILITY')
        b.execute('SELECT VERSION(),@@server_uuid,DATABASE()')
        target = tuple(b.fetchone())
        require(target[0].startswith('8.4.'),'TARGET_VERSION')
        caps = [tuple(r) for r in a.execute("""SELECT capture_instance,object_id,source_object_id,
            CONVERT(varchar(33),create_date,126) FROM cdc.change_tables
            WHERE capture_instance IN ('dbo_hs_gate','dbo_hs_child','dbo_hs_parent')
            AND source_object_id=OBJECT_ID('dbo.'+SUBSTRING(capture_instance,5,120))
            ORDER BY capture_instance""")]
        require(len(caps)==3,'CAPTURE_INSTANCES')
        parts=[setting('EPOCH'),source,target,caps,'hs-0.5.0',numeric_contract()]
        for t in TABLES:
            columns = [tuple(r) for r in a.execute("""SELECT name,TYPE_NAME(user_type_id),max_length,
                precision,scale,is_nullable,collation_name,is_computed,is_identity
                FROM sys.columns WHERE object_id=OBJECT_ID(?) ORDER BY column_id""",'dbo.'+t)]
            types = ['bigint']*(len(FIELDS[t])-4) + ['nvarchar','decimal','datetime2']
            require([c[0] for c in columns]==list(FIELDS[t][:-1]) and
                    [c[1] for c in columns]==types and all(not c[5] and not c[7] for c in columns)
                    and columns[-3][2]==200 and columns[-2][3:5]==(19,4) and columns[-1][4]==7,
                    'SOURCE_PROFILE')
            keys = [tuple(r) for r in a.execute("""SELECT i.name,i.is_primary_key,i.is_unique,
                  col.name,ic.key_ordinal FROM sys.indexes i JOIN sys.index_columns ic
                  ON i.object_id=ic.object_id AND ic.index_id=i.index_id JOIN sys.columns col
                  ON col.object_id=i.object_id AND col.column_id=ic.column_id
                  WHERE i.object_id=OBJECT_ID(?) ORDER BY i.name,ic.index_column_id""",'dbo.'+t)]
            require([k[3] for k in keys if k[1]]==['id'],'SOURCE_KEY')
            refs = [tuple(r) for r in a.execute("""SELECT name,referenced_object_id,is_disabled,
                 is_not_trusted,delete_referential_action,update_referential_action
                 FROM sys.foreign_keys WHERE parent_object_id=OBJECT_ID(?) ORDER BY name""",'dbo.'+t)]
            parts.extend((columns,keys,refs))
        for t in (*TABLES,'hs_state'):
            b.execute('SELECT ENGINE FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name=%s',(t,))
            require(b.fetchone()==('InnoDB',),'TARGET_ENGINE')
            b.execute(f'SHOW CREATE TABLE {t}')
            ddl=b.fetchone()[1]
            parts.append(ddl)
            b.execute("""SELECT column_name,column_type,is_nullable,character_set_name,collation_name,
                column_key,extra FROM information_schema.columns WHERE table_schema=DATABASE()
                AND table_name=%s ORDER BY ordinal_position""",(t,))
            cols=b.fetchall()
            if t in TABLES:
                types=['bigint']*(len(FIELDS[t])-4)+['varchar(100)','decimal(19,4)','datetime(6)','tinyint unsigned']
                require(tuple(r[0] for r in cols)==FIELDS[t] and [r[1].lower() for r in cols]==types
                        and all(r[2]=='NO' and not r[6] for r in cols) and cols[0][5]=='PRI'
                        and cols[-4][3]=='utf8mb4' and cols[-4][4]=='utf8mb4_0900_bin','TARGET_PROFILE')
                if t==TABLES[1]:
                    require('FOREIGN KEY (`parent_id`) REFERENCES `hs_parent` (`id`)' in ddl,'TARGET_FK')
                else:
                    require(cols[-4][5]=='UNI','TARGET_UNIQUENESS')
            else:
                require([r[0] for r in cols]==['slot','pos','contract'] and cols[0][5]=='PRI','STATE_PROFILE')
        b.execute("""SELECT COUNT(*) FROM information_schema.triggers WHERE trigger_schema=DATABASE()
                      AND event_object_table IN ('hs_parent','hs_child','hs_state')""")
        require(b.fetchone()[0]==0,'TARGET_TRIGGER')
        return hashlib.sha256(json.dumps(parts,default=str).encode()).hexdigest()

def source_rows(c,t):
    for r in c.execute(f'SELECT {cdc.projection(t)} FROM dbo.{t} ORDER BY id'):
        yield canonical(t,r)

def bootstrap(src,dst,token,approved):
    # Requires source quiescence throughout. No destructive reset path.
    with closing(src.cursor()) as a, closing(dst.cursor()) as b:
        pos=cdc.fence(a,token)
        require(not cdc.read(a,pos,approved,2).commits,'STALE_GATE')
        b.execute('START TRANSACTION')
        count=0
        try:
            for t in ('hs_state',*TABLES):
                b.execute(f'SELECT 1 FROM {t} LIMIT 1 FOR UPDATE')
                require(b.fetchone() is None,'TARGET_NOT_EMPTY')
            for t in TABLES:
                for row in source_rows(a,t):
                    write_row(b,t,row[0],None,row,True)
                    count+=1
            require(identify(src,dst)==approved,'REPLAN')
            require(cdc.fence(a,token)==pos and not cdc.read(a,pos,approved,2).commits,'GATE_CHANGED')
            b.execute('INSERT INTO hs_state(slot,pos,contract) VALUES(1,%s,%s)',(pos,approved))
            dst.commit()
        except BaseException:
            dst.rollback()
            raise
        return dict(snapshot=count, checkpoint=pos)

def verify(src,dst,token,approved):
    from pymysql.cursors import SSCursor
    with closing(src.cursor()) as a, closing(dst.cursor()) as b:
        gate=cdc.fence(a,token)
        b.execute('START TRANSACTION WITH CONSISTENT SNAPSHOT')
        try:
            pos,contract=read_state(b)
            require(pos>=gate and contract==approved,'NOT_CAUGHT_UP')
            require(not cdc.read(a,pos,approved,2).commits,'MORE_CHANGES')
            report={}
            for t in TABLES:
                with closing(dst.cursor(SSCursor)) as scan:
                    scan.execute(f"SELECT {','.join(FIELDS[t])} FROM {t} ORDER BY id")
                    report[t]=reconcile(source_rows(a,t),(normalized(r) for r in scan))
            return report
        finally:
            dst.rollback()

def step(src,dst,approved,cap):
    with closing(dst.cursor()) as c:
        pos,contract=read_state(c)
    require(contract==approved,'REPLAN')
    with closing(src.cursor()) as a:
        window=cdc.read(a,pos,approved,cap)
    require(identify(src,dst)==approved,'REPLAN')
    if window.previous==window.end:
        return {'idle':True}
    return dict(checkpoint=window.end,**apply(dst,window,mysql=True))

def run(args):
    with connections() as (src,dst):
        contract=identify(src,dst)
        if args.command=='inspect':
            with closing(src.cursor()) as check:
                floors=cdc.floors(check)
                require(all(x!=cdc.ZERO for x in floors),'CAPTURE_NOT_READY')
            return {'plan':contract,'profile':'hs_parent + hs_child','min_lsn':floors}
        require(contract==args.plan,'UNAPPROVED_PLAN')
        if args.command in ('bootstrap','verify'):
            require(args.fence and args.quiescent,'NEED_FROZEN_WRITERS_AND_FENCE')
            return (bootstrap if args.command=='bootstrap' else verify)(src,dst,args.fence,contract)
        return step(src,dst,contract,args.cap)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['inspect','bootstrap','once','follow','verify'])
    p.add_argument('--plan')
    p.add_argument('--fence')
    p.add_argument('--quiescent',action='store_true')
    p.add_argument('--cap',type=int,default=512)
    p.add_argument('--poll',type=float,default=1)
    args=p.parse_args()
    while True:
        require(.05<=args.poll<=3600,'POLL_RANGE')
        start=time.perf_counter()
        out=retry(lambda:run(args), attempts=1 if args.command=='bootstrap' else 5)
        print(json.dumps(dict(result=out,cycle_ms=round(1000*(time.perf_counter()-start),3))),flush=True)
        if args.command=='verify':
            return int(any(v[k] for v in out.values() for k in ('different','missing','extra')))
        if args.command!='follow':
            return 0
        if out.get('idle'):
            time.sleep(args.poll)

if __name__=='__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        # Avoid logging data rows, DSNs, passwords and driver messages.
        print(str(exc) if isinstance(exc,Stop) else type(exc).__name__,file=sys.stderr)
        sys.exit(2)
