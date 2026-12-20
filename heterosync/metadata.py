"""Discover, review and export schema metadata in a private catalog."""

import argparse, datetime, hashlib, sqlite3, json, sys, os
from pathlib import Path
from .paths import WORK_CATALOG, ensure_writable
from collections import Counter
from contextlib import closing
from heterosync.discovery import ROOT, ENGINES, pack, connect, remote, local


class CatalogError(ValueError):
    pass


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def digest(obj):
    return hashlib.sha256(pack(obj).encode()).hexdigest()


def version(db, name, label):
    ids = db.execute(
        "SELECT v.id FROM database_versions v JOIN database_engines e ON v.engine_id=e.id WHERE e.name=? AND v.version_label=?",
        (name, label),
    ).fetchall()
    if len(ids) != 1:
        raise CatalogError("Version not uniquely identified")
    return ids[0][0]


def source(db, kind, url, when, confidence, sha):
    db.execute(
        "INSERT OR IGNORE INTO source_registry VALUES(NULL,?,?,?,?,?)",
        (kind, url, when, confidence, sha),
    )
    return db.execute(
        "SELECT id FROM source_registry WHERE kind=? AND locator=? AND digest=?",
        (kind, url, sha),
    ).fetchone()[0]


def record(db, table, rid, field, value, sid):
    db.execute(
        "INSERT OR IGNORE INTO evidence VALUES(NULL,?,?,?,?,?)",
        (table, rid, field, pack(value), sid),
    )


def enrich(db):
    docs = json.loads((ROOT / "reference/words.json").read_text("utf8"))
    for doc in docs:
        vid = version(db, doc["engine"], doc["version"])
        sid = source(
            db, "documentation", doc["url"], "2026-12-18", "documented", digest(doc)
        )
        for word in doc["values"]:
            db.execute(
                "INSERT OR IGNORE INTO keyword_inventory VALUES(NULL,?,?,?,?)",
                (vid, word, doc["kind"], sid),
            )
            if doc["kind"] == "reserved":
                db.execute(
                    "INSERT OR IGNORE INTO reserved_keywords VALUES(NULL,?,?)",
                    (vid, word),
                )
                rid = db.execute(
                    "SELECT id FROM reserved_keywords WHERE version_id=? AND keyword=?",
                    (vid, word),
                ).fetchone()[0]
                record(db, "reserved_keywords", rid, "keyword", word, sid)

    for doc in json.loads((ROOT / "reference/encodings.json").read_text("utf8")):
        vid = version(db, doc["engine"], doc["version"])
        sid = source(
            db, "documentation", doc["url"], "2026-12-18", "documented", digest(doc)
        )
        for item in doc["entries"]:
            eid, size = db.execute(
                "SELECT id,max_bytes FROM character_encodings WHERE version_id=? AND name=?",
                (vid, item["name"]),
            ).fetchone()
            if size != item["max_bytes"]:
                raise CatalogError("Encoding size conflict")
            db.execute(
                "INSERT OR IGNORE INTO encoding_profiles VALUES(?,?,?,?,?,?,?)",
                (
                    vid,
                    eid,
                    item.get("server"),
                    item.get("icu"),
                    item.get("default_collation"),
                    size,
                    sid,
                ),
            )
            for key in ("name", "max_bytes"):
                record(db, "character_encodings", eid, key, item[key], sid)
            if item.get("default_collation"):
                cid = db.execute(
                    "SELECT id FROM collations WHERE encoding_id=? AND name=?",
                    (eid, item["default_collation"]),
                ).fetchone()[0]
                record(db, "collations", cid, "name", item["default_collation"], sid)


