"""The fixes after the review of the V2 cell's failure paths (10 Dec 2026): each test is one finding of that review."""

import math
import time

import pytest

from cell_live.control import v2_arms
from cell_live.control.run_context import BoxState
from cell_live.control.states import MOVE_REFUSED, Action, StepPause
from cell_live.control.v2_cycle import V2RunController
from cell_live.control.v2_moves import _park_first
from cell_live.control.v2_pick_steps import m1_place_card, nova_place_candy
from cell_live.control.v2_states import CANDY_MISSING, V2State
from cell_live.control.v2_steps import V2Context, V2Limits, _feed, box_out
from cell_live.tests import test_v2_arms as base
from cell_live.tests.control_fakes import FakeLog
from cell_live.tests.test_v2_settle import ZONES, Belt, Session, carrying, run_one, wait
from cell_live.tests.v2_fakes import Camera, thing


def near_axis(start, end, name, least_mm=175.0):
    """The M1 Pro's rule in short: a straight line must stay this far from the robot's own axis."""
    nearest = min(math.hypot(start[0] + part / 50 * (end[0] - start[0]), start[1] + part / 50 * (end[1] - start[1])) for part in range(51))
    return "" if nearest >= least_mm else f"the straight move to {name} passes {nearest:.0f} mm from its axis"


def test_an_arm_goes_round_its_own_axis_to_its_park_place_when_the_straight_line_is_refused():
    """From above the card (-9, 271) the M1 Pro's line to its park place (254, -157) passes 134 mm from its axis."""
    ctx = base.context(base.POINTS)
    ctx.m1_spec = base.spec("m1pro", {}, (254.0, -157.0), way=near_axis)
    ctx.m1.at[:3] = [-9.0, 271.0, 200.0]
    _park_first(ctx, ctx.m1, ctx.m1_spec)
    assert ctx.m1.calls[0] == "hold" and len(ctx.m1.calls) == 3 and ctx.m1.calls[2] == (254, -157, 200)
    assert math.hypot(*ctx.m1.calls[1][:2]) > 250 and ctx.m1.calls[1][0] > 200  # the place in between lies out on the box's side
    ctx.m1_spec = base.spec("m1pro", {}, (254.0, -157.0), way=lambda start, end, name: "no way at all")
    ctx.m1.at[:3] = [-9.0, 271.0, 200.0]
    with pytest.raises(StepPause):
        _park_first(ctx, ctx.m1, ctx.m1_spec)


class StopArm:
    def __init__(self, wait_s=0.0):
        self.wait_s, self.closed_with, self.off = wait_s, None, 0

    def software_estop(self):
        time.sleep(self.wait_s)
        return ["stopped"]

    def outputs_off(self):
        self.off += 1
        return ["gripper off"]

    def close(self, keep_grip=False):
        self.closed_with = keep_grip
        return ["disabled"]


def test_the_software_stop_reaches_one_arm_while_the_other_does_not_answer(monkeypatch):
    monkeypatch.setattr(v2_arms, "STOP_WAIT_S", 0.2)
    silent, quick = StopArm(wait_s=3.0), StopArm()
    session = v2_arms.Session(None, [silent, quick], inputs=None)
    started = time.monotonic()
    reports = session.software_estop()
    assert time.monotonic() - started < 1.5 and reports[-1] == "stopped" and "no answer to the stop" in reports[0]
    assert silent.estopped and quick.estopped


def test_an_item_that_could_not_be_put_down_is_not_dropped_when_the_run_ends():
    holding, free = StopArm(), StopArm()
    session = v2_arms.Session(None, [holding, free], inputs=type("Inputs", (), {"stop": lambda self: None})())
    session.keeps = [holding]
    reports = session.close()
    assert holding.closed_with is True and free.closed_with is False and any("take it off the cup by hand" in report for report in reports)


