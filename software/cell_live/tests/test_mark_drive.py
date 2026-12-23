"""The calibration drive from the Calibration tab to the robot's ports (control/v2_mark_run.py, v2_mark_gate.py,
calibration_drive.py). Both robots, the camera and the detector are stand-ins. No hardware.

What must hold: nothing is sent before the gate, the arm token and Start; the arm moves only at its travel height,
never switches its gripper on and moves no conveyor; a place without a reading is left out and the drive goes on;
the readings give the true calibration back; and a person saves the result."""

import math
import threading

import pytest

from cell_live import api_routes
from cell_live.calibration_routes import handle_post
from cell_live.checks.calibration3d import ONE_HEIGHT_MARK
from cell_live.control import calibration_drive as drive, v2_mark_run
from cell_live.control.calibration_view import state
from cell_live.tests.calibration_fakes import ROTATION
from cell_live.tests.mark_drive_fakes import OFFSET, PARK, POINTS, SHIFT, TRAVEL, cell, pixel, wait_for_end
from cell_live.tests.v2_fakes import DASHBOARD

MOVE_PORT = 30003
ARM = {"hand_on_estop": True, "clear": True}  # both switches of the step
CLEAR = "Nothing stands where the arm goes: a person looked, the camera names nothing that high"


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    """The stand-in arm stands at once: the waits before a reading are for a real arm."""
    monkeypatch.setattr(v2_mark_run, "STILL_S", 0.0)
    monkeypatch.setattr(v2_mark_run, "STILL_GAP_S", 0.0)


def press(backend, action, **body):
    code, reply = handle_post(backend, ["api", "calibration", action], body)
    assert code == 200
    return reply


def handle_run(backend, action):
    return api_routes.handle_post(backend, f"/api/run/{action}", {})


def run_drive(backend):
    armed = press(backend, "arm", **ARM)
    assert armed["ok"], (armed["message"], [item for item in armed["state"]["drive"]["gate"]["items"] if not item["ok"]])
    assert press(backend, "drive")["ok"]
    return wait_for_end(backend)


def test_the_m1_pro_carries_its_mark_at_its_travel_height_and_the_readings_give_the_calibration(tmp_path):
    backend = cell(tmp_path, "m1")
    session, net = backend.calibration, backend.m1_net
    assert net.sent == []  # choosing the robot and building the cell sends nothing
    status = run_drive(backend)
    assert status["finished"] and status["fault"] == "" and status["pause_reason"] == "", status
    moves = [[float(number) for number in command[5:-1].split(",")] for command in net.commands(MOVE_PORT) if command.startswith("MovL")]
    report = session.drive["report"]
    assert report["ended"] and report["places"] >= 6 and report["taken"] == report["places"] and report["missed"] == []
    assert len(moves) >= report["places"] + 1 and {move[2] for move in moves} == {TRAVEL["m1"]}  # never another height
    assert moves[-1][:2] == PARK["m1"][:2] and moves[-1][3] == -30.0  # back at its park place, the tool at its taught angle
    assert all(-90.0 <= move[3] <= 30.0 for move in moves) and len({move[3] for move in moves}) >= 5  # turned by at most 60 deg
    dashboard = net.commands(DASHBOARD)
    assert dashboard[:4] == ["ClearError()", "EnableRobot()", "SpeedFactor(10)", "SetArmOrientation(1)"] and dashboard[-1] == "DisableRobot()"
    assert not any(command.startswith("DOExecute") and not command.endswith(",0)") for command in dashboard)  # the gripper only ever off
    assert not any(command.startswith(("DOExecute(3", "DOExecute(4", "DOExecute(5", "DOExecute(6")) for command in dashboard)  # no conveyor
    assert backend.nova_net.sent == []
    fit = session.work.fit
    assert len(session.work.crosses) == report["taken"] and all(cross["mark"] for cross in session.work.crosses)
    assert fit["offset_from"] == "the calibration in use" and fit["mark_on"] == "tool" and fit["max_error_mm"] < 0.1
    assert fit["t"] == pytest.approx(SHIFT["m1"], abs=0.2) and fit["R"][0] == pytest.approx(ROTATION[0], abs=1e-3)
    shown = state(session)
    assert shown["result"]["state"] == "WARN" and shown["result"]["notes"] == [ONE_HEIGHT_MARK] and shown["result"]["can_save"]
    assert shown["drive"]["report"]["taken"] == report["taken"] and not shown["drive"]["running"]
    saved = press(backend, "save")
    assert saved["ok"], saved["message"]
    first = open(status["run_log"], encoding="utf-8").readline()
    assert "calibration drive of the M1 Pro" in first and "no going down, no vacuum, no conveyor; speed 10 %" in first


