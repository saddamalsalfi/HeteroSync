"""Read-only catalog discovery. No application rows are requested."""

from pathlib import Path
import sqlite3, re, os, json
from contextlib import closing

from .paths import PACKAGE as ROOT
ENGINES = {
    "sqlserver": ("SQL Server", "2022"),
    "mysql": ("MySQL", "8.4"),
    "sqlite": ("SQLite", "3"),
}


def pack(x):
    return json.dumps(
        x, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":")
    )


def statements(engine):
    chunks = re.split(
        r"^-- @(\w+)\s*$",
        (ROOT / "sql" / "discovery" / f"{engine}.sql").read_text("utf8"),
        flags=re.M,
    )
    assert not chunks[0].strip()
    result = dict(zip(chunks[1::2], (x.strip() for x in chunks[2::2])))
    if len(result) != len(chunks) // 2 or any(
        not x.startswith("SELECT ") or ";" in x for x in result.values()
    ):
        raise ValueError("Invalid query bundle")
    return result


def fetch(conn, statement, args=()):
    with closing(conn.cursor()) as cur:
        if args:
            cur.execute(statement, args)
        else:
            cur.execute(statement)
        cols = [i[0].lower() for i in cur.description]
        return [dict(zip(cols, r)) for r in cur]


def connect(engine):
    host, user, pwd, database = [
        os.environ["HS_" + key] for key in ("HOST", "USER", "PASSWORD", "DATABASE")
    ]
    if not database or not re.fullmatch(r"[a-zA-Z0-9_.:-]+", host):
        raise ValueError("Invalid host or database")
    port = int(os.getenv("HS_PORT", "3306" if engine == "mysql" else "1433"))
    if engine == "mysql":
        import pymysql

        return pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=pwd,
            database=database,
            charset="utf8mb4",
            ssl_ca=os.environ["HS_CA"],
            ssl_verify_cert=True,
            ssl_verify_identity=True,
            connect_timeout=10,
            read_timeout=90,
            autocommit=True,
        )
    import pyodbc

    def escape(value):
        return "{" + value.replace("}", "}}") + "}"

    dsn = (
        "DRIVER={ODBC Driver 18 for SQL Server};Encrypt=yes;TrustServerCertificate=no;"
        f"SERVER=tcp:{host},{port};DATABASE={escape(database)};UID={escape(user)};PWD={escape(pwd)};"
    )
    conn = pyodbc.connect(dsn, timeout=12, autocommit=True)
    conn.timeout = 90
    return conn


def remote(engine, conn):
    sections = {}
    errors = {}
    for name, statement in statements(engine).items():
        try:
            sections[name] = fetch(conn, statement)
        except Exception as exc:
            if name == "server":
                raise
            errors[name] = type(exc).__name__
            continue
        if name == "server":
            h = sections[name][0]
            build = str(h["build"])
            if not h["db_name"] or not build.startswith(
                {"sqlserver": "16.", "mysql": "8.4."}[engine]
            ):
                raise ValueError("Outside configured version family")
            if engine == "sqlserver" and h.get("view_definition") != 1:
                errors["visibility"] = "VIEW DEFINITION not confirmed"
            if engine == "mysql" and (
                "mariadb" in build.lower()
                or "mysql" not in (str(h.get("edition")) + build).lower()
            ):
                errors["vendor"] = "MySQL distribution unconfirmed"
    if not sections.get("databases"):
        errors["databases"] = "No visible database"
    return sections, errors


def local(path):
    with closing(
        sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    ) as c:
        c.execute("PRAGMA query_only=ON")
        c.execute("PRAGMA trusted_schema=OFF")
        c.execute("BEGIN")
        s = {
            "server": [dict(build=sqlite3.sqlite_version, db_name=Path(path).name)],
            "encodings": [
                dict(encoding_name=c.execute("PRAGMA encoding").fetchone()[0])
            ],
            "collations": fetch(
                c, "SELECT name AS collation_name FROM pragma_collation_list"
            ),
            "databases": [
                {
                    "schema_name": "main",
                    "user_version": c.execute("PRAGMA user_version").fetchone()[0],
                }
            ],
        }
        for key in [
            "tables",
            "views",
            "triggers",
            "indexes",
            "foreign_keys",
            "columns",
            "keys",
            "index_columns",
        ]:
            s[key] = []
        for row in fetch(
            c,
            "SELECT name,type,tbl_name,sql FROM sqlite_schema WHERE substr(name,1,7)<>'sqlite_' ORDER BY name",
        ):
            name = row["name"]
            kind = row["type"]
            if kind in ("table", "view", "trigger"):
                s[kind + "s"].append(row)
            if kind not in ("table", "view"):
                continue
            for col in fetch(c, "SELECT * FROM pragma_table_xinfo(?)", (name,)):
                col.update(
                    table_name=name, column_name=col["name"], data_type=col["type"]
                )
                s["columns"].append(col)
                if col["pk"]:
                    s["keys"].append(
                        dict(
                            table_name=name, column_name=col["name"], ordinal=col["pk"]
                        )
                    )
            if kind != "table":
                continue
            for fk in fetch(c, "SELECT * FROM pragma_foreign_key_list(?)", (name,)):
                s["foreign_keys"].append(dict(fk, table_name=name))
            for idx in fetch(c, "SELECT * FROM pragma_index_list(?)", (name,)):
                idx["sql"] = c.execute(
                    "SELECT sql FROM sqlite_schema WHERE type='index' AND name=?",
                    (idx["name"],),
                ).fetchone()[0]
                s["indexes"].append(dict(idx, table_name=name))
                for ic in fetch(
                    c, "SELECT * FROM pragma_index_xinfo(?)", (idx["name"],)
                ):
                    s["index_columns"].append(dict(ic, index_name=idx["name"]))
        s["types"] = [
            dict(type_name=x)
            for x in sorted({r["data_type"] for r in s["columns"] if r["data_type"]})
        ]
        return s, {}
