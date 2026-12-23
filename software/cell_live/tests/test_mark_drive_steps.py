"""The calibration drive's parts on their own: the places (control/mark_places.py), the step (v2_mark_run.carry_mark)
with an arm that only records what it is asked, what each robot's own rules refuse, and the reading's picture.
No hardware. FIXED TEST DATA."""

import threading
from types import SimpleNamespace

import pytest

from cell_live.control import calibration_marks, mark_places, v2_mark_run
from cell_live.control.calibration_crosses import CrossWork, Refused
from cell_live.control.robot_client import ControlRefused
from cell_live.control.states import StepPause
from cell_live.control.v2_pick_steps import ArmSpec
from cell_live.control.v2_steps import V2Context, V2Limits
from cell_live.tests.control_fakes import FakeClock, FakeLog
from cell_live.tests.mark_drive_fakes import SETTINGS
from cell_live.tests.test_v2_arms import Recorder
from cell_live.tests.v2_fakes import ready_config, robots

PARK = (215.0, 100.0)


def spec(way=lambda start, end, name: "", in_reach=lambda point: True):
    return ArmSpec("M1 Pro", "m1pro", 200.0, PARK, {}, way, in_reach)


def test_the_places_are_the_tips_places_in_a_short_round_with_a_turn_each():
    file = {"robot_points_mm": [[1.0, 1.0, 5.0]], "tip_points_mm": [[310.0, 100.0, 90.0], [250.0, 100.0, 90.0], ["x", 2.0, 0.0], [252.0, 101.0, 90.0]]}
    assert mark_places.tip_points(file) == [[310.0, 100.0], [250.0, 100.0], [252.0, 101.0]]  # the tip's places before the mark's
    assert mark_places.tip_points({"robot_points_mm": [[1.0, 2.0, 3.0]]}) == [[1.0, 2.0]] and mark_places.tip_points(None) == []
    places, left_out = mark_places.plan(spec(), mark_places.tip_points(file), most=3)
    assert [(place["number"], place["x_mm"], place["y_mm"]) for place in places] == [(1, 250.0, 100.0), (2, 280.0, 100.0), (3, 310.0, 100.0)]
    assert [place["turn_deg"] for place in places] == [0.0, 40.0, -40.0] and left_out == []  # the third is the middle of the two; 2 mm apart is one place
    assert max(abs(turn) for turn in mark_places.TURNS_DEG) == 60.0 and len(mark_places.TURNS_DEG) == mark_places.MAX_PLACES


def test_a_place_is_left_out_when_the_arm_may_not_stand_there_or_no_checked_way_leads_to_it_and_back():
    far = spec(in_reach=lambda point: point[0] < 400.0)
    places, left_out = mark_places.plan(far, [[250.0, 100.0], [500.0, 100.0]])
    assert [place["x_mm"] for place in places] == [250.0] and left_out == ["(500, 100): outside what the M1 Pro may reach"]
    walled = spec(way=lambda start, end, name: "a wall" if end[0] == 300.0 or start[0] == 300.0 else "")
    places, left_out = mark_places.plan(walled, [[250.0, 100.0], [300.0, 100.0], [250.0, 200.0]])
    assert [(place["x_mm"], place["y_mm"]) for place in places][0] == (250.0, 100.0) and all(place["x_mm"] != 300.0 for place in places)
    assert left_out == ["(300, 100): M1 Pro: a wall (the move starts at (250, 100) mm); no way round its own axis fits either: a wall"]
    no_way_back = spec(way=lambda start, end, name: "no way home" if name == "its park place" else "")
    assert mark_places.plan(no_way_back, [[250.0, 100.0]])[0] == []


def drive_context(arm, places, monkeypatch, refuse=(), arm_spec=None):
    taken = []

    def take(work, key, name, still_pose, read_now, vision, config, find=None):
        taken.append(tuple(round(value) for value in arm.at[:3]))
        if len(taken) in refuse:
            raise Refused("mark 11 is not in the camera picture")
        return f"reading {len(taken)}"

    monkeypatch.setattr(v2_mark_run.calibration_marks, "take", take)
    clock = FakeClock()
    tab = SimpleNamespace(_lock=threading.RLock(), work=CrossWork(), config=None, drive={})
    drive = v2_mark_run.MarkDrive("m1", places, tab, None)
    ctx = V2Context(None, None, V2Limits(0.0, 0.0, 0.0, 1, 0.0, 1, {}), FakeLog(), lambda: None, clock.advance, clock, m1=arm, m1_spec=arm_spec or spec(),
                    session=SimpleNamespace(alarm_text=lambda: "no error"), mark_drive=drive)
    return ctx, drive, taken


