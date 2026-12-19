"""Offline integration example. Runs in a fresh directory."""

from pathlib import Path
import shutil, sqlite3, sys, json, subprocess, tempfile
from contextlib import closing

root = Path(__file__).resolve().parents[1]
folder = Path(tempfile.mkdtemp(prefix="demo-", dir=".")).resolve()
catalog = folder / "catalog.sqlite"
shutil.copyfile(root / "heterosync/reference/catalog.sqlite", catalog)
src = folder / "university.sqlite"


def cli(*args):
    subprocess.run(
        [sys.executable, "-m", "heterosync.metadata", "--catalog", str(catalog), *args],
        cwd=root, check=True,
    )


with closing(sqlite3.connect(src)) as db:
    db.executescript("""
    CREATE TABLE majors(id INTEGER PRIMARY KEY,name TEXT UNIQUE);
    CREATE TABLE students(id INTEGER PRIMARY KEY, major_id INTEGER REFERENCES majors(id),
    "اسم الطالب" TEXT NOT NULL, grade DECIMAL(5,2) CHECK(grade BETWEEN 0 AND 100),
    passed INTEGER GENERATED ALWAYS AS (grade >= 50) STORED);
    CREATE INDEX ix_major ON students(major_id);
    CREATE VIEW graduates AS SELECT id FROM students WHERE passed=1;
    CREATE TRIGGER valid_grade BEFORE INSERT ON students WHEN NEW.grade<0
    BEGIN SELECT RAISE(ABORT,'invalid grade'); END;
    """)
cli("scan", "sqlite", "campus", "--file", str(src))
cli("report", "1", str(folder / "baseline.json"))
cli("approve", "1", "--reviewer", "offline-demo")
with closing(sqlite3.connect(src)) as db:
    db.execute("ALTER TABLE students ADD COLUMN email TEXT")
cli("scan", "sqlite", "campus", "--file", str(src))
cli("report", "2", str(folder / "change.json"))
diff = json.loads((folder / "change.json").read_text("utf8"))["changes_from_approved"]
assert diff["columns"]["added"][0]["column_name"] == "email"
print("Added email. Reports:", folder)
