"""What the V2 cell does when a run is interrupted (control/v2_settle.py, v2_cycle.py; asked for on 10 Dec 2026):
nothing is dropped, both arms end at their park places, and a belt that brings nothing says what to check."""

import time

import pytest

from cell_live.control.run_context import BoxState
from cell_live.control.states import MOVE_REFUSED, AbortRequested, Action, StepFault, StepPause
from cell_live.control.v2_cycle import V2RunController
from cell_live.control.v2_pick_steps import nova_place_candy
from cell_live.control.v2_settle import settle
from cell_live.control.v2_states import CANDY_MISSING, V2State
from cell_live.control.v2_steps import V2Context, V2Limits, _feed
from cell_live.tests import test_v2_arms as base
from cell_live.tests.control_fakes import FakeLog
from cell_live.tests.v2_fakes import Camera, thing

ZONES = {"candy": (700.0, 100.0, 900.0, 300.0), "card": (300.0, 100.0, 500.0, 300.0)}
PUT_BACK = [(-300, 100, 100), "release", (-300, 100, 300), "hold", (-400, 0, 300)]  # down where it was picked, let go, up, then the park place


def carrying(ctx, at=(-300.0, 100.0, 300.0)):
    """The Nova 2 holds a candy in the air; it was picked at (-300, 100) at a height of 100 mm."""
    ctx.nova.at[:3] = list(at)
    ctx.carried = {"arm": ctx.nova, "spec": ctx.nova_spec, "what": "candy", "pick": [-300.0, 100.0, 100.0], "pick_z": 100.0}
    return ctx


class Session:
    def __init__(self):
        self.keeps, self.closed = [], False

    def outputs_off(self):
        return []

    def close(self):
        self.closed = True
        return []

    def alarm_text(self):
        return "no error"


def run_one(ctx, action):
    session = Session()
    controller = V2RunController(lambda c: ctx, 1, session, FakeLog(), steps=(V2State.PLACE_CANDY,), actions={V2State.PLACE_CANDY: action})
    controller.start()
    return controller, session


def wait(predicate, timeout_s=8.0):
    deadline_s = time.monotonic() + timeout_s
    while not predicate() and time.monotonic() < deadline_s:
        time.sleep(0.01)
    assert predicate()


def test_an_item_in_the_air_goes_back_where_it_was_picked_and_both_arms_park():
    ctx = carrying(base.context(base.POINTS), at=(-350.0, 150.0, 300.0))
    ctx.m1.at[:3] = [215.0, 203.0, 130.0]  # the M1 Pro stands low over the box
    assert settle(ctx) == ["the Nova 2 put the candy back where it was picked"] and ctx.carried is None
    assert ctx.nova.calls == ["hold", (-300, 100, 300), *PUT_BACK]  # first back over the place it came from
    assert ctx.m1.calls == ["hold", (215, 203, 200), (215, 100, 200)]  # straight up, then its park place


def test_an_arm_in_alarm_is_not_moved_and_keeps_what_it_holds_until_it_is_revived():
    ctx, done = carrying(base.context(base.POINTS)), []
    ctx.nova.alarm_text = lambda: "alarm ids [3]"
    assert settle(ctx) == ["the Nova 2 reports an alarm (alarm ids [3]) and was not moved: it keeps its suction on the candy"]
    assert ctx.nova.calls == [] and ctx.carried is not None
    ctx.nova.clear_alarm = lambda: done.append("clear") or "alarm was: alarm ids [3]; ClearError sent"
    ctx.nova.enable_again = lambda: (done.append("enable"), setattr(ctx.nova, "alarm_text", lambda: "no error"))
    assert settle(ctx, revive=True) == ["the Nova 2 put the candy back where it was picked"] and done == ["clear", "enable"]
    assert ctx.nova.calls == PUT_BACK and ctx.carried is None


def test_an_arm_that_cannot_go_says_so_and_nothing_is_raised():
    ctx = base.context(base.POINTS)
    ctx.nova_spec = base.spec("nova2", {"candy_pick": 100.0, "candy_place": 150.0}, (-400.0, 0.0), way=lambda start, end, name: f"the way to {name} does not fit")
    notes = settle(carrying(ctx, at=(-350.0, 150.0, 300.0)))
    assert len(notes) == 1 and "could not put the candy down" in notes[0] and notes[0].endswith("it keeps its suction on the candy")
    assert ctx.nova.calls == [] and ctx.carried is not None


