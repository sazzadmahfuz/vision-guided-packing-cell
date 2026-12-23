"""The steps of one box on the V2 cell (control/v2_steps.py, control/v2_cycle.py) with stand-ins for the
conveyors, the box sensors and the camera. No hardware. What must hold: a conveyor a step started is stopped
when the step ends, however it ends; the arms' steps wait for a person; every pause leaves all conveyors off."""

import time

import pytest

from cell_live.control.states import AbortRequested, StepFault, StepPause
from cell_live.control.v2_cycle import V2RunController
from cell_live.control.v2_states import V2_STEPS, HandStep, V2State
from cell_live.control.v2_steps import STEPS, V2Context, V2Limits, box_out, box_to_m1, box_to_nova, feed_candy, feed_card, in_zone
from cell_live.tests.control_fakes import FakeClock, FakeLog
from cell_live.tests.v2_fakes import Camera, Cell, thing

ZONES = {"candy": (700.0, 100.0, 900.0, 300.0), "card": (300.0, 100.0, 500.0, 300.0)}
TWO_CANDIES = [thing("candy", 750), thing("candy", 850)]


def limits(**changes):
    values = {"box_travel_timeout_s": 5.0, "feed_timeout_s": 5.0, "settle_s": 0.0, "feed_frames": 2, "box_out_extra_s": 0.0,
              "candies_per_box": 2, "zones": ZONES}
    return V2Limits(**{**values, **changes})


def context(cell=None, seen=lambda frame: [], **changes):
    clock = FakeClock()
    camera = Camera(seen, clock)
    return V2Context(cell or Cell(), camera, limits(**changes), FakeLog(), lambda: None, clock.advance, clock)


def test_the_eight_steps_are_the_teams_cycle_in_order():
    assert [step.value for step in V2_STEPS] == ["BOX_TO_NOVA", "FEED_CANDY", "NOVA_PLACE_CANDY", "BOX_TO_M1", "FEED_CARD",
                                                 "M1_PLACE_CARD", "M1_CLOSE_LID", "BOX_OUT"]
    assert set(STEPS) == set(V2_STEPS)


def test_the_long_conveyor_brings_the_box_to_the_sensor_and_stops():
    ctx = context(Cell(arrive={"nova": 3}))
    box_to_nova(ctx, None)
    assert ctx.cell.calls == [("run", "long"), ("stop", "long")] and ctx.cell.running == set()
    assert ctx.log.rows[-1]["event"] == "the box is at the Nova 2: its box sensor sees it"
    there = context(Cell())
    there.cell.sensors["m1"] = True
    box_to_m1(there, None)
    assert there.cell.calls == [] and "already at the M1 Pro" in there.log.rows[-1]["event"]  # it is not pushed on


def test_a_box_that_does_not_come_pauses_with_the_conveyor_stopped():
    ctx = context(Cell(), box_travel_timeout_s=1.0)
    with pytest.raises(StepPause) as pause:
        box_to_m1(ctx, None)
    assert pause.value.reason == "box did not reach the M1 Pro" and "within 1 s" in pause.value.detail
    assert ctx.cell.calls == [("run", "long"), ("stop", "long")]


def test_a_small_belt_runs_until_the_camera_sees_the_items_in_their_area():
    frames = {1: [], 2: [thing("candy", 750)], 3: [thing("candy", 750), thing("candy", 650)]}  # the second is not there yet
    ctx = context(seen=lambda frame: frames.get(frame, TWO_CANDIES))
    feed_candy(ctx, None)
    assert ctx.cell.calls == [("run", "belt_a"), ("stop", "belt_a")] and ctx.vision.frames == 5  # stopped at 4, seen again at 5
    assert ctx.log.rows[-1]["event"] == "2 candy in the pick area, seen in 2 pictures in a row"
    card = context(seen=lambda frame: [thing("card", 400, 260)])  # at the end of its area: Belt B stops there (14 Dec 2026)
    feed_card(card, None)
    assert card.cell.calls == [] and card.vision.frames == 2  # it lies there already: the belt does not start


