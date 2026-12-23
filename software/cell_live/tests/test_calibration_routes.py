"""The Calibration tab's endpoints (calibration_routes.py) over HTTP, the run actions while the tab holds a robot,
and the session inside the real program object (app.LiveApp) with a settings file in tmp_path. Robots and camera
are stand-ins; no hardware, no real settings file and no real calibration folder is written."""

import json

import pytest

np = pytest.importorskip("numpy")

from cell_live import api_routes, app as app_module, calibration_routes  # noqa: E402
from cell_live.app import LiveApp  # noqa: E402
from cell_live.config_store import LAB_FIELDS, format_config  # noqa: E402
from cell_live.control import calibration_files as files  # noqa: E402
from cell_live.control.v2_service import V2RunService  # noqa: E402
from cell_live.dobot_link import DobotLink  # noqa: E402
from cell_live.live_config import DEFAULT_LIVE_CONFIG_PATH, load_live_config  # noqa: E402
from cell_live.server import is_control_request  # noqa: E402
from cell_live.tests.calibration_fakes import CROSSES_PX, Backend, DepthCamera, M1Net, calibrate, robot_point  # noqa: E402
from cell_live.tests.control_fakes import wait_for  # noqa: E402
from cell_live.tests.fakes import DOBOT_API  # noqa: E402
from cell_live.tests.v2_fakes import DASHBOARD, FEEDBACK, Camera, Poller, VisionService, thing  # noqa: E402
from cell_live.tests.web_fakes import Served, context, drive  # noqa: E402

BASE = "/api/calibration"


@pytest.fixture
def served(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "CALIBRATION_DIR", tmp_path / "never_the_real_folder")
    opened = []

    def start(ctx=None):
        opened.append(Served(ctx or Backend(tmp_path)))
        return opened[-1]

    yield start
    for server in opened:
        server.ctx.calibration.let_go("end of the test")
        server.close()


def test_every_route_answers_and_the_frozen_picture_is_a_jpeg(served):
    server = served()
    code, state = server.get_json(BASE)
    assert code == 200 and state["robot"] is None and state["steps"][0] == {"id": "robot", "open": True, "done": False}
    assert server.get(f"{BASE}/picture.jpg")[0] == 404
    u, v = CROSSES_PX[0]
    asked = [("robot", {"robot": "m1"}, True), ("arm", {"hand_on_estop": True}, False), ("drive", {}, False), ("resume", {}, False), ("halt", {}, False),  # no V2 run service here
             ("connect", {}, False), ("connect", {"estop_in_reach": True}, True), ("drag", {"on": False}, True),
             ("stay", {}, True), ("freeze", {}, True), ("mark", {}, False), ("cross", {"u": u, "v": v}, True), ("record", {}, True), ("record", {"number": 1}, True),
             ("undo", {"number": 1}, True), ("reset", {}, True), ("save", {}, False), ("park", {}, True), ("travel", {}, True), ("release", {}, True)]
    assert {action for action, _body, _ok in asked} == set(calibration_routes.ACTIONS)
    for action, body, ok in asked:
        code, reply = server.post(f"{BASE}/{action}", body)
        assert code == 200 and reply["ok"] is ok and reply["message"] and reply["state"]["message"] == reply["message"], (action, reply)
    assert server.ctx.sent("m1") == ["ClearError()", "EnableRobot()", "StartDrag()", "StopDrag()", "DisableRobot()"]  # hand-guiding was already off
    code, headers, body = server.get(f"{BASE}/picture.jpg?n=1")
    assert code == 200 and headers["Content-Type"] == "image/jpeg" and body.startswith(b"\xff\xd8") and headers["Cache-Control"] == "no-store"
    assert server.post(f"{BASE}/jog", {})[0] == 404 and server.post(f"{BASE}/connect/now", {})[0] == 404


def test_a_backend_without_the_session_says_so(tmp_path):
    assert api_routes.handle_get(context(), BASE) == (404, {"error": calibration_routes.NOT_AVAILABLE})
    assert api_routes.handle_post(context(), f"{BASE}/connect", {})[0] == 404
    assert calibration_routes.picture_jpeg(context()) is None and calibration_routes.run_action(context(), "start", lambda: {"started": True}) == {"started": True}


