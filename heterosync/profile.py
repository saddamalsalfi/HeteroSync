"""Bind the restricted transport profile to the v0.4 numeric catalog and MICA."""
from contextlib import closing
from .paths import CATALOG
import sqlite3
from heterosync import mica
from heterosync.catalog import domains
from .engine import require

def numeric_contract():
    uri=CATALOG.as_uri()+'?mode=ro'
    with closing(sqlite3.connect(uri,uri=True)) as db:
        ranges=domains(db)
    for engine in ('SQL Server','MySQL'):
        require(ranges.get((engine,'bigint',0))==(-2**63,2**63-1),'CATALOG_RANGE')
    for field,details,target in [
        ('bigint',{},{}),('decimal',{'precision':19,'scale':4},{'numeric_precision':19,'numeric_scale':4})
    ]:
        flags=mica.compare(dict(data_type=field,is_nullable=0,**details),
                           dict(data_type=field,column_type=field,is_nullable='NO',**target),ranges)
        require(not flags,'CATALOG_INCOMPATIBLE')
    return (mica.RULES,sorted(ranges.items()))
