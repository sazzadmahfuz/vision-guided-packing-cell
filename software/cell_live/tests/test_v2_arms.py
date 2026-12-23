"""The arms in the V2 box cycle (control/v2_nova.py, v2_pick_steps.py, v2_arms.py, v2_nova_gate.py, v2_arm_gate.py).
Both robots are stand-ins for their ports; the camera and its positions are fixed. No hardware.

What must hold: a robot gets only what its own rules allow, an arm never goes below its lowest taught height or
outside its limits, every place and height the run uses is in the settings, a step that does not fit pauses before
anything moves, and during a run each robot has one dashboard connection."""

import time
from types import SimpleNamespace

import pytest

from cell_live.control import v2_arm_runs, v2_arms, v2_hover
from cell_live.control.robot_client import ControlRefused
from cell_live.control.run_context import BoxState
from cell_live.control.states import StepFault, StepPause
from cell_live.control.v2_arm_gate import check
from cell_live.control.v2_gate import V2Facts
from cell_live.control.v2_pick_steps import ArmSpec, m1_close_lid, m1_place_card, nova_hover, nova_place_candy
from cell_live.control.v2_service import V2RunService
from cell_live.control.v2_steps import V2Context, V2Limits
from cell_live.tests.control_fakes import FakeClock, FakeLog
from cell_live.tests.v2_fakes import AT_M1, AT_NOVA, DASHBOARD, Camera, Poller, VisionService, ready_config, robots, thing

BOX_LIMITS = (-700.0, -100.0, -500.0, 500.0, 0.0, 500.0)
TAUGHT = {  # fixed for the tests, NOT the cell's values
    "v2__m1_travel_z_mm": 200.0, "v2__m1_card_pick_z_mm": 98.0, "v2__m1_card_place_z_mm": 130.0, "v2__m1_lid_pick_z_mm": 115.0,
    "v2__m1_lid_place_z_mm": 125.0, "v2__m1_park_x_mm": 215.0, "v2__m1_park_y_mm": 100.0,
    "v2__nova_travel_z_mm": 300.0, "v2__nova_candy_pick_z_mm": 100.0, "v2__nova_candy_place_z_mm": 150.0, "v2__nova_park_x_mm": -400.0,
    "v2__nova_park_y_mm": 0.0, "v2__candy_gap_x_mm": 50.0, "v2__candy_gap_y_mm": 0.0, "v2__nova_vacuum_tool_do": 1,
    "v2__nova_release_tool_do": 2, "nova__workspace_limits_mm": "-700, -100, -500, 500, 0, 500", "nova__speed_cap_percent": 10,
}
SEEN = [thing("candy", 800, 280), thing("candy", 830, 250), thing("card", 358, 293), thing("box", 276, 567), thing("lid", 416, 570)]
M1_POINTS = [None, None, [-10.0, 266.0, 98.0], [215.0, 203.0, 112.0], [150.0, 250.0, 115.0]]
NOVA_POINTS = [[-300.0, 100.0, 100.0], [-300.0, 150.0, 100.0], None, [-450.0, 200.0, 110.0], None]
M1_RIGHT = {"pose_xyzr": [215.0, 100.0, 205.0, -30.0], "joints_deg": [-20.0, 88.0, 205.0, 0.0], "error_status": 0}
OK_ROW = {"state": "OK", "detail": "answers", "data": {}}
OK_CAL = {"state": "OK", "words": "fixed for the test"}


# The steps, with arms that only record what they are asked


class Recorder:
    def __init__(self, pose):
        self.calls, self.at, self.turns = [], list(pose), []

    def pose(self):
        return list(self.at)

    def hold_from(self, pose):
        self.calls.append("hold")

    def move_to(self, x, y, z, turn_deg=0.0):
        self.at[:3], self.turns = [x, y, z], [*self.turns, round(turn_deg)]
        self.calls.append((round(x), round(y), round(z)))

    def grip(self):
        self.calls.append("grip")

    def release(self):
        self.calls.append("release")

    def alarm_text(self):
        return "no error"

    def enable_again(self):
        pass


def spec(robot, heights, park, way=lambda start, end, name: "", in_reach=lambda point: True):
    return ArmSpec("M1 Pro" if robot == "m1pro" else "Nova 2", robot, 200.0 if robot == "m1pro" else 300.0, park, heights, way, in_reach)


