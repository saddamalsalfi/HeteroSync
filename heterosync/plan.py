"""Versioned advisory planning CLI. No server writes or CDC execution."""

import argparse, json, re, sqlite3
from contextlib import closing
from pathlib import Path
from .paths import WORK_CATALOG, ensure_writable
from heterosync.catalog import domains
from heterosync.metadata import snapshot, version, now, digest, pack
from heterosync.mica import analyze, RULES
from .knowledge import provider


def load(db, pid):
    row = db.execute(
        "SELECT report,checksum FROM compatibility_plans WHERE id=?", (pid,)
    ).fetchone()
    if not row:
        raise ValueError("No plan")
    data = json.loads(row[0])
    if digest(data) != row[1]:
        raise ValueError("Corrupt plan")
    return data


def plan(db, s, t, schema="dbo", parent=None):
    parts = []
    scope = []
    for rid, engine, v in [(s, "SQL Server", "2022"), (t, "MySQL", "8.4")]:
        info = db.execute(
            """SELECT alias,db_name,version_id,status FROM discovery_runs WHERE id=?""",
            (rid,),
        ).fetchone()
        if not info or info[2] != version(db, engine, v) or info[3] != "approved":
            raise ValueError("Need approved SQL Server 2022 and MySQL 8.4 runs")
        scope.append(info[:2])
        parts.append(snapshot(db, rid))
    prior = load(db, parent) if parent else None
    if prior and (
        prior["scope"] != json.loads(pack(scope)) or prior["schema"] != schema
    ):
        raise ValueError("Baseline belongs to another scope")
    ranges, state, rules = provider.planning(domains(db))
    knowledge = (state, rules) if state["state"] == "ready" else None
    result = analyze(parts, ranges, prior, schema, scope, "B3", knowledge=knowledge)
    result["reference"] = state
    result.update(
        scope=scope, schema=schema, source_run=s, target_run=t, rule_version=RULES
    )
    pid = db.execute(
        "INSERT INTO compatibility_plans VALUES(NULL,?,?,?,?,?,?,?,?,?)",
        (
            s,
            t,
            schema,
            parent,
            now(),
            result["fingerprint"],
            result["decision"],
            pack(result),
            digest(result),
        ),
    ).lastrowid
    db.executemany(
        "INSERT INTO plan_checks VALUES(?,?,?,?)",
        [(pid, k, v["decision"], pack(v)) for k, v in result["checks"].items()],
    )
    return pid, result


def lsn(x):
    if not re.fullmatch("[0-9a-fA-F]{20}", x):
        raise ValueError("Expected 10-byte LSN as 20 hex digits")
    return x.lower()


def guard(saved, current, minimum, next_lsn, event_plan):
    if lsn(next_lsn) < lsn(minimum):
        return "REINITIALIZE"
    if current["decision"] != "PASS":
        return "HOLD"
    if saved != current["fingerprint"] or saved != event_plan:
        return "REPLAN"
    return "MATCH_ONLY"


def latest(db, p):
    for rid, (alias, _) in zip([p["source_run"], p["target_run"]], p["scope"]):
        if (
            db.execute(
                "SELECT max(id) FROM discovery_runs WHERE alias=? AND status!='rejected'",
                (alias,),
            ).fetchone()[0]
            != rid
        ):
            raise ValueError("New capture exists; replan")
    if p["rule_version"] != RULES:
        raise ValueError("Rules changed")
    ranges = domains(db)
    knowledge = None
    if p.get("reference", {}).get("state") == "ready":
        ranges, state, rules = provider.planning(ranges)
        if state != p["reference"]:
            raise ValueError("UDMSR reference changed or unavailable; restore the snapshot or replan")
        knowledge = state, rules
    rebuilt = analyze(
        [snapshot(db, p["source_run"]), snapshot(db, p["target_run"])],
        ranges,
        schema=p["schema"],
        scope=p["scope"],
        knowledge=knowledge,
    )
    if rebuilt["fingerprint"] != p["fingerprint"]:
        raise ValueError("Baseline changed")


def mark(db, pid, stream, commit):
    p = load(db, pid)
    latest(db, p)
    commit = lsn(commit)
    if p["decision"] != "PASS":
        raise ValueError("Hold: plan requires review or is blocked")
    last = db.execute(
        "SELECT max(commit_lsn) FROM resume_guards WHERE stream=?", (stream,)
    ).fetchone()[0]
    if not stream.strip() or last and commit <= last:
        raise ValueError("Invalid stream or stale LSN")
    return db.execute(
        "INSERT INTO resume_guards VALUES(NULL,?,?,?,?,?)",
        (pid, stream, commit, p["fingerprint"], now()),
    ).lastrowid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=WORK_CATALOG)
    commands = parser.add_subparsers(dest="op", required=True)
    a = commands.add_parser("analyze")
    a.add_argument("source", type=int)
    a.add_argument("target", type=int)
    a.add_argument("--schema", default="dbo")
    a.add_argument("--parent", type=int)
    a = commands.add_parser("export")
    a.add_argument("plan", type=int)
    a.add_argument("file", type=Path)
    a = commands.add_parser("mark")
    a.add_argument("plan", type=int)
    a.add_argument("stream")
    a.add_argument("commit")
    a = commands.add_parser("check")
    a.add_argument("plan", type=int)
    a.add_argument("stream")
    for name in ["minimum", "next_lsn", "event_plan"]:
        a.add_argument(name)
    a = parser.parse_args()
    ensure_writable(a.catalog)
    with closing(
        sqlite3.connect(a.catalog.resolve().as_uri() + "?mode=rw", uri=True)
    ) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        if a.op == "analyze":
            pid, p = plan(db, a.source, a.target, a.schema, a.parent)
            print(
                pack(
                    dict(
                        id=pid,
                        **{
                            k: p[k]
                            for k in [
                                "decision",
                                "total",
                                "evaluated",
                                "fingerprint",
                                "global_flags",
                            ]
                        }
                    )
                )
            )
        elif a.op == "export":
            p = load(db, a.plan)
            with a.file.open("x", encoding="utf8") as f:
                json.dump(p, f, ensure_ascii=False, indent=2)
        elif a.op == "mark":
            print(mark(db, a.plan, a.stream, a.commit))
        else:
            p = load(db, a.plan)
            latest(db, p)
            row = db.execute(
                "SELECT fingerprint,commit_lsn FROM resume_guards WHERE stream=? ORDER BY commit_lsn DESC LIMIT 1",
                (a.stream,),
            ).fetchone()
            if not row or lsn(a.next_lsn) <= row[1]:
                raise ValueError("Missing checkpoint or invalid next LSN")
            result = guard(row[0], p, a.minimum, a.next_lsn, a.event_plan)
            print(result)
            if result != "MATCH_ONLY":
                return 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, sqlite3.Error, OSError) as exc:
        raise SystemExit(str(exc))
