"""The console says when it runs an older program than the disk holds (freshness.py). No hardware, no network.

3 Dec 2026 at the lab: the console had been started at 15:06, the conveyor switches were added to its files at
15:17. The page, read from disk, showed the new buttons; the running program did not know them and still used the
settings it had loaded. Nothing on the screen said why."""

import os
from pathlib import Path
from types import SimpleNamespace

from cell_live import api_routes
from cell_live.freshness import CHECK_EVERY_S, StartedFrom, newest_change
from cell_live.server import restart_words
from cell_live.tests.web_fakes import context

WEB = Path(__file__).resolve().parents[1] / "web"


class Clock:
    def __init__(self, now_s):
        self.now_s = now_s

    def __call__(self):
        return self.now_s


def program(tmp_path, started_s=1000.0):
    """A small stand-in for the program folder and its settings file, all older than the start."""
    folder = tmp_path / "cell_live"
    (folder / "control").mkdir(parents=True)
    (folder / "tests").mkdir()
    files = [folder / "app.py", folder / "control" / "idle_stop.py", folder / "tests" / "test_app.py", tmp_path / "live_config.json"]
    for path in files:
        path.write_text("x", encoding="utf-8")
        os.utime(path, (started_s - 100, started_s - 100))
    clock = Clock(started_s)
    return StartedFrom(tmp_path / "live_config.json", folder, clock), clock, folder


def test_nothing_is_said_while_the_program_is_what_the_disk_holds(tmp_path):
    started, clock, folder = program(tmp_path)
    assert started.restart_needed() == ""
    clock.now_s += 600
    assert started.restart_needed() == "" and newest_change(folder)[1] in ("app.py", "control/idle_stop.py")


def test_a_program_file_changed_after_the_start_asks_for_a_restart_and_names_the_file(tmp_path):
    started, clock, folder = program(tmp_path)
    os.utime(folder / "control" / "idle_stop.py", (1660.0, 1660.0))
    clock.now_s = 1700.0
    words = started.restart_needed()
    assert words.startswith("RESTART NEEDED: the program file control/idle_stop.py changed at ")
    assert "It still runs the old program: stop it (Ctrl+C) and start python -m cell_live again." in words


def test_a_changed_test_file_is_not_the_program_and_the_answer_is_kept_for_a_few_seconds(tmp_path):
    started, clock, folder = program(tmp_path)
    os.utime(folder / "tests" / "test_app.py", (1660.0, 1660.0))
    clock.now_s = 1700.0
    assert started.restart_needed() == ""
    os.utime(folder / "app.py", (1701.0, 1701.0))
    clock.now_s = 1700.0 + CHECK_EVERY_S - 1
    assert started.restart_needed() == ""  # not looked at again yet
    clock.now_s = 1700.0 + CHECK_EVERY_S + 1
    assert "app.py" in started.restart_needed()


def test_a_settings_file_written_by_hand_is_noticed_and_a_settings_save_through_the_console_is_not(tmp_path):
    started, clock, _folder = program(tmp_path)
    os.utime(tmp_path / "live_config.json", (1500.0, 1500.0))
    clock.now_s = 1600.0
    assert "live_config.json changed on disk at " in started.restart_needed()
    started.settings_loaded()  # the console read the file again (LiveApp.reload after a save)
    assert started.restart_needed() == ""


def test_the_page_gets_the_words_with_the_component_list_and_with_every_heartbeat():
    plain = context()
    code, reply = api_routes.handle_get(plain, "/api/components")
    assert code == 200 and reply["restart_needed"] == "" and restart_words(plain) == ""
    stale = context(restart_needed=lambda: "RESTART NEEDED: the program file app.py changed at 15:17")
    assert api_routes.handle_get(stale, "/api/components")[1]["restart_needed"].startswith("RESTART NEEDED")
    assert restart_words(stale).startswith("RESTART NEEDED") and restart_words(SimpleNamespace()) == ""
    api_js, app_js = (WEB / "js" / "api.js").read_text(encoding="utf-8"), (WEB / "js" / "app.js").read_text(encoding="utf-8")
    assert api_js.count('store.restartNeeded = ') == 2 and 'restart.classList.toggle("hidden", !store.restartNeeded || !store.connected);' in app_js
    assert '<div id="restart" class="banner banner-warn hidden" role="alert"></div>' in (WEB / "index.html").read_text(encoding="utf-8")


def test_the_real_console_object_answers_for_its_own_files():
    from cell_live.app import LiveApp

    assert "restart_needed" in LiveApp.__dict__ and "self.started_from.settings_loaded()" in Path(
        api_routes.__file__).with_name("app.py").read_text(encoding="utf-8")