def context(points_by_robot, **more):
    clock = FakeClock()
    limits = V2Limits(1.0, 1.0, 0.0, 1, 0.0, 2, {"candy": (700.0, 100.0, 900.0, 300.0), "card": (300.0, 100.0, 500.0, 300.0)})
    m1, nova = Recorder([215.0, 100.0, 205.0, -30.0]), Recorder([-400.0, 0.0, 300.0, 180.0, 0.0, 90.0])
    ctx = V2Context(None, Camera(lambda frame: SEEN, clock), limits, FakeLog(), lambda: None, clock.advance, clock, m1=m1,
                    m1_spec=spec("m1pro", {"card_pick": 98.0, "card_place": 130.0, "lid_pick": 115.0, "lid_place": 125.0}, (215.0, 100.0)),
                    nova=nova, nova_spec=spec("nova2", {"candy_pick": 100.0, "candy_place": 150.0}, (-400.0, 0.0)),
                    locate=lambda robot, frame, objects: points_by_robot[robot], candy_gap_mm=(50.0, 0.0), session=m1)
    for name, value in more.items():
        setattr(ctx, name, value)
    return ctx


POINTS = {"m1pro": M1_POINTS, "nova2": NOVA_POINTS}


def test_the_m1_pro_carries_the_card_and_then_the_lid_at_taught_heights_only():
    ctx, box = context(POINTS), BoxState(1)
    m1_place_card(ctx, box)
    assert ctx.m1.calls == ["hold", (215, 203, 200), (-10, 266, 200), (-10, 266, 98), "grip", (-10, 266, 200), (215, 203, 200), (215, 203, 130),
                            "release", (215, 203, 200)]  # over the box, above, down, suction, up, above the box, down, let go, up; no park: the lid is next
    assert box.placed == [{"type": "card"}]
    ctx.m1.calls.clear()
    m1_close_lid(ctx, box)
    assert ctx.m1.calls[1:5] == [(215, 203, 200), (150, 250, 200), (150, 250, 115), "grip"] and ctx.m1.calls[-4:] == [(215, 203, 125), "release", (215, 203, 200), (215, 100, 200)]
    assert box.lid == "closed by the M1 Pro"
    heights = {call[2] for call in ctx.m1.calls if isinstance(call, tuple)}
    assert heights <= {200, 115, 125}  # never a height the camera measured


def test_the_nova_2_lays_the_two_candies_side_by_side_in_the_box():
    ctx, box = context(POINTS), BoxState(1)
    nova_place_candy(ctx, box)
    moves = [call for call in ctx.nova.calls if isinstance(call, tuple)]
    assert moves[:2] == [(-300, 100, 300), (-300, 100, 100)] and (-475, 200, 150) in moves and (-425, 200, 150) in moves  # 50 mm apart
    assert moves[-1] == (-400, 0, 300) and ctx.nova.calls.count("grip") == 2 and box.placed == [{"type": "candy"}] * 2


@pytest.mark.parametrize("step, points, reason", [
    (m1_place_card, {"m1pro": [None] * 5}, "card missing"),
    (m1_place_card, {"m1pro": [None, None, [-10.0, 266.0, 98.0], None, None]}, "box not seen"),
    (m1_close_lid, {"m1pro": [None, None, None, [215.0, 203.0, 112.0], None]}, "lid not found or out of reach"),
    (nova_place_candy, {"nova2": [None, None, None, [-450.0, 200.0, 110.0], None]}, "candy missing"),  # one alone is taken: test_v2_feed_end.py
    (nova_hover, {"nova2": [None] * 5}, "candy missing"),
])
def test_a_step_without_its_item_or_its_box_pauses_and_no_arm_moves(step, points, reason):
    ctx = context({**POINTS, **points})
    with pytest.raises(StepPause) as pause:
        step(ctx, BoxState(1))
    assert pause.value.reason == reason and ctx.m1.calls == [] and ctx.nova.calls == []


def test_a_way_that_does_not_fit_pauses_before_the_first_move_and_a_refused_move_pauses_too():
    blocked = spec("m1pro", {"card_pick": 98.0, "card_place": 130.0}, (215.0, 100.0), way=lambda start, end, name: f"no way to {name}")
    ctx = context(POINTS, m1_spec=blocked)
    with pytest.raises(StepPause, match="move refused: M1 Pro: no way to the box"):
        m1_place_card(ctx, BoxState(1))
    assert ctx.m1.calls == []
    ctx = context(POINTS)
    ctx.m1.move_to = lambda x, y, z: (_ for _ in ()).throw(ControlRefused("MovL refused: below the lowest taught height"))
    with pytest.raises(StepPause, match="below the lowest taught height"):
        m1_place_card(ctx, BoxState(1))
    lost = context(POINTS)
    lost.nova.pose = lambda: None
    with pytest.raises(StepFault, match="the Nova 2 does not report where it stands"):
        nova_place_candy(lost, BoxState(1))


