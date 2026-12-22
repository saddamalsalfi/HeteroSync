"""Single writer job queue. No connection object or credentials in disk/UI state."""
from contextlib import closing
from datetime import datetime, timezone
import copy
import hashlib
import json
import re
import sqlite3
import ssl
import threading
import time
import uuid

from .. import live_desk as backend
from .. import universal, universal_plan
from . import catalog, provision
from ..engine import Stop, require
from ..adaptive import PhaseRate
from ..knowledge import provider, store


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def error_code(exc):
    if isinstance(exc,Stop) and re.fullmatch(r'[A-Z0-9_]{1,64}', str(exc)):
        return str(exc)
    if isinstance(exc,ssl.SSLError):
        return 'CERT'
    if isinstance(exc,sqlite3.Error):
        return 'STORAGE'
    # Driver strings may include DSNs, data, query text or credentials. Never return them.
    n = exc.args[0] if exc.args else None
    if n in (1045, 1044, '28000'):
        return 'LOGIN'
    if n in (1049,'3D000'):
        return 'DATABASE'
    if n in (1142, '42000'):
        return 'PERMISSION'
    if n in (2006,2013,2055):
        return 'MYSQL_LOST'
    if n in ('HYT00','HYT01'):
        return 'ODBC_TIMEOUT'
    if n in (2003, '08001', '08S01') or isinstance(exc,OSError):
        return 'CONNECT'
    if isinstance(exc,(ValueError,TypeError,KeyError)):
        return 'INPUT'
    return 'OPERATION'


