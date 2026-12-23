"""The first lines of CrossPoint.exe (the script PyInstaller freezes; nothing else of the program is frozen).

CrossPoint.exe is a Python runtime with every package. The program itself lies as loose files beside it, in the
folder cell, which mirrors the repo: cell/software/cell_desktop, cell/software/cell_live, ... This script puts
the right software folder first on sys.path and hands over to cell_desktop.

With a linked project folder (cell_desktop/paths.py: --root, or %LOCALAPPDATA%\\CrossPoint\\project_folder.txt) that
folder's software comes first and the program's own second: cell_live is then the project's, and cell_desktop
too when that branch of the project has it. The names are imported by text, so that PyInstaller does not freeze
a second copy of the loose files into the exe.
"""

import importlib
import multiprocessing
import os
import sys
from pathlib import Path

PACKAGE = "cell_desktop"


def main() -> None:
    multiprocessing.freeze_support()  # a child process of a library must not open a second window
    sys.dont_write_bytecode = True  # no __pycache__ in the program folder or in a linked project
    # ultralytics installs a package it misses by running `sys.executable -m pip`: here that would be CrossPoint.exe.
    os.environ.setdefault("YOLO_AUTOINSTALL", "false")
    for name in ("stdout", "stderr"):  # a windowed program has neither until cell_desktop opens its log file
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    own_software = Path(sys.executable).resolve().parent / "cell" / "software"
    sys.path.insert(0, str(own_software))
    paths = importlib.import_module(f"{PACKAGE}.paths")  # the program's own copy decides which root is used
    order = paths.software_path_order(paths.chosen_root().root, paths.own_root())
    if order[0] != own_software:
        for name in [name for name in sys.modules if name == PACKAGE or name.startswith(PACKAGE + ".")]:
            del sys.modules[name]  # loaded again below, from the linked project when it has the package
        sys.path.remove(str(own_software))
        sys.path[0:0] = [str(folder) for folder in order]
        importlib.invalidate_caches()
    importlib.import_module(f"{PACKAGE}.__main__").run_and_exit()


if __name__ == "__main__":
    main()
