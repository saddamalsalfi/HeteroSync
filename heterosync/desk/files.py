"""SQLite journal transport for explicitly prepared HeteroSync pairs in databases/."""
from contextlib import closing
from pathlib import Path
import sqlite3

from .. import local
from ..engine import TABLES, apply, read_state, require, Stop, check_mark
from .catalog import ROOT

DATA = ROOT/'databases'
EXT = {'.sqlite','.sqlite3','.db'}


def path(name):
    require(isinstance(name,str) and name and '\\' not in name and ':' not in name
            and not Path(name).is_absolute() and '..' not in Path(name).parts,'FILE_PATH')
    try:
        root = DATA.resolve(strict=True)
        candidate = (root/name).resolve(strict=True)
        require(root.parent==ROOT and candidate.is_relative_to(root)
                and candidate.is_file() and candidate.suffix.lower() in EXT
                and candidate.stat().st_nlink==1, 'FILE_PATH')
        return candidate
    except (OSError, ValueError, RuntimeError) as exc:
        raise Stop('FILE_PATH') from exc


def browse():
    names=[]
    for item in DATA.rglob('*'):
        if item.suffix.lower() not in EXT:
            continue
        name=item.relative_to(DATA).as_posix()
        try:
            if path(name).relative_to(DATA.resolve()).as_posix()==name:
                names.append(name)
        except Stop:
            continue
    return sorted(names)


def connect(p, writing=False):
    db = sqlite3.connect(p.as_uri()+('?mode=rw' if writing else '?mode=ro'),
                         uri=True,timeout=5,isolation_level=None)
    db.execute('PRAGMA trusted_schema=OFF')
    db.execute('PRAGMA foreign_keys=ON')
    db.create_collation('LAB_AI_CI',local.compare_text)
    return db


def probe(name):
    try:
        with closing(connect(path(name))) as db:
            count=db.execute("SELECT count(*) FROM sqlite_schema WHERE type='table' "
                             "AND name NOT LIKE 'sqlite_%'").fetchone()[0]
            return dict(version=sqlite3.sqlite_version,db=name,tables=count)
    except sqlite3.Error as exc:
        raise Stop('FILE_FORMAT') from exc


def locations(cfg):
    a,b = (path(cfg[side]['db']) for side in ('src','dst'))
    require(not a.samefile(b),'DUPLICATE_DB')
    return a,b


def contract(a,b):
    for db,names in [(a,{'journal','retention','history',*TABLES}), (b,{'hs_state',*TABLES})]:
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        require(names <= tables,'FILE_SCHEMA')
    require(not b.execute("SELECT 1 FROM sqlite_schema WHERE type='trigger'").fetchone(),'TARGET_TRIGGER')
    require(a.execute("SELECT COUNT(*) FROM retention WHERE slot=1").fetchone()[0]==1,'FILE_SCHEMA')
    position, plan=read_state(b.cursor())
    require(plan==local.fingerprint(a,b),'CONTRACT')
    return check_mark(position), plan


def inspect(cfg):
    src,dst=locations(cfg)
    with closing(connect(src)) as a, closing(connect(dst)) as b:
        position, plan=contract(a,b)
        counts={t:[db.execute('SELECT count(*) FROM '+t).fetchone()[0] for db in (a,b)] for t in TABLES}
        return dict(position=position,plan=plan,counts=counts,src=sqlite3.sqlite_version,
                    dst=sqlite3.sqlite_version)


def cycle(cfg,approved,action,stop,progress):
    require(action in ('compare','once','follow'),'NO_ROUTE')
    src,dst=locations(cfg)
    with closing(connect(src)) as a, closing(connect(dst,action!='compare')) as b:
        pos,plan=contract(a,b)
        require(plan==approved,'REPLAN')
        progress(position=pos,phase='compare' if action=='compare' else 'scan')
        if action=='compare':
            a.execute('BEGIN')
            b.execute('BEGIN')
            result={t:local.reconcile(
                (local.canonical(t,r) for r in a.execute(f'SELECT * FROM {t} ORDER BY id')),
                (local.normalized(r) for r in b.execute(f'SELECT * FROM {t} ORDER BY id')))
                for t in TABLES}
            return progress(parity=result)
        high=a.execute('SELECT coalesce(max(id),0) FROM history').fetchone()[0]
        require(int(pos,16)<=high,'SOURCE_REWIND')
        while int(pos,16)<high and not stop.is_set():
            progress(phase='applying')
            window=local.read_window(a,b,cfg['cap'])
            require(window.contract==approved and window.end>pos,'REPLAN')
            changes=apply(b,window)
            pos=window.end
            progress(position=pos,events=changes.get('events',0),
                     commits=changes.get('commits',0),batches=1)
        progress(cycles=1,phase='waiting')