def test_the_nova_2_drives_the_same_way_and_its_speed_is_never_above_the_drive_speed(tmp_path):
    backend = cell(tmp_path, "nova", v2__nova_speed_percent=60)
    session, net = backend.calibration, backend.nova_net
    status = run_drive(backend)
    assert status["finished"] and status["fault"] == "" and status["pause_reason"] == "", status
    sent = net.commands(DASHBOARD)
    moves = [[float(number) for number in command[11:-2].split(",")] for command in sent if command.startswith("MovL(pose={")]
    assert sent[:4] == ["ClearError()", "Stop()", "EnableRobot()", "SpeedFactor(20)"] and sent[-1] == "DisableRobot()"
    assert {move[2] for move in moves} == {TRAVEL["nova"]} and {tuple(move[3:5]) for move in moves} == {(180.0, 0.0)}
    assert all(30.0 <= move[5] <= 150.0 for move in moves) and moves[-1][:2] == PARK["nova"][:2] and moves[-1][5] == 90.0
    assert not any(command.startswith(("DOInstant", "AOInstant", "MovJ")) for command in sent)  # no conveyor, no joint move
    assert not any(command.startswith("ToolDOInstant") and not command.endswith(",0)") for command in sent)
    assert backend.m1_net.sent == []
    report, fit = session.drive["report"], session.work.fit
    assert report["taken"] == report["places"] >= 6 and fit["max_error_mm"] < 0.1 and fit["t"] == pytest.approx(SHIFT["nova"], abs=0.2)


def test_a_place_where_the_mark_is_not_found_is_left_out_and_the_drive_goes_on(tmp_path):
    backend = cell(tmp_path, "m1", hidden=(2, 5))
    status = run_drive(backend)
    report = backend.calibration.drive["report"]
    assert status["fault"] == "" and report["ended"] and report["done"] == report["places"] and report["taken"] == report["places"] - 2
    assert [words.split(":")[0] for words in report["missed"]] == ["place 2", "place 5"] and "is not in the camera picture" in report["missed"][0]
    assert backend.calibration.work.fit["max_error_mm"] < 0.1  # the others are enough


def test_the_first_drive_needs_one_touched_cross_for_the_marks_height_and_saves_where_the_mark_sits(tmp_path):
    backend = cell(tmp_path, "m1", known=False)
    session, net = backend.calibration, backend.m1_net
    armed = press(backend, "arm", **ARM)
    assert armed["ok"] and any("not known yet (first time)" in note for note in armed["state"]["drive"]["gate"]["notes"])
    assert press(backend, "drive")["ok"] and wait_for_end(backend)["fault"] == ""
    assert session.work.fit is None and "no cross was touched with the tip for the height" in session.work.fit_problem
    assert "touch ONE tape cross" in state(session)["next"]
    # by hand, once: connect, freeze, click one cross, touch it (the readings of the mark stay)
    assert press(backend, "connect", estop_in_reach=True)["ok"] and press(backend, "freeze")["ok"]
    taken = session.drive["report"]["taken"]
    assert len(session.work.crosses) == taken
    cross = [200.0, 230.0, SHIFT["m1"][2] - 2000.0]  # a cross on the stand-in's far plane, in the robot's mm
    u, v, _depth = pixel("m1", cross)
    assert press(backend, "cross", u=round(u), v=round(v))["ok"]
    u, v = round(u), round(v)  # the tip stands where the clicked pixel lies
    camera = [(u - 321.0) / 610.5 * 2000.0, (v - 239.5) / 611.25 * 2000.0, 2000.0]
    net.pose = [*(sum(ROTATION[row][k] * camera[k] for k in range(3)) + SHIFT["m1"][row] for row in range(3)), -30.0, 0.0, 0.0]
    assert press(backend, "record")["ok"]
    fit = session.work.fit
    assert fit["offset_from"] == "these readings" and fit["mark_on"] == "tool" and fit["offset_mm"] == pytest.approx(OFFSET["m1"], abs=0.2)
    saved = press(backend, "save")
    assert saved["ok"], saved["message"]
    import json
    written = json.loads((backend.calibration_dir / "calib3d_m1.json").read_text(encoding="utf-8"))
    assert written["tool_mark"]["offset_mm"] == pytest.approx(OFFSET["m1"], abs=0.2) and len(written["tip_points_mm"]) == taken + 1
    assert all(point[2] == TRAVEL["m1"] for point in written["tip_points_mm"][:taken])  # the tip's places, not the mark's


