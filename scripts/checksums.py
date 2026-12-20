"""Check the exact reference inputs shared by the checkout and installed package."""
import argparse
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ("catalog.sqlite", "connectors.json", "encodings.json", "words.json", "udmsr.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update", action="store_true", help="Refresh after a reviewed catalog change.")
    args = parser.parse_args()
    manifest = ROOT / "SHA256SUMS"
    lines = []
    for name in FILES:
        relative = f"heterosync/reference/{name}"
        digest = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
        lines.append(f"{digest}  {relative}\n")
    content = "".join(lines)
    if args.update:
        manifest.write_text(content, "ascii", newline="\n")
    if manifest.read_text("ascii") != content:
        raise SystemExit("Reference inputs differ from SHA256SUMS.")
    print(f"Verified {len(FILES)} reference inputs.")


if __name__ == "__main__":
    main()