def test_a_candy_without_a_place_for_the_robot_pauses_instead_of_feeding_for_ever():
    ctx, box, belt = base.context(base.POINTS, locate=lambda robot, frame, objects: [None, None, *base.POINTS[robot][2:]]), BoxState(1), Belt()
    ctx.cell, box.placed = belt, [{"type": "candy"}]  # one candy is in the box; the other is seen at the belt's end but has no depth
    with pytest.raises(StepPause) as pause:
        nova_place_candy(ctx, box)
    assert pause.value.reason == CANDY_MISSING and "no place for it inside the Nova 2's reach" in pause.value.detail and belt.calls == []


def test_resume_does_not_go_on_while_an_arm_still_holds_an_item():
    ctx, steps = base.context(base.POINTS), []
    ctx.nova_spec = base.spec("nova2", {"candy_pick": 100.0, "candy_place": 150.0}, (-400.0, 0.0), way=lambda start, end, name: "the way does not fit")

    def action(c, box):
        steps.append("step")
        if len(steps) == 1:
            carrying(c, at=(-350.0, 150.0, 300.0))
            raise StepPause(MOVE_REFUSED, "the Nova 2 refused a move")

    controller, session = run_one(ctx, action)
    wait(lambda: controller.state.value == "PAUSED")
    assert "keeps its suction on the candy" in controller.pause_reason and session.keeps == [ctx.nova]
    controller.act(Action.RETRY)  # the Resume button
    wait(lambda: controller.state.value == "PAUSED" and "it is set down before the run goes on" in controller.pause_reason)
    assert steps == ["step"]  # the step was not started again with the item still on the cup
    controller.act(Action.ABORT)
    wait(lambda: controller.finished)


def test_an_item_seen_in_some_pictures_only_ends_in_a_pause_not_in_an_endless_look():
    clock, belt = base.FakeClock(), Belt()
    flicker = lambda frame: [thing("candy", 800, 260)] if frame % 2 else []  # noqa: E731 (never twice in a row, never missing twice in a row)
    ctx = V2Context(belt, Camera(flicker, clock), V2Limits(1.0, 1.0, 0.0, 2, 0.0, 2, ZONES, feed_cycles=2), FakeLog(), lambda: None, clock.advance, clock)
    with pytest.raises(StepPause) as pause:
        _feed(ctx, "belt_a", "candy", 2, CANDY_MISSING)
    assert "in some pictures and not in others" in pause.value.detail and (not belt.calls or belt.calls[-1] == ("stop", "belt_a"))


def test_an_item_is_counted_when_it_is_let_go_also_if_the_lift_after_it_fails():
    ctx, box = base.context(base.POINTS), BoxState(1)
    plain = ctx.m1.move_to

    def move_to(x, y, z, **more):  # the lift out of the box is refused
        if "release" in ctx.m1.calls:
            raise RuntimeError("move refused")
        plain(x, y, z, **more)

    ctx.m1.move_to = move_to
    with pytest.raises(StepPause):
        m1_place_card(ctx, box)
    assert box.placed == [{"type": "card"}] and ctx.carried is None  # a Resume must not bring a second card


def test_a_skipped_box_that_stands_before_the_m1_pro_is_brought_to_its_sensor_first():
    class Cell(Belt):
        sees = False

        def sees_box(self, sensor):
            return self.sees

    cell, clock, box = Cell(), base.FakeClock(), BoxState(1)
    ctx = V2Context(cell, Camera(lambda frame: [], clock), V2Limits(0.5, 1.0, 0.0, 1, 0.0, 2, ZONES), FakeLog(), lambda: None, clock.advance, clock)
    box.skipped = True
    with pytest.raises(StepPause) as pause:  # no box ever comes to the sensor: said, and the conveyor is stopped
        box_out(ctx, box)
    assert pause.value.reason == "box did not reach the M1 Pro" and cell.calls == [("run", "long"), ("stop", "long")]


def test_the_step_names_used_here_exist():
    assert V2State.PLACE_CANDY in V2RunController(lambda c: base.context(base.POINTS), 1, Session(), FakeLog()).steps