PLACES = [{"number": 1, "x_mm": 250.0, "y_mm": 150.0, "turn_deg": 0.0}, {"number": 2, "x_mm": 150.0, "y_mm": 250.0, "turn_deg": 40.0},
          {"number": 3, "x_mm": 100.0, "y_mm": 260.0, "turn_deg": -40.0}]


def test_the_step_goes_from_the_park_place_to_every_place_and_back_and_never_leaves_the_travel_height(monkeypatch):
    arm = Recorder([230.0, 160.0, 150.0, -30.0])  # left low, away from its park place
    ctx, drive, taken = drive_context(arm, PLACES, monkeypatch, refuse=(2,))
    v2_mark_run.carry_mark(ctx, None)
    moves = [call for call in arm.calls if isinstance(call, tuple)]
    assert moves == [(230, 160, 200), (215, 100, 200), (250, 150, 200), (150, 250, 200), (100, 260, 200), (215, 100, 200)]  # up first, park, places, park
    assert arm.turns[2:] == [0, 40, -40, 0] and taken == [(250, 150, 200), (150, 250, 200), (100, 260, 200)]  # read only where it stands
    assert drive.tab.drive["report"] == {"places": 3, "done": 3, "taken": 2, "missed": ["place 2: mark 11 is not in the camera picture"], "ended": True}
    events = [row["event"] for row in ctx.log.rows]
    assert "place 2 of 3: no reading: mark 11 is not in the camera picture" in events and events[-1].startswith("calibration drive of the M1 Pro: the mark was read at 2 of 3 places")


def test_a_place_whose_way_is_refused_is_left_out_and_a_refused_move_pauses_and_goes_on_there_after_resume(monkeypatch):
    arm = Recorder([215.0, 100.0, 200.0, -30.0])
    blocked = spec(way=lambda start, end, name: "the line passes too near the arm's own axis" if end[0] == 150.0 else "")
    ctx, drive, taken = drive_context(arm, PLACES, monkeypatch, arm_spec=blocked)
    plain, refused_once = arm.move_to, []

    def move_to(x, y, z, turn_deg=0.0):
        if x == 100.0 and not refused_once:
            refused_once.append(True)
            raise ControlRefused("MovL refused by the controller")
        plain(x, y, z, turn_deg)

    arm.move_to = move_to
    with pytest.raises(StepPause):
        v2_mark_run.carry_mark(ctx, None)
    assert drive.done == 2 and drive.taken == 1 and drive.missed[0].startswith("place 2: not driven to: M1 Pro: the line passes too near")
    v2_mark_run.carry_mark(ctx, None)  # Resume: the place the pause came at is driven to again, the ones before are not
    assert taken == [(250, 150, 200), (100, 260, 200)] and drive.done == 3 and drive.tab.drive["report"]["ended"]


