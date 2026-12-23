"""--link-project PATH and --unlink-project: which folder the installed program reads.

On the laptop that is both the development PC and the cell's control PC the settings must exist once. The teach
tools and the teammate's calibration script write into the project folder; an installed copy with settings and
calibrations of its own would drift from them without a word, and a wrong taught height can crash an arm. The
link is one line in %LOCALAPPDATA%\\CrossPoint\\project_folder.txt (paths.link_file). These two actions only write
or remove that file: no window, no backend. Standard library only.
"""

from __future__ import annotations

from pathlib import Path

from . import paths
from .version import APP_NAME

LINKED_TEXT = (
    "{app} now uses the project folder {path}.\n\n"
    "Settings, calibrations, models, run logs and the console's own code are read there from the next start on; "
    "{app}'s own copy of them is not used while the link is set.\n\nUndo it with:  {app}.exe --unlink-project")
NOT_A_PROJECT_TEXT = (
    "{path} cannot be linked: {problem}.\n\n"
    "A project folder holds software\\cell_live\\live_config.json and software\\cell_live\\__main__.py. "
    "Nothing was changed{current}.")
UNLINKED_TEXT = ("{app} no longer uses the project folder {path}.\n\n"
                 "From the next start on it reads its own copy of the settings and calibrations.")
NOT_LINKED_TEXT = "{app} was not linked to a project folder: it reads its own copy. Nothing was changed."
LINK_NOT_WRITTEN_TEXT = "The link file {file} could not be written ({error}). Nothing was changed."


def link_project(folder: str, link_path: Path) -> tuple[bool, str]:
    """(done, words for the operator). The file is written only for a folder that holds a console."""
    current = paths.read_link(link_path)
    path = Path(folder).expanduser().resolve() if folder.strip() else None
    problem = "no folder was given" if path is None else paths.project_problem(path)
    if problem:
        still = f": the link still names {current}" if current else ""
        return False, NOT_A_PROJECT_TEXT.format(path=path if path is not None else "(nothing)", problem=problem, current=still)
    try:
        link_path.parent.mkdir(parents=True, exist_ok=True)
        link_path.write_text(f"{path}\n", encoding="utf-8")
    except OSError as error:
        return False, LINK_NOT_WRITTEN_TEXT.format(file=link_path, error=error)
    return True, LINKED_TEXT.format(app=APP_NAME, path=path)


def unlink_project(link_path: Path) -> tuple[bool, str]:
    """(done, words). Only the link file is removed; the folder it named is never touched."""
    current = paths.read_link(link_path)
    try:
        link_path.unlink()
    except FileNotFoundError:
        return True, NOT_LINKED_TEXT.format(app=APP_NAME)
    except OSError as error:
        return False, LINK_NOT_WRITTEN_TEXT.format(file=link_path, error=error)
    return True, UNLINKED_TEXT.format(app=APP_NAME, path=current or "(none named)")
