"""The M1 Pro hover test of the V2 cell (control/v2_m1.py, v2_arm_steps.py, v2_arm_gate.py, v2_hover.py).
The robot is a stand-in for its dashboard and move ports, the camera and its positions are fixed. No hardware.

What must hold: only straight moves, never below the hover height, the gripper is never switched on, the gate
refuses the posture the arm stood in on 3 Dec (left arm), and nothing goes to the Nova 2 or to a conveyor."""

import time
from types import SimpleNamespace

import pytest

from cell_live.control import v2_hover
from cell_live.control.arm_reach import ArmReach
from cell_live.control.robot_client import ControlRefused
from cell_live.control.states import StepFault, StepPause
from cell_live.control.v2_arm_gate import HOVER_NOTE, check
from cell_live.control.v2_arm_steps import HoverContext, HoverLimits, hover_facts, hover_limits, m1_hover, plan, targets
from cell_live.control.v2_gate import V2Facts
from cell_live.control.v2_m1 import M1Arm
from cell_live.control.v2_service import V2RunService
from cell_live.tests.control_fakes import FakeClock, FakeLog
from cell_live.tests.fakes import DOBOT_API
from cell_live.tests.v2_fakes import DASHBOARD, Camera, Poller, VisionService, ready_config, robots, thing

MOVE = 30003
BOX, CARD = [215.0, 203.0, 112.0], [-10.0, 266.0, 98.0]  # as the camera gave them on 3 Dec, in the M1 Pro's mm
RIGHT = {"pose_xyzr": [215.0, 100.0, 205.0, -30.0], "joints_deg": [-20.0, 88.0, 205.0, 0.0], "error_status": 0}
LEFT = {"pose_xyzr": [270.5, -276.4, 207.6, -209.0], "joints_deg": [-30.82, -29.58, 207.58, 0.0], "error_status": 0}  # 3 Dec, read
SEEN = [thing("card", 358, 293), thing("box", 276, 567), thing("candy", 811, 295)]
POINTS = [CARD, BOX, None]
OK_ROW = {"state": "OK", "detail": "answers", "data": {}}


def limits(left=False, **changes):
    values = {"hover_z_mm": 200.0, "wait_s": 0.0, "reach_min_mm": 175.0, "reach_max_mm": 375.0, "j1_range_deg": 85.0,
              "arm": ArmReach(200.0, 200.0, left, 85.0), "card_zone": (295.0, 40.0, 420.0, 345.0)}
    return HoverLimits(**{**values, **changes})


def arm(net=None, floor=199.5):
    m1, m1_net, _nova, nova_net = robots()
    log = FakeLog()
    made = M1Arm(m1, 10, (175.0, 375.0), floor, {1: 0, 2: 0}, MOVE, 0.5, log.command, lambda: DOBOT_API, sleep=lambda s: None, arm_code=1)
    return made, m1, m1_net, nova_net, log


# The arm


def test_the_arm_enables_moves_straight_at_one_height_and_disables():
    made, m1, net, nova_net, log = arm()
    made.open()
    assert net.commands(DASHBOARD) == ["ClearError()", "EnableRobot()", "SpeedFactor(10)", "SetArmOrientation(1)"] and m1.control_session is made
    made.move_to(215.0, 203.0, 200.0, -30.0)
    assert net.commands(MOVE) == ["MovL(215.000000,203.000000,200.000000,-30.000000)", "Sync()"]
    assert made.close() == ["M1 Pro DO1 = 0 (gripper off)", "M1 Pro DO2 = 0 (gripper off)", "M1 Pro disabled"]
    assert net.commands(DASHBOARD)[-3:] == ["DOExecute(1,0)", "DOExecute(2,0)", "DisableRobot()"] and m1.control_session is None
    assert nova_net.sent == [] and len(log.rows) == len(net.sent)  # every command is in the run log; nothing to the Nova 2


def test_what_the_arm_can_never_send():
    made, _m1, net, _nova_net, _log = arm()
    made.open()
    before = list(net.sent)
    with pytest.raises(ControlRefused, match="below the lowest taught height 199.5"):
        made.move_to(215.0, 203.0, 150.0, 0.0)  # going down
    with pytest.raises(ControlRefused, match="380.0 mm from the robot, allowed 175-375"):
        made.move_to(380.0, 0.0, 200.0, 0.0)
    with pytest.raises(ControlRefused, match="MovJ is not allowed"):
        made.move.MovJ(215.0, 203.0, 200.0, 0.0)  # it flips the arm
    with pytest.raises(ControlRefused, match="only switches the gripper outputs off"):
        made.dash.DOExecute(1, 1)  # suction on
    with pytest.raises(ControlRefused, match="DO3 is not one of the cell outputs"):
        made.dash.DOExecute(3, 0)  # a conveyor
    assert net.sent == before  # a refused command is not sent
    made.software_estop()
    assert net.commands(DASHBOARD)[-1] == "EmergencyStop()"
    with pytest.raises(ControlRefused, match="the software e-stop is active"):
        made.policy.check("move", "MovL(215,203,200,0)")


