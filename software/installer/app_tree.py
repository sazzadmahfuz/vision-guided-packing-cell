"""The loose program files of the installed CrossPoint: <dist>/CrossPoint/cell, a mirror of the repo's needed parts.

  cell/software/cell_live, cell_sim, cell_desktop, third_party/dobot_api     without tests and caches
  cell/<every file or folder live_config.json names>                         a teammate's model, code, calibrations
  cell/<the files the console reads beside those>                            cell_desktop/shipped.py, COMPANIONS
  cell/<the modules a named .py file imports from its own folder>            cell_desktop/shipped.py, beside_modules

Files are copied, never changed: a teammate's files stay as they are in the repo. cell_sim is shipped because
cell_live imports it (hardware_config, drivers, v2_events). Standard library only.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOFTWARE = HERE.parent
REPO = SOFTWARE.parent
sys.path.insert(0, str(SOFTWARE))
from cell_desktop import loose_imports, shipped  # noqa: E402

SKIPPED_FOLDERS = ("__pycache__", "tests", ".pytest_cache", ".venv")
SKIPPED_SUFFIXES = (".pyc", ".pyo", ".bak")  # live_config.json.bak is written by the console at a Settings save
SETTINGS = "software/cell_live/live_config.json"


class TreeError(RuntimeError):
    pass


def files_under(folder: Path, skip_tests: bool) -> list[Path]:
    skipped = SKIPPED_FOLDERS if skip_tests else tuple(name for name in SKIPPED_FOLDERS if name != "tests")
    return [path for path in sorted(folder.rglob("*")) if path.is_file() and path.suffix not in SKIPPED_SUFFIXES
            and not any(part in skipped for part in path.relative_to(folder).parts)]


def plan(repo: Path = REPO) -> dict[str, Path]:
    """destination (relative to cell/, forward slashes) -> source file in the repo."""
    wanted: dict[str, Path] = {}
    for tree in shipped.SOFTWARE_TREES:
        folder = repo / "software" / tree
        if not folder.is_dir():
            raise TreeError(f"{folder} is missing")
        for path in files_under(folder, skip_tests=True):
            wanted[path.relative_to(repo).as_posix()] = path
    raw = json.loads((repo / SETTINGS).read_text(encoding="utf-8"))
    named = shipped.named_paths(raw, repo)
    missing = [f"{entry.key} = {entry.value}" for entry in named if not entry.path.exists()]
    if missing:
        raise TreeError("live_config.json names what is not in the repo: " + "; ".join(missing))
    for entry in named:
        if shipped.inside_software_tree(entry.value):
            continue
        sources = files_under(entry.path, skip_tests=False) if entry.path.is_dir() else [entry.path]
        for path in sources:
            wanted[path.relative_to(repo).as_posix()] = path
    for value in shipped.companion_values(named):
        if (repo / value).is_file():
            wanted[value] = repo / value
    for value in shipped.beside_modules(named, repo):  # a named .py file's own modules beside it
        sources = files_under(repo / value, skip_tests=True) if (repo / value).is_dir() else [repo / value]
        for path in sources:
            wanted[path.relative_to(repo).as_posix()] = path
    return wanted


def loose_modules(repo: Path = REPO) -> list[str]:
    """Every module the shipped .py files import that is not their own: the frozen runtime must hold them."""
    files = [path for path in plan(repo).values() if path.suffix == ".py"]
    wanted, unread = loose_imports.foreign_imports(files, repo / "software")
    if unread:
        raise TreeError(f"cannot read the imports of: {unread}")
    return sorted(wanted)


def assemble(destination: Path, repo: Path = REPO) -> dict[str, int]:
    """Write the tree anew. Returns {"files": n, "bytes": n}."""
    wanted = plan(repo)
    if destination.exists():
        shutil.rmtree(destination)
    total_bytes = 0
    for relative, source in wanted.items():
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)  # with its time stamp: the console compares file times (freshness.py)
        total_bytes += target.stat().st_size
    (destination / "testing").mkdir(exist_ok=True)  # run logs are written here at run time
    return {"files": len(wanted), "bytes": total_bytes}


if __name__ == "__main__":
    for relative in plan():
        print(relative)
