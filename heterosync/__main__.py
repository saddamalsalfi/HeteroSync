"""HeteroSync: inspect the catalog, prepare a private workspace or open the console."""
import argparse
import json
from pathlib import Path

from . import __version__
from .paths import initialize
from .knowledge import store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version="HeteroSync " + __version__)
    commands = parser.add_subparsers(dest="action")
    for name in ("info", "init", "desk"):
        commands.add_parser(name)
    ref = commands.add_parser("reference", help="Manage the UDMSR snapshot")
    operations = ref.add_subparsers(dest="op", required=True)
    operations.add_parser("status")
    operations.add_parser("update")
    operations.add_parser("install").add_argument("database", type=Path)
    rules = operations.add_parser("rules")
    rules.add_argument("source", type=int, help="HeteroSync connector version ID")
    rules.add_argument("target", type=int)
    rules.add_argument("--type")
    args = parser.parse_args()
    action = args.action
    if action == "reference":
        try:
            if args.op == "status":
                result = store.current()[1]
            elif args.op == "rules":
                from .knowledge.provider import rules as lookup
                result = lookup(args.source, args.target)
                if args.type:
                    result["rules"] = [r for r in result["rules"]
                                       if r["src_name"].casefold() == args.type.casefold()]
            else:
                result = store.ensure(refresh=True, local=getattr(args, "database", None))
        except store.ERRORS as exc:
            parser.exit(1, f"UDMSR: {exc}\n")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result.get("reference", result)["state"] != "ready":
            parser.exit(1)
        return
    if action == "init":
        try:
            print(initialize())
            print("UDMSR:", store.first_run()["state"])
        except FileExistsError:
            parser.exit(1, "Private catalog already exists. No files were overwritten.\n")
    elif action == "desk":
        from .desk.__main__ import main as serve
        serve()
    else:
        from .desk.catalog import read
        data = read(directory=True)
        print(f"HeteroSync {__version__} | catalog {data['revision']} | "
              f"{len(data['directory'])} engines | {len(data['connectors'])} connectors | "
              f"{len(data['routes'])} routes")
        ref = data["reference"]
        print("UDMSR:", ref["state"], ref.get("version", ""), ref.get("doi", ""))


if __name__ == "__main__":
    main()
