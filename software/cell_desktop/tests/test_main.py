"""The command line and what is decided before a window opens. Temp settings files with a port the system hands
out; no window, no backend, no message box (the native calls are replaced)."""

import json
from pathlib import Path

import pytest

from cell_desktop import __main__ as main_module
from cell_desktop import paths, ports
from cell_live.live_config import DEFAULT_LIVE_CONFIG_PATH, REPO_ROOT

REPO = paths.RootChoice(REPO_ROOT, paths.PROJECT, paths.FROM_REPO)


def settings_file(tmp_path: Path, port: int) -> Path:
    raw = json.loads(DEFAULT_LIVE_CONFIG_PATH.read_text(encoding="utf-8"))  # read only
    raw["server"]["port"]["value"] = port
    raw["dobot"]["ip"]["value"] = raw["nova"]["ip"]["value"] = "127.0.0.1"
    path = tmp_path / "live_config.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


@pytest.fixture
def messages(monkeypatch):
    shown = []
    monkeypatch.setattr(main_module.native, "message_box", lambda text, kind="info", **more: shown.append((kind, text)))
    return shown


def test_paths_on_the_command_line_are_made_absolute_before_the_working_folder_changes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    args = main_module.parse_args(["--config", "my.json", "--self-test", "out/report.json", "--port", "8794"])
    assert args.config == str(tmp_path / "my.json") and args.self_test == str(tmp_path / "out" / "report.json")
    assert args.port == 8794 and not args.debug and not args.unlink_project and args.link_project is None


def test_wrong_arguments_end_with_code_2():
    with pytest.raises(SystemExit) as stopped:
        main_module.parse_args(["--no-such-option"])
    assert stopped.value.code == main_module.EXIT_USAGE == 2


def test_the_exit_codes_are_the_documented_ones():
    assert (main_module.EXIT_OK, main_module.EXIT_START_FAILED, main_module.EXIT_USAGE, main_module.EXIT_ALREADY_RUNNING,
            main_module.EXIT_OTHER_CONSOLE, main_module.EXIT_NO_WINDOW, main_module.EXIT_PORT_SILENT) == (0, 1, 2, 3, 4, 5, 6)


def test_the_plan_takes_the_port_of_the_settings_file_when_it_is_free(tmp_path):
    port = ports.free_port()
    args = main_module.parse_args(["--config", str(settings_file(tmp_path, port))])
    plan, choice = main_module.start_plan(args, tmp_path / "a.log", REPO)
    assert (plan.host, plan.port, plan.error) == ("127.0.0.1", port, "")
    assert choice == ports.PortChoice(port, ports.CONFIGURED, port)
    assert (plan.root, plan.root_kind, plan.log_path) == (REPO_ROOT, "project folder", tmp_path / "a.log")


def test_the_port_on_the_command_line_comes_before_the_settings(tmp_path):
    in_file, asked = ports.free_port(), ports.free_port()
    args = main_module.parse_args(["--config", str(settings_file(tmp_path, in_file)), "--port", str(asked)])
    assert main_module.start_plan(args, None, REPO)[0].port == asked


def test_settings_that_cannot_be_read_give_a_plan_with_the_words_and_no_port(tmp_path):
    args = main_module.parse_args(["--config", str(tmp_path / "missing.json")])
    plan, choice = main_module.start_plan(args, None, REPO)
    assert choice is None and plan.port is None
    assert plan.error.startswith("live_config.json error: cannot read") and plan.config_path == tmp_path / "missing.json"


def test_a_cell_live_from_another_place_than_the_root_starts_nothing(tmp_path):
    """The safety of the linked project folder: settings and code must come from the one root that is shown."""
    elsewhere = paths.RootChoice(tmp_path, paths.OWN_COPY, paths.FROM_OWN_COPY)
    args = main_module.parse_args(["--config", str(settings_file(tmp_path, ports.free_port()))])
    plan, choice = main_module.start_plan(args, None, elsewhere)
    assert choice is None and plan.port is None and "cell_live was loaded from another place" in plan.error


def test_linking_and_unlinking_only_change_the_link_file_and_say_so(tmp_path, monkeypatch, messages):
    link = tmp_path / "CrossPoint" / "project_folder.txt"
    monkeypatch.setattr(main_module.paths, "link_file", lambda: link)
    assert main_module.link_action(main_module.parse_args(["--link-project", str(REPO_ROOT / "no_such_folder")])) == 2
    assert not link.exists() and messages[-1][0] == "error" and "cannot be linked" in messages[-1][1]
    project = tmp_path / "project"
    for needed in paths.NEEDED_IN_A_PROJECT:
        (project / needed).parent.mkdir(parents=True, exist_ok=True)
        (project / needed).write_text("", encoding="utf-8")
    assert main_module.link_action(main_module.parse_args(["--link-project", str(project)])) == 0
    assert paths.read_link(link) == str(project.resolve())
    assert messages[-1] == ("info", messages[-1][1]) and "CrossPoint now uses the project folder" in messages[-1][1]
    assert main_module.link_action(main_module.parse_args(["--unlink-project"])) == 0
    assert not link.exists() and "no longer uses the project folder" in messages[-1][1]