def test_nothing_is_sent_before_the_gate_the_token_and_start(tmp_path):
    backend = cell(tmp_path, "m1")
    session, net = backend.calibration, backend.m1_net
    assert press(backend, "drive")["message"] == "the drive is not armed: press Check and arm first"
    refused = press(backend, "arm")  # neither switch is on
    failed = [item["title"] for item in refused["state"]["drive"]["gate"]["items"] if not item["ok"]]
    assert not refused["ok"] and failed == [CLEAR, "Operator: hand on the emergency stop"] and not refused["state"]["drive"]["armed"]
    assert [item["title"] for item in press(backend, "arm", hand_on_estop=True)["state"]["drive"]["gate"]["items"] if not item["ok"]] == [CLEAR]
    assert press(backend, "drive")["ok"] is False and net.sent == [] and backend.nova_net.sent == []
    armed = press(backend, "arm", **ARM)
    assert armed["ok"] and armed["state"]["drive"]["armed"] and len(armed["state"]["drive"]["gate"]["items"]) == 11 and net.sent == []
    assert "token" not in armed["state"]["drive"]  # the token stays in the program
    session.clock.advance(61.0)  # the page's "armed" ends with the token's time
    assert not state(session)["drive"]["armed"]
    assert press(backend, "halt")["message"] == "no calibration drive is running" and press(backend, "resume")["ok"] is False


def test_arming_lets_go_of_a_robot_the_tab_holds_and_a_used_token_does_not_start_twice(tmp_path):
    backend = cell(tmp_path, "m1")
    session, net = backend.calibration, backend.m1_net
    assert press(backend, "connect", estop_in_reach=True)["ok"] and session.holding
    assert press(backend, "arm", **ARM)["ok"] and not session.holding
    assert net.commands(DASHBOARD)[-2:] == ["StopDrag()", "DisableRobot()"]  # hand-guiding off and disabled before the run opens the robot
    assert press(backend, "drive")["ok"]
    assert press(backend, "drive")["message"] == "the drive is not armed: press Check and arm first"
    assert press(backend, "connect", estop_in_reach=True)["message"] == "a run is active: the Calibration tab connects to no robot during a run"
    assert wait_for_end(backend)["fault"] == "" and not drive.is_running(session)