def test_a_robot_that_refuses_to_enable_is_a_fault_and_is_let_go():
    made, m1, net, _nova_net, _log = arm()
    net.replies["EnableRobot"] = "-1,{},EnableRobot();"
    with pytest.raises(StepFault, match="the M1 Pro did not start: EnableRobot refused"):
        made.open()
    assert m1.control_session is None and not any(command.startswith("MovL") for _port, command in net.sent)


# The plan


def test_the_plan_goes_box_card_box_and_only_in_the_posture_that_reaches_them():
    legs, problem = plan(limits(), RIGHT["pose_xyzr"], CARD, BOX)
    assert problem == "" and legs == [("above the box", BOX[:2]), ("above the card", CARD[:2]), ("above the box", BOX[:2]),
                                      ("back at its start", [215.0, 100.0])]
    outside = plan(limits(), [270.5, -276.4, 207.6, 0.0], CARD, BOX)[0][-1][1]  # it stood 387 mm out: it returns to 370 mm on that ray
    assert round((outside[0] ** 2 + outside[1] ** 2) ** 0.5) == 370 and outside[1] / outside[0] == pytest.approx(-276.4 / 270.5)
    _legs, problem = plan(limits(left=True), LEFT["pose_xyzr"], CARD, BOX)  # the arm as it stood on 3 Dec
    assert "on the straight move to the box J1 would have to go to" in problem and "left-arm posture" in problem
    assert "is 381 mm from the M1 Pro, allowed 175 to 375 mm" in plan(limits(), RIGHT["pose_xyzr"], CARD, [212.0, 317.0, 113.0])[1]
    assert "nearer than 175 mm" in plan(limits(), [270.0, -276.0, 205.0, 0.0], [-10.0, 266.0, 98.0], [-10.0, 266.0, 98.0])[1]


def test_the_targets_are_a_card_in_its_area_and_the_nearest_box_in_reach():
    assert targets(limits(), SEEN, POINTS) == {"card": CARD, "box": BOX}
    outside = [thing("card", 573, 201), thing("box", 276, 567)]  # the loose card between the belts
    assert targets(limits(), outside, [[-91.0, 430.0, 41.0], BOX]) == {"card": None, "box": BOX}
    assert targets(limits(), SEEN, [CARD, None, None]) == {"card": CARD, "box": None}  # no depth: no place to fly to
    assert targets(limits(), [thing("box", 1040, 578)], [[205.0, 827.0, 108.0]])["box"] is None  # the box at the Nova 2 stop


def context(points=POINTS, pose=RIGHT["pose_xyzr"], seen=SEEN, arrives=True, **changes):
    moves, clock = [], FakeClock()
    flown = SimpleNamespace(move_to=lambda x, y, z, r: moves.append((x, y, z, r)), alarm_text=lambda: "no error")
    where = lambda: [*moves[-1]] if moves and arrives else pose  # the robot's own position: the last target once it has moved
    ctx = HoverContext(flown, Camera(lambda frame: seen, clock), lambda frame, objects: points, where, limits(**changes),
                       FakeLog(), lambda: None, clock.advance, clock)
    return ctx, moves


def test_the_step_flies_the_plan_at_the_hover_height_and_keeps_the_tool_angle():
    ctx, moves = context()
    m1_hover(ctx, None)
    assert moves == [(215.0, 203.0, 200.0, -30.0), (-10.0, 266.0, 200.0, -30.0), (215.0, 203.0, 200.0, -30.0), (215.0, 100.0, 200.0, -30.0)]
    events = [row["event"] for row in ctx.log.rows]
    assert events[0].startswith("hover plan: box at (215, 203), card at (-10, 266)") and events[2] == "M1 Pro above the card at (-10, 266) mm: look where the cup points"
    assert events[-1] == "M1 Pro back at its start at (215, 100) mm"  # away from between the camera and the box
    assert events[0].endswith("the arm starts at (215, 100, 205)")  # 3 Dec: the log could not say where it began


