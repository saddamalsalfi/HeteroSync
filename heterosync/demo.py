"""Replay changes in a new directory and leave both SQLite databases available for inspection."""
from pathlib import Path
import argparse
import json
from .local import setup,writer,drain,verify
from .lab import parent,child,add

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    args=parser.parse_args()
    args.folder.mkdir(parents=True,exist_ok=False)
    src,dst=setup(args.folder)
    with writer(src) as db:
        add(db,parent(1,'صنعاء'),child(2,1))
    initial=drain(src,dst)
    with writer(src) as db:
        add(db,parent(3,'عدن'))
        db.execute("UPDATE hs_child SET parent_id=3,amount='1.9900',label='باحث' WHERE id=2")
        db.execute('DELETE FROM hs_parent WHERE id=1')
    changes=drain(src,dst)
    result=verify(src,dst)
    print(json.dumps(dict(initial=initial,changes=changes,parity=result),indent=2))
    return int(any(r[k] for r in result.values() for k in ('missing','extra','different')))

if __name__=='__main__':
    raise SystemExit(main())
