"""The window's behaviour around the console's parts, with stand-ins for both: start behind the splash, the
refusal to close during a run, what the page may ask. No pywebview, no hardware."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from cell_desktop import closing, ports
from cell_desktop.backend import PortTaken, StartError
from cell_desktop.shell import MAIN, VIEWER, JsApi, Shell, StartPlan
from cell_desktop.tests.fakes import FakeApp, FakeBackend, FakeRun, FakeWindow
from cell_desktop.version import VERSION


def make_shell(plan=None, backends=None, rechoose=None):
    """A shell with a stand-in window. backends: port -> the FakeBackend (or the error its prepare raises)."""
    made, messages = [], []

    def make_backend(port):
        wanted = (backends or {}).get(port)
        backend = FakeBackend(port, prepare_error=wanted if isinstance(wanted, Exception) else None)
        made.append(backend)
        return backend

    plan = plan or StartPlan(Path("live_config.json"), port=8791, log_path=Path("logs/crosspoint.log"))
    shell = Shell(plan, make_backend, show_message=lambda text, kind: messages.append((kind, text)), rechoose=rechoose)
    shell.window = FakeWindow()
    return shell, made, messages


def test_start_shows_the_version_starts_the_parts_and_then_loads_the_console():
    shell, made, _ = make_shell()
    shell.start()
    assert shell.window.said("setVersion") == [f"CrossPoint {VERSION}"]
    assert len(shell.window.said("setStatus")) == 2
    assert made[0].calls == ["prepare", "start"] and made[0].port == 8791
    assert shell.window.urls == ["http://127.0.0.1:8791/"]
    assert shell.failed == "" and shell.exit_code() == 0 and shell.window.said("setError") == []


def test_settings_that_cannot_be_read_are_shown_with_the_log_file_and_nothing_starts():
    shell, made, _ = make_shell(backends={8791: StartError("live_config.json error: v2.run_stage is missing")})
    shell.start()
    error, = shell.window.said("setError")
    assert "v2.run_stage is missing" in error and "crosspoint.log" in error and "live_config.json" in error
    assert made[0].calls == ["prepare"] and shell.window.urls == [] and shell.backend is None
    assert shell.exit_code() == 1


def test_an_error_known_before_the_window_opened_is_shown_and_no_backend_is_made():
    plan = StartPlan(Path("missing.json"), error="live_config.json error: cannot read missing.json", log_path=Path("a.log"))
    shell, made, _ = make_shell(plan=plan)
    shell.start()
    assert made == [] and "cannot read missing.json" in shell.window.said("setError")[0]


def test_any_other_fault_while_starting_is_shown_too():
    shell, _, _ = make_shell(backends={8791: RuntimeError("camera library broke")})
    shell.start()
    assert "RuntimeError: camera library broke" in shell.window.said("setError")[0] and shell.exit_code() == 1


def test_a_port_taken_in_the_last_moment_by_another_program_moves_the_console():
    shell, made, _ = make_shell(backends={8791: PortTaken("port 8791 could not be opened")},
                                rechoose=lambda: ports.PortChoice(50123, ports.MOVED, 8791))
    shell.start()
    assert [backend.port for backend in made] == [8791, 50123]
    assert made[1].calls == ["prepare", "start"] and shell.window.urls == ["http://127.0.0.1:50123/"]


@pytest.mark.parametrize("reason, words", [(ports.OTHER_CONSOLE, "Only one console may run"),
                                           (ports.NO_ANSWER, "does not answer")])
def test_a_port_taken_in_the_last_moment_by_a_console_starts_nothing(reason, words):
    shell, made, _ = make_shell(backends={8791: PortTaken("port 8791 could not be opened")},
                                rechoose=lambda: ports.PortChoice(None, reason, 8791))
    shell.start()
    assert len(made) == 1 and made[0].calls == ["prepare"]
    assert words in shell.window.said("setError")[0] and shell.window.urls == []


def test_a_window_closed_while_the_parts_were_built_starts_nothing():
    shell, made, _ = make_shell()
    assert shell.on_closing() is True  # no backend yet: the window may close
    shell.start()
    assert made[0].calls == ["prepare", "close"] and shell.window.urls == [] and shell.backend is None


def test_a_window_that_is_gone_does_not_break_the_start():
    shell, made, _ = make_shell()
    shell.window = FakeWindow(fail_js=True)
    shell.start()
    assert made[0].calls == ["prepare", "start"]


def test_closing_is_refused_while_a_run_is_active_with_a_message_and_no_way_round():
    shell, made, messages = make_shell()
    shell.start()
    made[0].app = FakeApp(run=FakeRun(active=True, state="PAUSED"))
    assert shell.on_closing() is False
    (kind, text), = messages
    assert kind == "warning" and text == closing.RUN_ACTIVE_TEXT
    assert "A run is active" in text and "Run screen (Abort) before closing" in text
    assert not any(word in text.lower() for word in ("force", "anyway", "close now"))
    assert made[0].calls == ["prepare", "start"]  # nothing was stopped
    shell.finish(wait_s=0.1)  # the test's own tidy-up


def test_closing_is_allowed_without_a_run_and_finish_stops_the_parts_once():
    shell, made, messages = make_shell()
    shell.start()
    assert shell.on_closing() is True and messages == []
    shell.on_closed()
    shell.finish(wait_s=0.1)
    assert made[0].calls == ["prepare", "start", "close"]


def test_finish_does_not_wait_for_a_start_that_never_began():
    shell, made, _ = make_shell()
    shell.finish(wait_s=30.0)  # returns at once
    assert made == []


def test_a_run_that_is_just_starting_refuses_like_an_active_one():
    """From Start until the run's first step (about 2 s) the robots are opened and enabled: active is still false."""
    starting = FakeApp(run=FakeRun(active=False, starting=True))
    assert closing.run_is_active(starting) is True
    assert closing.close_refusal(starting) == closing.RUN_ACTIVE_TEXT


