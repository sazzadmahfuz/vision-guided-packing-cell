"""Which modules do the loose program files import?

Installed, the console's files lie beside a frozen Python runtime that was built without reading them. The
runtime must still hold every module they import, from the standard library and from other packages. So the
self-test reads the import lines of the files themselves and imports each module. Standard library only.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path
from typing import Iterable

SKIPPED_FOLDERS = ("__pycache__", "tests", ".venv")
NOT_FOR_A_PC = ("csi", "machine", "network", "pyb")  # MicroPython on the Nicla camera board (Choton's nicla_main.py)


def python_files(places: Iterable[Path]) -> list[Path]:
    """The .py files of these files and folders, without tests and caches."""
    files: list[Path] = []
    for place in places:
        if place.is_file() and place.suffix == ".py":
            files.append(place)
        elif place.is_dir():
            files.extend(path for path in sorted(place.rglob("*.py"))
                         if not any(part in SKIPPED_FOLDERS for part in path.relative_to(place).parts))
    return files


def imports_of(source: str) -> dict[str, set[str]]:
    """module -> the names taken from it with 'from module import name' (empty for 'import module').
    Relative imports are the file's own package and are left out."""
    found: dict[str, set[str]] = {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.setdefault(alias.name, set())
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.setdefault(node.module, set()).update(alias.name for alias in node.names if alias.name != "*")
    return found


def is_local(module: str, importing_file: Path, software_dir: Path) -> bool:
    """A module that lies beside the importing file or in software/: part of the loose files themselves."""
    top = module.split(".")[0]
    return any((folder / top).is_dir() or (folder / f"{top}.py").is_file()
               for folder in (importing_file.parent, software_dir))


def foreign_imports(files: Iterable[Path], software_dir: Path) -> tuple[dict[str, set[str]], dict[str, str]]:
    """(module -> names, file -> why it could not be read) for every import that is not the loose files' own
    and not for another machine."""
    wanted: dict[str, set[str]] = {}
    unread: dict[str, str] = {}
    for path in files:
        try:
            found = imports_of(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError, ValueError) as error:
            unread[str(path)] = f"{type(error).__name__}: {error}"
            continue
        for module, names in found.items():
            if module.split(".")[0] in NOT_FOR_A_PC or is_local(module, path, software_dir):
                continue
            wanted.setdefault(module, set()).update(names)
    return wanted, unread


def import_problem(module: str, names: Iterable[str] = ()) -> str:
    """'' when the module imports and holds every name (as an attribute or a submodule); otherwise why not."""
    try:
        loaded = importlib.import_module(module)
    except Exception as error:  # ImportError, or whatever a broken native library raises
        return f"{type(error).__name__}: {error}"
    for name in sorted(names):
        if hasattr(loaded, name):
            continue
        try:
            importlib.import_module(f"{module}.{name}")
        except Exception as error:
            return f"{module}.{name}: {type(error).__name__}: {error}"
    return ""
