"""Offline consistency checks for the source distribution and release documentation."""
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from heterosync import __version__


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def check():
    version = __version__
    changelog = read("CHANGELOG.md")
    entry = re.search(r"^## (\d+\.\d+\.\d+) — (\d{4}-\d\d-\d\d)\b", changelog, re.M)
    if not entry or entry[1] != version:
        raise SystemExit("Missing dated changelog entry for the current version.")
    citation = read("CITATION.cff").splitlines()
    if f'version: "{version}"' not in citation or f"date-released: {entry[2]}" not in citation:
        raise SystemExit("CITATION.cff version/date differ from the changelog.")
    if f"/releases/tag/v{version}" not in read("README.md"):
        raise SystemExit("Missing current release link in README.md.")
    read(f"docs/releases/{version}.md")
    about = json.loads(read(".github/repository.json"))
    topics = about["topics"]
    if not (0 < len(topics) == len(set(topics)) <= 20 and
            all(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,49}", t) for t in topics) and
            0 < len(about["description"]) <= 350):
        raise SystemExit("Review repository description and topics.")
    docs = [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md"), ROOT / "databases/README.md"]
    checked = 0
    for file in sorted(docs):
        links = re.findall(r'(?:\]\(|(?:href|src)=")([^)"\s]+)', file.read_text(encoding="utf-8"))
        for link in links:
            url = urlsplit(link)
            if url.scheme or url.netloc or not url.path:
                continue
            target = (file.parent / unquote(url.path)).resolve()
            if not target.is_relative_to(ROOT) or not target.exists():
                raise SystemExit(f"{file.relative_to(ROOT)}: invalid local link: {link}")
            checked += 1
    print(f"HeteroSync {version}: citation, changelog, {len(topics)} topics and {checked} local paths OK.")


if __name__ == "__main__":
    check()