def test_the_nova_2_hover_test_stays_at_its_travel_height_and_ends_where_it_began():
    ctx = context(POINTS, hover_wait_s=0.0)
    nova_hover(ctx, BoxState(1))
    assert ctx.nova.calls == ["hold", (-300, 100, 300), (-450, 200, 300), (-400, 0, 300)] and "grip" not in ctx.nova.calls


# The gate


def facts(config, m1=M1_RIGHT, nova_fields=None, m1_cal=OK_CAL, nova_cal=OK_CAL):
    nova_fields = {"robot_mode": 5, "pose_mm_deg": [-400.0, 0.0, 300.0, 180.0, 0.0, 90.0]} if nova_fields is None else nova_fields
    return V2Facts(config=config, vision=Camera().status(), robots={"m1pro": OK_ROW, "nova2": OK_ROW}, operator={"hand_on_estop": True, "boxes": 1},
                   arm={"pose": m1["pose_xyzr"], "joints": m1["joints_deg"], "error": 0, "calibration": m1_cal, "tops_z_mm": 118.0},
                   nova={"fields": nova_fields, "calibration": nova_cal})


def failed(report):
    return [item["title"] for item in report.items if not item["ok"]]


def test_each_arm_adds_its_own_items_to_the_cycle_gate():
    assert len(check(facts(ready_config(**TAUGHT))).items) == 12  # all three steps by hand: the conveyor gate as it was
    card = check(facts(ready_config(**TAUGHT, v2__card_by="arm")))
    assert card.ok and len(card.items) == 19 and card.items[12]["title"] == "M1 Pro: teacher approval"
    assert any(note.startswith("arms in this run: candy by hand, card by its arm, lid by hand") for note in card.notes)
    assert not any("no arm moves in this run" in note for note in card.notes)
    everything = check(facts(ready_config(**TAUGHT, v2__card_by="arm", v2__lid_by="arm", v2__candy_by="arm")))
    assert everything.ok and len(everything.items) == 22 and everything.items[-1]["title"].startswith("Nova 2: calibration usable")


@pytest.mark.parametrize("changes, title, words", [
    ({"v2__card_by": "arm", "v2__m1_card_pick_z_mm": None}, "M1 Pro: heights and park place taught", "v2.m1_card_pick_z_mm is not set"),
    ({"v2__lid_by": "arm", "v2__m1_lid_place_z_mm": 210.0}, "M1 Pro: heights and park place taught", "must be below the travel height"),
    ({"v2__card_by": "arm", "v2__m1_park_x_mm": 10.0, "v2__m1_park_y_mm": 10.0}, "M1 Pro: heights and park place taught", "the park place (10, 10) is not 175 to 375 mm"),
    ({"v2__candy_by": "arm", "nova__workspace_limits_mm": "wide"}, "Nova 2: speed cap, workspace box, gripper outputs", "must be six numbers"),
    ({"v2__candy_by": "arm", "nova__speed_cap_percent": None}, "Nova 2: speed cap, workspace box, gripper outputs", "nova.speed_cap_percent is not set"),
    ({"v2__candy_by": "arm", "v2__nova_vacuum_tool_do": (1, "ASSUMED")}, "Nova 2: speed cap, workspace box, gripper outputs", "is still ASSUMED"),
    ({"v2__candy_by": "arm", "v2__nova_candy_pick_z_mm": 350.0}, "Nova 2: heights, park place and candy places taught", "below the travel height 300 mm"),
    ({"v2__candy_by": "arm", "v2__candy_gap_x_mm": None}, "Nova 2: heights, park place and candy places taught", "v2.candy_gap_x_mm is not set"),
])
def test_a_missing_or_impossible_value_refuses_with_its_own_item(changes, title, words):
    report = check(facts(ready_config(**{**TAUGHT, **changes})))
    assert failed(report) == [title] and any(words in problem for problem in report.problems), report.problems


