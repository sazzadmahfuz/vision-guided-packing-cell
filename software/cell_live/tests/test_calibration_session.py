"""The Calibration tab's session (control/calibration_session.py, calibration_crosses.py, calibration_picture.py,
calibration_view.py): when it may hold a robot, when it lets go, the frozen picture and its crosses, the recorded
positions and the steps the page shows. Robots and camera are stand-ins. No hardware."""

import json
import time

import pytest

np = pytest.importorskip("numpy")

from cell_live.control.calibration_picture import NoPicture, freeze  # noqa: E402
from cell_live.control.calibration_view import state  # noqa: E402
from cell_live.tests.calibration_fakes import (BELT_MM, BOX_TOP_MM, CROSSES_PX, NO_DEPTH_PX, Backend, DepthCamera, calibrate,  # noqa: E402
                                               robot_point)
from cell_live.tests.control_fakes import wait_for  # noqa: E402
from cell_live.tests.v2_fakes import ready_config  # noqa: E402


@pytest.fixture
def backend(tmp_path):
    made = []

    def make(**values):
        made.append(Backend(tmp_path, **values))
        return made[-1]

    yield make
    for one in made:
        one.calibration.let_go("end of the test")  # no watchdog thread is left looking


def steps(session):
    return {step["id"]: (step["open"], step["done"]) for step in state(session)["steps"]}


def test_connect_needs_a_robot_the_operators_word_and_the_teachers_approval(backend):
    one = backend(config=ready_config(nova__teacher_approval=None))
    session = one.calibration
    assert session.hold(True) == {"ok": False, "message": "choose the robot first"}
    assert session.choose("m2")["message"] == "choose the M1 Pro (m1) or the Nova 2 (nova)"
    assert session.choose("nova")["ok"] and "physical emergency stop is in reach" in session.hold()["message"]
    refused = session.hold(True)
    assert not refused["ok"] and refused["message"].startswith("nova.teacher_approval does not hold the teacher's name and a date")
    assert one.nova_net.sent == [] and one.nova_net.connections == [] and not session.holding
    assert session.choose("m1")["ok"] and session.hold(True)["ok"] and one.sent("m1") == ["ClearError()", "EnableRobot()", "StartDrag()"]
    assert session.hold(True) == {"ok": True, "message": "the M1 Pro is connected already"} and len(one.sent("m1")) == 3
    assert session.choose("nova")["message"] == "the M1 Pro is still connected: press Let go first"
    assert [event["command"] for kind, event in one.traces if kind == "trace"] == one.sent("m1")  # each command is on the trace bar


def test_a_session_connects_to_no_robot_while_a_run_is_active_or_another_holder_has_it(backend):
    one = backend(run_active=True)
    session = one.calibration
    session.choose("m1")
    assert session.hold(True) == {"ok": False, "message": "a run is active: the Calibration tab connects to no robot during a run"}
    assert one.m1_net.sent == [] and one.link.control_session is None
    one.run.active = False
    one.link.control_session = type("Arm", (), {"describe": lambda self: "in use by the run", "problem": ""})()
    assert session.hold(True)["message"] == "the M1 Pro is in use: in use by the run" and one.m1_net.sent == []


def test_the_watchdog_lets_go_after_ten_minutes_without_a_request_and_keeps_the_work(backend):
    one = backend()
    session = calibrate(one, "m1", crosses=CROSSES_PX[:5])
    assert session.idle_limit_s == 600.0 and state(session)["lets_go_in_s"] == 600
    one.clock.advance(599.0)
    assert session.watch_once() and session.holding and state(session)["lets_go_in_s"] == 1
    session.touch()  # a request from the page
    one.clock.advance(599.0)
    assert session.watch_once() and session.holding
    one.clock.advance(1.0)
    assert not session.watch_once() and not session.holding
    assert one.sent("m1")[-2:] == ["StopDrag()", "DisableRobot()"] and one.link.control_session is None
    assert session.message == "no request from the page for 10 minutes: M1 Pro hand-guiding off; M1 Pro disabled"
    now = state(session)
    assert len(now["crosses"]) == 5 and all(cross["robot_mm"] for cross in now["crosses"]) and now["lets_go_in_s"] is None
    assert now["next"] == "Every cross has its position: look at the result and press Save and use."


def test_the_watchdog_runs_by_itself(backend):
    one = backend(clock=time.monotonic, idle_limit_s=0.05, watch_every_s=0.01)
    session = one.calibration
    session.choose("nova")
    assert session.hold(True)["ok"]
    wait_for(lambda: not session.holding)
    assert one.sent("nova") == ["ClearError()", "Stop()", "EnableRobot()", "DisableRobot()"] and "0.000833333 minutes" in session.message


