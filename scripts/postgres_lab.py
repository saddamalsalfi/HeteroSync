"""Create an isolated, temporary PostgreSQL 16 target for HeteroSync connection tests."""
import argparse
from contextlib import contextmanager
import getpass
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time


def docker(*args, sql=None, env=None):
    result = subprocess.run(["docker", *args], text=True, capture_output=True, input=sql, env=env,
                            timeout=60, check=False)
    if result.returncode:
        raise RuntimeError("Docker " + args[0] + " failed. Check Docker Desktop and postgres:16-alpine.")
    return result.stdout.strip()


@contextmanager
def lab(password, port, *, transfer=False):
    # No host storage, existing containers or fixed container name. The app never uses the admin.
    ident = docker("run", "--rm", "-d", "--pull=never", "--tmpfs", "/var/lib/postgresql/data",
                   "-p", f"127.0.0.1:{port or ''}:5432", "-e", "POSTGRES_PASSWORD",
                   "-e", "POSTGRES_DB=hs_lab", "postgres:16-alpine",
                   env={**os.environ, "POSTGRES_PASSWORD": secrets.token_urlsafe(32)})
    if not re.fullmatch("[0-9a-f]{64}", ident):
        raise RuntimeError("Unexpected Docker response")
    try:
        for _ in range(60):
            try:
                docker("exec", ident, "pg_isready", "-h", "127.0.0.1", "-U", "postgres", "-d", "hs_lab")
                break
            except RuntimeError:
                time.sleep(.5)
        else:
            raise RuntimeError("PostgreSQL startup timed out")
        # Use psql's password command; only the salted verifier reaches SQL.
        sql = ("CREATE ROLE hs_reader LOGIN;\n\\password hs_reader\n" + password + "\n" + password + "\n"
               "ALTER ROLE hs_reader SET default_transaction_read_only = on;\n")
        docker("exec", "-i", ident, "psql", "-X", "-v", "ON_ERROR_STOP=1",
               "-U", "postgres", "-d", "hs_lab", sql=sql)
        if transfer:
            # A distinct login and database in this disposable container only.
            sql = ("CREATE ROLE hs_writer LOGIN CREATEDB;\n\\password hs_writer\n" + password + "\n" + password +
                   "\nCREATE DATABASE hs_transfer OWNER hs_writer;\n")
            docker("exec", "-i", ident, "psql", "-X", "-v", "ON_ERROR_STOP=1",
                   "-U", "postgres", "-d", "hs_lab", sql=sql)
        address = docker("port", ident, "5432/tcp")
        if not re.fullmatch(r"127\.0\.0\.1:\d+", address):
            raise RuntimeError("Expected one loopback-only port")
        yield int(address.split(":")[1])
    finally:
        docker("stop", "-t", "5", ident)
        print("Temporary PostgreSQL container stopped (--rm).")


def check(port, password):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from heterosync import live_desk
    opts = dict(versionId=-216, mode="loopback", user="hs_reader", host="localhost",
                port=port, db="hs_lab")
    listing = live_desk.probe("src", dict(opts, db=""), password, listing=True)
    target = live_desk.probe("dst", opts, password)
    if not {"hs_lab", "postgres"}.issubset(listing["databases"]) or target["db"] != "hs_lab":
        raise RuntimeError("Unexpected PostgreSQL discovery result")
    print("PostgreSQL", target["version"].split()[0], "Browse:", ", ".join(listing["databases"]),
          "Test:", target["db"], "OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Auto-test with an ephemeral password, then exit.")
    parser.add_argument("--port", type=int, default=0, help="Loopback port. Default: choose a free port.")
    parser.add_argument("--transfer", action="store_true", help="Also create an isolated writable transfer database.")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Invalid port")
    password = secrets.token_urlsafe(24) if args.check else getpass.getpass("New temporary lab password (12+ characters): ")
    if not 12 <= len(password) <= 128 or not password.isprintable():
        parser.error("Use a temporary password of 12 to 128 characters")
    with lab(password, args.port, transfer=args.transfer) as port:
        print(f"PostgreSQL 16 | 127.0.0.1:{port} | hs_lab | hs_reader | loopback")
        check(port, password)
        if args.transfer:
            print(f"Writable lab only | 127.0.0.1:{port} | hs_transfer | hs_writer | same temporary password")
        if not args.check:
            input("Use Test connection in HeteroSync. Press Enter to discard this lab. ")


if __name__ == "__main__":
    try:
        main()
    except FileNotFoundError:
        sys.exit("Docker is required. Start Docker Desktop and check the docker command.")
    except RuntimeError as exc:
        sys.exit(str(exc))
    except subprocess.TimeoutExpired:
        sys.exit("Docker timed out. Check Docker Desktop before retrying.")
    except (KeyboardInterrupt, EOFError):
        sys.exit("Lab session ended.")