def migrate(base, target):
    base = Path(base)
    target = Path(target)
    if not base.is_file():
        raise CatalogError("Missing v0.2")
    with target.open("xb"):
        pass
    try:
        with closing(
            sqlite3.connect(base.resolve().as_uri() + "?mode=ro", uri=True)
        ) as src, closing(sqlite3.connect(target)) as db:
            if src.execute(
                "SELECT version FROM catalog_revisions ORDER BY id DESC LIMIT 1"
            ).fetchone() != ("0.2",):
                raise CatalogError("Expected v0.2")
            src.backup(db)
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript((ROOT / "sql/catalog.sql").read_text("utf8"))
            with db:
                sid = source(
                    db,
                    "import",
                    "HeteroSync-v0.2.sqlite",
                    "2026-12-18",
                    "legacy-unverified",
                    hashlib.sha256(base.read_bytes()).hexdigest(),
                )
                for (table,) in src.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ):
                    cur = db.execute('SELECT * FROM "' + table.replace('"', '""') + '"')
                    fields = [x[0] for x in cur.description]
                    for row in cur:
                        record(db, table, row[0], "*", dict(zip(fields, row)), sid)
                enrich(db)
                db.execute(
                    "INSERT INTO catalog_revisions VALUES(NULL,'0.3','2026-12-18','Metadata discovery, provenance, review and keyword reference')"
                )
                if db.execute("PRAGMA foreign_key_check").fetchall():
                    raise CatalogError("Broken reference")
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def save(db, engine, alias, parts, errors, *, fixture=False):
    if not alias.strip():
        raise CatalogError("Missing alias")
    vid = version(db, *ENGINES[engine])
    h = parts["server"][0]
    name = h["db_name"]
    when = now()
    prior = db.execute(
        "SELECT id,version_id,db_name FROM discovery_runs WHERE alias=? ORDER BY id DESC LIMIT 1",
        (alias,),
    ).fetchone()
    if prior and prior[1:] != (vid, name):
        raise CatalogError("Use a new alias for another database")
    last = db.execute(
        "SELECT max(id) FROM discovery_runs WHERE alias=? AND status='approved'",
        (alias,),
    ).fetchone()[0]
    sid = source(
        db,
        "fixture" if fixture else "live-catalog",
        engine + ":" + alias,
        when,
        "synthetic" if fixture else ("observed-partial" if errors else "observed"),
        digest([when, parts, errors]),
    )
    rid = db.execute(
        "INSERT INTO discovery_runs VALUES(NULL,?,?,?,?,?,?,?,?,?)",
        (
            alias,
            vid,
            name,
            h["build"],
            when,
            sid,
            "partial" if errors else "pending",
            pack(errors),
            last,
        ),
    ).lastrowid
    for section, items in parts.items():
        db.execute(
            "INSERT INTO discovery_sections VALUES(?,?,?)", (rid, section, len(items))
        )
        db.executemany(
            "INSERT INTO observations VALUES(?,?,?,?)",
            ((rid, section, i, x) for i, x in enumerate(sorted(map(pack, items)))),
        )
    return rid


def snapshot(db, rid):
    if rid is None:
        return {}
    data = {
        k: []
        for k, in db.execute(
            "SELECT section FROM discovery_sections WHERE run_id=?", (rid,)
        )
    }
    for k, v in db.execute(
        "SELECT section,payload FROM observations WHERE run_id=? ORDER BY section,ordinal",
        (rid,),
    ):
        data[k].append(json.loads(v))
    return data


def report(db, rid):
    cur = db.execute("SELECT * FROM discovery_runs WHERE id=?", (rid,))
    row = cur.fetchone()
    if not row:
        raise CatalogError("Missing run")
    meta = dict(zip([x[0] for x in cur.description], row))
    meta["errors"] = json.loads(meta["errors"])
    parts = snapshot(db, rid)
    old = snapshot(db, meta["previous_id"])
    vid = meta["version_id"]
    deltas = {}
    if old:
        for key in sorted(set(parts) | set(old)):
            if key not in parts or key not in old:
                deltas[key] = {"unavailable": True}
                continue
            a, b = [Counter(map(pack, x[key])) for x in (parts, old)]
            if a != b:
                deltas[key] = {
                    "added": list(map(json.loads, (a - b).elements())),
                    "removed": list(map(json.loads, (b - a).elements())),
                }
    unknown = {}
    from .knowledge import provider
    vocabulary, reference = provider.inventory(vid)
    for key, attr, stmt in [
        (
            "types",
            "type_name",
            "SELECT name FROM data_types WHERE version_id=? UNION SELECT a.alias FROM data_type_aliases a JOIN data_types t ON a.type_id=t.id WHERE t.version_id=?",
        ),
        (
            "encodings",
            "encoding_name",
            "SELECT name FROM character_encodings WHERE version_id=?",
        ),
        (
            "collations",
            "collation_name",
            "SELECT c.name FROM collations c JOIN character_encodings e ON c.encoding_id=e.id WHERE e.version_id=?",
        ),
        (
            "keywords",
            "keyword",
            "SELECT keyword FROM reserved_keywords WHERE version_id=?",
        ),
    ]:
        if key not in parts:
            continue
        known = vocabulary.get(key) or {r[0].casefold() for r in db.execute(stmt, (vid,) * stmt.count("?"))}
        unknown[key] = sorted(
            {
                r[attr]
                for r in parts[key]
                if r.get(attr)
                and (str(r[attr]).casefold() not in known or r.get("is_user_defined"))
            }
        )
    return dict(
        run=meta,
        reference=reference,
        counts={k: len(v) for k, v in parts.items()},
        review_candidates=unknown,
        changes_from_approved=deltas,
        metadata=parts,
    )


