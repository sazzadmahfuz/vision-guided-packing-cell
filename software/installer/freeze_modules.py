"""What goes into the frozen Python runtime (CrossPoint.exe and _internal).

PyInstaller follows the imports of the script it freezes. Here that script is a few lines (crosspoint_entry.py), and
the program itself ships as loose files it never reads. So everything those files may import is named here: the
whole standard library, and every other package with all of its submodules. build.py reads the import lines of
the loose files and stops when they need a package this list does not know. Standard library only.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

# Standard library parts that are tests, demos or tools of a Python installation, not of a program.
SKIPPED_STDLIB = ("test", "idlelib", "turtledemo", "ensurepip", "venv", "lib2to3", "antigravity", "this",
                  "__hello__", "__phello__", "__main__")
SKIPPED_PARTS = ("tests", "test", "idle_test", "__pycache__", "__main__")

# Packages collected whole (code, data files and native libraries): no PyInstaller hook does it for them, or the
# hook leaves the submodules out.
COLLECTED_WHOLE = ("ultralytics", "pyrealsense2", "serial", "robodk", "yaml", "webview", "clr_loader", "pythonnet")
# Packages whose PyInstaller hooks bring data and native libraries; all of their submodules are added here.
ALL_SUBMODULES = ("numpy", "PIL", "matplotlib", "torchvision")
# Named only: their hooks collect every submodule themselves (torch, cv2), or they are one module.
PLAIN = ("torch", "cv2", "clr", "tkinter")
# Installed on the build PC and offered by ultralytics for training, export or tables; the console uses none of
# them, and together they are several hundred MB.
EXCLUDED = ("polars", "_polars_runtime_32", "pandas", "onnxruntime", "onnx", "tensorflow", "tensorboard", "IPython",
            "pytest", "_pytest")
# The loose program itself: never frozen into the exe, or two copies of it would exist.
LOOSE_PACKAGES = ("cell_desktop", "cell_live", "cell_sim")
# Their version is asked of the installed package's metadata (the self-test prints it).
METADATA_OF = ("ultralytics", "torch", "torchvision", "numpy", "opencv-python", "pillow", "PyYAML", "pyserial",
               "pyrealsense2", "pywebview", "pythonnet", "matplotlib", "robodk")
OTHER_PLATFORMS = ("cocoa", "gtk", "qt", "android", "cef")  # window libraries of pywebview that are not Windows'


def keep(module: str) -> bool:
    """A submodule that belongs into the runtime: no test folders, no window library of another system."""
    parts = module.split(".")
    if any(part in ("tests", "conftest") for part in parts):
        return False
    return not (parts[0] == "webview" and any(part in OTHER_PLATFORMS for part in parts))


def submodules_in(package: str, folder: Path) -> list[str]:
    """The dotted names of every module file under a standard library package, found without importing it."""
    names = []
    for path in sorted(folder.rglob("*.py")):
        parts = path.relative_to(folder).with_suffix("").parts
        if any(part in SKIPPED_PARTS or part.startswith("test_") for part in parts):
            continue
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if parts:
            names.append(".".join((package, *parts)))
    return names


def standard_library() -> list[str]:
    """Every module of this Python's standard library that exists on this system."""
    names = []
    for name in sorted(sys.stdlib_module_names):
        if name in SKIPPED_STDLIB:
            continue
        try:
            spec = importlib.util.find_spec(name)
        except (ImportError, ValueError):
            spec = None
        if spec is None:
            continue  # a module of another operating system (posix, pwd, termios)
        names.append(name)
        for location in spec.submodule_search_locations or ():
            names.extend(submodules_in(name, Path(location)))
    return names


def known_packages() -> set[str]:
    return {*COLLECTED_WHOLE, *ALL_SUBMODULES, *PLAIN}


def not_covered(modules: list[str]) -> list[str]:
    """The top-level names among `modules` (what the loose files import) that are neither standard library nor
    a package of this list."""
    tops = {module.split(".")[0] for module in modules}
    return sorted(top for top in tops if top not in sys.stdlib_module_names and top not in known_packages())
