"""The way round an arm's own axis when the straight line is refused (control/v2_moves.way), with the Nova 2's own
rule and its limits of 14 Dec 2026. No hardware."""

import math

import pytest

from cell_live.control.states import MOVE_REFUSED, StepPause
from cell_live.control.v2_arms import BASE_CLEAR_MM, ArmSpec, _nova_way
from cell_live.control.v2_moves import _park_first, way
from cell_live.control.v2_nova import outside
from cell_live.tests import test_v2_arms as base

LIMITS = (-480.0, -70.0, -490.0, 420.0, 140.0, 330.0)  # nova.workspace_limits_mm, unchanged since 8 Dec 2026
PARK = (-321.0, 387.4)  # v2.nova_park_x_mm, v2.nova_park_y_mm
TRAVEL_MM = 245.0


def nova(limits=LIMITS):
    return ArmSpec("Nova 2", "nova2", TRAVEL_MM, PARK, {}, lambda start, end, name: _nova_way(limits, TRAVEL_MM, start, end, name),
                   lambda point: not outside(limits, [point[0], point[1], TRAVEL_MM]))


def clear_mm(start, end):
    return min(math.hypot(start[0] + part / 50 * (end[0] - start[0]), start[1] + part / 50 * (end[1] - start[1])) for part in range(51))


def test_from_above_the_box_of_14_dec_the_nova_2_has_a_way_round_to_its_park_place():
    """Runs 20261214_150947 to 151827: the box stood at (-246, -398) for the Nova 2 (saved picture 20261214_151848, the
    calibration of that day). The straight line to the park place passes 283 mm from its base, and the place half way
    round lies at x = -484, outside the limit of -480: every candy step paused before its first move."""
    spec, box = nova(), [-246.0, -398.0, TRAVEL_MM]
    assert "passes 283 mm from the Nova 2's own base" in spec.way(box, PARK, "its park place")
    half_way = (math.hypot(*box[:2]) + math.hypot(*PARK)) / 2
    assert outside(LIMITS, [-half_way * math.cos(math.radians(3.98)), -33.7, TRAVEL_MM])  # the one place tried until then
    stops = way(spec, box, PARK, "its park place")
    assert len(stops) == 2 and stops[1] == PARK
    via = stops[0]
    assert not outside(LIMITS, [via[0], via[1], TRAVEL_MM])
    assert clear_mm(box, via) >= BASE_CLEAR_MM and clear_mm(via, PARK) >= BASE_CLEAR_MM  # both lines keep the arm's own rule
    assert math.hypot(*via) == pytest.approx(math.hypot(*box[:2]))  # the nearer circle: the box's own distance from the base


def test_the_place_half_way_round_stays_the_first_choice():
    """Run 20261214_141507: from above the box at (-211.4, -383.5) the Nova 2 went round by (-468.4, -44.2)."""
    stops = way(nova(), [-211.4, -383.5, TRAVEL_MM], PARK, "its park place")
    assert stops[0] == pytest.approx([-468.4, -44.2], abs=0.1) and stops[1] == PARK


def test_a_straight_line_that_fits_is_taken_as_it_is():
    assert way(nova(), [-405.0, -89.0, TRAVEL_MM], [-246.0, -398.0], "the box") == [[-246.0, -398.0]]


def test_the_pause_names_where_the_refused_move_starts_and_why_no_way_round_fits():
    """The operator read 'push it to the conveyor side by hand' on 14 Dec and did so; the refused move was a planned
    one, from above the box, and no push could help it."""
    with pytest.raises(StepPause) as pause:
        way(nova((-400.0, -70.0, -490.0, 420.0, 140.0, 330.0)), [-246.0, -398.0, TRAVEL_MM], PARK, "its park place")
    words = pause.value.detail
    assert pause.value.reason == MOVE_REFUSED
    assert "passes 283 mm from the Nova 2's own base, nearer than 300 mm (the move starts at (-246, -398) mm)" in words
    assert "no way round its own axis fits either" in words and "is outside -400 to -70 mm (nova.workspace_limits_mm)" in words
    assert "by hand" not in words and "nova_park" not in words


def test_an_arm_that_stands_where_no_way_leads_to_its_park_place_is_told_what_a_person_can_do():
    """8 Dec 2026: the Nova 2 stood at (302, -336), on the far side of its own base."""
    ctx = base.context(base.POINTS)
    ctx.nova_spec = nova()
    ctx.nova.at[:3] = [302.0, -336.0, TRAVEL_MM]
    with pytest.raises(StepPause) as pause:
        _park_first(ctx, ctx.nova, ctx.nova_spec)
    assert "(the move starts at (302, -336) mm)" in pause.value.detail
    assert "The arm stands there now: send it to its park place first (v2.run_stage = nova_park), or push it to the conveyor side by hand" in pause.value.detail
    assert ctx.nova.calls == []  # nothing moved
