"""What the independent review of the calibration drive found on 13 Dec 2026, each with the test of its fix.
Both robots, the camera and the detector are stand-ins. No hardware.

1. After an alarm the run's Abort clears it, enables the arm and parks it: the screen now says so before the press.
2. A SOFTWARE STOP or a Stop pressed while the run starts (the robot is being enabled) was not done: it is done
   before the run's first step now, for every V2 run (v2_service.py, v2_cycle.py).
3. An error of the detector that the step does not name ended the drive in FAULT: it is one place without a reading.
4. A start that failed half-way with an error the arm does not name left the robot enabled and held.
5. The speed without its two settings crashed the gate."""

import threading
import time

import pytest

from cell_live import api_routes
from cell_live.calibration_routes import handle_post
from cell_live.control import v2_mark_run, v2_nova
from cell_live.control.calibration_view import state
from cell_live.tests.mark_drive_fakes import PARK, cell, wait_for_end
from cell_live.tests.v2_fakes import DASHBOARD

ARM = {"hand_on_estop": True, "clear": True}
NO_ERROR = "0,{[[],[],[],[],[],[]]},GetErrorID();"
MOVES = ("MovL", "MovJ")


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(v2_mark_run, "STILL_S", 0.0)
    monkeypatch.setattr(v2_mark_run, "STILL_GAP_S", 0.0)


def press(backend, action, **body):
    return handle_post(backend, ["api", "calibration", action], body)[1]


def wait_state(backend, wanted, limit_s=10.0):
    deadline_s = time.monotonic() + limit_s
    while backend.run.status().get("state") != wanted and time.monotonic() < deadline_s:
        time.sleep(0.01)
    return backend.run.status().get("state") == wanted


def while_enabling(backend, net, do):
    """Run `do` in another thread at the moment the robot is told to switch on: the run does not exist yet."""
    follow_it, seen = net.on_command, {}

    def on_command(command):
        if command.startswith("EnableRobot") and not seen:
            seen["sent_before"], done = len(net.sent), {}
            thread = threading.Thread(target=lambda: done.update(reply=do()), daemon=True)
            thread.start()
            thread.join(5.0)
            seen["reply"] = done.get("reply")
        if follow_it is not None:
            follow_it(command)

    net.on_command = on_command
    return seen


@pytest.mark.parametrize("key, stop_command", [("m1", "EmergencyStop()"), ("nova", "Stop()")])
def test_a_software_stop_pressed_while_the_drive_starts_is_done_before_its_first_step(tmp_path, key, stop_command):
    backend = cell(tmp_path, key)
    net = backend.m1_net if key == "m1" else backend.nova_net
    seen = while_enabling(backend, net, lambda: api_routes.handle_post(backend, "/api/run/estop", {})[1])
    assert press(backend, "arm", **ARM)["ok"]
    started = press(backend, "drive")
    assert seen["reply"]["ok"] and "software stop noted while the run starts" in seen["reply"]["message"]
    assert started["ok"] and wait_state(backend, "FAULT") and "software e-stop" in backend.run.status()["fault"]
    after = [command for _port, command in net.sent[seen["sent_before"]:]]
    assert stop_command in after and not any(command.startswith(MOVES) for command in after)
    assert press(backend, "halt")["message"].startswith("the drive is ended; after the SOFTWARE STOP no move is sent")
    assert wait_for_end(backend)["finished"] and net.commands(DASHBOARD)[-1] == "DisableRobot()"
    assert not any(command.startswith(MOVES) for _port, command in net.sent)  # the arm never went anywhere


def test_stop_the_drive_pressed_while_it_starts_ends_it_before_a_place(tmp_path):
    backend = cell(tmp_path, "m1")
    net = backend.m1_net
    seen = while_enabling(backend, net, lambda: press(backend, "halt"))
    assert press(backend, "arm", **ARM)["ok"] and press(backend, "drive")["ok"]
    assert seen["reply"]["ok"] and "abort noted while the run starts" in seen["reply"]["message"]
    status = wait_for_end(backend)
    moves = [command for command in net.commands(30003) if command.startswith("MovL")]
    assert status["finished"] and status["fault"] == "" and backend.calibration.drive["report"]["taken"] == 0
    assert all(command.startswith(f"MovL({PARK['m1'][0]:.6f},{PARK['m1'][1]:.6f},") for command in moves)  # at most to its park place
    assert net.commands(DASHBOARD)[-1] == "DisableRobot()"


