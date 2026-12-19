"""Packaged resources are read-only. User workspaces belong to the launch directory."""
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
CATALOG = PACKAGE / "reference" / "catalog.sqlite"
WORKSPACE = Path.cwd().resolve()
WORK_CATALOG = WORKSPACE / "runs" / "catalog.sqlite"
LOCAL_RUN = WORKSPACE / "runs" / "local"


def ensure_writable(path: Path) -> None:
    if path.resolve() == CATALOG or (path.exists() and path.samefile(CATALOG)):
        raise ValueError("Use a private catalog copy: python -m heterosync init")


def initialize() -> Path:
    """Create a private copy without overwriting a prior scan or a saved plan."""
    import os
    import shutil

    WORK_CATALOG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with CATALOG.open("rb") as src:
        fd = os.open(WORK_CATALOG, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        try:
            with os.fdopen(fd, "wb") as dest:
                shutil.copyfileobj(src, dest)
        except BaseException:
            WORK_CATALOG.unlink(missing_ok=True)
            raise
    return WORK_CATALOG