def test_a_calibration_above_the_limit_or_a_robot_in_the_wrong_state_refuses():
    config = ready_config(**TAUGHT, v2__candy_by="arm", v2__card_by="arm")
    bad = {"state": "FAIL", "words": "mean error above 3 mm"}
    assert "the Nova 2's 3D calibration cannot be used: mean error above 3 mm" in check(facts(config, nova_cal=bad)).problems
    assert "the M1 Pro's 3D calibration cannot be used: mean error above 3 mm" in check(facts(config, m1_cal=bad)).problems
    assert any("the Nova 2 reports mode 7" in problem for problem in check(facts(config, nova_fields={"robot_mode": 7, "pose_mm_deg": [-400.0, 0.0, 300.0]})).problems)  # an alarm (9) is cleared at the start: test_v2_turn.py
    assert any("outside its workspace box" in problem for problem in check(facts(config, nova_fields={"robot_mode": 5, "pose_mm_deg": [0.0, 0.0, 300.0]})).problems)
    left = {"pose_xyzr": [270.5, -276.4, 207.6, -209.0], "joints_deg": [-30.8, -29.6, 207.6, 0.0]}
    assert any("stands in its left-arm posture" in problem for problem in check(facts(config, m1=left)).problems)
    hover = check(facts(ready_config(**TAUGHT, v2__run_stage="nova_hover")))
    assert hover.ok and len(hover.items) == 7 and hover.items[0]["title"] == "Teacher approval recorded for the Nova 2"


# One box with both arms, from the Run screen's side


def test_one_box_with_both_arms_and_one_dashboard_connection_per_robot(tmp_path, monkeypatch):
    m1, m1_net, nova, nova_net = robots()
    nova_net.pose, nova_net.inputs = [-400.0, 0.0, 300.0, 180.0, 0.0, 90.0], AT_NOVA

    def m1_reports():  # the stand-in M1 Pro is where its last straight move sent it
        sent = [command for command in m1_net.commands(30003) if command.startswith("MovL")]
        pose = [float(number) for number in sent[-1][5:-1].split(",")] if sent else M1_RIGHT["pose_xyzr"]
        return SimpleNamespace(fields={**M1_RIGHT, "pose_xyzr": pose})

    m1.last_packet, m1.read_feedback = SimpleNamespace(fields=dict(M1_RIGHT)), m1_reports
    nova_net.on_command = lambda command: setattr(nova_net, "inputs", {AT_NOVA: AT_M1, AT_M1: 0}.get(nova_net.inputs, 0)) if command == "DOInstant(3,1)" else None
    camera = Camera(lambda frame: SEEN)
    camera.latest = ("frame", SEEN, 0.0)
    for module in (v2_arms, v2_hover, v2_arm_runs):
        monkeypatch.setattr(module, "robot_points", lambda session, config, frame, objects, robot="m1pro": (POINTS[robot], ""))
    monkeypatch.setattr(v2_hover, "calibrations", lambda config: ({}, {"m1pro": OK_CAL, "nova2": OK_CAL}))
    config = ready_config(**TAUGHT, v2__candy_by="arm", v2__card_by="arm", v2__lid_by="arm")
    poller = Poller(nova)
    poller.checks["nova_feedback"].last = (0.0, {"robot_mode": 5, "pose_mm_deg": list(nova_net.pose), "digital_inputs": AT_NOVA})
    service = V2RunService(config, m1, poller, out_dir=tmp_path, vision_service=VisionService(camera))
    body = {"hand_on_estop": True, "boxes": 1}
    gate = service.gate(body)
    assert gate["ok"] and len(gate["items"]) == 22, gate["problems"]
    reply = service.start({"token": service.arm(body)["token"], "boxes": 1})
    assert reply["started"], reply
    deadline_s = time.monotonic() + 10.0
    while not service.status()["finished"] and time.monotonic() < deadline_s:
        time.sleep(0.01)
    status = service.status()
    assert status["finished"] and status["fault"] == "" and status["pause_reason"] == "", status
    assert status["box_results"] == [{"box": 1, "result": "done", "placed": ["candy", "candy", "card"], "lid": "closed by the M1 Pro"}]
    nova_sent, m1_sent = nova_net.commands(DASHBOARD), m1_net.commands(DASHBOARD)
    assert sum(command.startswith("MovL(pose={") for command in nova_sent) == 2 * 6 + 1 and nova_sent.count("ToolDOInstant(1,1)") == 2  # no park place between the candies
    assert "DOInstant(3,1)" in nova_sent and nova_sent[-1] == "DisableRobot()"  # the long conveyor went through the arm's connection
    assert m1_sent.count("DOExecute(1,1)") == 2 and m1_sent[-1] == "DisableRobot()" and "DOExecute(3,1)" in m1_sent
    assert sum(command.startswith("MovL") for command in m1_net.commands(30003)) == 2 * 7 + 1  # each carry goes over the box first; one park move, after the lid
    for net in (m1_net, nova_net):
        assert sum(connection.port == DASHBOARD for connection in net.connections) == 1  # a robot keeps one dashboard client
    first = open(reply["run_log"], encoding="utf-8").readline()
    assert "V2 cell, box cycle: candy by its arm, card by its arm, lid by its arm" in first


