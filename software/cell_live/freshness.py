"""Has this program changed on disk since it was started? Standard library only.

The console is often left running while its files change (a pull, an edit, a settings file written by hand).
The page is read from disk on every request, the Python code and live_config.json only at the start. Then the page
can show a control the running program does not know, or a setting it does not use. restart_needed() says so in
words, and the page shows them on every screen (web/index.html, the banner under the top bar).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

FOLDER = Path(__file__).parent
CHECK_EVERY_S = 5.0  # the files are looked at this often at most


def _clock_words(time_s: float) -> str:
    return time.strftime("%H:%M", time.localtime(time_s))


def newest_change(folder: Path) -> tuple[float, str]:
    """(modification time, name) of the newest .py file of the program. Its tests are not part of the program."""
    newest = (0.0, "")
    for path in folder.rglob("*.py"):
        if "tests" in path.parts or "__pycache__" in path.parts:
            continue
        try:
            changed_s = path.stat().st_mtime
        except OSError:
            continue
        if changed_s > newest[0]:
            newest = (changed_s, path.relative_to(folder).as_posix())
    return newest


class StartedFrom:
    """What was on disk when the program started, and when its settings file was last loaded."""

    def __init__(self, config_path: Path, folder: Path = FOLDER, clock: Callable[[], float] = time.time) -> None:
        self.folder, self.config_path, self.clock = folder, Path(config_path), clock
        self.started_s = clock()
        self.settings_loaded_s = self.started_s
        self._checked_s, self._words = 0.0, ""

    def settings_loaded(self) -> None:
        """Call after live_config.json was read again (a Settings save rebuilds the program's parts)."""
        self.settings_loaded_s, self._checked_s = self.clock(), 0.0

    def restart_needed(self) -> str:
        """'' while the running program is what the disk holds; otherwise what changed and what to do."""
        now_s = self.clock()
        if now_s - self._checked_s < CHECK_EVERY_S:
            return self._words
        self._checked_s, self._words = now_s, ""
        changed_s, name = newest_change(self.folder)
        try:
            settings_s = self.config_path.stat().st_mtime
        except OSError:
            settings_s = 0.0
        if changed_s > self.started_s:
            what = f"the program file {name} changed at {_clock_words(changed_s)}"
        elif settings_s > self.settings_loaded_s:
            what = f"{self.config_path.name} changed on disk at {_clock_words(settings_s)}"
        else:
            return ""
        self._words = (f"RESTART NEEDED: {what}, after this console was started at {_clock_words(self.started_s)}. It still runs "
                       "the old program: stop it (Ctrl+C) and start python -m cell_live again.")
        return self._words
