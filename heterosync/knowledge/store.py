"""Pin UDMSR archives and SQLite bytes. Never import or execute code from a download."""
from contextlib import closing, contextmanager
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile
import threading
from urllib.error import URLError
from urllib.request import Request, urlopen
from http.client import HTTPException
from zipfile import BadZipFile, ZipFile

from ..paths import PACKAGE, WORKSPACE

MANIFEST = PACKAGE / "reference" / "udmsr.json"
CACHE = WORKSPACE / "runs" / "reference" / "UDMSR.sqlite"
MAX_ZIP = 64 * 1024 * 1024
LOCK = threading.Lock()
ERRORS = (ValueError, OSError, sqlite3.Error, BadZipFile, HTTPException, URLError)
# Local connector ID -> (historical directory ID, engine, version, scope).
# UDMSR version IDs are resolved from the snapshot, never inferred from local IDs.
CONNECTORS = {
    1: (1026, "SQL Server", "2022", "family"),
    2: (684, "MySQL", "8.4", "family"),
    4: (1024, "SQLite", "3", "family"),
    21: (684, "MySQL", "8.0.43", "build"),
}


def require(value, message):
    if not value:
        raise ValueError(message)


def manifest():
    custom = os.getenv("HS_UDMSR_MANIFEST")
    pin = os.getenv("HS_UDMSR_MANIFEST_SHA256")
    if custom or pin:
        require(custom and pin, "An external manifest requires its independent SHA-256 pin")
        raw = Path(custom).read_bytes()
        require(sha256(raw).hexdigest() == pin, "Unexpected manifest digest")
    else:
        raw = MANIFEST.read_bytes()
    m = json.loads(raw)
    require(isinstance(m, dict), "Invalid manifest")
    for key, pattern in (("version", r"\d+\.\d+\.\d+"), ("doi", r"10\.5281/zenodo\.\d+"),
                         ("revision", r"\d+\.\d+"), ("sha256", "[0-9a-f]{64}"),
                         ("github_zip_sha256", "[0-9a-f]{64}"), ("zenodo_zip_sha256", "[0-9a-f]{64}")):
        require(isinstance(m.get(key), str) and re.fullmatch(pattern, m[key], re.ASCII), "Invalid " + key)
    require(type(m.get("schema")) is int and m["schema"] == 1, "Unsupported schema")
    require(type(m.get("bytes")) is int and 0 < m["bytes"] <= 128 * 1024 * 1024, "Invalid size")
    counts = m.get("counts")
    require(isinstance(counts, dict) and set(counts) == {"engines", "features", "mappings"}
            and all(type(x) is int and x > 0 for x in counts.values()), "Invalid inventory")
    return m


def identity(m):
    return {k: m[k] for k in ("version", "doi", "revision", "schema", "sha256", "counts")}


def sources(m):
    v, record = m["version"], m["doi"].rsplit(".", 1)[1]
    return (
        ("github", f"https://github.com/saddamalsalfi/UDMSR/releases/download/v{v}/UDMSR-{v}.zip"),
        ("zenodo", f"https://zenodo.org/api/records/{record}/files/saddamalsalfi/UDMSR-v{v}.zip/content"),
    )


def download(url):
    request = Request(url, headers={"User-Agent": "HeteroSync-UDMSR/1"})
    with urlopen(request, timeout=15) as response:
        require(response.geturl().startswith("https://"), "Expected an HTTPS archive")
        data = response.read(MAX_ZIP + 1)
        require(len(data) <= MAX_ZIP, "Oversized reference archive")
        return data


def extract(archive, m, provider):
    require(sha256(archive).hexdigest() == m[provider + "_zip_sha256"], "Archive digest mismatch")
    with ZipFile(BytesIO(archive)) as z:
        entries = [f for f in z.infolist()
                   if re.fullmatch(r"[^/\\]+/udmsr/data/UDMSR\.sqlite", f.filename)]
        require(len(entries) == 1 and entries[0].file_size == m["bytes"], "Unexpected archive layout")
        # Read one named payload into memory. No archive paths are written to disk.
        return z.read(entries[0])


def version_ids(db):
    result = {}
    for local, values in CONNECTORS.items():
        rows = db.execute("""SELECT v.id FROM versions v JOIN engines e ON v.engine_id=e.id
                             WHERE e.id=? AND e.name=? AND v.label=? AND v.scope=?""", values).fetchall()
        require(len(rows) == 1, "Missing or ambiguous UDMSR version scope")
        result[local] = rows[0][0]
    return result


