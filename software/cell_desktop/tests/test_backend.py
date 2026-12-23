"""The console's parts inside the desktop program: the order of the calls, the port, the single instance.
Stand-ins for the parts; the server is cell_live's real one on a port the system hands out. No robot, no camera,
never the console's own port."""

import json
import sys
import uuid
from pathlib import Path

import pytest

from cell_desktop import ports
from cell_desktop.backend import Backend, PortTaken, StartError, configured_address
from cell_desktop.single_instance import MUTEX_NAME, InstanceLock, find_window
from cell_desktop.tests.fakes import FakeApp, FakeRun, FakeServer
from cell_live.live_config import DEFAULT_LIVE_CONFIG_PATH, LiveConfigError


def fake_backend(log, port=8791):
    servers = []

    def make_server(poller, host, port, context=None):
        log.append(("make_server", host, port, context is not None))
        servers.append(FakeServer(log))
        return servers[-1]

    backend = Backend("some.json", port, make_app=lambda path: FakeApp(log=log), make_server=make_server)
    return backend, servers


def test_the_calls_are_those_of_cell_live_main_in_its_order():
    log = []
    backend, servers = fake_backend(log)
    backend.prepare()
    assert log == [("make_server", "127.0.0.1", 8791, True)]  # the port is opened before anything is started
    backend.start()
    assert servers[0].serving.wait(5.0) and backend.serving
    backend.close()
    assert log == [("make_server", "127.0.0.1", 8791, True), "app.start", "server.serve_forever",
                   "app.close", "server.shutdown", "server.server_close"]
    assert not backend.serving
    backend.close()  # a second close does nothing
    assert log.count("app.close") == 1 and log.count("server.server_close") == 1


def test_parts_that_were_built_but_never_started_are_only_closed():
    """server.shutdown() waits for the serve loop: it must not be called when that loop never ran."""
    log = []
    backend, _ = fake_backend(log)
    backend.prepare()
    backend.close()
    assert log == [("make_server", "127.0.0.1", 8791, True), "server.server_close"]
    backend.start()  # after close: nothing starts any more
    assert "app.start" not in log


def test_the_server_is_closed_even_when_stopping_the_parts_fails():
    log = []
    backend, _ = fake_backend(log)
    backend.prepare()
    backend.app.close = lambda: (_ for _ in ()).throw(RuntimeError("robot link broke"))
    backend.start()
    backend.close()
    assert log[-2:] == ["server.shutdown", "server.server_close"]


def test_a_settings_error_and_a_taken_port_come_out_as_words_for_the_operator():
    def bad_settings(path):
        raise LiveConfigError("v2.run_stage is missing from live_config.json")

    with pytest.raises(StartError, match="live_config.json error: v2.run_stage is missing"):
        Backend(None, 8791, make_app=bad_settings).prepare()

    def taken(poller, host, port, context=None):
        raise OSError(10048, "only one usage of each socket address")

    backend = Backend(None, 8791, make_app=lambda path: FakeApp(), make_server=taken)
    with pytest.raises(PortTaken, match="port 8791 could not be opened"):
        backend.prepare()
    backend.close()  # nothing to stop, and no error


def test_the_address_is_read_from_the_settings_file(tmp_path):
    raw = json.loads(DEFAULT_LIVE_CONFIG_PATH.read_text(encoding="utf-8"))  # read only
    raw["server"]["port"]["value"] = 8793
    path = tmp_path / "live_config.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert configured_address(path) == ("127.0.0.1", 8793)
    with pytest.raises(StartError, match="live_config.json error: cannot read"):
        configured_address(tmp_path / "missing.json")
    raw["server"]["port"]["value"] = "eighty"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(StartError, match="server.port is not a port number"):
        configured_address(path)


def test_with_the_real_server_the_console_answers_and_no_second_one_gets_the_port():
    """cell_live's own server around a stand-in app, on a free port: GET / is the console's page, GET /api/run is
    what ports.who_holds asks, a second backend on the port is refused, and after close the port is free."""
    port = ports.free_port()
    first = Backend(None, port, make_app=lambda path: FakeApp(run=FakeRun(state="IDLE")))
    first.prepare()
    first.start()
    try:
        assert ports.who_holds(port) == ports.CONSOLE
        page = ports.fetch(f"http://127.0.0.1:{port}/", 5.0).decode("utf-8")
        assert "<html" in page.lower()
        assert ports.port_is_free("127.0.0.1", port) is False
        assert ports.choose_port("127.0.0.1", port).reason == ports.OTHER_CONSOLE
        second = Backend(None, port, make_app=lambda path: FakeApp())
        with pytest.raises(PortTaken):
            second.prepare()
        second.close()
    finally:
        first.close()
    assert ports.port_is_free("127.0.0.1", port) is True


@pytest.mark.skipif(sys.platform != "win32", reason="the named mutex is Windows'")
def test_only_one_instance_holds_the_name():
    name = f"CrossPoint_test_{uuid.uuid4().hex}"
    first, second = InstanceLock(name), InstanceLock(name)
    assert first.acquire() is True
    assert second.acquire() is False
    first.release()
    assert second.acquire() is True
    second.release()


def test_the_installer_waits_on_the_same_mutex_name():
    script = Path(__file__).resolve().parents[2] / "installer" / "crosspoint.iss"
    if not script.is_file():
        pytest.skip("the installer script is not part of this copy")
    assert f"AppMutex={MUTEX_NAME}" in script.read_text(encoding="utf-8")


def test_the_setup_script_never_replaces_or_removes_the_users_data():
    """Settings and calibrations are written only where none exist and stay at an uninstall, the program's
    files leave them out, and the folder of the run logs is never removed."""
    script = Path(__file__).resolve().parents[2] / "installer" / "crosspoint.iss"
    if not script.is_file():
        pytest.skip("the installer script is not part of this copy")
    lines = script.read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if line.startswith("Source:") and "onlyifdoesntexist" in line]
    assert len(kept) == 3 and all("uninsneveruninstall" in line and "ignoreversion" not in line for line in kept)
    for data in (r"cell_live\live_config.json", r"cell_live\calibration\*.json", r"cell\calib3d_*.json"):
        assert sum(data in line for line in kept) == 1, data
    program = next(line for line in lines if line.startswith(r'Source: "{#AppDir}\cell\*"'))
    for left_out in (r"\testing\*", r"\software\cell_live\live_config.json", r"\software\cell_live\calibration\*.json", "calib3d_*.json"):
        assert left_out in program.split("Excludes:")[1], left_out
    assert r'Name: "{app}\cell\testing"; Flags: uninsneveruninstall' in lines
    assert "PrivilegesRequired=lowest" in lines and "CloseApplications=no" in lines


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' window list")
def test_a_window_title_nobody_has_is_not_found():
    assert find_window(f"no such window {uuid.uuid4().hex}") == 0
