"""Validate the public checkout without touching a user's database servers."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
import unittest

from heterosync import __version__
from heterosync.desk import catalog
from heterosync.paths import CATALOG, PACKAGE, ensure_writable

ROOT = Path(__file__).resolve().parents[1]


class RepositoryTests(unittest.TestCase):
    def test_private_workspace_cannot_overwrite_or_change_seed(self):
        with tempfile.TemporaryDirectory() as work:
            env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "HS_UDMSR_OFFLINE": "1"}

            def run(*args):
                return subprocess.run([sys.executable, "-B", "-m", "heterosync", *args],
                                      cwd=work, env=env, capture_output=True, text=True)

            self.assertEqual(run("info").returncode, 0)
            self.assertFalse((Path(work) / "runs").exists())
            self.assertEqual(run("init").returncode, 0)
            copy = Path(work) / "runs" / "catalog.sqlite"
            self.assertEqual(copy.read_bytes(), CATALOG.read_bytes())
            copy.write_bytes(b"private work")
            self.assertNotEqual(run("init").returncode, 0)
            self.assertEqual(copy.read_bytes(), b"private work")
        with self.assertRaises(ValueError):
            ensure_writable(CATALOG)
        with self.assertRaises(ValueError):
            catalog.install(CATALOG)

    def test_public_seed(self):
        with closing(sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
            for table in ("discovery_runs", "observations", "review_log", "compatibility_plans",
                          "resume_guards", "plan_checks", "discovery_sections"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone(), (0,))
            locator, digest = db.execute(
                "SELECT locator,digest FROM source_registry WHERE kind='project-template'"
            ).fetchone()
            self.assertEqual(hashlib.sha256((ROOT/locator).read_bytes()).hexdigest(), digest)
            self.assertEqual(db.execute("SELECT count(*) FROM source_registry WHERE "
                                        "kind='project-observation'").fetchone(), (0,))
        data = catalog.read(directory=True)
        self.assertEqual((len(data["connectors"]), len(data["routes"])), (4, 3))

    def test_no_version_bound_runtime_paths(self):
        for name in ("sql/replication/source.sql", "sql/replication/target.sql",
                     "sql/discovery/mysql.sql", "sql/discovery/sqlserver.sql", "sql/catalog.sql",
                     "desk/web/app.js", "cases.json", "matrix.html", "reference/catalog.sqlite"):
            self.assertTrue((PACKAGE / name).is_file(), name)
        for path in PACKAGE.rglob("*"):
            if path.suffix in {".py", ".js", ".sql", ".html", ".css"}:
                self.assertNotRegex(path.read_text("utf8"),
                                    r"sync05|sql05|catalog04|coverage04|HeteroSync-v0\.4\.sqlite|runs/hs-\d+",
                                    path.name)

    def test_documentation_links(self):
        for path in [*ROOT.glob("*.md"), *(ROOT/"docs").rglob("*.md"),
                     ROOT/"databases/README.md", PACKAGE/"reference/README.md"]:
            for link in re.findall(r'(?:\]\(|(?:src|href)=")([^)"\s]+)', path.read_text("utf8")):
                if link.startswith(("https://", "#")):
                    continue
                target = (path.parent / link.split("#")[0]).resolve()
                self.assertTrue(target.is_relative_to(ROOT) and target.exists(), (path.name, link))

    def test_public_metadata(self):
        project = tomllib.loads((ROOT/"pyproject.toml").read_text("utf8"))["project"]
        self.assertEqual(project["license"], "MIT")
        self.assertEqual(project["name"], "heterosync")
        self.assertIn(f'version: "{__version__}"', (ROOT/"CITATION.cff").read_text("utf8"))
        self.assertEqual(project["optional-dependencies"]["live"],
                         [line for line in (ROOT/"requirements.txt").read_text().splitlines()
                          if line and not line.startswith("#")])
        cfg = json.loads((ROOT/".github/repository.json").read_bytes())
        self.assertLessEqual(len(cfg["description"]), 350)
        self.assertTrue(0 < len(cfg["topics"]) <= 20)
        self.assertEqual(len(cfg["topics"]), len(set(cfg["topics"])))
        for topic in cfg["topics"]:
            self.assertRegex(topic, r"^[a-z0-9-]{1,50}$")