def check_schema(db, m):
    require(db.execute("PRAGMA user_version").fetchone()[0] == m["schema"], "Schema mismatch")
    require([tuple(row) for row in db.execute("SELECT name,revision FROM repository")] ==
            [("Universal Database Metadata and Semantic Mapping Repository", m["revision"])],
            "Wrong repository or revision")
    require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            and not db.execute("PRAGMA foreign_key_check").fetchone(), "Damaged database")
    for table, count in m["counts"].items():
        require(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == count, "Inventory mismatch")
    version_ids(db)
    check_domains(db)
    for view, fields in (
        ("directory", "id,name,models,dialect,vendors_or_developers,named_versions,profiles"),
        ("features", "id,version_id,kind,name,variant"),
        ("integer_domains", "feature_id,minimum,maximum,unsigned"),
        ("rule_review", "id,src_name,dst_name,src_kind,dst_kind,src_version_id,dst_version_id,"
                        "risk,grade,condition_text,potential_loss,alternative,strategy,testing,"
                        "locator,basis,auto_approved,on_failure"),
        ("rule_sources", "mapping_id,locator,grade,reason"),
    ):
        db.execute(f"SELECT {fields} FROM {view} LIMIT 0")
    require(not db.execute("SELECT 1 FROM rule_review WHERE auto_approved<>0 LIMIT 1").fetchone(),
            "Only advisory mappings are supported")


def integer_ranges(db):
    ids = version_ids(db)
    engines = {ids[k]: CONNECTORS[k][1] for k in (1, 2)}
    ranges = {}
    for vid, name, unsigned, low, high in db.execute("""
        SELECT f.version_id,f.name,i.unsigned,i.minimum,i.maximum FROM integer_domains i
        JOIN features f ON f.id=i.feature_id WHERE f.version_id IN (?,?)""", tuple(engines)):
        key = engines[vid], name.casefold().removesuffix(" unsigned"), unsigned
        require(key not in ranges, "Ambiguous numeric domain")
        ranges[key] = int(low), int(high)
    return ranges


def check_domains(db):
    from ..catalog import domains
    from ..paths import CATALOG
    with closing(sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True)) as local:
        require(integer_ranges(db) == domains(local), "Incompatible numeric profile")


@contextmanager
def connection(data):
    # Use only the bytes we actually verified. Disk sidecars cannot affect these reads.
    with closing(sqlite3.connect(":memory:")) as db:
        if not hasattr(db, "deserialize"):
            raise ValueError("SQLite deserialize support is required")
        db.deserialize(data)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        yield db


@lru_cache(maxsize=1)
def _validate(data, spec):
    with connection(data) as db:
        check_schema(db, json.loads(spec))


def validate(data, m):
    require(len(data) == m["bytes"] and sha256(data).hexdigest() == m["sha256"], "Snapshot digest mismatch")
    _validate(data, json.dumps(identity(m), sort_keys=True))


def read_file(path, m):
    with path.open("rb") as f:
        raw = f.read(m["bytes"] + 1)
    validate(raw, m)
    return raw


def publish(data, m):
    validate(data, m)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=CACHE.parent, prefix=".udmsr-", delete=False) as tmp:
        path = Path(tmp.name)
    try:
        with path.open("wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        read_file(path, m)
        os.replace(path, CACHE)
    finally:
        path.unlink(missing_ok=True)


def current():
    try:
        m = manifest()
    except ERRORS:
        return None, {"state": "invalid-manifest"}
    try:
        data = read_file(CACHE, m)
    except FileNotFoundError:
        return None, {"state": "missing"}
    except ERRORS:
        return None, {"state": "invalid"}
    return data, {"state": "ready", **identity(m)}


def ensure(*, refresh=False, local=None):
    """One writer at a time, with atomic replacement for concurrent readers."""
    with LOCK:
        _, state = current()
        if not refresh and local is None and state["state"] == "ready":
            return state
        m = manifest()
        if local is not None:
            publish(read_file(Path(local), m), m)
            return {"state": "ready", "source": "local", **identity(m)}
        if os.getenv("HS_UDMSR_OFFLINE") == "1":
            if refresh:
                raise ValueError("Downloads disabled by HS_UDMSR_OFFLINE")
            return state
        for provider, url in sources(m):
            try:
                data = extract(download(url), m, provider)
                publish(data, m)
                return {"state": "ready", "source": provider, **identity(m)}
            except ERRORS:
                continue
        raise ValueError("Neither pinned UDMSR archive could be installed; existing files kept")


def first_run():
    """Network failures must not prevent local SQLite or the legacy planner from starting."""
    try:
        return ensure()
    except ERRORS:
        return current()[1]