@pytest.mark.parametrize("changes, reason, words", [
    ({"points": [None, BOX, None]}, "card missing", "lay one at the end of Belt B"),
    ({"points": [CARD, None, None]}, "box not seen", "no box with a position"),
    ({"pose": [380.0, 100.0, 150.0, 0.0]}, "move refused", "stands low and 393 mm from its axis, outside its reach ring"),
    ({"pose": LEFT["pose_xyzr"], "arm": ArmReach(200.0, 200.0, True, 85.0)}, "move refused", "J1 would have to go to"),
])
def test_the_step_pauses_before_any_move_when_something_does_not_fit(changes, reason, words):
    ctx, moves = context(**changes)
    with pytest.raises(StepPause) as pause:
        m1_hover(ctx, None)
    assert pause.value.reason == reason and words in pause.value.detail and moves == []


def test_a_refused_move_pauses_and_a_missing_position_is_a_fault():
    ctx, _moves = context()
    ctx.arm.move_to = lambda *where: (_ for _ in ()).throw(ControlRefused("MovL refused"))
    with pytest.raises(StepPause, match="move refused: MovL refused"):
        m1_hover(ctx, None)
    lost, _moves = context(pose=None)
    with pytest.raises(StepFault, match="does not report where it stands"):
        m1_hover(lost, None)


# The gate


def facts(fields=RIGHT, config=None, points=POINTS, note="", **arm_changes):
    config = config or ready_config(v2__run_stage="m1_hover")
    arm_facts = hover_facts(hover_limits(config), fields, SEEN, points, note)
    arm_facts.update({"calibration": {"state": "WARN", "words": "mean error above the goal of 2 mm"}, **arm_changes})
    return V2Facts(config=config, vision=Camera().status(), robots={"m1pro": OK_ROW, "nova2": None},
                   operator={"hand_on_estop": True, "boxes": 1}, arm=arm_facts)


def failed(report):
    return [item["number"] for item in report.items if not item["ok"]]


def test_the_hover_gate_passes_with_the_arm_in_its_right_posture_and_says_what_the_test_does():
    report = check(facts())
    assert report.ok and len(report.items) == 10 and HOVER_NOTE in report.notes and "never goes down" in HOVER_NOTE
    assert any("3D calibration of the M1 Pro: mean error above the goal" in note for note in report.notes)
    assert len(check(V2Facts(config=ready_config(), vision=Camera().status(), robots={"m1pro": OK_ROW, "nova2": OK_ROW},
                             operator={"hand_on_estop": True, "boxes": 1})).items) == 12  # the conveyor run keeps its own gate


def test_the_gate_refuses_the_posture_the_arm_stood_in_on_3_dec():
    report = check(facts(fields=LEFT))
    assert 7 in failed(report)
    assert any("stands in its left-arm posture (J2 = -29.6 deg)" in problem and "right-arm posture" in problem and "by hand" in problem
               for problem in report.problems)


@pytest.mark.parametrize("change, item, words", [
    ({"config": ready_config(v2__run_stage="m1_hover", v2__m1_speed_percent=None)}, 3, "v2.m1_speed_percent is not set"),
    ({"config": ready_config(v2__run_stage="m1_hover", control__reach_max_mm=None)}, 4, "control.reach_max_mm is not set"),
    ({"config": ready_config(v2__run_stage="m1_hover", v2__m1_hover_z_mm=140.0)}, 4, "less than 40 mm above the highest thing"),
    ({"config": ready_config(v2__run_stage="m1_hover", dobot__vacuum_do=None)}, 5, "dobot.vacuum_do is not set"),
    ({"config": ready_config(v2__run_stage="m1_hover", dobot__teacher_approval=None)}, 1, "dobot.teacher_approval is not set"),
    ({"calibration": {"state": "FAIL", "words": "mean error above 3 mm"}}, 6, "cannot be used: mean error above 3 mm"),
    ({"fields": {**RIGHT, "error_status": 1}}, 7, "reports an error"),
    ({"points": [None, BOX, None]}, 9, "no whole card with a position inside the card area"),
    ({"note": "no depth picture for this frame"}, 9, "no positions from the camera: no depth picture"),
])
def test_each_missing_piece_refuses_with_its_own_item(change, item, words):
    report = check(facts(**change))
    assert item in failed(report) and any(words in problem for problem in report.items[item - 1]["problems"]), report.problems


# From the Run screen's side