def test_after_an_alarm_the_screen_says_what_end_the_drive_does_before_the_press(tmp_path):
    backend = cell(tmp_path, "m1")
    net, follow_it, moves = backend.m1_net, backend.m1_net.on_command, []

    def on_command(command):
        if command.startswith("MovL("):
            moves.append(command)
            if len(moves) == 3:  # the arm stops on its way with an alarm and does not arrive
                net.replies["GetErrorID"] = "0,{[[23],[],[],[],[],[]]},GetErrorID();"
                return
        if command.startswith("ClearError") and len(moves) >= 3:
            net.replies["GetErrorID"] = NO_ERROR
        follow_it(command)

    net.on_command = on_command
    assert press(backend, "arm", **ARM)["ok"] and press(backend, "drive")["ok"] and wait_state(backend, "FAULT")
    shown = state(backend.calibration)
    assert shown["drive"]["after_fault"] == "alarm" and len(moves) == 3  # nothing was sent to the arm in alarm
    assert "that press clears the alarm, switches the arm on again and sends it to its park place: keep clear" in shown["next"]
    ended = press(backend, "halt")
    assert ended["message"].startswith("the drive is ended: the alarm is cleared, the arm is enabled again and goes to its park place. Keep clear")
    assert wait_for_end(backend)["finished"] and net.commands(DASHBOARD)[-1] == "DisableRobot()"
    assert moves[-1].startswith(f"MovL({PARK['m1'][0]:.6f},{PARK['m1'][1]:.6f},200.000000")  # the park move the words announced


def test_an_error_of_the_detector_is_one_place_without_a_reading_and_not_a_fault(tmp_path):
    backend = cell(tmp_path, "m1")
    session, plain, calls = backend.calibration, backend.calibration.find_mark, []

    def find(frame, mark_id, cv2):
        calls.append(mark_id)
        if len(calls) == 3:
            raise ZeroDivisionError("an error of the detector's own")
        return plain(frame, mark_id, cv2)

    session.find_mark = find
    assert press(backend, "arm", **ARM)["ok"] and press(backend, "drive")["ok"]
    status, report = wait_for_end(backend), session.drive["report"]
    assert status["finished"] and status["fault"] == "" and report["ended"] and report["taken"] == report["places"] - 1
    (kept,) = (tmp_path / "mark_pictures").iterdir()  # the picture the reader looked at, beside this run's log
    assert report["missed"] == [f"place 3: the reading failed (ZeroDivisionError: an error of the detector's own) (the camera's picture of this place is kept: {kept.as_posix()})"]
    assert kept.name.endswith("_place_03.jpg") and kept.stat().st_size > 0


def test_a_start_that_fails_with_an_unnamed_error_leaves_the_robot_disabled_and_free(tmp_path, monkeypatch):
    backend = cell(tmp_path, "nova")
    plain = v2_nova.NovaArm.send

    def send(self, command):
        reply = plain(self, command)
        if command.startswith("SpeedFactor"):
            raise ValueError("an error the arm's open does not name, after the robot was switched on")
        return reply

    monkeypatch.setattr(v2_nova.NovaArm, "send", send)
    assert press(backend, "arm", **ARM)["ok"]
    reply = press(backend, "drive")
    assert reply["ok"] is False and "the drive did not start: an error the arm's open does not name" in reply["message"]
    assert backend.nova_net.commands(DASHBOARD)[-1] == "DisableRobot()" and not backend.run.active
    assert backend.nova_link.control_session is None and getattr(backend.run, "calibration", None) is None


def test_the_speed_without_its_settings_is_the_drives_own_and_the_gate_still_answers(tmp_path):
    backend = cell(tmp_path, "m1", v2__m1_speed_percent=None, control__speed_percent_max=None)
    assert v2_mark_run.drive_speed(backend.run.config, "m1") == v2_mark_run.DRIVE_SPEED_PERCENT
    gate = backend.run.gate({**ARM, "boxes": 1, "calibrate": "m1"})
    assert gate["ok"] is False and [item["title"] for item in gate["items"] if not item["ok"]] == ["M1 Pro: speed set and within the maximum"]
