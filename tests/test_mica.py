import unittest, sqlite3, copy, tempfile
from contextlib import closing
from unittest.mock import patch
from heterosync.benchmark import ROOT, sample, link, ranges, scenarios
from heterosync.mica import analyze, key, compare
from heterosync.plan import plan, load, guard, mark, latest
from heterosync.metadata import save, review
from heterosync.catalog import upgrade

R = ranges()
from heterosync.benchmark import imported


class Mica(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(":memory:")
        self.addCleanup(self.c.close)
        with closing(
            sqlite3.connect(
                (ROOT / "reference/catalog.sqlite").as_uri() + "?mode=ro", uri=True
            )
        ) as db:
            db.backup(self.c)
        self.c.execute("pragma foreign_keys=on")

    def test_identical_snapshots_in_one_clock_tick_remain_synthetic(self):
        with patch("heterosync.metadata.now", return_value="2026-01-01T00:00:00+00:00"):
            first = imported(self.c, sample())
            second = imported(self.c, sample())
        self.assertNotEqual(first, second)
        rows = self.c.execute(
            "SELECT kind,confidence,COUNT(*) FROM discovery_runs r "
            "JOIN source_registry s ON s.id=r.source_id GROUP BY kind,confidence"
        ).fetchall()
        self.assertEqual(rows, [("fixture", "synthetic", 4)])

    def test_all_cases(self):
        for tag, a, b in scenarios():
            old = analyze(a, R)
            inc = analyze(b, R, old)
            self.assertEqual(inc["checks"], analyze(b, R)["checks"], tag)

    def test_propagation(self):
        _, a, b = list(scenarios())[4]
        old = analyze(a, R)
        self.assertEqual(analyze(b, R, old)["evaluated"], 3)
        self.assertEqual(
            analyze(b, R, old)["checks"][key("t1", "c11")]["decision"], "BLOCK"
        )
        self.assertEqual(
            analyze(b, R, old, mode="B1")["checks"][key("t1", "c11")]["decision"],
            "REVIEW",
        )

    def test_drop_edge(self):
        a = sample(20)
        link(a)
        old = analyze(a, R)
        a[0]["foreign_keys"] = []
        self.assertEqual(analyze(a, R, old)["evaluated"], 3)

    def test_all_domains(self):
        for (name, typ, u), (lo, hi) in R.items():
            if name != "SQL Server":
                continue
            for (n, t, unsigned), (low, high) in R.items():
                if n != "MySQL":
                    continue
                a = dict(data_type=typ, is_nullable=False)
                b = dict(
                    data_type=t,
                    is_nullable="NO",
                    column_type=t + (" unsigned" if unsigned else ""),
                )
                self.assertEqual(bool(compare(a, b, R)), lo < low or hi > high)

    def test_identity(self):
        a = sample()
        a[0]["columns"][0]["is_identity"] = 1
        self.assertEqual(analyze(a, R)["decision"], "REVIEW")

    def test_missing(self):
        a = sample()
        a[1].pop("indexes")
        self.assertEqual(analyze(a, R)["decision"], "REVIEW")

    def test_rule_invalidation(self):
        a = sample()
        r = R.copy()
        r.pop(("MySQL", "smallint", 0))
        self.assertTrue(analyze(a, r, analyze(a, R))["full"])

    def test_metadata_change(self):
        a = sample()
        old = analyze(a, R)
        a[0]["server"][0]["build"] = "new"
        self.assertTrue(analyze(a, R, old)["full"])

    def test_null(self):
        a = sample()
        a[0]["columns"][0]["is_nullable"] = True
        self.assertEqual(analyze(a, R)["decision"], "BLOCK")

    def test_time(self):
        a = sample()
        a[0]["columns"][0].update(data_type="datetime2", scale=7)
        a[1]["columns"][0].update(data_type="datetime", datetime_precision=6)
        self.assertEqual(analyze(a, R)["decision"], "BLOCK")

    def test_unknown(self):
        a = sample()
        a[0]["columns"][0]["data_type"] = "xml"
        self.assertEqual(analyze(a, R)["decision"], "REVIEW")

    def test_replan(self):
        c = self.c
        a = sample()
        pid, x = plan(c, *imported(c, a))
        self.assertEqual(x["fingerprint"], load(c, pid)["fingerprint"])
        mark(c, pid, "test", "0" * 20)
        with self.assertRaises(ValueError):
            mark(c, pid, "test", "0" * 20)
        a[1]["columns"][0].update(data_type="bigint", column_type="bigint")
        _, y = plan(c, *imported(c, a), parent=pid)
        self.assertEqual(y["evaluated"], 1)
        self.assertEqual(
            guard(x["fingerprint"], y, "0" * 20, "1" * 20, x["fingerprint"]), "REPLAN"
        )
        self.assertEqual(
            guard(x["fingerprint"], x, "2" * 20, "1" * 20, x["fingerprint"]),
            "REINITIALIZE",
        )
        with self.assertRaises(ValueError):
            latest(c, x)
        latest(c, y)
        self.assertFalse(c.execute("pragma foreign_key_check").fetchall())

    def test_reject_partial(self):
        a = sample()
        ids = imported(self.c, a)
        self.c.execute("update discovery_runs set status='partial'")
        with self.assertRaises(ValueError):
            plan(self.c, *ids)

    def test_no_marker_on_review(self):
        a = sample()
        link(a)
        pid, _ = plan(self.c, *imported(self.c, a))
        with self.assertRaises(ValueError):
            mark(self.c, pid, "demo", "1" * 20)

    def test_tampering(self):
        pid, _ = plan(self.c, *imported(self.c, sample()))
        self.c.execute("update compatibility_plans set report='{}'")
        with self.assertRaises(ValueError):
            load(self.c, pid)

    def test_no_overwrite(self):
        with self.assertRaises(FileExistsError):
            upgrade(ROOT / "reference/catalog.sqlite", ROOT / "reference/catalog.sqlite")
