"""Seeded paired microbenchmark. Fixtures are metadata, not server sessions."""

import sqlite3, random, statistics, time, csv, json, copy, math
from contextlib import closing
from pathlib import Path
from heterosync.catalog import domains
from heterosync.mica import analyze, key
from heterosync.plan import guard
from heterosync.metadata import save, review

from .paths import PACKAGE as ROOT


def ranges():
    with closing(
        sqlite3.connect(
            (ROOT / "reference/catalog.sqlite").as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        return domains(db)


def sample(n=100):
    def part(src):
        data = {
            s: []
            for s in "indexes keys foreign_keys tables checks views triggers columns".split()
        }
        schema = "dbo" if src else "dst"
        data.update(
            server=[dict(db_name="src" if src else "dst")],
            databases=[dict(name=schema)],
        )
        for i in range(n):
            table = "t" + str(i // 10)
            if i % 10 == 0:
                data["tables"].append(
                    dict(table_schema=schema, table_name=table, table_type="BASE TABLE")
                )
            data["columns"].append(
                dict(
                    table_schema=schema,
                    table_name=table,
                    column_name="c" + str(i),
                    data_type="smallint",
                    is_nullable=0 if src else "NO",
                    **({} if src else {"column_type": "smallint"})
                )
            )
        return data

    return [part(True), part(False)]


def link(p):
    p[0]["foreign_keys"].append(
        dict(
            table_schema="dbo",
            table_name="t1",
            name="fk",
            column_name="c10",
            target_schema="dbo",
            target_table="t0",
            target_column="c0",
        )
    )
    for i in (10, 11):
        p[0]["indexes"].append(
            dict(
                table_schema="dbo", table_name="t1", name="ix", column_name="c" + str(i)
            )
        )


def scenarios():
    for i in range(1, 9):
        p = sample(20)
        if i == 5:
            link(p)
        if i == 4:
            p[0]["columns"][0].update(
                data_type="nvarchar", length_bytes=80, collation_name="Arabic_CI_AS"
            )
            p[1]["columns"][0].update(
                data_type="varchar",
                character_maximum_length=40,
                character_set_name="utf8mb4",
                collation_name="utf8mb4_0900_as_ci",
            )
            p[1]["indexes"].append(
                dict(table_name="t0", column_name="c0", index_name="uq", non_unique=0)
            )
        q = copy.deepcopy(p)
        a, b = [s["columns"][0] for s in q]
        if i == 1:
            for src in (0, 1):
                q[src]["columns"].append(
                    dict(
                        q[src]["columns"][0],
                        column_name="optional",
                        is_nullable=1 if src == 0 else "YES",
                    )
                )
        if i in (2, 5):
            a["data_type"] = "int"
        if i == 3:
            a.update(data_type="decimal", precision=38, scale=35)
            b.update(
                data_type="decimal",
                column_type="decimal(38,30)",
                numeric_precision=38,
                numeric_scale=30,
            )
        if i == 4:
            b["collation_name"] = "utf8mb4_0900_ai_ci"
        if i == 6:
            b.update(data_type="int", column_type="int")
        if i == 8:
            a["column_name"] = "renamed"
        yield "T" + str(i), p, q


def run(out):
    out.mkdir(exist_ok=False)
    r = ranges()
    events = {}
    for name, p, q in scenarios():
        first = analyze(p, r)
        x = analyze(q, r, first, mode="B3")
        base = analyze(q, r, mode="B0")
        assert x["fingerprint"] == base["fingerprint"]
        result = x["decision"]
        if name in ("T6", "T7"):
            result = guard(
                first["fingerprint"],
                x,
                "0" * 19 + ("4" if name == "T7" else "1"),
                "0" * 19 + "3",
                first["fingerprint"],
            )
        assert (
            result
            == [
                "PASS",
                "BLOCK",
                "BLOCK",
                "REVIEW",
                "BLOCK",
                "REPLAN",
                "REINITIALIZE",
                "BLOCK",
            ][int(name[1]) - 1]
        )
        events[name] = [result, x["evaluated"], x["total"]]
        if name == "T5":
            (out / "T5.json").write_text(json.dumps(x, indent=2))
            assert x["checks"][key("t1", "c11")]["decision"] == "BLOCK"
    (out / "scenarios.json").write_text(json.dumps(events, indent=2))
    rng = random.Random(4026)
    records = []
    summary = []
    for n in [100, 1000]:
        p = sample(n)
        old = analyze(p, r)
        for rate in [1, 10, 50]:
            times = []
            for j in range(-3, 30):
                q = copy.deepcopy(p)
                for i in rng.sample(range(n), n * rate // 100):
                    q[0]["columns"][i]["data_type"] = "tinyint"
                order = ["B0", "B2"]
                rng.shuffle(order)
                t = {}
                results = {}
                for mode in order:
                    start = time.perf_counter_ns()
                    results[mode] = analyze(q, r, old, mode=mode)
                    t[mode] = (time.perf_counter_ns() - start) / 1e6
                assert results["B0"]["fingerprint"] == results["B2"]["fingerprint"]
                if j < 0:
                    continue
                records.append(
                    [
                        n,
                        rate,
                        j,
                        order[0],
                        t["B0"],
                        t["B2"],
                        results["B2"]["evaluated"],
                        True,
                    ]
                )
                times.append((t["B0"], t["B2"], 100 * (1 - t["B2"] / t["B0"])))
            a, b, g = map(statistics.median, zip(*times))
            rand = random.Random(n + rate)
            boot = sorted(
                statistics.median(rand.choices([v[2] for v in times], k=30))
                for _ in range(3000)
            )
            summary.append(
                [n, rate, *[round(v, 3) for v in [a, b, g, boot[74], boot[2924]]]]
            )
    for f, head, rows in [
        (
            "paired",
            "columns,change_pct,iteration,first,B0_ms,B2_ms,evaluated,identical",
            records,
        ),
        (
            "summary",
            "columns,change_pct,median_B0_ms,median_B2_ms,median_paired_gain_pct,lower95_pct,upper95_pct",
            summary,
        ),
    ]:
        with (out / (f + ".csv")).open("w", newline="") as file:
            w = csv.writer(file)
            w.writerow(head.split(","))
            w.writerows(rows)
    print(events, summary)


if __name__ == "__main__":
    import sys

    run(Path(sys.argv[1] if len(sys.argv) > 1 else "benchmark-local"))

def imported(db, parts):
    ids = []
    for tag, p in zip(["sqlserver", "mysql"], parts):
        p["server"][0]["build"] = "mock"
        rid = save(db, tag, tag, p, {}, fixture=True)
        review(db, rid, "offline-test", True)
        ids.append(rid)
    return ids
