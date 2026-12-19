"""Non-destructive catalog upgrade and version-specific numeric domains."""

import sqlite3, json
from pathlib import Path
from contextlib import closing
from heterosync.metadata import version, source, record, digest

DDL = """
CREATE TABLE numeric_domains(
 type_id INTEGER REFERENCES data_types, unsigned INTEGER CHECK(unsigned IN(0,1)),
 lo TEXT NOT NULL, hi TEXT NOT NULL, source_id INTEGER REFERENCES source_registry,
 PRIMARY KEY(type_id,unsigned));
CREATE TABLE compatibility_plans(
 id INTEGER PRIMARY KEY, source_run INTEGER NOT NULL REFERENCES discovery_runs,
 target_run INTEGER NOT NULL REFERENCES discovery_runs, schema_name TEXT NOT NULL,
 parent INTEGER REFERENCES compatibility_plans, created TEXT NOT NULL,
 fingerprint TEXT NOT NULL, decision TEXT NOT NULL, report TEXT NOT NULL, checksum TEXT NOT NULL);
CREATE INDEX plan_history ON compatibility_plans(source_run,target_run,schema_name);
CREATE TABLE plan_checks(
 plan_id INTEGER REFERENCES compatibility_plans, field_key TEXT NOT NULL,
 decision TEXT NOT NULL, reason_json TEXT NOT NULL, PRIMARY KEY(plan_id,field_key));
CREATE TABLE resume_guards(
 id INTEGER PRIMARY KEY, plan_id INTEGER REFERENCES compatibility_plans,
 stream TEXT NOT NULL, commit_lsn TEXT NOT NULL, fingerprint TEXT NOT NULL,
 created TEXT NOT NULL, UNIQUE(stream,commit_lsn));
"""
MS = "https://learn.microsoft.com/en-us/sql/t-sql/data-types/int-bigint-smallint-and-tinyint-transact-sql?view=sql-server-ver16"
MY = "https://dev.mysql.com/doc/refman/8.4/en/integer-types.html"


def upgrade(base, target):
    base, target = Path(base), Path(target)
    with target.open("xb"):
        pass
    try:
        with closing(
            sqlite3.connect(base.resolve().as_uri() + "?mode=ro", uri=True)
        ) as src, closing(sqlite3.connect(target)) as db:
            if src.execute(
                "SELECT version FROM catalog_revisions ORDER BY id DESC LIMIT 1"
            ).fetchone() != ("0.3",):
                raise ValueError("Expected catalog 0.3")
            src.backup(db)
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(DDL)
            for name, label, url in [("SQL Server", "2022", MS), ("MySQL", "8.4", MY)]:
                vid = version(db, name, label)
                entries = []
                for typ, bits in [
                    ("tinyint", 8),
                    ("smallint", 16),
                    ("mediumint", 24),
                    ("int", 32),
                    ("bigint", 64),
                ]:
                    if name == "SQL Server" and bits == 24:
                        continue
                    tid = db.execute(
                        "SELECT id FROM data_types WHERE version_id=? AND lower(name)=?",
                        (vid, typ),
                    ).fetchone()[0]
                    for unsigned in ([0, 1] if name == "MySQL" else [int(bits == 8)]):
                        end = 2 ** (bits - 1 + unsigned)
                        entries.append(
                            (tid, unsigned, str(0 if unsigned else -end), str(end - 1))
                        )
                sid = source(
                    db,
                    "documentation",
                    url,
                    "2026-12-18",
                    "documented",
                    digest(entries),
                )
                db.executemany(
                    "INSERT INTO numeric_domains VALUES(?,?,?,?,?)",
                    [(*e, sid) for e in entries],
                )
            db.execute(
                "INSERT INTO catalog_revisions VALUES(NULL,'0.4','2026-12-18','MICA: structural analysis, versioned plans and resume guards')"
            )
            if db.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("Broken foreign key")
            db.commit()
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def domains(db):
    return {
        (name, typ, u): (int(lo), int(hi)) for name, typ, u, lo, hi in db.execute("""
        SELECT e.name,lower(t.name),d.unsigned,d.lo,d.hi FROM numeric_domains d
        JOIN data_types t ON d.type_id=t.id JOIN database_versions v ON v.id=t.version_id
        JOIN database_engines e ON e.id=v.engine_id""")
    }