class Controller:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.active = None
        self.rate = None
        self.rate_total = 0
        self.cancel = threading.Event()
        self.thread = None
        self.ticket = None
        self.server_ticket = None
        with closing(self.db()) as db, db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY, config TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, record TEXT NOT NULL);
            """)
            if not db.execute('SELECT 1 FROM profiles LIMIT 1').fetchone():
                db.execute('INSERT INTO profiles VALUES(?,?)', ('local',json.dumps(backend.defaults())))
            for k, data in db.execute('SELECT id,record FROM runs').fetchall():
                record = json.loads(data)
                if record['status'] == 'running':
                    record.update(status='interrupted', phase='ended', ended=now())
                    db.execute('UPDATE runs SET record=? WHERE id=?',(json.dumps(record), k))

    def db(self):
        return sqlite3.connect(self.path, timeout=5)

    def profiles(self, meta=None):
        meta=meta or catalog.read()
        with closing(self.db()) as db:
            return {k:backend.upgrade_config(json.loads(v),meta)
                    for k,v in db.execute('SELECT id,config FROM profiles ORDER BY rowid')}

    def edit(self, data, remove=False):
        with self.lock, closing(self.db()) as db, db:
            require(self.active is None, 'BUSY')
            key = data.get('id')
            saved = self.profiles()
            if remove:
                require(key in saved and len(saved)>1, 'LAST_PROFILE')
                db.execute('DELETE FROM profiles WHERE id=?',(key,))
            else:
                cfg = backend.profile(data.get('config'))
                require(not key or key in saved, 'PROFILE')
                require(not any(k!=key and p['name'].casefold()==cfg['name'].casefold()
                                for k,p in saved.items()), 'DUPLICATE')
                key = key or uuid.uuid4().hex
                db.execute('INSERT OR REPLACE INTO profiles VALUES (?,?)',
                           (key,json.dumps(cfg,ensure_ascii=False)))
            self.ticket = None
            return {'id':key}

    def status(self):
        with self.lock, closing(self.db()) as db:
            rows = db.execute('SELECT record FROM runs ORDER BY rowid DESC LIMIT 100')
            history = [x for (v,) in rows if (x:=json.loads(v))['status']!='running']
            active = copy.deepcopy(self.active)
            if active and self.rate:
                active.update(self.rate.metrics(time.monotonic(),self.rate_total))
            return {'active':active, 'history':history}

    def store(self, job):
        with closing(self.db()) as db, db:
            db.execute('INSERT OR REPLACE INTO runs VALUES(?,?)',(job['id'],json.dumps(job)))
            db.execute('DELETE FROM runs WHERE rowid NOT IN (SELECT rowid FROM runs ORDER BY rowid DESC LIMIT 100)')

    def inspect(self,cfg,secrets):
        with self.lock:
            require(self.active is None, 'BUSY')
            self.ticket = None
        adapter=backend.route(cfg)
        plans=[]
        for i,pair in enumerate(backend.pairs(cfg),1):
            try:
                row=backend.inspect_pair(pair,secrets)
            except Exception as exc:
                if not cfg['links']:
                    raise
                raise Stop(f'PAIR_{i}_'+error_code(exc)) from exc
            plans.append(dict(row,source=pair['src']['db'],target=pair['dst']['db']))
        info=dict(plans[0],adapter=adapter)
        if any(p.get('mode')=='schema' for p in plans):
            require(len(plans)==1, 'SCHEMA_SINGLE')
            info['adapter']='schema'
            if info.get('state')=='staged':
                approved=backend.schema_sync.stage_review.previous_job(self.status()['history'],info)
                info['knownStage']=plans[0]['knownStage']=bool(approved)
                info['selected']=plans[0]['selected']=approved
        if len(plans)>1:
            require(len({r['plan'] for r in plans})==len(plans),'DUPLICATE_DB')
            require(len({bool(r['position']) for r in plans})==1,'MIXED_STATE')
            info['plan']=hashlib.sha256(json.dumps([r['plan'] for r in plans]).encode()).hexdigest()
            info['counts']={t:[sum(r['counts'][t][n] for r in plans) for n in range(2)]
                            for t in plans[0]['counts']}
            info['items']=plans
        with self.lock:
            require(self.active is None, 'BUSY')
            ticket = uuid.uuid4().hex
            self.ticket = (ticket,cfg,info['plan'],time.monotonic(),copy.deepcopy(plans))
        return dict(info,ticket=ticket)

    def universal_preview(self, cfg, secrets, include_keyless=False):
        with self.lock:
            require(self.active is None, 'BUSY')
            self.ticket = None
        info = universal.inspect(cfg, secrets, include_keyless)
        history = self.status()['history']
        for record in history:
            if record.get('recoveryKey')!=info['recoveryKey']:
                continue
            if record.get('status') in ('failed','stopped','interrupted') and record.get('checkpointIds'):
                info['recovery']=dict(id=record['id'],ids=record['approvedIds'],done=record['checkpointIds'],
                                      rows=record.get('checkpointRows',0))
            break
        with self.lock:
            require(self.active is None, 'BUSY')
            ticket = uuid.uuid4().hex
            self.ticket = (ticket, cfg, info['plan'], time.monotonic(), [copy.deepcopy(info)])
        return dict(info, ticket=ticket)

    def start(self,data,cfg,secrets):
        with self.lock:
            require(self.active is None, 'BUSY')
            action = data.get('action')
            require(action in ('once','follow','compare','bootstrap','resume','universal'), 'INPUT')
            if action in ('bootstrap','compare'):
                require(data.get('paused') is True,'FREEZE')
            require(self.ticket is not None and self.ticket[:3]==(data.get('ticket'),cfg,data.get('plan'))
                    and time.monotonic()-self.ticket[3]<1800, 'INSPECT')
            meta=catalog.read()
            plans=self.ticket[4]
            is_universal = plans[0].get('mode')=='universal'
            require(is_universal == (action=='universal'), 'INSPECT')
            adapter='universal' if is_universal else backend.route(cfg)
            selection=None
            require(action!='resume' or plans[0].get('mode')=='schema','INPUT')
            if is_universal:
                selection=universal_plan.authorize(plans[0],data)
                if data.get('resumeFrom'):
                    record=plans[0].get('recovery')
                    require(record and selection['durable'] and record['id']==data['resumeFrom']
                            and selection['ids']==record['ids'], 'U_CHANGED')
                    selection['resume']=record['done']
            elif plans[0].get('mode')=='schema':
                selection=backend.schema_sync.authorize(plans[0],data)
                adapter='schema'
            elif action=='bootstrap':
                require(adapter=='cdc' and all(p.get('position') is None for p in plans),'TARGET_NOT_EMPTY')
            else:
                require(all(p.get('position',True) for p in plans),'NEED_BOOTSTRAP')
            job = dict(id=uuid.uuid4().hex, name=cfg['name'], src=cfg['src']['db'],
                       dst=cfg['dst']['db'], sourceHost=cfg['src']['host'], targetHost=cfg['dst']['host'],
                       action=action, status='running', phase='opening', started=now(),
                       events=0, commits=0, batches=0, cycles=0, plan=data['plan'],
                       scan=cfg['scan'], cap=cfg['cap'], poll=cfg['poll'], adapter=adapter,
                       engines=[catalog.connector(meta,cfg[s]['versionId'])['name'] for s in ('src','dst')])
            if len(plans)>1:
                job['items']=[dict(source=p['source'],target=p['target'],plan=p['plan'],
                                   position=p['position'],events=0,commits=0,batches=0,
                                   cycles=0,status='queued') for p in plans]
            if is_universal:
                job.update(total=len(selection['ids']),completed=0,workers=cfg['workers'],cap=min(cfg['cap'],250),
                           engineVersion='2.0',recoveryKey=plans[0]['recoveryKey'],approvedIds=selection['ids'],
                           durable=selection['durable'],checkpointIds=[],resumed=len(selection['resume']),
                           scopes=[plans[0]['sourceScope'],plans[0]['targetScope']],
                           activeWorkers=0,verified=0,scanned=0,snapshot=0,inserted=0,updatedRows=0,
                           referenceVersion=plans[0]['reference']['version'],published=False)
                self.ticket=None
            elif selection:
                selected = set(selection)
                estimate = sum(t.get('rows',0) for t in plans[0]['tables'] if t['id'] in selected)
                job.update(total=len(selection),completed=0,cap=min(cfg['cap'],1000),
                           computedMode='fresh' if action=='compare' else cfg.get('computedMode','fresh'),
                           workers=cfg.get('workers',1) if action!='once' else 1,
                           projectionMode=cfg.get('projectionMode','adaptive') if action!='compare' else 'native',
                           estimatedRows=estimate,activeWorkers=0,verified=0,scanned=0)
                if action=='once':
                    job['keyedEstimate']=sum(t['rows'] for t in plans[0]['tables']
                                             if t['id'] in selected and t['pk'])
                if action in ('bootstrap','resume'):
                    job.update(approvedIds=sorted(selected),originalPlan=plans[0].get('emptyPlan',job['plan']))
                if action=='resume':
                    job['stagePrefix']=plans[0]['diff']['group']['prefix']
                self.ticket=None
            self.store(job)
            self.active = job
            self.cancel.clear()
            self.thread = threading.Thread(target=self.work, args=(job,cfg,secrets,selection),daemon=False)
            self.thread.start()
            return {'id':job['id']}

    def work(self,job,cfg,secrets,selection=None):
        start = time.monotonic()
        index=None
        def update(**changes):
            with self.lock:
                item=job['items'][index] if index is not None else job
                if selection and 'phase' in changes:
                    phase_start = time.monotonic()
                    job['rowRate'] = 0
                    phase = changes['phase']
                    self.rate = PhaseRate(phase_start) if phase in ('copy','compare','repair') else None
                    self.rate_total = job.get('estimatedRows',0)
                    if phase=='copy':
                        self.rate_total = (job.get('keyedEstimate',self.rate_total)
                                           -job.get('snapshot',0)-job.get('reusedRows',0))
                    if phase=='repair':
                        self.rate_total = changes.get('repairTotal',0)
                    if changes['phase']!='recover':
                        clear_check()
                if 'checkTable' in changes:
                    job['checkStarted']=now()
                    self.rate = PhaseRate(time.monotonic())
                    self.rate_total = changes.get('checkEstimate',0)
                if 'workingTables' in changes and changes['workingTables']!=job.get('workingTables'):
                    job['workStarted']=now()
                for k,v in changes.items():
                    if k=='peakWorkers':
                        item[k]=max(item.get(k,0),v)
                    elif k in ('events','commits','batches','cycles','snapshot','verified','scanned'):
                        item[k]=item.get(k,0)+v
                        if item is not job and k!='cycles':
                            job[k]=job.get(k,0)+v
                    else:
                        item[k]=v
                        if k=='phase':
                            job[k]=v
                if selection and self.rate:
                    at = time.monotonic()
                    if job.get('adapter')=='universal':
                        delta=changes.get('verified',0)+changes.get('scanned',0)
                    else:
                        delta = changes.get('snapshot',0)+changes.get('scanned',0)
                    if 'checkRows' in changes:
                        delta = changes['checkRows']-self.rate.count
                    self.rate.add(at,delta)
                    elapsed = at-self.rate.start
                    job['rowRate'] = round(self.rate.count/elapsed) if elapsed>=0.1 else 0
                job['updated'] = now()
                if 'stagePrefix' in changes or 'checkpointIds' in changes:
                    self.store({k:v for k,v in job.items() if k!='workingTables'})
        def clear_check():
            # Table/column labels are transient, never written to the history.
            for k in ('checkTable','checkEstimate','checkRows','checkComputed','checkStarted','checkParallel'):
                job.pop(k,None)
        status = 'done'
        try:
            if job.get('adapter')=='universal':
                universal.execute(cfg,secrets,job['plan'],selection,self.cancel,update)
                if job.get('published'):
                    status='full' if job.get('fullyCompleted') else 'partial'
            elif selection:
                backend.execute_schema(cfg,secrets,job['plan'],selection,job['action'],self.cancel,update)
            elif 'items' not in job:
                backend.execute(cfg,secrets,job['plan'],job['action'],self.cancel,update)
            else:
                action='once' if job['action']=='follow' else job['action']
                while not self.cancel.is_set():
                    for n,pair in enumerate(backend.pairs(cfg)):
                        if self.cancel.is_set():
                            break
                        index=n
                        item=job['items'][index]
                        update(status='running',phase='opening')
                        backend.execute(pair,secrets,item['plan'],action,self.cancel,update)
                        different=any(r[k] for r in item.get('parity',{}).values()
                                      for k in ('extra','missing','different'))
                        update(status='stopped' if self.cancel.is_set() else
                               'different' if different else 'done')
                    index=None
                    if self.cancel.is_set():
                        break
                    update(cycles=1,phase='waiting')
                    if job['action']!='follow' or self.cancel.wait(cfg['poll']):
                        break
                if all('parity' in item for item in job['items']):
                    first=job['items'][0]['parity']
                    update(parity={t:{k:sum(item['parity'][t][k] for item in job['items'])
                                      for k in first[t]} for t in first})
            if self.cancel.is_set() and not job.get('published'):
                status = 'stopped'
            elif any(row[k] for row in job.get('parity',{}).values() for k in ('extra','missing','different')):
                status = 'different'
        except Exception as exc:
            if index is not None:
                update(status='failed',error=error_code(exc))
                index=None
            update(error=error_code(exc))
            status = 'failed'
        finally:
            secrets.clear()
            with self.lock:
                job.pop('stopping',None)
                if status=='failed' and job.get('phase')=='recover' and job.get('checkTable'):
                    # Store position, never the table/column labels or driver strings.
                    job.update(failedCheck=job['completed']+1,failedCheckRows=job.get('checkRows',0))
                clear_check()
                self.rate = None
                for field in ('candidateFunctions','observedFunctions','windowColumns','groupColumns','lookupColumns','workingTables','fkActive'):
                    job.pop(field,None)
                job.pop('workStarted',None)
                job.update(status=status,ended=now(),phase='ended',ms=round((time.monotonic()-start)*1000))
                if job['action']=='bootstrap' or status=='failed':
                    self.ticket=None
                try:
                    self.store(job)
                finally:
                    self.active=None

    def call(self,path,data):
        require(isinstance(data,dict),'INPUT')
        if path=='init':
            meta=catalog.read(directory=True)
            return dict(profiles=self.profiles(meta), defaults=backend.defaults(meta), catalog=meta,
                        **self.status())
        if path=='status':
            return self.status()
        if path=='reference-rules':
            meta = catalog.read()
            for key in ('src', 'dst'):
                catalog.connector(meta, data.get(key))
            try:
                return provider.rules(data['src'], data['dst'])
            except provider.MissingScope:
                raise Stop('REFERENCE_SCOPE') from None
        if path=='reference-update':
            try:
                store.ensure(refresh=True)
            except store.ERRORS as exc:
                raise Stop('REFERENCE_UPDATE') from exc
            return catalog.read(directory=True)
        if path in ('save','remove'):
            return self.edit(data,path=='remove')
        if path=='stop':
            with self.lock:
                require(self.active and self.active['id']==data.get('id'), 'ENDED')
                self.cancel.set()
                self.active['stopping']=True
                return {'ok':True}
        secret = data.get('secrets',{})
        require(isinstance(secret,dict),'INPUT')
        if path in ('server-test','create-database'):
            spec,opts=provision.normalize(data)
            with self.lock:
                require(self.active is None,'BUSY')
                if path=='server-test':
                    self.server_ticket=None
                    identity=provision.check(spec,opts,secret)
                    token=uuid.uuid4().hex
                    self.server_ticket=(token,opts,identity,time.monotonic())
                    return dict(ticket=token,version=identity[0])
                name=data.get('database')
                ticket=self.server_ticket
                self.server_ticket=None
                require(ticket and ticket[:2]==(data.get('ticket'),opts) and
                        time.monotonic()-ticket[3]<180 and name==data.get('confirmName'),'CREATE_RETEST')
                self.ticket=None
                return provision.create(spec,opts,secret,ticket[2],name)
        if path in ('list','test'):
            side = data.get('side')
            require(side in ('src','dst'),'INPUT')
            result=backend.probe(side,data.get('endpoint'),secret.get(side),secret.get('ca',''),path=='list')
            vid=data['endpoint'].get('versionId')
            if path=='test' and vid in (-100,-200):
                driver=catalog.connector(catalog.read(),vid)['driver']
                result['resolvedId']=universal_plan.resolved_version(vid,driver,result['version'])
            return result
        cfg = backend.profile(data.get('config'))
        if path=='universal-plan':
            return self.universal_preview(cfg,secret,data.get('includeKeyless') is True)
        if path=='inspect':
            return self.inspect(cfg,secret)
        if path=='start':
            return self.start(data,cfg,secret)
        raise Stop('INPUT')
