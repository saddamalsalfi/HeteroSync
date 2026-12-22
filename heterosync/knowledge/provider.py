"""Translate exact UDMSR scopes into HeteroSync's directory, discovery and planning model."""
from . import store
from ..connection_profiles import review_ids


def directory(catalog):
    data, state = store.current()
    catalog["reference"] = state
    if data is None:
        return False
    with store.connection(data) as db:
        ids = store.version_ids(db)
        for item in catalog["connectors"]:
            key = item["id"]
            if (item["engineId"], item["name"], item["label"]) != store.CONNECTORS.get(key, ())[:3]:
                raise ValueError("Connector identity mismatch")
            item["referenceVersionId"] = ids[key]
            item["typeCount"] = db.execute(
                "SELECT count(DISTINCT name) FROM features WHERE kind='type' AND version_id=?",
                (ids[key],),
            ).fetchone()[0]
        review = review_ids(db)
        for item in catalog.get("connectionProfiles", ()):
            if item["id"] in review:
                item["referenceVersionId"] = review[item["id"]]
        catalog["directory"] = [dict(row) for row in db.execute("""
            WITH profiles AS (
                SELECT DISTINCT v.engine_id,v.label FROM versions v
                JOIN features f ON f.version_id=v.id ORDER BY v.engine_id,v.label
            ), scopes AS (
                SELECT engine_id, group_concat(label, ', ') AS versions FROM profiles GROUP BY engine_id
            ), types AS (
                SELECT v.engine_id,count(DISTINCT f.name) AS total FROM features f
                JOIN versions v ON v.id=f.version_id WHERE f.kind='type' GROUP BY v.engine_id
            )
            SELECT d.id,d.name,d.models AS model,d.dialect,d.vendors_or_developers AS organizations,
                   d.named_versions AS versionCount, scopes.versions, coalesce(types.total,0) AS types
            FROM directory d LEFT JOIN scopes ON scopes.engine_id=d.id
            LEFT JOIN types ON types.engine_id=d.id ORDER BY d.name COLLATE NOCASE,d.id""")]
        return True


def inventory(local_id):
    """Same-version review vocabulary only. A build never inherits its family's features."""
    data, state = store.current()
    if data is None or local_id not in store.CONNECTORS:
        return {}, state
    with store.connection(data) as db:
        version = store.version_ids(db)[local_id]
        names = {name: set() for name in ("types", "encodings", "collations", "keywords")}
        for kind, name in db.execute("""SELECT kind,name FROM features WHERE version_id=?
                       AND kind IN ('type','alias','encoding','collation','keyword')""", (version,)):
            names["types" if kind == "alias" else kind + "s"].add(name.casefold())
    return names, {**state, "version_id": version}


def _rules(db, src, dst):
    rows = db.execute("""SELECT id,src_name,dst_name,basis,condition_text,strategy,risk,potential_loss,
                         alternative,on_failure,grade,testing,locator
                         FROM rule_review WHERE src_version_id=? AND dst_version_id=?
                         AND src_kind='type' AND dst_kind='type' AND auto_approved=0
                         ORDER BY src_name COLLATE NOCASE,dst_name COLLATE NOCASE,id""", (src, dst))
    return [dict(row) for row in rows]


class MissingScope(ValueError):
    """A connection can be tested without a matching reference scope."""


def rules(source_id, target_id):
    data, state = store.current()
    if data is None:
        return {"reference": state, "rules": []}
    with store.connection(data) as db:
        ids = store.version_ids(db)
        if any(isinstance(k, int) and k < 0 for k in (source_id, target_id)):
            ids.update(review_ids(db))
            if source_id not in ids or target_id not in ids:
                raise MissingScope("No matching reference scope")
        if source_id not in ids or target_id not in ids:
            raise ValueError("Unknown connector")
        return {"reference": state, "rules": _rules(db, ids[source_id], ids[target_id])}


def planning(local_ranges, *, include_rules=True):
    """Use validated ranges for the exact SQL Server 2022 -> MySQL 8.4 planner profile."""
    data, state = store.current()
    if data is None:
        return local_ranges, state, []
    with store.connection(data) as db:
        ids = store.version_ids(db)
        ranges = store.integer_ranges(db)
        store.require(ranges == local_ranges, "UDMSR and the local numeric contract differ; review required")
        rows = _rules(db, ids[1], ids[2]) if include_rules else []
        return ranges, state, rows


def match(nodes, rules):
    """Attach candidates, never executable SQL, to one plan. Store each rule only once."""
    index = {}
    for rule in rules:
        key = rule["src_name"].casefold(), rule["dst_name"].casefold()
        index.setdefault(key, []).append(rule["id"])
    fields = {}
    for key, node in nodes.items():
        a, b = node["s"], node["t"]
        if not a or not b or a.get("type_schema", "sys") != "sys" or a.get("is_user_defined"):
            fields[key] = []
            continue
        src = str(a.get("data_type", "")).casefold()
        dst = str(b.get("data_type", "")).casefold()
        column_type = str(b.get("column_type") or "").casefold()
        if not column_type and dst in {"tinyint", "smallint", "mediumint", "int", "bigint"}:
            fields[key] = []
            continue
        if "unsigned" in column_type and not dst.endswith(" unsigned"):
            dst += " unsigned"
        fields[key] = index.get((src, dst), [])
    used = {rid for matches in fields.values() for rid in matches}
    return {"fields": fields, "rules": [r for r in rules if r["id"] in used], "auto_approved": False}
