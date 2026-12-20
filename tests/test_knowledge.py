"""Offline reference provider tests. The small synthetic catalog has nonlocal version IDs."""
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from heterosync.benchmark import imported, ranges, sample
from heterosync.desk import catalog
from heterosync.knowledge import provider, store
from heterosync.metadata import report
from heterosync.plan import plan, latest


def fixture():
    with closing(sqlite3.connect(":memory:")) as d:
        d.executescript("""
        PRAGMA user_version=1;
        CREATE TABLE repository(name, revision);
        INSERT INTO repository VALUES('Universal Database Metadata and Semantic Mapping Repository','1.0');
        CREATE TABLE engines(id PRIMARY KEY,name);
        CREATE TABLE versions(id,engine_id,label,scope);
        CREATE VIEW directory AS SELECT id,name,'model' models,NULL dialect,'fixture' vendors_or_developers,
          1 named_versions,0 profiles FROM engines;
        CREATE TABLE features(id INTEGER PRIMARY KEY,version_id,kind,name,variant);
        CREATE TABLE integer_domains(feature_id,unsigned,minimum,maximum);
        CREATE TABLE mappings(id,src_name,dst_name,src_kind,dst_kind,src_version_id,dst_version_id,
          risk,grade,condition_text,potential_loss,alternative,strategy,testing,locator,basis,
          auto_approved,on_failure);
        CREATE VIEW rule_review AS SELECT * FROM mappings;
        CREATE TABLE rule_sources(mapping_id,locator,grade,reason);
        INSERT INTO mappings VALUES(99,'smallint','SMALLINT','type','type',101,102,
          'contained','derived','review','check','keep original','copy','fixture','unit-test','integer-domain',
          0,'STOP_AND_REVIEW');
        """)
        for key, (eid, name, label, scope) in store.CONNECTORS.items():
            d.execute("INSERT OR IGNORE INTO engines VALUES(?,?)", (eid, name))
            d.execute("INSERT INTO versions VALUES(?,?,?,?)", (100+key, eid, label, scope))
        for (engine, name, unsigned), (low, high) in ranges().items():
            source = engine == "SQL Server"
            typ = name + (" UNSIGNED" if unsigned and not source else "")
            row = d.execute("INSERT INTO features VALUES(NULL,?,'type',?,'')",
                            (101 if source else 102, typ))
            d.execute("INSERT INTO integer_domains VALUES(?,?,?,?)",
                      (row.lastrowid, unsigned, str(low), str(high)))
        d.commit()
        raw = d.serialize()
    blob = BytesIO()
    with ZipFile(blob, "w") as z:
        z.writestr("release/udmsr/data/UDMSR.sqlite", raw)
        z.writestr("../other.txt", "not part of the payload")
    archive = blob.getvalue()
    m = store.manifest()
    m.update(sha256=sha256(raw).hexdigest(), bytes=len(raw), counts=dict(engines=3,features=14,mappings=1),
             github_zip_sha256=sha256(archive).hexdigest(), zenodo_zip_sha256=sha256(archive).hexdigest())
    return raw, archive, m


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name)/"reference"/"UDMSR.sqlite"
        self.enterContext(patch.object(store, "CACHE", self.cache))
        self.enterContext(patch.dict(os.environ, {"HS_UDMSR_OFFLINE":"0",
                         "HS_UDMSR_MANIFEST":"", "HS_UDMSR_MANIFEST_SHA256":""}))
        self.raw, self.archive, self.m = fixture()
        self.pin = Path(tmp.name)/"pin.json"
        self.pin.write_bytes(json.dumps(self.m).encode())
        os.environ.update(HS_UDMSR_MANIFEST=str(self.pin),
                          HS_UDMSR_MANIFEST_SHA256=sha256(self.pin.read_bytes()).hexdigest())

    def test_first_run_failover_then_offline(self):
        with patch.object(store, "download", side_effect=[b"invalid", self.archive]) as get:
            self.assertEqual(store.first_run()["source"], "zenodo")
            self.assertEqual(store.first_run()["state"], "ready")
            self.assertEqual(get.call_count, 2)
        self.assertFalse((self.cache.parent.parent/"other.txt").exists())
        self.assertEqual(self.cache.read_bytes(), self.raw)

    def test_first_run_network_failure_and_offline_policy(self):
        with patch.object(store, "download", side_effect=TimeoutError) as get:
            self.assertEqual(store.first_run()["state"], "missing")
            self.assertEqual(get.call_count, 2)
            os.environ["HS_UDMSR_OFFLINE"] = "1"
            self.assertEqual(store.first_run()["state"], "missing")
            self.assertEqual(get.call_count, 2)
        self.assertFalse(self.cache.exists())
        self.assertEqual(len(catalog.read(directory=True)["routes"]), 3)

    def test_bad_refresh_does_not_replace_good_file(self):
        store.publish(self.raw, self.m)
        with patch.object(store, "download", return_value=b"truncated"), self.assertRaises(ValueError):
            store.ensure(refresh=True)
        self.assertEqual(self.cache.read_bytes(), self.raw)
        self.cache.write_bytes(b"corrupted")
        self.assertEqual(store.current()[1]["state"], "invalid")
        self.assertEqual(provider.rules(1, 2)["rules"], [])

    def test_manifest_and_schema_must_match(self):
        os.environ["HS_UDMSR_MANIFEST_SHA256"] = "0"*64
        self.assertEqual(store.current()[1]["state"], "invalid-manifest")
        for change in (dict(revision="9.0"), dict(schema=2), dict(sha256="0"*64),
                       dict(counts=dict(engines=4, features=14, mappings=1))):
            with self.assertRaises(ValueError):
                store.validate(self.raw, dict(self.m, **change))

    def test_local_install_uses_exact_build_and_does_not_expand_routes(self):
        temp = self.pin.with_suffix(".sqlite")
        temp.write_bytes(self.raw)
        os.environ["HS_UDMSR_OFFLINE"] = "1"
        before = catalog.read()
        store.ensure(local=temp)
        data = catalog.read(directory=True)
        self.assertEqual(len(data["directory"]), 3)
        self.assertEqual(before["routes"], data["routes"])
        self.assertEqual(provider.inventory(2)[1]["version_id"], 102)
        self.assertFalse(provider.rules(1, 21)["rules"])
        self.assertFalse(provider.rules(2, 1)["rules"])
        self.assertEqual(provider.rules(1, 2)["rules"][0]["id"], 99)

    def test_planning_binds_digest_and_never_authorizes_a_conversion(self):
        store.publish(self.raw, self.m)
        with closing(sqlite3.connect(":memory:")) as db:
            with closing(sqlite3.connect(catalog.CATALOG.as_uri()+"?mode=ro", uri=True)) as seed:
                seed.backup(db)
            ids = imported(db, sample(10))
            self.assertEqual(report(db, ids[0])["reference"]["version_id"], 101)
            _, result = plan(db, *ids)
            self.assertEqual(result["reference"]["sha256"], self.m["sha256"])
            self.assertFalse(result["semantic_review"]["auto_approved"])
            self.assertEqual(result["semantic_review"]["rules"][0]["id"], 99)
            latest(db, result)
            self.cache.unlink()
            with self.assertRaisesRegex(ValueError, "replan"):
                latest(db, result)
            _, fallback = plan(db, *ids)
            self.assertEqual(fallback["decision"], result["decision"])
            self.assertNotEqual(fallback["fingerprint"], result["fingerprint"])

    def test_signed_unsigned_and_user_types_are_distinct(self):
        rules = [{"id": 8, "src_name": "tinyint", "dst_name": "TINYINT UNSIGNED"}]
        nodes = {"field": {"s": {"data_type":"tinyint"}, "t": {"data_type":"tinyint"}}}
        for typ, expected in (("tinyint", []), ("tinyint unsigned", [8]), ("", [])):
            nodes["field"]["t"]["column_type"] = typ
            self.assertEqual(provider.match(nodes, rules)["fields"]["field"], expected)
        nodes["field"]["s"]["is_user_defined"] = True
        nodes["field"]["t"]["column_type"] = "tinyint unsigned"
        self.assertEqual(provider.match(nodes, rules)["fields"]["field"], [])
