"""Where the program's files are: started from the repo (development) or installed (frozen).

Installed, CrossPoint.exe is a Python runtime with every package, and the program itself lies as loose files in the
folder cell beside it. That folder mirrors the repo (cell/software/cell_live, cell/software/cell_desktop,
cell/vision/..., cell/testing), so it is for the program what the repo root is in development, and
cell_live's own rule (REPO_ROOT = two folders above the package) holds unchanged.

One set of settings on the development laptop: the installed program can be linked to the project folder. Then
that folder is its root (settings, calibrations, models, logs and the console's code are read there), and its own
copy is only what the project folder does not have. The root of the installed program is, in this order:
--root PATH on the command line; the folder named in %LOCALAPPDATA%\\CrossPoint\\project_folder.txt when it holds a
console; its own copy. A link that names a missing or incomplete folder is never passed over silently.
Standard library only.
"""

from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .version import APP_NAME

CELL_FOLDER = "cell"  # beside CrossPoint.exe: the repo root of the installed program
PACKAGE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = PACKAGE_DIR / "assets"
LINK_FILE_NAME = "project_folder.txt"  # one line: the project folder
NEEDED_IN_A_PROJECT = ("software/cell_live/live_config.json", "software/cell_live/__main__.py")
PROJECT, OWN_COPY = "project folder", "own copy"
FROM_ARGUMENT, FROM_LINK, FROM_OWN_COPY, FROM_REPO = "--root", "link file", "own copy", "repo"
LINK_NOT_FOUND_TEXT = "The linked project folder {path} was not found: CrossPoint uses its own copy of the settings."
LINK_INCOMPLETE_TEXT = ("The linked project folder {path} is incomplete ({missing} is missing): "
                        "CrossPoint uses its own copy of the settings.")


@dataclass(frozen=True)
class RootChoice:
    root: Path
    kind: str  # PROJECT or OWN_COPY
    source: str  # FROM_ARGUMENT, FROM_LINK, FROM_OWN_COPY or FROM_REPO
    notice: str = ""  # to be said visibly: the link names a folder that cannot be used
    error: str = ""  # --root cannot be used: nothing may start


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def own_root(frozen: bool | None = None, executable: str | Path | None = None,
             package_file: str | Path | None = None) -> Path:
    """The program's own files: installed, the folder cell beside CrossPoint.exe; from the repo, the repo."""
    frozen = is_frozen() if frozen is None else frozen
    if frozen:
        return Path(executable or sys.executable).resolve().parent / CELL_FOLDER
    return Path(package_file or __file__).resolve().parents[2]


def project_problem(folder: Path) -> str:
    """'' when the folder holds a console (its settings file and its program); otherwise what is missing."""
    if not folder.is_dir():
        return "the folder was not found"
    missing = [needed for needed in NEEDED_IN_A_PROJECT if not (folder / needed).is_file()]
    return f"{' and '.join(missing)} missing" if missing else ""


def root_argument(argv: list[str]) -> str | None:
    """The PATH of --root PATH or --root=PATH, read before any other part of the program is loaded."""
    for position, word in enumerate(argv):
        if word == "--root":
            return argv[position + 1] if position + 1 < len(argv) else ""
        if word.startswith("--root="):
            return word[len("--root="):]
    return None


def read_link(link_path: Path) -> str:
    """The folder the link file names; '' when there is no link."""
    try:
        lines = link_path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return ""
    return next((line.strip().strip('"') for line in lines if line.strip()), "")


def choose_root(own: Path, frozen: bool, argument: str | None = None, linked: str = "") -> RootChoice:
    """The root for this start. own: the program's own files (own_root). Nothing is read but the folders."""
    own = Path(own).resolve()

    def kind(root: Path) -> str:
        return OWN_COPY if (frozen and root == own) else PROJECT

    if argument is not None:
        asked = Path(argument).expanduser().resolve() if argument.strip() else None
        problem = "no folder was given" if asked is None else project_problem(asked)
        if not problem and not frozen and asked != own:
            problem = f"started from the repo, the root is the repo itself ({own})"
        if problem:
            return RootChoice(own, kind(own), FROM_ARGUMENT, error=f"--root {argument}: {problem}. Nothing was started.")
        return RootChoice(asked, kind(asked), FROM_ARGUMENT)
    if not frozen:
        return RootChoice(own, PROJECT, FROM_REPO)  # the link is for the installed program only
    if linked:
        folder = Path(linked).expanduser()
        problem = project_problem(folder)
        if not problem:
            return RootChoice(folder.resolve(), kind(folder.resolve()), FROM_LINK)
        text = LINK_NOT_FOUND_TEXT if not folder.is_dir() else LINK_INCOMPLETE_TEXT
        notice = text.format(path=folder, missing=problem.removesuffix(" missing").replace("/", "\\"))
        return RootChoice(own, OWN_COPY, FROM_OWN_COPY, notice=notice)
    return RootChoice(own, OWN_COPY, FROM_OWN_COPY)


_chosen: RootChoice | None = None


def chosen_root() -> RootChoice:
    """The root of this process, decided once from its command line and the link file."""
    global _chosen
    if _chosen is None:
        _chosen = choose_root(own_root(), is_frozen(), root_argument(sys.argv[1:]), read_link(link_file()))
    return _chosen


def software_path_order(root: Path, own: Path) -> list[Path]:
    """The folders Python looks in first: the root's software, then the program's own. So cell_live comes from
    a linked project, and cell_desktop too when that branch of the project has it."""
    order = [software_dir(Path(root)), software_dir(Path(own))]
    return order[:1] if order[0] == order[1] else order


def software_dir(root: Path) -> Path:
    return root / "software"


def default_config_path(root: Path) -> Path:
    return software_dir(root) / "cell_live" / "live_config.json"


def desktop_logs_dir(root: Path) -> Path:
    return root / "testing" / "desktop_logs"


def user_data_dir(local_app_data: str | None = None) -> Path:
    """A folder of this Windows user for what is not the cell's data: the link to the project folder, the
    window's own storage, logs when the program folder cannot be written."""
    base = local_app_data if local_app_data is not None else os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path(tempfile.gettempdir())) / APP_NAME


def link_file(local_app_data: str | None = None) -> Path:
    return user_data_dir(local_app_data) / LINK_FILE_NAME


def fallback_logs_dir(local_app_data: str | None = None) -> Path:
    return user_data_dir(local_app_data) / "desktop_logs"


def webview_storage_dir(local_app_data: str | None = None) -> Path:
    """Where the window keeps what the page stores (the chosen theme)."""
    return user_data_dir(local_app_data) / "webview"


def splash_file() -> Path:
    return ASSETS_DIR / "splash.html"


def icon_file() -> Path:
    return ASSETS_DIR / "crosspoint.ico"


def layout_problem(root: Path, live_repo_root: Path) -> str:
    """'' when cell_live reads its files from the same root as this program; otherwise what is wrong."""
    if Path(root).resolve() == Path(live_repo_root).resolve():
        return ""
    return (f"cell_live was loaded from another place: its root is {Path(live_repo_root).resolve()}, "
            f"this program's root is {Path(root).resolve()}")