def test_arm_and_start_fly_the_test_and_nothing_else_is_switched(tmp_path, monkeypatch):
    m1, m1_net, nova, nova_net = robots()
    m1.last_packet = SimpleNamespace(fields=dict(RIGHT))

    def reported():  # the stand-in robot is where its last straight move sent it
        sent = [command for command in m1_net.commands(30003) if command.startswith("MovL")]
        pose = [float(number) for number in sent[-1][5:-1].split(",")] if sent else RIGHT["pose_xyzr"]
        return SimpleNamespace(fields={**RIGHT, "pose_xyzr": pose})

    m1.read_feedback = reported
    camera = Camera(lambda frame: SEEN)
    camera.latest = ("frame", SEEN, 0.0)
    monkeypatch.setattr(v2_hover, "robot_points", lambda session, config, frame, objects: (POINTS, ""))
    monkeypatch.setattr(v2_hover, "calibrations", lambda config: ({}, {"m1pro": {"state": "OK", "words": "fixed for the test"}}))
    config = ready_config(v2__run_stage="m1_hover", v2__m1_hover_wait_s=0.0)
    service = V2RunService(config, m1, Poller(nova), out_dir=tmp_path, vision_service=VisionService(camera))
    body = {"hand_on_estop": True, "boxes": 1}
    gate = service.gate(body)
    assert gate["ok"] and len(gate["items"]) == 10 and m1_net.sent == []
    reply = service.start({"token": service.arm(body)["token"], "boxes": 1})
    assert reply["started"], reply
    deadline_s = time.monotonic() + 5.0
    while not service.status()["finished"] and time.monotonic() < deadline_s:
        time.sleep(0.01)
    assert service.status()["finished"] and service.status()["fault"] == ""
    moves = [command for command in m1_net.commands(30003) if command.startswith("MovL")]
    assert [command.split(",")[:3] for command in moves] == [["MovL(215.000000", "203.000000", "200.000000"], ["MovL(-10.000000", "266.000000", "200.000000"],
                                                             ["MovL(215.000000", "203.000000", "200.000000"], ["MovL(215.000000", "100.000000", "200.000000"]]
    assert m1_net.commands(DASHBOARD) == ["ClearError()", "EnableRobot()", "SpeedFactor(10)", "SetArmOrientation(1)", "DOExecute(1,0)",
                                          "DOExecute(2,0)", "DisableRobot()"]  # 1: the right arm, as the arm stands (alarm 22 without it)
    assert nova_net.sent == [] and m1.control_session is None  # no conveyor, no Nova 2, and the robot is let go
    first = open(reply["run_log"], encoding="utf-8").readline()
    assert first.startswith("# HARDWARE RUN; V2 cell, M1 Pro hover test at 200 mm: no going down, no vacuum, no conveyor; speed 10 %;")


def test_a_move_the_robot_did_not_make_is_a_fault_and_the_arm_can_say_which_alarm_stopped_it():
    ctx, moves = context(arrives=False)  # the robot answers, but stays where it was
    with pytest.raises(StepFault, match=r"reports \(215, 100, 205\) after the move above the box, not \(215, 203, 200\): it did not arrive; robot alarm: no error"):
        m1_hover(ctx, None)
    assert len(moves) == 1  # nothing more is sent after that
    made, m1, net, _nova_net, _log = arm()
    made.open()
    m1.last_packet, m1.packet_age_s = SimpleNamespace(fields={"error_status": 1}), lambda: 0.5
    net.replies["GetErrorID"] = "0,{[[23],[],[],[],[],[]]},GetErrorID();"
    assert made.alarm_that_stopped_a_move() == "alarm ids [[23],[],[],[],[],[]] (a point of the straight move is outside the working area)"
    m1.last_packet = SimpleNamespace(fields={"error_status": 0})
    assert made.alarm_that_stopped_a_move() == ""  # no error reported: the connection may really be lost


def test_an_arm_left_below_the_hover_height_is_lifted_straight_up_first():
    """8 Dec: the M1 Pro stood at 144 mm after the calibration, 35 mm under its travel height."""
    ctx, moves = context(pose=[215.0, 100.0, 144.0, -30.0])
    m1_hover(ctx, None)
    assert moves[0] == (215.0, 100.0, 200.0, -30.0) and moves[1] == (215.0, 203.0, 200.0, -30.0)  # up where it stands, then the plan
    assert any(row["event"] == "M1 Pro lifted straight up from 144 mm to the hover height" for row in ctx.log.rows)
    low = check(facts(fields={**RIGHT, "pose_xyzr": [215.0, 100.0, 144.0, -30.0]}))
    assert low.ok and any("its first move is straight up to 200 mm" in note for note in low.notes)


def test_the_height_check_looks_only_at_what_lies_inside_the_arms_reach():
    """8 Dec: the Nova 2's own arm, 800 mm from the M1 Pro, was seen as a candy with its top at 380 mm."""
    seen = [*SEEN, thing("candy", 1177, 579)]
    far = hover_facts(hover_limits(ready_config(v2__run_stage="m1_hover")), RIGHT, seen, [*POINTS, [118.0, 787.0, 380.0]], "")
    assert far["tops_z_mm"] == 112.0  # the box at the M1 Pro stop, not the other robot's arm