def test_an_item_that_slides_out_again_restarts_the_belt_but_one_picture_without_it_does_not():
    gone = {frame: [thing("candy", 750)] for frame in (2, 3, 4)}  # 8 Dec 2026: the belt waits feed_frames pictures before it starts again
    ctx = context(seen=lambda frame: {1: TWO_CANDIES, **gone}.get(frame, TWO_CANDIES))
    feed_candy(ctx, None)
    assert ctx.cell.calls == [("run", "belt_a"), ("stop", "belt_a")]
    ctx = context(seen=lambda frame: {1: TWO_CANDIES, 2: gone[2]}.get(frame, TWO_CANDIES))
    feed_candy(ctx, None)
    assert ctx.cell.calls == []


def test_only_whole_items_of_the_right_kind_inside_the_area_count():
    zone = ZONES["card"]
    assert in_zone(thing("card", 400), "card", zone)
    assert not in_zone(thing("candy", 400), "card", zone)  # another kind
    assert not in_zone(thing("card", 400, edge=True), "card", zone)  # cut by the picture's border
    assert not in_zone(thing("card", 501), "card", zone) and not in_zone(thing("card", 400, v=301), "card", zone)
    assert not in_zone({"type": "card"}, "card", zone)


def test_items_that_do_not_come_pause_with_the_belt_stopped():
    ctx = context(seen=lambda frame: [thing("candy", 750)], feed_timeout_s=1.0)
    with pytest.raises(StepPause) as pause:
        feed_candy(ctx, None)
    assert pause.value.reason == "candy missing" and pause.value.detail.startswith("1 of 2 in the area after 1 s: Belt A (candy) ran 1 time(s)")
    assert ctx.cell.calls == [("run", "belt_a"), ("stop", "belt_a")] and ctx.cell.running == set()


def test_the_box_leaves_or_the_run_pauses():
    cell = Cell(leave={"m1": 2})
    cell.sensors["m1"] = True
    ctx = context(cell)
    box_out(ctx, None)
    assert cell.calls == [("run", "long"), ("stop", "long")] and ctx.log.rows[-1]["event"] == "the box has left the M1 Pro stop"
    stuck = Cell()
    stuck.sensors["m1"] = True
    with pytest.raises(StepPause) as pause:
        box_out(context(stuck, box_travel_timeout_s=1.0), None)
    assert pause.value.reason == "box did not leave" and stuck.calls == [("run", "long"), ("stop", "long")]


@pytest.mark.parametrize("error", [AbortRequested(), StepFault("sensor lost"), RuntimeError("anything")])
def test_a_conveyor_is_stopped_whatever_ends_its_step(error):
    def stop_here():
        raise error

    for step, key in ((box_to_nova, "long"), (feed_candy, "belt_a"), (feed_card, "belt_b"), (box_out, "long")):
        ctx = context(Cell())
        ctx.cell.sensors["m1"] = step is box_out
        calls = []
        ctx.checkpoint = lambda: (calls.append(1), stop_here())[1] if "long" in ctx.cell.running or len(calls) else calls.append(1)
        with pytest.raises(type(error)):
            step(ctx, None)
        assert ctx.cell.running == set() and ctx.cell.calls[-1] == ("stop", key), step.__name__


@pytest.mark.parametrize("step", [V2State.PLACE_CANDY, V2State.PLACE_CARD, V2State.CLOSE_LID])
def test_the_arms_steps_are_for_a_person_and_switch_nothing(step):
    ctx = context()
    with pytest.raises(HandStep, match="does not move in this run.*then Resume"):
        STEPS[step](ctx, type("Box", (), {"lid": "not done"})())
    assert ctx.cell.calls == []


# The whole cycle, in its thread


def wait_for(predicate, timeout_s=3.0):
    deadline_s = time.monotonic() + timeout_s
    while not predicate() and time.monotonic() < deadline_s:
        time.sleep(0.005)
    assert predicate()


def run(cell, seen, boxes=1, **changes):
    log, camera = FakeLog(), Camera(seen)
    numbers = limits(**{"box_travel_timeout_s": 0.3, "feed_timeout_s": 0.3, **changes})
    controller = V2RunController(lambda c: V2Context(cell, camera, numbers, log, c.checkpoint, c.sleep, time.monotonic), boxes, cell, log)
    controller.start()
    return controller, log


def everything(frame):
    return TWO_CANDIES + [thing("card", 400, 260)]


