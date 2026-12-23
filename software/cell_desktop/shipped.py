"""The loose files the settings name: a model, calibrations, a teammate's code folder, Dobot's API file.

Every path in live_config.json is relative to the cell's root (the repo root; installed, the folder cell beside
CrossPoint.exe). installer/build.py copies exactly what this file lists, and the self-test checks that each is
there, so the two cannot drift apart. Nothing is ever written to these files. Standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from . import loose_imports

CELL_FOLDERS = ("vision", "software", "testing", "docs")  # what a path entry starts with
SOFTWARE_TREES = ("cell_live", "cell_sim", "cell_desktop", "third_party/dobot_api")  # under software/, shipped whole
# Files the console reads beside a named one without a settings entry of their own (control/v2_clear.py: Choton's
# taught box rims are in the settings.json beside the 3D calibration, else in config/ beside his colour library).
COMPANIONS = {"v2.calib3d_nova_file": "settings.json", "v2.calib3d_m1_file": "settings.json",
              "vision.box_colour_lib": "config/settings.json"}


@dataclass(frozen=True)
class NamedPath:
    key: str  # "section.key" in live_config.json
    value: str  # as written there, with forward slashes
    path: Path  # under the root


def is_path_value(value: Any) -> bool:
    """A relative path under one of the cell's top folders ('192.168.1.0/24' is not one)."""
    if not isinstance(value, str) or not value.strip():
        return False
    parts = PurePosixPath(value.replace("\\", "/")).parts
    return len(parts) >= 2 and parts[0] in CELL_FOLDERS and ".." not in parts


def named_paths(raw: dict[str, Any], root: Path) -> list[NamedPath]:
    """Every settings entry whose value is such a path, in the file's order."""
    found = []
    for section, entries in raw.items():
        if section.startswith("_") or not isinstance(entries, dict):
            continue
        for key, entry in entries.items():
            value = entry.get("value") if isinstance(entry, dict) else None
            if is_path_value(value):
                posix = value.replace("\\", "/")
                found.append(NamedPath(f"{section}.{key}", posix, root / PurePosixPath(posix)))
    return found


def companion_values(named: list[NamedPath]) -> list[str]:
    """The paths (relative to the root, forward slashes) of the files read beside the named ones."""
    values = []
    for entry in named:
        beside = COMPANIONS.get(entry.key)
        if beside:
            value = (PurePosixPath(entry.value).parent / beside).as_posix()
            if value not in values:
                values.append(value)
    return values


def beside_modules(named: list[NamedPath], root: Path) -> list[str]:
    """The modules beside a named .py file that it imports, and those they import in turn (relative to the root,
    forward slashes; a .py file or a package folder). A teammate's file is shipped with its own modules: his
    yolo_lib.py imports his vision_lib.py and realsense_lib.py. Without them the same import would count as the
    file's own in the repo and as another package's in the installed copy."""
    found: list[str] = []
    for entry in named:
        if entry.path.suffix != ".py" or not entry.path.is_file() or inside_software_tree(entry.value):
            continue
        folder, waiting, seen = entry.path.parent, [entry.path], {entry.path}
        while waiting:
            try:
                modules = loose_imports.imports_of(waiting.pop().read_text(encoding="utf-8", errors="replace"))
            except (OSError, SyntaxError, ValueError):
                continue  # the self-test names a file whose import lines cannot be read
            for top in sorted({module.split(".")[0] for module in modules}):
                beside = next((place for place in (folder / f"{top}.py", folder / top) if place.exists()), None)
                if beside is None or beside in seen:
                    continue
                seen.add(beside)
                found.append(beside.relative_to(root).as_posix())
                waiting.extend([beside] if beside.is_file() else sorted(beside.rglob("*.py")))
    return sorted(set(found))


def inside_software_tree(value: str) -> bool:
    """Is this path already part of a tree that is shipped whole?"""
    return any(value == f"software/{tree}" or value.startswith(f"software/{tree}/") for tree in SOFTWARE_TREES)
