"""Advisory SQL Server 2022 -> MySQL 8.4 compatibility planning."""

from collections import defaultdict

from itertools import chain

from heterosync.metadata import digest, pack

RULES = "0.4.0"
LEVEL = {"PASS": 0, "REVIEW": 1, "BLOCK": 2}


def worst(items):
    return max(items, key=LEVEL.get, default="REVIEW")


def key(table, col):
    return pack([table, col])


def typename(c):
    return str(c.get("data_type", "")).lower()


def nullable(c):
    n = c.get("is_nullable")
    if n in (1, "YES", True):
        return True
    if n in (0, "NO", False):
        return False
    return None


def compare(a, b, ranges):
    reasons = []

    def flag(code, detail, level="REVIEW"):
        reasons.append([level, code, detail])

    def block(code, detail):
        flag(code, detail, "BLOCK")

    if not a:
        flag("TARGET_ONLY", "Check default, generated value or rename")
        return reasons
    if not b:
        block("NO_TARGET", "Add a matching column or supply a verified rename")
        return reasons
    s, t = typename(a), typename(b)
    if None in (nullable(a), nullable(b)):
        flag("NULL_UNKNOWN", "Check nullability")
    elif nullable(a) and not nullable(b):
        block("NULL_LOSS", "Allow NULL or validate explicit policy")
    if (
        a.get("is_computed")
        or a.get("generated_always_type")
        or b.get("generation_expression")
        or "generated" in str(b.get("extra", "")).lower()
    ):
        flag("GENERATED", "Check writeability and generation semantics")
    if a.get("is_identity") or "auto_increment" in str(b.get("extra", "")).lower():
        flag("IDENTITY", "Preserve keys and check zero handling")
    if a.get("type_schema", "sys") != "sys":
        flag("USER_TYPE", "Resolve source type domain")
    uns = int("unsigned" in str(b.get("column_type", "")).lower())
    x = ranges.get(("SQL Server", s, int(s == "tinyint")))
    y = ranges.get(("MySQL", t, uns))
    if x and y:
        if not b.get("column_type"):
            flag("SIGN_UNKNOWN", "Read COLUMN_TYPE")
        if x[0] < y[0] or x[1] > y[1]:
            block("RANGE", f"{x} outside {y}; widen target")
    elif (s in ("decimal", "numeric", "money", "smallmoney") or x) and t == "decimal":
        p, d = (b.get("numeric_precision"), b.get("numeric_scale"))
        if x:
            sp, sd = max(len(str(abs(z))) for z in x), 0
        else:
            sp, sd = a.get("precision"), a.get("scale")
        if None in (p, d, sp, sd):
            flag("PRECISION_UNKNOWN", "Read precision and scale")
        elif not (
            0 <= sd <= sp <= 38 and 0 <= d <= min(30, p) and 1 <= p <= 65 and sp > 0
        ):
            block("INVALID_PRECISION", "Invalid declaration")
        else:
            if uns and (not x or x[0] < 0):
                block("SIGN", "Preserve negative values")
            if d < sd:
                block(
                    "SCALE",
                    "Preserve fractional digits or route to exact representation",
                )
            if p - d < sp - sd:
                block("INTEGER_DIGITS", "Increase integer capacity")
        if not b.get("column_type"):
            flag("SIGN_UNKNOWN", "Read COLUMN_TYPE")
    elif s in ("varchar", "nvarchar", "char", "nchar", "text", "ntext") and t in (
        "varchar",
        "char",
        "tinytext",
        "text",
        "mediumtext",
        "longtext",
    ):
        n = a.get("length_bytes")
        m = b.get("character_maximum_length")
        if n in (-1, None) or s in ("text", "ntext") or m is None:
            flag("LOB", "Check encoded size and streaming limits")
        else:
            if s.startswith("n") and n // 2 > m:
                block("LENGTH", "Target too short for BMP strings")
            elif not s.startswith("n") and n > m:
                block("LENGTH", "Insufficient ASCII capacity")
            octets = b.get("character_octet_length")
            if octets is not None and octets < (n // 2 if s.startswith("n") else n) * 4:
                flag("BYTE_LIMIT", "Verify worst-case encoded length")
        if b.get("character_set_name") != "utf8mb4":
            flag("ENCODING", "Verify repertoire and Arabic round trip")
        sc, tc = a.get("collation_name"), b.get("collation_name")
        if not sc or not tc:
            flag("COLLATION_UNKNOWN", "Load both collation names")
        else:
            left = set(sc.lower().split("_"))
            right = set(tc.lower().split("_"))
            for pos, neg in [("as", "ai"), ("cs", "ci")]:
                if pos in left and neg in right:
                    flag(
                        "EQUALITY_COLLAPSE",
                        f"{sc} -> {tc}: test duplicate keys under target collation",
                    )
                if neg in left and pos in right:
                    flag(
                        "EQUALITY_SPLIT",
                        f"{sc} -> {tc}: verify joins and lookup semantics",
                    )
        flag(
            "COLLATION",
            "Check equality, normalization, padding and key collisions in both engines",
        )
    elif s in (
        "date",
        "datetime",
        "datetime2",
        "smalldatetime",
        "time",
        "datetimeoffset",
    ) and t in ("date", "datetime", "time", "timestamp"):
        if s == "datetimeoffset":
            block("OFFSET", "Preserve UTC and offset separately")
        if (t == "date" and s != "date") or ((s == "time") != (t == "time")):
            block("TEMPORAL_COMPONENT", "Date or time component lost")
        if s in ("datetime2", "time", "datetimeoffset"):
            f, g = a.get("scale"), b.get("datetime_precision")
            if None in (f, g):
                flag("TIME_PRECISION", "Check fractional seconds")
            elif f > g:
                block("FRACTION", "Preserve remaining digits separately")
        flag("TIME_DOMAIN", "Verify year range, timezone and rounding")
    elif s in ("binary", "varbinary", "rowversion", "timestamp") and t in (
        "binary",
        "varbinary",
    ):
        n = a.get("length_bytes")
        m = b.get("character_octet_length")
        if n in (None, -1) or m is None:
            flag("BINARY_UNKNOWN", "Verify binary length")
        elif n > m:
            block("BINARY_SIZE", "Widen binary column")
        elif t == "binary" and (m != n or s == "varbinary"):
            flag("PADDING", "Check zero padding")
        if s in ("rowversion", "timestamp"):
            flag("VERSION", "Preserve bytes only; no automatic counter")
    else:
        flag("NO_RULE", f"No verified domain rule for {s} -> {t}")
    return reasons


def build(parts, schema):
    """Keep column identity unambiguous. Constraint membership creates edges in both directions."""
    nodes = defaultdict(lambda: {"s": None, "t": None, "links": [], "flags": []})
    graph = defaultdict(set)
    global_flags = []
    context = []
    for side, p in zip(("s", "t"), parts):
        src = side == "s"

        def inside(r):
            return not src or r.get("table_schema") == schema

        required = {
            "server",
            "databases",
            "tables",
            "columns",
            "keys",
            "foreign_keys",
            "indexes",
            "checks",
            "triggers",
            "views",
        }
        missing = required - p.keys()
        if missing:
            global_flags.append("MISSING_" + ",".join(sorted(missing)))
        tables = {
            r["table_name"]
            for r in p.get("tables", [])
            if inside(r) and (src or r.get("table_type") == "BASE TABLE")
        }
        bytable = defaultdict(list)
        for c in p.get("columns", []):
            if not inside(c) or c["table_name"] not in tables:
                continue
            k = key(c["table_name"], c["column_name"])
            if nodes[k][side] is not None:
                raise ValueError("Ambiguous column")
            nodes[k][side] = c
            bytable[c["table_name"]].append(k)
        if not tables or set(bytable) != tables:
            global_flags.append("EMPTY_OR_HIDDEN_TABLES")
        if not p.get("server") or not p.get("databases"):
            global_flags.append("INCOMPLETE_CONTEXT")
        groups = defaultdict(list)
        for kind in ("indexes", "keys", "foreign_keys"):
            for r in p.get(kind, []):
                if not inside(r) or r.get("table_name") not in tables:
                    continue
                table = r["table_name"]
                name = r.get("constraint_name") or r.get("index_name") or r.get("name")
                group = groups[kind, table, name]
                col = r.get("column_name")
                if col:
                    group.append((key(table, col), r))
                elif kind == "foreign_keys" and not src:
                    group.extend((k, r) for k in bytable[table])
                else:
                    global_flags.append("UNRESOLVED_EXPRESSION_INDEX")
                parent = r.get("target_table") or r.get("referenced_table_name")
                pc = r.get("target_column") or r.get("referenced_column_name")
                if parent and pc:
                    if (src and r.get("target_schema") != schema) or (
                        not src
                        and r.get("referenced_table_schema")
                        != (p.get("server") or [{}])[0].get("db_name")
                    ):
                        global_flags.append("EXTERNAL_REFERENCE")
                    group.append((key(parent, pc), r))
                if kind == "foreign_keys" and parent and not pc:
                    group.extend((k, r) for k in bytable[parent])
        for (kind, table, name), members in groups.items():
            ids = sorted({k for k, _ in members})
            if not ids:
                global_flags.append("UNRESOLVED_GROUP")
                continue
            link = [side, kind, table, name, sorted(pack(r) for _, r in members)]
            for k in ids:
                if k not in nodes or nodes[k][side] is None:
                    global_flags.append("UNKNOWN_DEPENDENCY")
                    continue
                nodes[k]["links"].append(link)
                nodes[k]["flags"].append("CHECK_KEY_OR_INDEX")
                graph[k].add(ids[0])
                graph[ids[0]].add(k)
        for r in p.get("tables", []):
            if r["table_name"] in tables and inside(r):
                for k in bytable[r["table_name"]]:
                    nodes[k]["links"].append([side, "table", pack(r)])
        if any(p.get(x) for x in ("checks", "triggers", "dependencies", "views")):
            global_flags.append("OPAQUE_SQL_DEPENDENCIES")
        if any(
            c.get("is_computed") or c.get("generation_expression")
            for c in p.get("columns", [])
        ):
            global_flags.append("COMPUTED_DEPENDENCIES")
        context.append(
            {
                k: v
                for k, v in p.items()
                if k not in ("columns", "tables", "indexes", "keys", "foreign_keys")
            }
        )
    for v in nodes.values():
        v["links"].sort(key=pack)
        v["flags"] = sorted(set(v["flags"]))
    return (
        dict(nodes),
        {k: sorted(v) for k, v in graph.items()},
        sorted(set(global_flags)),
        context,
    )


def analyze(parts, ranges, old=None, schema="dbo", scope="fixture", mode="B2", *, knowledge=None):
    if mode not in ("B0", "B1", "B2", "B3"):
        raise ValueError("Unknown mode")
    nodes, graph, flags, context = build(parts, schema)
    policy = digest([RULES, scope, schema, sorted(ranges.items()), context, flags])
    if knowledge:
        policy = digest([policy, knowledge[0]])
    hashes = {k: digest(v) for k, v in nodes.items()}
    full = not old or mode == "B0" or flags or old["policy"] != policy
    before = old["hashes"] if old else {}
    delta = {k for k in hashes.keys() | before.keys() if hashes.get(k) != before.get(k)}
    affected = set(nodes) if full else set(delta)
    if not full and mode != "B1":
        stack = list(delta)
        while stack:
            k = stack.pop()
            for j in chain(graph.get(k, ()), old["graph"].get(k, ())):
                if j not in affected:
                    affected.add(j)
                    stack.append(j)
    checks = {}
    for k, v in nodes.items():
        if k not in affected:
            checks[k] = old["checks"][k]
            continue
        reasons = compare(v["s"], v["t"], ranges)
        for code in v["flags"]:
            reasons.append(
                [
                    "REVIEW",
                    code,
                    "Verify grouped keys, indexes and referential integrity",
                ]
            )
        checks[k] = {"local": reasons}
    # Recompute component-level risk; no mutation of cached results.
    remaining = set(nodes)
    while remaining:
        root = remaining.pop()
        component = {root}
        stack = [root]
        while stack:
            for k in graph.get(stack.pop(), ()):
                if k in remaining:
                    remaining.remove(k)
                    component.add(k)
                    stack.append(k)
        blocked = mode != "B1" and any(
            any(x[0] == "BLOCK" for x in checks[k]["local"]) for k in component
        )
        for k in component:
            reasons = checks[k]["local"]
            checks[k] = dict(
                local=reasons,
                decision=(
                    "BLOCK" if blocked else worst([x[0] for x in reasons] or ["PASS"])
                ),
            )
    decision = worst(
        [x["decision"] for x in checks.values()] + (["REVIEW"] if flags else [])
    )
    result = dict(
        policy=policy,
        hashes=hashes,
        graph=graph,
        checks=checks,
        global_flags=flags,
        decision=decision,
        fingerprint=digest([policy, hashes, graph, checks]),
        mode=mode,
        changed=sorted(delta),
        removed=sorted(before.keys() - hashes.keys()),
        full=bool(full),
        evaluated=len(affected & nodes.keys()),
        total=len(nodes),
    )
    if knowledge:
        from .knowledge.provider import match
        result["reference"] = knowledge[0]
        result["semantic_review"] = match(nodes, knowledge[1])
    return result
