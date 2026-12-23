"""A small belt stops when one item is at its end, and the Nova 2 takes the candies one after another (8 Dec 2026)."""

from cell_live.control.run_context import BoxState
from cell_live.control.v2_pick_steps import nova_place_candy
from cell_live.control.v2_states import CANDY_MISSING
from cell_live.control.v2_steps import V2Context, V2Limits, _feed
from cell_live.tests import test_v2_arms as base
from cell_live.tests.control_fakes import FakeLog
from cell_live.tests.v2_fakes import thing

ZONES = {"candy": (700.0, 100.0, 900.0, 300.0), "card": (300.0, 100.0, 500.0, 300.0)}  # the end part of the candy area: v 250 to 300


class Belt:
    def __init__(self):
        self.calls = []

    def run(self, key):
        self.calls.append(("run", key))

    def stop(self, key):
        self.calls.append(("stop", key))


class Pictures:
    def __init__(self, shots):
        self.shots, self.taken = shots, 0

    def read(self):
        return "frame"

    def detect(self, frame):
        self.taken += 1
        return self.shots[min(self.taken, len(self.shots)) - 1]


def feed(shots, frames=2, belt_key="belt_a", kind="candy", needed=2, **more):
    clock, belt, log = base.FakeClock(), Belt(), FakeLog()
    ctx = V2Context(belt, Pictures(shots), V2Limits(1.0, 5.0, 0.0, frames, 0.0, 2, ZONES), log, lambda: None, clock.advance, clock)
    _feed(ctx, belt_key, kind, needed, CANDY_MISSING, **more)
    return belt, log


def test_a_card_runs_on_to_the_end_of_its_area_before_belt_b_stops():
    """14 Dec 2026: Belt B stopped a card as it came into the top of its area, where the M1 Pro reaches it only with its
    first joint at its limit (run 20261214_161810 paused there)."""
    shots = [[thing("card", 400, 110)], [thing("card", 400, 180)], [thing("card", 400, 255)], [thing("card", 400, 258)]]
    belt, log = feed(shots, belt_key="belt_b", kind="card", needed=1, to_end=True)
    assert belt.calls == [("run", "belt_b"), ("stop", "belt_b")] and any("1 card, at the end of its belt," in str(row) for row in log.rows)
    belt, _log = feed(shots, belt_key="belt_b", kind="card", needed=1)  # the rule until then: any place in the area
    assert belt.calls == []


def test_one_candy_at_the_end_of_the_belt_stops_it_although_two_are_wanted():
    """Run 20261208_161640: Belt A ran 23 s and 10 s more, it stopped only with two candies in the area at once."""
    belt, log = feed([[], [], [thing("candy", 800, 150)], [thing("candy", 800, 260)], [thing("candy", 800, 262)]])
    assert belt.calls == [("run", "belt_a"), ("stop", "belt_a")]
    assert any("1 of 2 candy, at the end of the belt" in str(row) for row in log.rows)


def test_one_picture_without_the_candy_does_not_start_the_belt():
    belt, _log = feed([[thing("candy", 800, 260)], [], [thing("candy", 800, 261)], [thing("candy", 800, 262)]])
    assert belt.calls == []


def test_the_nova_2_takes_one_candy_and_belt_a_brings_the_next():
    ctx, box, belt = base.context(base.POINTS), BoxState(1), Belt()
    ctx.cell = belt
    rest = base.SEEN[2:]
    first = [thing("candy", 800, 250), thing("candy", 830, 50), *rest]  # one in the area, the other still above it
    none = [thing("candy", 800, 50), thing("candy", 830, 60), *rest]
    second = [thing("candy", 800, 50), thing("candy", 830, 280), *rest]
    ctx.vision.detect = lambda frame: first if "grip" not in ctx.nova.calls else (second if belt.calls else none)
    nova_place_candy(ctx, box)
    assert box.placed == [{"type": "candy"}, {"type": "candy"}] and ctx.nova.calls.count("grip") == 2
    assert belt.calls == [("run", "belt_a"), ("stop", "belt_a")]
    lowered = [call for call in ctx.nova.calls if isinstance(call, tuple) and call[2] == 150]
    assert len(lowered) == 2 and lowered[1][0] - lowered[0][0] == 50  # side by side in the box: the gap of the settings


def test_the_candy_nearest_the_end_of_the_belt_is_taken_first_and_the_tool_correction_moves_every_place():
    """Run 20261208_163441: the Nova 2 took the candy further back first, and the cup came down beside the middle."""
    ctx, box = base.context(base.POINTS, nova_tool_mm=(5.0, -10.0)), BoxState(1)
    back, front = base.NOVA_POINTS[0], base.NOVA_POINTS[1]
    both = [thing("candy", 800, 150), thing("candy", 830, 280), *base.SEEN[2:]]  # the second listed is nearer the end
    ctx.vision.detect = lambda frame: both if "grip" not in ctx.nova.calls else [both[0], thing("candy", 830, 20), *both[2:]]
    nova_place_candy(ctx, box)
    downs = [call for call in ctx.nova.calls if isinstance(call, tuple) and call[2] == 100]
    assert downs == [(round(front[0] + 5), round(front[1] - 10), 100), (round(back[0] + 5), round(back[1] - 10), 100)]
    centre = base.NOVA_POINTS[3]
    lowered = [call for call in ctx.nova.calls if isinstance(call, tuple) and call[2] == 150]
    assert [call[1] for call in lowered] == [round(centre[1] - 10)] * 2 and sum(call[0] for call in lowered) == 2 * round(centre[0] + 5)


def test_the_card_step_of_a_run_asks_for_the_end_of_the_belt():
    """Run 20261214_165738: the rule was there and the card step did not ask for it. The card stayed at the top of its
    area and the M1 Pro's move to it was refused (its first joint at 85.8 deg)."""
    from cell_live.control.v2_steps import feed_card

    clock, belt, log = base.FakeClock(), Belt(), FakeLog()
    shots = [[thing("card", 400, 110)], [thing("card", 400, 180)], [thing("card", 400, 255)], [thing("card", 400, 258)]]
    ctx = V2Context(belt, Pictures(shots), V2Limits(1.0, 5.0, 0.0, 2, 0.0, 2, ZONES), log, lambda: None, clock.advance, clock)
    feed_card(ctx, None)
    assert belt.calls == [("run", "belt_b"), ("stop", "belt_b")]
