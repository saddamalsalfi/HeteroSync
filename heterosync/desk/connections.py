"""Read-only probes and shared driver factories for reviewed transfers."""
from contextlib import closing
from importlib import import_module
import re

from ..engine import Stop, require


def database(name, driver):
    if driver == "oracle":
        require(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.$#-]*", name), "SERVICE")
    elif driver == "postgresql":
        # Never let libpq expand a database name as connection parameters.
        require("=" not in name and "://" not in name and len(name.encode()) <= 63, "DATABASE")
    elif driver == "odbc":
        require(valid_dsn(name), "DSN")
    return name


def valid_dsn(name):
    return bool(re.fullmatch(r"[^;={}\\/\[\],?*!@\x00-\x1f\x7f]{1,32}", name)
                and name == name.strip() and name.casefold() != "default")


def postgres_connection(driver, opts, password, writing=False):
    local = opts["mode"] == "loopback"
    tls = ({"sslmode": "disable", "hostaddr": "127.0.0.1"} if local
           else {"sslmode": "verify-full", "sslrootcert": "system"})
    return driver.connect(
            host=opts["host"], port=opts["port"], dbname=opts["db"], user=opts["user"],
            password=password, connect_timeout=8, gssencmode="disable", **tls,
            options=("-c default_transaction_read_only=" + ("off" if writing else "on") +
                     " -c statement_timeout=60000 -c lock_timeout=8000 -c search_path=pg_catalog"),
            application_name="HeteroSync")


def _postgresql(driver, opts, password, listing):
    with closing(postgres_connection(driver, opts, password)) as db:
        with closing(db.cursor()) as cur:
            cur.execute("SELECT current_database(), current_setting('server_version')")
            name, version = cur.fetchone()
            result = dict(db=name, version=version)
            if listing:
                cur.execute("""SELECT datname FROM pg_catalog.pg_database
                               WHERE datallowconn AND NOT datistemplate
                                 AND has_database_privilege(datname, 'CONNECT') ORDER BY datname""")
                result["databases"] = [r[0] for r in cur.fetchall()
                                       if "=" not in r[0] and "://" not in r[0]]
            return result


def oracle_connection(driver, opts, password):
    return driver.connect(
            user=opts["user"], password=password, host=opts["host"], port=opts["port"],
            service_name=opts["db"], protocol="tcp" if opts["mode"] == "loopback" else "tcps",
            ssl_server_dn_match=True, tcp_connect_timeout=8, retry_count=0)


def _oracle(driver, opts, password, listing):
    with closing(oracle_connection(driver, opts, password)) as db:
        db.call_timeout = 10000
        with closing(db.cursor()) as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SELECT SYS_CONTEXT('USERENV','SERVICE_NAME'), "
                        "SYS_CONTEXT('USERENV','CON_NAME') FROM dual")
            service, container = cur.fetchone()
            result = dict(db=opts["db"], service=service, container=container, version=db.version)
            if listing:
                # Only confirm the requested login service. Don't enumerate other PDBs.
                result["databases"] = [opts["db"]]
            return result


def server_names(driver):
    # Only trusted server DSNs registered with this user's driver manager.
    # Do not browse files or accept DSN-less strings/driver overrides.
    names = sorted((n for n, d in driver.dataSources().items()
                    if valid_dsn(n) and d and not re.search(
                        r"access|excel|text driver|dbase|paradox|sqlite|filemaker|csv", d, re.I)),
                   key=str.casefold)
    return names


def odbc_connection(driver, opts, password, writing=False):
    require(opts["db"] in server_names(driver), "DSN")
    auth = ""
    if opts["mode"] == "dsnlogin":
        def quote(value):
            return "{" + value.replace("}", "}}") + "}"
        auth = "UID=" + quote(opts["user"]) + ";PWD=" + quote(password) + ";"
    return driver.connect("DSN=" + opts["db"] + ";" + auth,
                          readonly=not writing, autocommit=False, timeout=8)


def _odbc(driver, opts, password, listing):
    if listing:
        return dict(databases=server_names(driver))
    with closing(odbc_connection(driver, opts, password)) as db:
        return dict(db=opts["db"], engine=db.getinfo(driver.SQL_DBMS_NAME),
                    version=db.getinfo(driver.SQL_DBMS_VER))


PROBES = {"postgresql": _postgresql, "oracle": _oracle, "odbc": _odbc}


def _code(exc):
    # Never relay connection strings, SQL or driver messages to the console.
    error = exc.args[0] if exc.args else None
    sqlstate = getattr(exc, "sqlstate", None) or (error if isinstance(error, str) else None)
    oracle = getattr(error, "full_code", "")
    if sqlstate in ("28000", "28P01") or oracle in ("ORA-01017", "ORA-28000", "ORA-28001"):
        return "LOGIN"
    if sqlstate == "3D000" or oracle in ("ORA-12514", "DPY-6001"):
        return "DATABASE"
    if sqlstate in ("IM002", "IM003"):
        return "DSN"
    if sqlstate == "42501" or oracle == "ORA-01031":
        return "PERMISSION"
    if "password authentication failed" in str(exc).lower():
        return "LOGIN"
    return "CONNECT"


def probe(spec, opts, password, listing):
    try:
        module = import_module(spec["module"])
    except (ImportError, OSError):
        raise Stop("ADAPTER_MISSING") from None
    try:
        result = PROBES[spec["driver"]](module, opts, password, listing)
    except Stop:
        raise
    except Exception as exc:
        raise Stop(_code(exc)) from None
    if spec["label"] != "Auto":
        major = re.match(r"\d+", spec["label"]).group()
        require(re.match(r"^" + major + r"(?:\.|\s|$)", result["version"]), "BUILD")
    return result