def review(db, rid, person, approve):
    if not person.strip():
        raise CatalogError("Missing reviewer")
    r = db.execute(
        "SELECT alias,version_id,db_name,build,status,previous_id FROM discovery_runs WHERE id=?",
        (rid,),
    ).fetchone()
    if not r or r[4] not in ("partial", "pending"):
        raise CatalogError("Invalid or closed run")
    alias, vid, name, build, status, previous = r
    if approve:
        if status == "partial":
            raise CatalogError("Cannot approve partial capture")
        latest = db.execute(
            "SELECT max(id) FROM discovery_runs WHERE alias=? AND status='approved'",
            (alias,),
        ).fetchone()[0]
        if latest != previous or (latest and latest >= rid):
            raise CatalogError("Stale baseline. Rescan.")
        existing = db.execute(
            "SELECT version_id,db_name FROM database_instances WHERE alias=?", (alias,)
        ).fetchone()
        if existing and existing != (vid, name):
            raise CatalogError("Alias collision")
        s = snapshot(db, rid)
        header = s["server"][0]
        d = s["databases"][0]
        db.execute(
            """INSERT INTO database_instances(version_id,alias,db_name,build,compatibility,default_collation,timezone)
        VALUES(?,?,?,?,?,?,?) ON CONFLICT(alias) DO UPDATE SET build=excluded.build,compatibility=excluded.compatibility,
        default_collation=excluded.default_collation,timezone=excluded.timezone""",
            (
                vid,
                alias,
                name,
                build,
                d.get("compatibility_level"),
                d.get("collation_name", d.get("default_collation_name")),
                header.get("zone_name", header.get("time_zone")),
            ),
        )
    result = "approved" if approve else "rejected"
    db.execute("INSERT INTO review_log VALUES(?,?,?,?)", (rid, person, result, now()))
    db.execute("UPDATE discovery_runs SET status=? WHERE id=?", (result, rid))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=WORK_CATALOG)
    commands = parser.add_subparsers(dest="op", required=True)
    commands.add_parser("upgrade").add_argument("base")
    commands.add_parser("status")
    p = commands.add_parser("scan")
    p.add_argument("engine", choices=ENGINES)
    p.add_argument("alias")
    p.add_argument("--file", type=Path)
    p = commands.add_parser("report")
    p.add_argument("run", type=int)
    p.add_argument("output", type=Path)
    for cmd in ("approve", "reject"):
        p = commands.add_parser(cmd)
        p.add_argument("run", type=int)
        p.add_argument("--reviewer", required=True)
    a = parser.parse_args()
    cat = a.catalog
    if a.op != "status":
        ensure_writable(cat)
    elif not cat.exists() and cat == WORK_CATALOG:
        from .paths import CATALOG
        cat = CATALOG
    if a.op == "upgrade":
        from heterosync.catalog import upgrade

        return upgrade(a.base, cat)
    with closing(sqlite3.connect(cat.resolve().as_uri() + ("?mode=ro" if a.op == "status" else "?mode=rw"), uri=True)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        if not db.execute(
            "SELECT 1 FROM catalog_revisions WHERE version='0.3'"
        ).fetchone():
            raise CatalogError("Expected v0.3")
        if a.op == "scan":
            if a.engine == "sqlite":
                if not a.file or cat.samefile(a.file):
                    raise CatalogError("Use a separate source")
                parts, errors = local(a.file)
            else:
                with closing(connect(a.engine)) as conn:
                    parts, errors = remote(a.engine, conn)
            with db:
                db.execute("BEGIN IMMEDIATE")
                rid = save(db, a.engine, a.alias, parts, errors)
            info = report(db, rid)
            print(
                pack(
                    dict(
                        run=rid,
                        status=info["run"]["status"],
                        counts=info["counts"],
                        errors=errors,
                    )
                )
            )
            if errors:
                return 2
        elif a.op == "report":
            data = report(db, a.run)
            with a.output.open("x", encoding="utf8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        elif a.op == "status":
            print(
                db.execute(
                    "SELECT * FROM catalog_revisions ORDER BY id DESC LIMIT 1"
                ).fetchone()
            )
            for row in db.execute(
                "SELECT id,alias,status,captured FROM discovery_runs ORDER BY id DESC LIMIT 30"
            ):
                print(row)
        else:
            with db:
                db.execute("BEGIN IMMEDIATE")
                review(db, a.run, a.reviewer, a.op == "approve")
            print("OK")


if __name__ == "__main__":
    if hasattr(os, "umask"):
        os.umask(0o077)
    try:
        sys.exit(main())
    except Exception as exc:
        msg = (
            str(exc)
            if type(exc)
            in (FileExistsError, FileNotFoundError, ModuleNotFoundError, KeyError)
            or isinstance(exc, CatalogError)
            else "Check driver, permissions, version, catalog, file and review state."
        )
        sys.exit(type(exc).__name__ + ": " + msg)