def test_each_robots_own_rules_refuse_a_lower_move_the_gripper_and_every_conveyor(tmp_path):
    config = ready_config(**SETTINGS)
    m1_link, _m1_net, nova_link, _nova_net = robots()
    service = SimpleNamespace(config=config, link=m1_link, nova_link=lambda: nova_link, clock=FakeClock())
    log = SimpleNamespace(command=lambda port, command, reply: None)
    nova = v2_mark_run.build_nova(service, None, log, v2_mark_run.drive_spec(config, "nova"), 20)
    assert nova._refusal("MovL(pose={-400.000,0.000,300.000,180.000,0.000,90.000})") == ""
    assert "z = 299 mm is outside" in nova._refusal("MovL(pose={-400.000,0.000,299.000,180.000,0.000,90.000})")
    assert nova._refusal("ToolDOInstant(1,1)") == "the calibration drive never switches the gripper on" and nova._refusal("ToolDOInstant(1,0)") == ""
    assert nova._refusal("DOInstant(3,1)") == "not an output of the long conveyor" and nova._refusal("AOInstant(1,1.5)") != ""
    assert nova._refusal("SpeedFactor(21)") == "the speed of this run is 20 %"
    assert nova._refusal("MovJ(joint={0.00,0.00,90.00,0.00,-90.00,0.00})") == "the only joint move is the one to the taught park place"
    assert nova.park_joints is None  # so not even that one: an interrupted drive parks by straight moves
    m1 = v2_mark_run.build_m1(service, log, v2_mark_run.drive_spec(config, "m1"), 20)
    m1.policy.check("move", "MovL(215.000000,100.000000,200.000000,-30.000000)")
    m1.policy.check("dashboard", "DOExecute(1,0)")
    for port, command in (("move", "MovL(215.000000,100.000000,199.000000,-30.000000)"), ("move", "MovJ(215.000000,100.000000,200.000000,-30.000000)"),
                          ("dashboard", "DOExecute(1,1)"), ("dashboard", "DOExecute(3,0)"), ("dashboard", "SpeedFactor(60)")):
        with pytest.raises(ControlRefused):
            m1.policy.check(port, command)
    assert m1.tool_r_deg == -30.0
    assert v2_mark_run.drive_speed(config, "m1") == 10 and v2_mark_run.drive_speed(ready_config(**SETTINGS, v2__m1_speed_percent=80), "m1") == 20
    assert v2_mark_run.drive_speed(ready_config(**{**SETTINGS, "v2__nova_speed_percent": 80, "nova__speed_cap_percent": 15}), "nova") == 15


def test_a_reading_waits_for_a_picture_that_is_newer_than_the_robots_still_reading(monkeypatch):
    ages, sleeps = iter([0.9, 0.5, 0.02]), []
    vision = SimpleNamespace(session=SimpleNamespace(status=lambda: {"frame_age_s": next(ages)}))
    monkeypatch.setattr(calibration_marks, "freeze_with_frame", lambda vision, max_age_s: ("the picture", "its frame"))
    now = [10.0]
    clock = lambda: now[0]  # noqa: E731 (a clock a test moves)

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    assert calibration_marks.newer_picture(vision, 2.0, 10.0, clock, sleep) == ("the picture", "its frame") and len(sleeps) == 2
    old = SimpleNamespace(session=SimpleNamespace(status=lambda: {"frame_age_s": 30.0}))
    with pytest.raises(Refused, match="the camera brought no new picture within 3 s"):
        calibration_marks.newer_picture(old, 2.0, 10.0, clock, sleep)


def test_a_new_frozen_picture_keeps_the_readings_of_the_mark_and_each_kind_has_its_own_limit(monkeypatch):
    work = CrossWork()
    picture = SimpleNamespace(intrinsics={"fx_px": 600.0, "fy_px": 600.0, "ppx_px": 80.0, "ppy_px": 60.0}, width_px=160, height_px=120, taken="12:00:00",
                              depth_mm_at=lambda u, v, window_px=5: 700.0)
    for number in range(12):
        work.add_mark(picture, {"u": 10.0 + 10 * number, "v": 20.0}, 700.0, [10.0 * number, 0.0, 200.0], {"tool": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]}, "M1 Pro")
    with pytest.raises(Refused, match="12 readings of the mark are the most"):
        work.add_mark(picture, {"u": 150.0, "v": 90.0}, 700.0, [500.0, 0.0, 200.0], {"tool": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]}, "M1 Pro")
    assert work.add(30, 40).startswith("cross 13 at (30, 40)")  # a tape cross still fits beside 12 readings
    from cell_live.control import calibration_crosses

    monkeypatch.setattr(calibration_crosses, "freeze", lambda vision, max_age_s: picture)
    assert work.freeze(None, None).endswith("click the tape crosses in order; the 12 reading(s) of the mark stay")
    assert len(work.crosses) == 12 and all(cross["mark"] for cross in work.crosses)
    assert work.drop(lambda cross: bool(cross.get("mark"))) == 0