def test_the_gate_names_what_stands_in_the_way(tmp_path, monkeypatch):
    def failed(backend):
        gate = backend.run.gate({**ARM, "boxes": 1, "calibrate": backend.calibration.robot_key})
        return [item["title"] for item in gate["items"] if not item["ok"]], gate["problems"]

    assert failed(cell(tmp_path, "m1"))[0] == [] and failed(cell(tmp_path, "nova"))[0] == []
    assert failed(cell(tmp_path, "m1", dobot__teacher_approval=None))[0] == ["Teacher approval recorded for the M1 Pro"]
    assert failed(cell(tmp_path, "nova", nova__teacher_approval=None))[0] == ["Teacher approval recorded for the Nova 2"]
    assert failed(cell(tmp_path, "nova", nova__workspace_limits_mm=None))[0][0] == "Nova 2: speed cap, workspace box, gripper outputs"
    assert failed(cell(tmp_path, "m1", v2__m1_travel_z_mm=None))[0] == ["M1 Pro: travel height and park place taught", "Places for the mark: enough, each with a checked way"]
    titles, problems = failed(cell(tmp_path, "m1", points=[]))
    assert titles == ["Places for the mark: enough, each with a checked way"] and "Calibrate this robot once by hand" in problems[0]
    titles, problems = failed(cell(tmp_path, "m1", points=[(215.0, 203.0), (150.0, 250.0), (900.0, 0.0)], known=False))
    assert titles == ["Places for the mark: enough, each with a checked way"] and "6 are needed" in problems[0] and "outside what the M1 Pro may reach" in problems[0]
    from cell_live.control import v2_mark_gate

    monkeypatch.setattr(v2_mark_gate, "_top", lambda service, spec, key: (185.0, ""))  # a box 15 mm under the travel height
    titles, problems = failed(cell(tmp_path, "m1"))
    assert titles == [CLEAR] and "Take it off the conveyor" in problems[0]
    monkeypatch.setattr(v2_mark_gate, "_top", lambda service, spec, key: (None, "no depth picture for this frame"))  # the camera cannot look
    looked = cell(tmp_path, "m1").run.gate({**ARM, "boxes": 1, "calibrate": "m1"})
    assert looked["ok"] and any("did not look at what stands where the arm goes (no depth picture" in note for note in looked["notes"])
    monkeypatch.setattr(v2_mark_gate, "_top", lambda service, spec, key: (None, ""))
    monkeypatch.setattr(v2_mark_gate.tool_mark, "detector_problem", lambda cv2=None: "this OpenCV cannot read printed codes")
    assert failed(cell(tmp_path, "m1"))[0] == ["Camera: fresh pictures with depth, printed codes can be read"]


def test_the_run_screens_own_gate_is_not_the_drives(tmp_path):
    backend = cell(tmp_path, "m1")
    plain = backend.run.gate({"hand_on_estop": True, "boxes": 1})
    assert "What this drive does" not in [item["title"] for item in plain["items"]]
    assert press(backend, "arm", **ARM)["ok"]  # the tab armed before: the run still knows no tab outside the tab's own Start
    token = backend.run.arm({**ARM, "boxes": 1, "calibrate": "m1"})["token"]  # the Run screen's route, with the drive's word in its body
    assert backend.run.start({"token": token, "boxes": 1}) == {"started": False, "problems": ["the calibration drive is started on the Calibration screen, for the robot chosen there"]}
    assert backend.m1_net.sent == []
    assert math.isclose(TRAVEL["m1"], 200.0) and len(POINTS["m1"]) == 7


def test_stop_the_drive_ends_it_with_the_arm_at_its_park_place_and_the_readings_so_far_stay(tmp_path):
    reached, go, moves_seen = threading.Event(), threading.Event(), []
    backend = cell(tmp_path, "m1")
    session, net = backend.calibration, backend.m1_net
    follow_it = net.on_command

    def on_its_way(command):  # the arm is on its way to the third place: the tab is free, the drive is not
        follow_it(command)
        moves_seen.extend([command] if command.startswith("MovL(") else [])
        if len(moves_seen) == 3 and command.startswith("MovL("):
            reached.set()
            assert go.wait(10.0)

    net.on_command = on_its_way
    assert press(backend, "arm", **ARM)["ok"] and press(backend, "drive")["ok"] and reached.wait(10.0)
    shown = state(session)
    assert shown["drive"]["running"] and shown["drive"]["report"]["taken"] == 2 and "carries its mark by itself" in shown["next"]
    assert press(backend, "robot", robot="nova")["message"] == drive.DRIVING and session.robot_key == "m1"  # no other robot while this one drives
    assert press(backend, "reset")["message"] == drive.DRIVING and press(backend, "undo")["ok"] is False and len(session.work.crosses) == 2
    stopped = press(backend, "halt")
    assert stopped["ok"] and stopped["message"].startswith("the drive is ended and the arm goes to its park place")
    go.set()
    status = wait_for_end(backend)
    moves = [[float(number) for number in command[5:-1].split(",")] for command in net.commands(MOVE_PORT) if command.startswith("MovL")]
    assert status["finished"] and status["fault"] == "" and moves[-1][:3] == [*PARK["m1"][:2], TRAVEL["m1"]]
    assert net.commands(DASHBOARD)[-1] == "DisableRobot()" and {move[2] for move in moves} == {TRAVEL["m1"]}
    report = session.drive["report"]
    assert not report["ended"] and report["taken"] in (2, 3) and len(session.work.crosses) == report["taken"]  # the reading it stood at may still count
    assert not state(session)["drive"]["running"] and press(backend, "halt")["message"] == "no calibration drive is running"