@pytest.mark.parametrize("name", ["M1 Pro", "Nova 2"])
def test_a_robot_held_by_the_calibration_screen_refuses_and_is_named(name):
    app = FakeApp()
    app.calibration = SimpleNamespace(holding=True, held=SimpleNamespace(name=name))
    assert closing.held_robot(app) == name
    assert closing.close_refusal(app) == f"The Calibration screen holds the {name}: press Let go there before closing."
    shell, made, messages = make_shell()
    shell.start()
    made[0].app = app
    assert shell.on_closing() is False and messages == [("warning", closing.close_refusal(app))]
    assert made[0].calls == ["prepare", "start"]  # nothing was stopped, the robot is still held
    app.calibration = SimpleNamespace(holding=False, held=None)  # the operator pressed Let go
    assert shell.on_closing() is True
    shell.finish(wait_s=0.1)


def test_a_run_comes_before_the_held_robot_and_a_hold_without_a_name_still_refuses():
    app = FakeApp(run=FakeRun(active=True))
    app.calibration = SimpleNamespace(holding=True, held=SimpleNamespace(name="M1 Pro"))
    assert closing.close_refusal(app) == closing.RUN_ACTIVE_TEXT
    let_go_meanwhile = FakeApp()
    let_go_meanwhile.calibration = SimpleNamespace(holding=True, held=None)
    assert closing.close_refusal(let_go_meanwhile) == "The Calibration screen holds the robot: press Let go there before closing."
    assert closing.held_robot(SimpleNamespace(run=None)) == ""  # a backend without the Calibration screen


def test_a_hold_that_cannot_be_read_keeps_the_window_open():
    class Broken:
        @property
        def holding(self):
            raise RuntimeError("session lock")

    app = FakeApp()
    app.calibration = Broken()
    refusal = closing.close_refusal(app)
    assert refusal.startswith("CrossPoint cannot tell whether a run is active or a robot is held (RuntimeError: session lock)")


def test_run_state_that_cannot_be_read_keeps_the_window_open():
    class Broken:
        @property
        def active(self):
            raise RuntimeError("no controller")

    assert closing.close_refusal(FakeApp(run=Broken())).startswith("CrossPoint cannot tell whether a run is active")
    assert closing.close_refusal(None) == ""  # the console's parts never started
    assert closing.close_refusal(FakeApp(run=FakeRun(active=False))) == ""
    assert closing.run_is_active(FakeApp(run=FakeRun(active=True))) is True


def test_the_page_is_told_what_it_runs_in():
    plan = StartPlan(Path("live_config.json"), port=8791, root=Path("C:/project"), root_kind="project folder")
    shell, _, _ = make_shell(plan=plan)
    assert JsApi(shell).app_info() == {"name": "CrossPoint", "version": VERSION, "desktop": True,
                                       "root": str(Path("C:/project")), "root_kind": "project folder"}
    assert [name for name in dir(JsApi) if not name.startswith("_")] == ["app_info", "open_viewer", "toggle_fullscreen"]


def test_the_viewer_is_a_second_window_on_the_live_screen_and_only_one():
    shell, _, _ = make_shell()
    opened = []

    def make_viewer(url, api):
        opened.append((url, api))
        return FakeWindow()

    shell.make_viewer = make_viewer
    assert JsApi(shell).open_viewer()["opened"] is False  # the console is not running yet
    shell.start()
    assert JsApi(shell).open_viewer() == {"opened": True, "new": True}
    assert opened[0][0] == "http://127.0.0.1:8791/?viewer=1#/show" and opened[0][1]._window_name == VIEWER
    viewer = shell.viewer
    assert JsApi(shell).open_viewer() == {"opened": True, "new": False}
    assert len(opened) == 1 and viewer.calls == ["restore", "show"]
    viewer.events.closed.fire()  # the operator closed it
    assert shell.viewer is None
    assert JsApi(shell).open_viewer()["new"] is True and len(opened) == 2


def test_fullscreen_is_toggled_on_the_window_that_asked():
    shell, _, _ = make_shell()
    shell.make_viewer = lambda url, api: FakeWindow()
    shell.start()
    JsApi(shell).open_viewer()
    assert JsApi(shell, MAIN).toggle_fullscreen() == {"ok": True}
    assert JsApi(shell, VIEWER).toggle_fullscreen() == {"ok": True}
    assert shell.window.calls == ["toggle_fullscreen"] and shell.viewer.calls == ["toggle_fullscreen"]


def test_closing_the_main_window_takes_the_viewer_with_it():
    shell, _, _ = make_shell()
    shell.make_viewer = lambda url, api: FakeWindow()
    shell.start()
    JsApi(shell).open_viewer()
    viewer = shell.viewer
    shell.on_closed()
    assert viewer.calls == ["destroy"]
