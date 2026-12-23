"""Where the files are, installed and from the repo, and where the log goes. No window, no hardware."""

import sys
import time
from pathlib import Path

from cell_desktop import logs, native, paths
from cell_desktop.version import APP_NAME, VERSION


def test_name_and_version():
    assert APP_NAME == "CrossPoint"
    assert VERSION.count(".") == 2 and all(part.isdigit() for part in VERSION.split("."))


def test_from_the_repo_the_own_files_are_two_folders_above_the_package(tmp_path):
    package_file = tmp_path / "repo" / "software" / "cell_desktop" / "paths.py"
    assert paths.own_root(frozen=False, package_file=package_file) == (tmp_path / "repo").resolve()


def test_installed_the_own_files_are_the_cell_folder_beside_the_exe(tmp_path):
    exe = tmp_path / "Programs" / "CrossPoint" / "CrossPoint.exe"
    assert paths.own_root(frozen=True, executable=exe) == (tmp_path / "Programs" / "CrossPoint" / "cell").resolve()


def test_this_repo_is_seen_as_development_and_agrees_with_cell_live():
    from cell_live.live_config import DEFAULT_LIVE_CONFIG_PATH, REPO_ROOT

    choice = paths.chosen_root()
    root = choice.root
    assert not paths.is_frozen()
    assert root == REPO_ROOT == paths.own_root()
    assert (choice.kind, choice.source, choice.notice, choice.error) == (paths.PROJECT, paths.FROM_REPO, "", "")
    assert paths.default_config_path(root) == DEFAULT_LIVE_CONFIG_PATH
    assert paths.layout_problem(root, REPO_ROOT) == ""


def test_the_installed_layout_keeps_cell_lives_own_root_rule(tmp_path):
    """REPO_ROOT in cell_live is parents[2] of live_config.py; installed, that must be the cell folder."""
    root = paths.own_root(frozen=True, executable=tmp_path / "CrossPoint.exe")
    live_config_py = paths.software_dir(root) / "cell_live" / "live_config.py"
    assert live_config_py.parents[2] == root
    assert paths.desktop_logs_dir(root) == root / "testing" / "desktop_logs"
    assert paths.default_config_path(root) == root / "software" / "cell_live" / "live_config.json"


def test_a_cell_live_from_another_place_is_named(tmp_path):
    words = paths.layout_problem(tmp_path / "a", tmp_path / "b")
    assert "another place" in words and str((tmp_path / "b").resolve()) in words


def test_the_users_own_folder_holds_the_window_storage_and_the_fallback_log(tmp_path):
    assert paths.webview_storage_dir(str(tmp_path)) == tmp_path / "CrossPoint" / "webview"
    assert paths.fallback_logs_dir(str(tmp_path)) == tmp_path / "CrossPoint" / "desktop_logs"
    assert paths.user_data_dir("").name == "CrossPoint"  # no LOCALAPPDATA: the temp folder


def test_the_splash_and_the_icon_are_in_the_package():
    assert paths.splash_file().is_file() and paths.icon_file().is_file()
    splash = paths.splash_file().read_text(encoding="utf-8")
    assert all(f"function {name}(" in splash for name in ("setStatus", "setVersion", "setError"))


def test_a_log_name_carries_the_time_and_the_process():
    moment = time.strptime("2026-12-13 14:05:09", "%Y-%m-%d %H:%M:%S")
    assert logs.log_name(moment, 4242) == "crosspoint_20261213_140509_4242.log"


def test_only_the_newest_logs_are_kept_and_other_files_are_left(tmp_path):
    for hour in range(6):
        (tmp_path / f"crosspoint_20261213_1{hour}0000_1.log").write_text("x", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("mine", encoding="utf-8")
    removed = logs.prune(tmp_path, keep=2)
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "crosspoint_20261213_140000_1.log", "crosspoint_20261213_150000_1.log", "notes.txt"]
    assert len(removed) == 4


def test_the_log_goes_to_the_fallback_folder_when_the_first_cannot_be_made(tmp_path):
    blocked = tmp_path / "a_file"
    blocked.write_text("not a folder", encoding="utf-8")
    path, stream = logs.open_log(blocked / "desktop_logs", tmp_path / "fallback")
    stream.write("line\n")
    stream.close()
    assert path.parent == tmp_path / "fallback" and path.read_text(encoding="utf-8") == "line\n"


def test_start_sends_prints_to_the_file_and_gives_them_back(tmp_path):
    before = sys.stdout, sys.stderr
    try:
        path = logs.start(tmp_path / "testing" / "desktop_logs", to_terminal=False)
        print("to the log")
        print("an error", file=sys.stderr)
        sys.stdout.flush()
        streams = sys.stdout, sys.stderr
    finally:
        sys.stdout, sys.stderr = before
    import faulthandler

    faulthandler.disable()  # it was pointed at the file that is closed next
    streams[0].log_stream.close()
    text = path.read_text(encoding="utf-8")
    assert "to the log" in text and "an error" in text
    assert path.parent == tmp_path / "testing" / "desktop_logs"


def test_every_line_of_the_file_begins_with_its_time_and_the_terminal_gets_the_plain_text(tmp_path):
    class Terminal:
        text = ""

        def write(self, text):
            self.text += text

    terminal, times = Terminal(), iter(["10:00:01", "10:00:02", "10:00:03", "10:00:04", "10:00:05"])
    with open(tmp_path / "log.txt", "w", encoding="utf-8") as stream:
        tee = logs.Tee(stream, terminal, clock=lambda: next(times))
        for text in ("first\n", "a line in ", "two parts\n", "", "two\nlines\n"):
            tee.write(text)
    assert (tmp_path / "log.txt").read_text(encoding="utf-8") == (
        "10:00:01 first\n10:00:02 a line in two parts\n10:00:04 two\n10:00:04 lines\n")
    assert terminal.text == "first\na line in two parts\ntwo\nlines\n"
    assert len(logs.time_of_day()) == 8


def test_a_terminal_that_is_gone_does_not_stop_a_print(tmp_path):
    class Gone:
        def write(self, text):
            raise OSError("closed")

    with open(tmp_path / "log.txt", "w", encoding="utf-8") as stream:
        tee = logs.Tee(stream, Gone())
        assert tee.write("kept") == 4
        tee.flush()
        assert tee.console_stream is None and not tee.isatty()
    assert (tmp_path / "log.txt").read_text(encoding="utf-8") == "kept"


def test_the_window_has_its_size_when_the_screen_holds_it():
    assert native.window_plan(1920, 1040) == native.WindowPlan(1440, 900, False)
    assert native.window_plan(1440, 900) == native.WindowPlan(1440, 900, False)


def test_on_a_smaller_screen_the_window_starts_maximised_and_never_under_its_minimum():
    assert native.window_plan(1536, 816) == native.WindowPlan(1440, 816, True)  # a 1920 x 1080 screen at 125 %
    assert native.window_plan(1280, 680) == native.WindowPlan(1280, 700, True)
    assert native.window_plan(1024, 600) == native.WindowPlan(1100, 700, True)
    assert native.MIN_SIZE_PX == (1100, 700) and native.BACKGROUND == "#0b0e14"


def test_the_work_area_is_a_real_size():
    width_px, height_px = native.work_area_px()
    assert width_px >= 640 and height_px >= 400


def test_the_package_files_stay_under_300_lines():
    package = Path(paths.__file__).resolve().parent
    long_files = {path.name: count for path in package.rglob("*.py")
                  if (count := len(path.read_text(encoding="utf-8").splitlines())) >= 300}
    assert not long_files
