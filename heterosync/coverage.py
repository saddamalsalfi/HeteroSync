"""Report remaining policy coverage without declaring unknown types compatible."""

from heterosync.catalog import domains
from .paths import CATALOG
from heterosync.metadata import version
from contextlib import closing
from pathlib import Path
import sqlite3, csv, sys


def inventory(db):
    r = domains(db)
    for engine, label in [("SQL Server", "2022"), ("MySQL", "8.4")]:
        vid = version(db, engine, label)
        for tid, name in db.execute(
            "SELECT id,name FROM data_types WHERE version_id=? ORDER BY name", (vid,)
        ):
            t = name.lower().split()[0]
            if any((engine, t, u) in r for u in (0, 1)):
                group = "integer"
            elif t in ("decimal", "numeric", "money", "smallmoney"):
                group = "exact numeric"
            elif t in (
                "char",
                "nchar",
                "varchar",
                "nvarchar",
                "text",
                "ntext",
                "longtext",
                "mediumtext",
                "tinytext",
            ):
                group = "text review"
            elif t in (
                "datetime",
                "datetime2",
                "datetimeoffset",
                "time",
                "date",
                "smalldatetime",
            ) or (engine == "MySQL" and t == "timestamp"):
                group = "temporal review"
            elif t in ("binary", "varbinary", "rowversion"):
                group = "binary"
            else:
                group = "manual"
            yield engine, label, name, group


if __name__ == "__main__":
    path = Path(sys.argv[1] if len(sys.argv) > 1 else CATALOG)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        w = csv.writer(sys.stdout)
        w.writerow(["engine", "version", "type", "analysis_family"])
        w.writerows(inventory(db))