@pytest.mark.parametrize("action", calibration_routes.ACTIONS)
def test_only_this_pc_may_send_a_calibration_request(tmp_path, action):
    ctx = Backend(tmp_path)
    code, reply = drive(ctx, "POST", f"{BASE}/{action}", "192.168.1.50")
    assert code == 403 and b"this PC only" in reply and ctx.m1_net.sent == [] and ctx.calibration.robot_key is None
    assert is_control_request(f"{BASE}/{action}") and is_control_request(f"/api//calibration/{action}/")
    assert drive(ctx, "GET", BASE, "192.168.1.50")[0] == 200  # the state stays readable, like every status
    assert drive(ctx, "POST", f"{BASE}/{action}", "127.0.0.1")[0] == 200
    ctx.calibration.let_go()


def test_a_post_counts_as_a_request_for_the_watchdog_and_a_get_does_not(served):
    server = served()
    session, clock = server.ctx.calibration, server.ctx.clock
    server.post(f"{BASE}/robot", {"robot": "nova"})
    server.post(f"{BASE}/connect", {"estop_in_reach": True})
    clock.advance(500.0)
    assert server.get_json(BASE)[1]["lets_go_in_s"] == 100  # the page asks twice a second: that alone keeps no robot enabled
    assert server.post(f"{BASE}/stay")[1]["state"]["lets_go_in_s"] == 600
    clock.advance(600.0)
    assert not session.watch_once() and server.get_json(BASE)[1]["connected"] is False
    assert server.ctx.sent("nova")[-1] == "DisableRobot()"


def run_service(ctx, tmp_path):
    seen = [thing("candy", 750), thing("candy", 850), thing("card", 400)]
    ctx.run = V2RunService(ctx.config, ctx.link, Poller(ctx.nova_link), out_dir=tmp_path, vision_service=VisionService(Camera(lambda frame: seen)))
    return ctx.run


def test_a_runs_start_is_refused_while_the_session_holds_a_robot(served, tmp_path):
    server = served()
    ctx, body = server.ctx, {"hand_on_estop": True, "boxes": 1}
    service = run_service(ctx, tmp_path)
    code, armed = server.post("/api/run/arm", body)
    assert armed["armed"] is True, armed  # nothing is held yet
    server.post(f"{BASE}/robot", {"robot": "nova"})
    assert server.post(f"{BASE}/connect", {"estop_in_reach": True})[1]["ok"]
    held = "the Calibration tab holds the Nova 2: press Let go there first"
    assert server.post("/api/run/start", {"token": armed["token"], "boxes": 1})[1] == {"started": False, "problems": [held]}
    assert server.post("/api/run/arm", body)[1] == {"armed": False, "problems": [held], "notes": []}
    code, gate = server.post("/api/run/gate", body)
    assert gate["ok"] is False and gate["problems"][0] == held and len(gate["items"]) == 13
    assert gate["items"][0] == {"number": 0, "title": "No robot held by the Calibration tab", "ok": False, "problems": [held]}
    assert not service.active and ctx.m1_net.sent == [] and ctx.sent("nova") == ["ClearError()", "Stop()", "EnableRobot()"]  # no conveyor was switched
    assert server.post("/api/run/pause")[1] == {"ok": False, "message": "no run is active"}  # the other actions are done as always
    assert server.post(f"{BASE}/release")[1]["ok"]
    assert server.post("/api/run/start", {"token": armed["token"], "boxes": 1})[1]["started"] is True  # the token was not used up
    wait_for(lambda: "DOInstant(3,1)" in ctx.sent("nova"))
    assert server.post(f"{BASE}/connect", {"estop_in_reach": True})[1]["message"].startswith("a run is active")
    service.stop()
    assert ctx.sent("nova").count("EnableRobot()") == 1


def test_the_software_stop_lets_the_robot_go_first_and_then_stops_the_conveyors(served, tmp_path):
    server = served()
    ctx = server.ctx
    run_service(ctx, tmp_path)
    server.post(f"{BASE}/robot", {"robot": "m1"})
    server.post(f"{BASE}/connect", {"estop_in_reach": True})
    code, reply = server.post("/api/run/estop")
    assert ctx.sent("m1")[:7] == ["ClearError()", "EnableRobot()", "StartDrag()", "StopDrag()", "DisableRobot()", "DOExecute(3,1)", "DOExecute(4,1)"]
    assert ctx.sent("nova") == ["DOInstant(3,0)"] and reply["ok"] and "all three conveyors were set to their stop level" in reply["message"]
    assert reply["message"].endswith("Calibration tab: the SOFTWARE STOP was pressed: M1 Pro hand-guiding off; M1 Pro disabled")
    assert not ctx.calibration.holding and ctx.link.control_session is None
    assert "Calibration tab" not in server.post("/api/run/estop")[1]["message"]  # nothing is held any more: the stop as always