def test_heights_from_the_depth_camera_stay_inside_the_taught_limits():
    """8 Dec, at the cell: "the camera is depth camera, use it". The top of the item less the press, never under the floor."""
    measured = spec("m1pro", {"floor": 75.0, "press": 2.0, "clear": 15.0}, (215.0, 100.0))
    ctx, box = context(POINTS, m1_spec=measured), BoxState(1)
    m1_place_card(ctx, box)
    moves = [call for call in ctx.m1.calls if isinstance(call, tuple)]
    assert (-10, 266, 96) in moves and (215, 203, 127) in moves  # card top 98 - 2; box top 112 + 15
    low = context({"m1pro": [None, None, [-10.0, 266.0, 40.0], [215.0, 203.0, 250.0], None]}, m1_spec=measured)
    m1_place_card(low, BoxState(1))
    heights = {call[2] for call in low.m1.calls if isinstance(call, tuple)}
    assert min(heights) == 75 and max(heights) == 200 and 190 in heights  # a wrong depth cannot take the cup under the floor or over the travel height
    camera = {**TAUGHT, "v2__heights_from": "camera", "v2__m1_floor_z_mm": 75.0, "v2__pick_press_mm": 2.0, "v2__place_clear_mm": 15.0,
              "v2__card_by": "arm", "v2__m1_card_pick_z_mm": None, "v2__m1_card_place_z_mm": None}
    report = check(facts(ready_config(**camera)))
    assert report.ok and any("heights from the depth camera" in note for note in report.notes)
    assert failed(check(facts(ready_config(**{**camera, "v2__m1_floor_z_mm": None})))) == ["M1 Pro: heights and park place taught"]
    assert failed(check(facts(ready_config(**{**camera, "v2__lid_by": "arm", "v2__m1_lid_place_z_mm": None})))) == ["M1 Pro: heights and park place taught"]


def test_the_m1_pro_card_test_is_one_step_without_any_conveyor(tmp_path, monkeypatch):
    m1, m1_net, nova, nova_net = robots()

    def reports():
        sent = [command for command in m1_net.commands(30003) if command.startswith("MovL")]
        pose = [float(number) for number in sent[-1][5:-1].split(",")] if sent else M1_RIGHT["pose_xyzr"]
        return SimpleNamespace(fields={**M1_RIGHT, "pose_xyzr": pose})

    m1.last_packet, m1.read_feedback = SimpleNamespace(fields=dict(M1_RIGHT)), reports
    camera = Camera(lambda frame: SEEN)
    camera.latest = ("frame", SEEN, 0.0)
    for module in (v2_arms, v2_hover, v2_arm_runs):
        monkeypatch.setattr(module, "robot_points", lambda session, config, frame, objects, robot="m1pro": (POINTS[robot], ""))
    monkeypatch.setattr(v2_hover, "calibrations", lambda config: ({}, {"m1pro": OK_CAL, "nova2": OK_CAL}))
    config = ready_config(**TAUGHT, v2__run_stage="m1_card", v2__heights_from="camera", v2__m1_floor_z_mm=75.0, v2__pick_press_mm=2.0, v2__place_clear_mm=15.0)
    service = V2RunService(config, m1, Poller(nova), out_dir=tmp_path, vision_service=VisionService(camera))
    body = {"hand_on_estop": True, "boxes": 1}
    gate = service.gate(body)
    assert gate["ok"] and len(gate["items"]) == 9, gate["problems"]
    assert service.start({"token": service.arm(body)["token"], "boxes": 1})["started"]
    deadline_s = time.monotonic() + 10.0
    while not service.status()["finished"] and time.monotonic() < deadline_s:
        time.sleep(0.01)
    assert service.status()["box_results"][0]["placed"] == ["card"] and service.status()["fault"] == ""
    moves = [command.split(",")[2] for command in m1_net.commands(30003) if command.startswith("MovL")]
    assert "96.000000" in moves and "127.000000" in moves  # card top 98 - 2, box top 112 + 15: from the camera
    dashboard = m1_net.commands(DASHBOARD)
    assert dashboard[:4] == ["ClearError()", "EnableRobot()", "SpeedFactor(10)", "SetArmOrientation(1)"] and "DOExecute(1,1)" in dashboard
    assert not any(command.startswith(("DOExecute(3", "DOExecute(4", "DOExecute(5", "DOExecute(6")) for command in dashboard)  # no conveyor
    assert nova_net.sent == []
