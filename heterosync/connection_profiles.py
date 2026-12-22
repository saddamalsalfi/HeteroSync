"""Stable, connection-only IDs. These are neither UDMSR IDs nor replication routes."""
from importlib.util import find_spec

# Negative IDs cannot alias the positive, immutable desk connector policy.
# A family label checks only the server major, never an exact release or edition.
FAMILIES = {
    "oracle": (757, "Oracle", 1521, "oracledb", ["loopback", "tcps"],
               {-100: "Auto", -123: "23ai", -121: "21c", -119: "19c"}),
    "postgresql": (817, "PostgreSQL", 5432, "psycopg", ["loopback", "verify"],
                   {-200: "Auto", -216: "16", -218: "18", -217: "17", -215: "15", -214: "14"}),
    "odbc": (None, "ODBC (DSN)", None, "pyodbc", ["dsn", "dsnlogin"], {-300: "Auto"}),
}


def profiles():
    result = []
    for driver, (engine, name, port, module, modes, labels) in FAMILIES.items():
        available = find_spec(module) is not None
        for key, label in labels.items():
            result.append(dict(id=key, driver=driver, engineId=engine, name=name, label=label,
                               port=port, modes=list(modes), module=module, installed=available,
                               connectionOnly=True))
    return result


def review_ids(db):
    """Resolve only unambiguous family profiles present in the verified snapshot."""
    ids = {}
    for engine, name, _, _, _, labels in FAMILIES.values():
        for key, label in labels.items():
            if engine is None or label == "Auto":
                continue
            rows = db.execute("""SELECT v.id FROM versions v JOIN engines e ON e.id=v.engine_id
                               WHERE e.id=? AND e.name=? AND v.label=? AND v.scope='family'""",
                              (engine, name, label)).fetchall()
            if len(rows) == 1:
                ids[key] = rows[0][0]
    return ids