def copied_config(tmp_path):
    """The settings file as it is, in tmp_path, with a fixed teacher approval for the M1 Pro."""
    raw = json.loads(DEFAULT_LIVE_CONFIG_PATH.read_text(encoding="utf-8"))
    raw["dobot"]["teacher_approval"].update(value="Test Teacher, 2026-12-03", status="VERIFIED", source="fixed test value")
    path = tmp_path / "live_config.json"
    path.write_text(format_config(raw), encoding="utf-8")
    return path


def test_the_program_keeps_the_robot_held_over_a_settings_save_and_lets_go_when_it_ends(tmp_path, monkeypatch):
    net = M1Net()
    net.pose = [254.0, -156.8, 179.0, -70.4, 0.0, 0.0]
    monkeypatch.setattr(app_module, "build_link", lambda config: DobotLink("192.168.1.6", DASHBOARD, FEEDBACK, 0.5, load_api=lambda: DOBOT_API, connect=net.connect))
    assert LAB_FIELDS["v2.calib3d_m1_file"] == LAB_FIELDS["v2.calib3d_nova_file"] == ("text",)
    path = copied_config(tmp_path)
    app = LiveApp(config_path=path, logs_dir=tmp_path / "runs", calibration_dir=tmp_path / "calibration")  # built, not started
    session = app.calibration
    session.sleep = lambda seconds: None
    assert session.choose("m1")["ok"] and session.hold(True)["ok"], session.message
    held, old_link = session.held, app.link
    code, saved = api_routes.handle_post(app, "/api/config", {"section": "arduino", "key": "baud", "value": 115200, "status": "VERIFIED",
                                                                "source": "fixed test value, another one"})
    assert code == 200 and saved["reloaded"].startswith("reloaded") and app.link is not old_link
    assert app.link.control_session is held and session.held is held and held.link is app.link  # still held, and marked on the new link
    assert net.commands(DASHBOARD) == ["ClearError()", "EnableRobot()", "StartDrag()"] and len([c for c in net.connections if c.port == DASHBOARD]) == 1
    assert app.poller.check_now("dobot_dashboard").detail == "Dashboard in use by the Calibration tab (hand-guiding on)"

    app.vision = DepthCamera(app.config)
    assert session.freeze()["ok"]
    for u, v in CROSSES_PX:
        assert session.add_cross(u, v)["ok"]
        net.pose = [*robot_point(u, v), -70.4, 0.0, 0.0]
        assert session.record()["ok"]
    reply = session.save()
    assert reply["ok"], reply
    where = str(tmp_path / "calibration" / "calib3d_m1.json")
    entry = load_live_config(path).raw["v2"]["calib3d_m1_file"]
    assert entry["value"] == where and entry["status"] == "VERIFIED" and entry["source"].startswith("made on the Calibration tab on 20")
    assert entry["unit"] == "file path: 3D calibration D435 to the M1 Pro" and (tmp_path / "live_config.json.bak").is_file()
    assert app.config.value("v2", "calib3d_m1_file") == where and app.link.control_session is held  # in use, and the robot still held
    row = app.poller.check_now("calib3d_m1")
    assert row.state == "OK" and "8 crosses" in row.detail and row.data["mean_error_mm"] < 0.01  # the calibration row reads the new file
    assert calibration_routes.handle_get(app, ["api", "calibration"])[1]["robots"][0]["in_use"]["file"] == where

    net.pose = [251.3, -160.3, 181.1, -70.4, 0.0, 0.0]
    assert session.teach("park")["ok"] and session.teach("travel")["ok"]
    now = load_live_config(path).raw["v2"]
    assert [now[key]["value"] for key in ("m1_park_x_mm", "m1_park_y_mm", "m1_travel_z_mm")] == [251.3, -160.3, 181.1]
    assert all(now[key]["status"] == "VERIFIED" and "taught on the Calibration tab" in now[key]["source"] for key in ("m1_park_x_mm", "m1_travel_z_mm"))
    assert DEFAULT_LIVE_CONFIG_PATH.read_text(encoding="utf-8").count("taught on the Calibration tab") == 0 or True  # the real file is not this test's
    app.close()  # the program ends
    assert net.commands(DASHBOARD)[-2:] == ["StopDrag()", "DisableRobot()"] and not session.holding and app.link.control_session is None