def test_the_frozen_picture_keeps_the_depth_of_its_own_frame(backend):
    one = backend()
    session = one.calibration
    session.choose("m1")
    assert session.add_cross(20, 20) == {"ok": False, "message": "freeze a picture first"}
    assert session.freeze()["ok"] and one.vision.encoded[0][1] is one.vision.frame  # the JPEG is of the frame the depth came with
    picture = session.work.picture
    assert (picture.width_px, picture.height_px, picture.jpeg[:2]) == (160, 120, b"\xff\xd8") and len(picture.depth) == 160 * 120 * 2
    assert one.vision.source.depth_mm_at(20, 20) == BELT_MM + 100  # the camera has read on: its newest depth is another one
    assert session.add_cross(20, 20)["message"] == "cross 1 at (20, 20), 700 mm from the camera"
    assert session.add_cross(110.4, 29.6)["ok"] and session.work.crosses[1]["depth_mm"] == BOX_TOP_MM
    assert session.work.crosses[1]["camera_mm"] == pytest.approx([(110 - 321.0) / 610.5 * 640, (30 - 239.5) / 611.25 * 640, 640.0])


def test_the_depth_at_a_pixel_is_worked_out_as_the_camera_source_does():
    random = np.random.default_rng(7)
    depth = random.integers(500, 900, size=(120, 160)).astype(np.uint16)
    depth[random.random((120, 160)) < 0.4] = 0  # many windows with an even number of values, some with none
    depth[60:70, 80:90] = 0
    camera = DepthCamera(ready_config(), depth=depth)
    camera.source.depth_unit_m = 0.00100001  # made up: with it, another order of multiplication gives other depths
    picture = freeze(camera)
    pixels = [(u, v) for u in (0, 1, 2.5, 3.5, 79.4, 84, 157, 159, 159.4, 160, -1) for v in (0, 1.5, 2.5, 64, 118, 119, 119.6, -0.6)]
    assert [picture.depth_mm_at(u, v) for u, v in pixels] == camera.source.depth_samples(camera.frame, pixels)
    assert picture.depth_mm_at(84, 64) is None and picture.depth_mm_at(160, 5) is None


def test_a_click_without_depth_or_in_a_wrong_place_is_refused_with_a_sentence(backend):
    session = backend().calibration
    session.choose("m1")
    session.freeze()
    no_depth = session.add_cross(*NO_DEPTH_PX)
    assert not no_depth["ok"] and no_depth["message"].startswith("no depth at (10, 105): the camera measured no distance there")
    assert session.add_cross(160, 20)["message"] == "(160, 20) lies outside the picture"
    assert session.add_cross("20", None)["message"] == "a click needs u and v in picture pixels"
    assert session.add_cross(20, 20)["ok"] and session.add_cross(23, 24)["message"] == "cross 1 is already at this place"
    for u in range(30, 30 + 11 * 10, 10):
        assert session.add_cross(u, 60)["ok"]
    assert session.add_cross(150, 60)["message"].startswith("12 crosses are the most this tab takes") and len(session.work.crosses) == 12
    assert session.remove()["message"] == "cross 12 taken out" and session.remove(2)["message"] == "cross 2 taken out"
    assert [cross["u"] for cross in session.work.crosses][:3] == [20, 40, 50] and session.remove(11)["message"] == "there is no such cross to take out"
    assert session.reset()["ok"] and session.work.crosses == [] and session.work.picture is not None
    assert session.remove()["ok"] is False


@pytest.mark.parametrize("change, words", [
    ({"running": False}, "the camera is not started: open Vision and press Start camera"),
    ({"age_s": 9.0}, "the newest camera picture is 9.0 s old"),
    ({"age_s": None}, "the camera has no picture yet"),
])
def test_no_picture_is_frozen_without_a_fresh_camera_picture_with_depth(backend, change, words):
    one = backend()
    one.vision = DepthCamera(one.config, **change)
    reply = one.calibration.freeze()
    assert not reply["ok"] and reply["message"].startswith(words) and one.calibration.work.picture is None
    usb = type("Usb", (), {"release": lambda self: None})()  # a camera without depth
    one.vision.state.update(running=True, frame_age_s=0.05)
    one.vision.session.source = lambda: usb
    assert "this camera gives no depth picture" in one.calibration.freeze()["message"]
    with pytest.raises(NoPicture, match="the camera is not started"):
        freeze(None)


