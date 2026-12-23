"""After a carry the camera must show that the item left its place; an Abort during a carry puts the item back; the three
speeds of the Run screen (all asked for on 10 Dec 2026)."""

import pytest

from cell_live.control.run_context import BoxState
from cell_live.control.states import AbortRequested, StepPause
from cell_live.control.v2_now import speeds
from cell_live.control.v2_pick_steps import m1_place_card, nova_place_candy
from cell_live.control.v2_settle import settle
from cell_live.tests import test_v2_arms as base
from cell_live.tests.v2_fakes import ready_config, thing


def test_a_candy_that_still_lies_where_it_was_is_not_counted_and_the_run_pauses():
    """Until 10 Dec 2026 a pick that failed was counted as placed, and the box went on with one candy, or none."""
    ctx, box = base.context(base.POINTS, pick_check=True), BoxState(1)  # the stand-in camera keeps showing both candies
    with pytest.raises(StepPause) as pause:
        nova_place_candy(ctx, box)
    assert box.placed == [] and pause.value.reason == "candy missing"
    assert pause.value.detail.startswith("the Nova 2 did not lift the candy in two tries: it still lies where it was")
    # 14 Dec 2026: one missed pick is tried again from where the arm stands; only the second miss pauses (and parks, test_v2_settle.py)
    assert ctx.nova.calls.count("grip") == 2 and any("One more try from where the arm stands" in str(row) for row in ctx.log.rows)


def test_candies_that_left_their_places_are_counted_and_the_last_one_is_checked_too():
    def locate(robot, frame, objects):  # a candy carried away has no place on the belt any more
        return [None if one["type"] == "candy" and one["v"] < 100 else point for one, point in zip(objects, base.POINTS[robot])]

    ctx, box = base.context(base.POINTS, pick_check=True, locate=locate), BoxState(1)
    both = base.SEEN
    away = [thing("candy", 800, 20), thing("candy", 830, 20), *both[2:]]  # outside the area: no longer on the belt's end
    ctx.vision.detect = lambda frame: [both, [away[0], both[1], *both[2:]], away][min(2, ctx.nova.calls.count("grip"))]
    looks = ctx.vision.frames
    nova_place_candy(ctx, box)
    assert box.placed == [{"type": "candy"}] * 2 and ctx.nova.calls.count("grip") == 2
    assert ctx.vision.frames - looks == 3 * 2  # a picture before each candy and one after the last (two frames each)


def test_a_card_that_still_lies_on_its_belt_is_not_counted():
    ctx, box = base.context(base.POINTS, pick_check=True), BoxState(1)
    with pytest.raises(StepPause) as pause:
        m1_place_card(ctx, box)
    assert box.placed == [] and pause.value.reason == "card missing" and "the M1 Pro did not lift the card" in pause.value.detail


def test_an_abort_after_the_lift_stops_the_carry_and_the_item_goes_back_where_it_was():
    ctx, box = base.context(base.POINTS), BoxState(1)
    plain = ctx.sleep

    def sleep(seconds):  # the run controller's sleep raises when an Abort is pending; the carry asks with 0 s after the lift
        if seconds == 0.0:
            raise AbortRequested()
        plain(seconds)

    ctx.sleep = sleep
    with pytest.raises(AbortRequested):
        nova_place_candy(ctx, box)
    assert ctx.nova.calls == ["hold", (-300, 100, 300), (-300, 100, 100), "grip", (-300, 100, 300)] and ctx.carried["what"] == "candy"
    ctx.sleep, ctx.nova.calls = plain, []
    assert settle(ctx) == ["the Nova 2 put the candy back where it was picked"] and box.placed == []
    assert ctx.nova.calls == [(-300, 100, 100), "release", (-300, 100, 300), "hold", (-400, 0, 300)]


def test_the_run_screen_gets_the_three_speeds_with_their_limits_and_the_gate_keeps_the_nova_2_under_its_cap():
    config = ready_config(nova__speed_cap_percent=25)
    assert speeds(config)["m1"]["value"] == 10 and speeds(config)["nova"] == {"value": 10, "max": 25, "note": "limit: nova.speed_cap_percent"}
    assert speeds(config)["long"]["value"] == 2.0 and speeds(config)["long"]["max"] == 5.0 and "3 Dec 2026" in speeds(config)["long"]["note"]
    fast = ready_config(**base.TAUGHT, v2__candy_by="arm", v2__nova_speed_percent=30)
    assert "v2.nova_speed_percent = 30 % must be from 1 to nova.speed_cap_percent = 10 %" in base.check(base.facts(fast)).problems
    assert base.check(base.facts(ready_config(**base.TAUGHT, v2__candy_by="arm"))).ok