def test_a_pause_parks_the_arm_and_go_on_continues_with_the_next_place(tmp_path):
    reached, go = threading.Event(), threading.Event()
    backend = cell(tmp_path, "nova", wait_at={2: (reached, go)})
    session = backend.calibration
    assert press(backend, "arm", **ARM)["ok"] and press(backend, "drive")["ok"] and reached.wait(10.0)
    assert backend.run.pause()["ok"]  # the Run screen's Pause, or a refused move
    go.set()
    deadline_s = threading.Event()
    for _ in range(1000):
        if backend.run.status()["state"] == "PAUSED" or deadline_s.wait(0.01):
            break
    shown = state(session)["drive"]
    assert shown["running"] and shown["state"] == "PAUSED" and shown["pause_reason"], backend.run.status()
    assert press(backend, "resume")["ok"]
    status = wait_for_end(backend)
    report = session.drive["report"]
    assert status["fault"] == "" and report["ended"] and report["taken"] == report["places"] and session.work.fit["max_error_mm"] < 0.1
    sent = backend.nova_net.commands(DASHBOARD)
    moves = [[float(number) for number in command[11:-2].split(",")] for command in sent if command.startswith("MovL(pose={")]
    assert {move[2] for move in moves} == {TRAVEL["nova"]} and sent[-1] == "DisableRobot()"
    assert sum(1 for move in moves if move[:2] == PARK["nova"][:2]) >= 2  # parked for the pause, and again at the end


@pytest.mark.parametrize("key, stop_command", [("m1", "EmergencyStop()"), ("nova", "Stop()")])
def test_the_software_stop_stops_the_arm_where_it_is_and_nothing_moves_after_it(tmp_path, key, stop_command):
    reached, go = threading.Event(), threading.Event()
    backend = cell(tmp_path, key, wait_at={2: (reached, go)})
    session, net = backend.calibration, backend.m1_net if key == "m1" else backend.nova_net
    assert press(backend, "arm", **ARM)["ok"] and press(backend, "drive")["ok"] and reached.wait(10.0)
    sent_before = len(net.sent)
    code, reply = handle_run(backend, "estop")  # the SOFTWARE STOP at the top of every screen
    assert code == 200 and reply["ok"] and any(stop_command in words for words in reply["outputs"])
    go.set()
    shown = state(session)
    assert shown["drive"]["state"] == "FAULT" and "stopped with a fault: software e-stop" in shown["next"] and shown["drive"]["running"]
    ended = press(backend, "halt")
    assert shown["drive"]["after_fault"] == "stop" and "(nothing moves any more)" in shown["next"]
    assert ended["ok"] and ended["message"].startswith("the drive is ended; after the SOFTWARE STOP no move is sent") and wait_for_end(backend)["finished"]
    after = [command for _port, command in net.sent[sent_before:]]
    assert stop_command in after and after[-1] == "DisableRobot()" and not any(command.startswith(("MovL", "MovJ")) for command in after)
    assert not any(command.endswith(",1)") for command in after) and not session.drive["report"]["ended"]