def test_an_abort_while_an_item_is_carried_sets_it_down_and_parks_the_arm():
    ctx = base.context(base.POINTS)

    def action(c, box):
        carrying(c)
        raise AbortRequested()

    controller, session = run_one(ctx, action)
    wait(lambda: controller.finished)
    assert ctx.nova.calls == PUT_BACK and ctx.carried is None and session.closed
    assert controller.box_results[0]["result"] == "aborted"


def test_a_pause_while_an_item_is_carried_sets_it_down_first_and_says_so():
    ctx = base.context(base.POINTS)

    def action(c, box):
        carrying(c)
        raise StepPause(MOVE_REFUSED, "the Nova 2 refused a move")

    controller, _session = run_one(ctx, action)
    wait(lambda: controller.state.value == "PAUSED")
    assert controller.pause_reason.endswith("the Nova 2 refused a move; the Nova 2 put the candy back where it was picked") and ctx.nova.calls == PUT_BACK
    controller.act(Action.ABORT)
    wait(lambda: controller.finished)


def test_a_fault_parks_the_arm_that_can_and_abort_revives_the_one_in_alarm():
    ctx = base.context(base.POINTS)
    ctx.nova.alarm_text = lambda: "alarm ids [3]"
    ctx.nova.clear_alarm = lambda: "alarm was: alarm ids [3]; ClearError sent"
    ctx.nova.enable_again = lambda: setattr(ctx.nova, "alarm_text", lambda: "no error")

    def action(c, box):
        carrying(c)
        c.m1.at[:3] = [215.0, 203.0, 130.0]
        raise StepFault("robot alarm: alarm ids [3]")

    controller, session = run_one(ctx, action)
    wait(lambda: controller.state.value == "FAULT")
    assert "was not moved: it keeps its suction on the candy" in controller.fault and "Abort clears the alarm" in controller.fault
    assert session.keeps == [ctx.nova] and ctx.nova.calls == [] and ctx.m1.calls == ["hold", (215, 203, 200), (215, 100, 200)]
    controller.act(Action.ABORT)
    wait(lambda: controller.finished)
    assert ctx.nova.calls == PUT_BACK and session.keeps == [] and ctx.carried is None


def test_after_the_software_stop_nothing_moves():
    ctx = carrying(base.context(base.POINTS))
    controller = V2RunController(lambda c: ctx, 1, Session(), FakeLog(), steps=(V2State.PLACE_CANDY,), actions={V2State.PLACE_CANDY: lambda c, box: None})
    controller._estopped = True
    assert controller._settle() == [] and ctx.nova.calls == [] and ctx.m1.calls == []


class Belt:
    def __init__(self):
        self.calls = []

    def run(self, key):
        self.calls.append(("run", key))

    def stop(self, key):
        self.calls.append(("stop", key))


def test_a_belt_that_brings_nothing_runs_twice_then_the_run_pauses_and_says_what_to_check():
    clock, belt, log = base.FakeClock(), Belt(), FakeLog()
    ctx = V2Context(belt, Camera(lambda frame: [], clock), V2Limits(1.0, 1.0, 0.0, 2, 0.0, 2, ZONES, feed_cycles=2), log, lambda: None, clock.advance, clock)
    with pytest.raises(StepPause) as pause:
        _feed(ctx, "belt_a", "candy", 2, CANDY_MISSING)
    assert belt.calls == [("run", "belt_a"), ("stop", "belt_a")] * 2
    assert pause.value.detail.startswith("0 of 2 in the area after 1 s: Belt A (candy) ran 2 time(s) and brought no candy to its pick end")
    assert "the belt does not run: check that it moves" in pause.value.detail and any("runs once more (2 of 2)" in str(row) for row in log.rows)


def test_with_one_candy_it_is_placed_and_the_belt_is_tried_twice_for_the_other():
    ctx, box, belt = base.context(base.POINTS), BoxState(1), Belt()
    ctx.cell, ctx.limits = belt, V2Limits(1.0, 1.0, 0.0, 1, 0.0, 2, ZONES, feed_cycles=2)
    one = [thing("candy", 800, 250), thing("candy", 830, 50), *base.SEEN[2:]]  # one in the area, the other never comes
    gone = [thing("candy", 800, 50), thing("candy", 830, 60), *base.SEEN[2:]]
    ctx.vision.detect = lambda frame: one if "grip" not in ctx.nova.calls else gone
    with pytest.raises(StepPause) as pause:
        nova_place_candy(ctx, box)
    assert box.placed == [{"type": "candy"}] and belt.calls == [("run", "belt_a"), ("stop", "belt_a")] * 2
    assert pause.value.reason == CANDY_MISSING and pause.value.detail.startswith("1 of 2 candies are in the box; 0 of 1 in the area after 1 s")
