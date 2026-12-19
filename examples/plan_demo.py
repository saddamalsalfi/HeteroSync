"""Create two synthetic approved snapshot pairs in an isolated catalog."""

import sys, tempfile, shutil, sqlite3, subprocess
from pathlib import Path
from contextlib import closing

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from heterosync.benchmark import imported
from heterosync.benchmark import scenarios

folder = Path(tempfile.mkdtemp(prefix="mica-", dir=".")).resolve()
catalog = folder / "fixture.sqlite"
shutil.copyfile(root / "heterosync/reference/catalog.sqlite", catalog)


def cli(*args):
    subprocess.run(
        [
            sys.executable,
            "-m", "heterosync.plan",
            "--catalog",
            str(catalog),
            *map(str, args),
        ],
        cwd=root, check=True,
    )


_, before, after = list(scenarios())[4]
with closing(sqlite3.connect(catalog)) as db, db:
    db.execute("PRAGMA foreign_keys=ON")
    ids = imported(db, before)
    second = imported(db, after)
cli("analyze", *ids)
cli("analyze", *second, "--parent", 1)
cli("export", 2, folder / "changed.json")
print(folder)
