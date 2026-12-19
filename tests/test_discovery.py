import unittest, tempfile, sqlite3, hashlib, shutil
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from heterosync import metadata as hs
from heterosync import discovery as ds


class Integration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        with closing(sqlite3.connect(ds.ROOT / "reference/catalog.sqlite")) as c:
            c.backup(self.db)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.src = self.root / "sample.sqlite"
        with closing(sqlite3.connect(self.src)) as c:
            c.executescript(
                """CREATE TABLE t(id INTEGER PRIMARY KEY,"العنوان" TEXT, a INT GENERATED ALWAYS AS(length("العنوان")) VIRTUAL);
            INSERT INTO t(id,"العنوان") VALUES (1,'ROW_VALUE_MUST_STAY_PRIVATE');
            CREATE TABLE links(id REFERENCES t(id));
            CREATE VIEW v AS SELECT id FROM t;
            CREATE UNIQUE INDEX u ON t("العنوان");"""
            )

    def scan(self, errors=None):
        return hs.save(
            self.db, "sqlite", "fixture", ds.local(self.src)[0], errors or {}
        )

    def approve(self, rid):
        hs.review(self.db, rid, "unit-test", True)

    def test_read_only(self):
        before = self.src.read_bytes()
        p = hs.report(self.db, self.scan())
        self.assertEqual(before, self.src.read_bytes())
        self.assertNotIn("ROW_VALUE_MUST_STAY_PRIVATE", ds.pack(p))
        self.assertIn("العنوان", ds.pack(p))
        self.assertEqual(p["counts"]["foreign_keys"], 1)
        self.assertTrue(any(c["hidden"] == 2 for c in p["metadata"]["columns"]))

    def test_no_source_creation(self):
        path = self.root / "absent"
        with self.assertRaises(sqlite3.OperationalError):
            ds.local(path)
        self.assertFalse(path.exists())

    def test_baseline(self):
        a = self.scan()
        self.approve(a)
        self.assertTrue(
            self.db.execute("select count(*) from approved_inventory").fetchone()[0]
        )
        self.assertEqual(hs.report(self.db, self.scan())["changes_from_approved"], {})

    def test_diff(self):
        self.approve(self.scan())
        with closing(sqlite3.connect(self.src)) as c:
            c.execute("ALTER TABLE links ADD COLUMN note TEXT")
        p = hs.report(self.db, self.scan())
        self.assertEqual(
            p["changes_from_approved"]["columns"]["added"][0]["name"], "note"
        )

    def test_review(self):
        r = self.scan()
        hs.review(self.db, r, "tester", False)
        with self.assertRaises(ValueError):
            self.approve(r)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM current_metadata").fetchone()[0], 0
        )

    def test_stale(self):
        a, b = self.scan(), self.scan()
        self.approve(b)
        with self.assertRaises(ValueError):
            self.approve(a)

    def test_partial(self):
        r = self.scan({"tables": "PermissionError"})
        with self.assertRaises(ValueError):
            self.approve(r)

    def test_catalog(self):
        self.assertEqual(self.db.execute("pragma integrity_check").fetchone()[0], "ok")
        self.assertFalse(self.db.execute("pragma foreign_key_check").fetchall())
        self.assertEqual(
            self.db.execute("select count(*) from database_engines").fetchone()[0], 1238
        )
        self.assertEqual(
            self.db.execute("select count(*) from encoding_profiles").fetchone()[0], 83
        )

    def test_enrich_idempotent(self):
        before = self.db.total_changes
        hs.enrich(self.db)
        self.assertEqual(before, self.db.total_changes)

    def test_no_overwrite(self):
        with self.assertRaises(FileExistsError):
            hs.migrate(self.src, self.src)

    def test_queries(self):
        for e in ["mysql", "sqlserver"]:
            self.assertTrue(
                {
                    "types",
                    "collations",
                    "columns",
                    "keys",
                    "indexes",
                    "triggers",
                    "routines",
                    "views",
                    "foreign_keys",
                }
                <= set(ds.statements(e))
            )

    def test_mocked_remote(self):
        for e, build in [("mysql", "8.4.1"), ("sqlserver", "16.0.1")]:

            def mock(conn, stmt):
                if "AS build" in stmt:
                    return [
                        dict(
                            build=build,
                            db_name="demo",
                            edition="MySQL",
                            view_definition=1,
                        )
                    ]
                if "sys.triggers" in stmt or "information_schema.TRIGGERS" in stmt:
                    raise PermissionError("PRIVATE")
                return [{}]

            with patch.object(ds, "fetch", mock):
                _, errors = ds.remote(e, None)
                self.assertEqual(errors, {"triggers": "PermissionError"})

    def test_wrong_version(self):
        with patch.object(ds, "fetch", return_value=[dict(db_name="x", build="15.0")]):
            with self.assertRaises(ValueError):
                ds.remote("sqlserver", None)


if __name__ == "__main__":
    unittest.main()