def paused_at(controller, step):
    wait_for(lambda: controller.state.value == "PAUSED" and controller.step is step)


def test_one_box_goes_through_all_steps_and_waits_for_the_person_three_times():
    cell = Cell(arrive={"nova": 2, "m1": 6}, leave={"m1": 9})
    controller, log = run(cell, everything)
    for step, words in ((V2State.PLACE_CANDY, "put the 2 candies into the box"), (V2State.PLACE_CARD, "put the card into the box"),
                        (V2State.CLOSE_LID, "put the lid on the box")):
        paused_at(controller, step)
        assert controller.pause_reason.startswith(f"by hand: {words}") and cell.running == set()
        assert cell.calls[-1] == ("outputs_off", "")  # every conveyor stands while the person works
        assert controller.act(controller_action("retry")) == "retry accepted"
    wait_for(lambda: controller.finished)
    entered = [row["event"][6:] for row in log.rows if row["event"].startswith("enter ")]
    assert entered == [step.value for step in V2_STEPS] + ["BOX_DONE"]
    assert controller.box_results == [{"box": 1, "result": "done", "placed": [], "lid": "by hand"}]
    assert cell.calls[-1] == ("outputs_off", "") and ("close", "") in cell.calls and log.closed


def controller_action(name):
    from cell_live.control.states import Action
    return Action(name)


def test_a_problem_pauses_and_resume_tries_the_same_step_again():
    cell = Cell()  # no box ever comes
    controller, _log = run(cell, everything)
    paused_at(controller, V2State.BOX_TO_NOVA)
    assert controller.pause_reason.startswith("box did not reach the Nova 2") and cell.running == set()
    cell.sensors["nova"] = True  # the operator pushed the box to the sensor
    controller.act(controller_action("retry"))
    paused_at(controller, V2State.PLACE_CANDY)  # the same step passed, the feed passed, now the person
    controller.act(controller_action("abort"))
    wait_for(lambda: controller.finished)
    assert controller.box_results[-1]["result"] == "aborted"


def test_skip_box_sends_the_unfinished_box_out():
    cell = Cell(arrive={"nova": 1}, leave={"m1": 3})
    controller, log = run(cell, everything)
    paused_at(controller, V2State.PLACE_CANDY)
    cell.sensors["m1"] = True  # for the test: the way out is watched by the sensor at the M1 Pro
    controller.act(controller_action("skip_box"))
    wait_for(lambda: controller.finished)
    entered = [row["event"][6:] for row in log.rows if row["event"].startswith("enter ")]
    assert entered == ["BOX_TO_NOVA", "FEED_CANDY", "NOVA_PLACE_CANDY", "BOX_OUT", "BOX_DONE"]
    assert controller.box_results == [{"box": 1, "result": "skipped by the operator, sent out unfinished", "placed": [], "lid": "not done"}]


def test_lost_sensors_are_a_fault_with_everything_off_and_only_abort_ends_it():
    cell = Cell()
    cell.fault = StepFault("the Nova 2's inputs are not read any more (no packet in time): a box sensor cannot be seen")
    controller, _log = run(cell, everything)
    wait_for(lambda: controller.state.value == "FAULT")
    assert "a box sensor cannot be seen" in controller.fault and cell.running == set() and ("outputs_off", "") in cell.calls
    assert controller.act(controller_action("retry")) == "after a FAULT only Abort is possible"
    controller.act(controller_action("abort"))
    wait_for(lambda: controller.finished)


def test_the_software_stop_and_the_operators_pause_stop_every_conveyor():
    cell = Cell()
    controller, _log = run(cell, everything, box_travel_timeout_s=30.0)
    wait_for(lambda: "long" in cell.running)
    controller.request_pause()
    paused_at(controller, V2State.BOX_TO_NOVA)
    assert controller.pause_reason == "paused by the operator" and cell.running == set()
    controller.act(controller_action("retry"))
    wait_for(lambda: "long" in cell.running)
    assert controller.estop() == ["Long conveyor stopped", "Belt A (candy) stopped", "Belt B (cards) stopped"]
    wait_for(lambda: controller.state.value == "FAULT" and cell.running == set())
    assert "software e-stop (not the physical emergency stop)" in controller.fault
    controller.act(controller_action("abort"))
    wait_for(lambda: controller.finished)
