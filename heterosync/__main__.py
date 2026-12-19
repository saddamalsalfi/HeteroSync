"""HeteroSync: inspect the catalog, prepare a private workspace or open the console."""
import argparse

from . import __version__
from .paths import initialize


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version="HeteroSync " + __version__)
    parser.add_argument("action", choices=("info", "init", "desk"), nargs="?", default="info")
    action = parser.parse_args().action
    if action == "init":
        try:
            print(initialize())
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


if __name__ == "__main__":
    main()