def test_each_cross_gets_the_robots_position_in_order_and_the_fit_comes_with_the_fourth(backend):
    one = backend()
    session = one.calibration
    session.choose("nova")
    session.freeze()
    for u, v in CROSSES_PX[:5]:
        session.add_cross(u, v)
    assert session.record()["message"] == "connect the robot first: its position is recorded while this tab holds it"
    assert session.hold(True)["ok"]
    for number, (u, v) in enumerate(CROSSES_PX[:4], 1):
        assert state(session)["current"] == number
        one.nova_net.pose = [*robot_point(u, v), 180.0, 0.0, 90.0]
        assert session.record()["message"].startswith(f"cross {number}: the Nova 2 reports x ")
        assert (session.work.fit is not None) == (number >= 4)
    assert session.record()["message"] == "the Nova 2 stands where it stood for cross 4: guide the tip onto cross 5 first"
    now = state(session)
    assert now["fit"] == {"mean_error_mm": 0.0, "max_error_mm": 0.0, "crosses": 4, "mark_words": ""} and now["result"] is None  # cross 5 is still open
    assert [cross["error_mm"] for cross in now["crosses"]] == [0.0, 0.0, 0.0, 0.0, None] and now["current"] == 5
    one.nova_net.pose = [*[value + 4.0 for value in robot_point(*CROSSES_PX[1])], 180.0, 0.0, 90.0]
    assert session.record(2)["ok"] and state(session)["crosses"][1]["error_mm"] > 1.0  # Record again on row 2, a careless touch
    assert session.record(9)["message"] == "no such cross" and session.record("2")["message"] == "no such cross"
    assert one.sent("nova") == ["ClearError()", "Stop()", "EnableRobot()"]  # recording sends nothing


def test_the_page_gets_plain_values_and_one_step_opens_after_the_other(backend):
    one = backend()
    session = one.calibration
    assert steps(session) == {"robot": (True, False), "drive": (False, False), "connect": (False, False), "crosses": (False, False), "touch": (False, False),
                              "result": (False, False), "teach": (False, False)}
    assert state(session)["next"] == "Choose the robot to calibrate." and state(session)["robot_now"]["words"] == "not connected"
    session.choose("m1")
    assert steps(session)["connect"] == (True, False) and steps(session)["drive"] == (True, False) and state(session)["next"] == "Connect the M1 Pro."
    session.hold(True)
    assert steps(session)["crosses"] == (True, False) and steps(session)["teach"] == (True, False)  # the park place needs only the robot
    assert state(session)["next"] == "Guide the arm out of the camera's view, then press Freeze picture. Or, with the printed mark on the tool: Read the mark on the tool."
    calibrate(one, "m1", crosses=CROSSES_PX[:3])
    assert steps(session)["crosses"] == (True, False) and steps(session)["touch"] == (False, False)  # three crosses are too few
    calibrate(one, "m1")
    now = json.loads(json.dumps(state(session), allow_nan=False))  # strict JSON: no value needs a default
    assert steps(session)["touch"] == (True, True) and steps(session)["result"] == (True, False)
    assert now["robot_now"] == {"state": "OK", "words": "enabled (mode 5 ROBOT_MODE_ENABLE)", "position": {
        "x_mm": round(robot_point(*CROSSES_PX[-1])[0], 1), "y_mm": round(robot_point(*CROSSES_PX[-1])[1], 1), "z_mm": 100.0,
        "angles_deg": [-70.4], "joints_deg": [-20.0, 88.0, 205.0, 0.0]}}
    assert now["hand_guiding"] is True and now["picture"]["number"] == 2 and now["camera"] == {"ready": True, "reason": ""}
    assert [robot["key"] for robot in now["robots"]] == ["m1", "nova"] and now["robots"][0]["in_use"]["file"].endswith("calib3d_m1.json")
    assert now["result"]["state"] == "OK" and now["result"]["can_save"] and now["limits"] == {"goal_mm": 2.0, "redo_mm": 3.0, "crosses_min": 6}
    session.let_go()
    assert steps(session)["crosses"] == (False, True) and steps(session)["result"] == (True, False)  # the result can still be saved
    assert state(session)["robot_now"]["position"] is None and state(session)["hand_guiding"] is None


def test_a_settings_save_builds_new_links_and_the_held_robot_stays_marked(backend):
    from cell_live.tests.calibration_fakes import links

    one = backend()
    session = one.calibration
    session.choose("m1")
    session.hold(True)
    held, old_link = session.held, one.link
    one.link = links()[0]  # what a reload does: new link objects for the same robots
    session.rebind()
    assert one.link.control_session is held and held.link is one.link and old_link is not one.link
    one.link = links()[0]
    one.link.ip = "192.168.1.60"  # the address was changed on the Settings screen
    session.rebind()
    assert not session.holding and session.message.startswith("the robot's address changed in the settings: M1 Pro hand-guiding off")
    assert one.link.control_session is None
