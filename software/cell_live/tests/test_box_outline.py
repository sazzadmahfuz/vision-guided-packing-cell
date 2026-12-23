"""Things on the long conveyor found by their height in the depth picture (adapters/box_outline.py; 10 Dec 2026)."""

import numpy as np

from cell_live.adapters.box_outline import things
from cell_live.control.run_context import BoxState
from cell_live.control.v2_pick_steps import m1_place_card
from cell_live.tests import test_v2_arms as base


def belt_with(*blocks):
    """A depth picture in mm: a belt seen at a slant (747 mm at row 445, 765 mm at row 655, as on 10 Dec 2026) with
    blocks (u1, v1, u2, v2, height in mm) standing on it."""
    depth = np.zeros((720, 1280), np.float32)
    depth[445:655] = (747.0 + 18.0 * (np.arange(445, 655) - 445) / 210.0)[:, None]
    for u1, v1, u2, v2, height_mm in blocks:
        depth[v1:v2, u1:u2] -= height_mm
    return depth


def test_a_box_is_found_by_its_height_and_a_lid_lying_against_it_is_not_joined_when_its_frame_is_known():
    depth = belt_with((10, 475, 150, 650, 20.0), (150, 470, 300, 652, 18.0))  # the box, and the lid right against it
    joined = things(np, depth, 1.0, 445, 655)
    assert len(joined) == 1 and joined[0]["box"][2] - joined[0]["box"][0] > 280  # one thing, too long for a box
    box = things(np, depth, 1.0, 445, 655, skip=[(150, 470, 300, 652)])[0]
    assert abs(box["u"] - 79) <= 4 and abs(box["v"] - 562) <= 4 and box["outline"][0] == 90.0 and len(box["outline"][2]) == 4
    assert things(np, belt_with((400, 500, 430, 530, 20.0)), 1.0, 445, 655) == []  # too small to be a box or a lid


def test_a_box_the_camera_did_not_name_is_taken_from_the_depth_picture():
    """Run 20261210_155415: no label at all on the filled box at the M1 Pro stop; the run paused with 'box not seen'."""
    unnamed = {"type": "box", "conf": 0.0, "edge": False, "from_depth": True, "u": 79.0, "v": 562.0, "box": (10.0, 475.0, 150.0, 650.0)}
    places = {"m1pro": [None, None, [-10.0, 266.0, 98.0], None, [222.0, 228.0, 110.0]]}  # the model's rows: no box among them
    ctx = base.context({**base.POINTS, **places}, depth_things=lambda frame, objects: [dict(unnamed)],
                       locate=lambda robot, frame, objects: [*places[robot], [225.0, 95.0, 105.0]][:len(objects)])
    ctx.vision.detect = lambda frame: [*base.SEEN[:3], {"type": "nothing", "conf": 0.1, "u": 0.0, "v": 0.0, "edge": True}, base.SEEN[4]]
    box = BoxState(1)
    m1_place_card(ctx, box)
    assert (225, 95, 130) in ctx.m1.calls and box.placed == [{"type": "card"}]


def test_the_depth_box_is_used_before_the_models_and_the_lid_gets_its_taught_correction():
    """10 Dec 2026: the lid did not sit exactly. The box is read the same way every time, and the lid's place has a correction."""
    from cell_live.control.v2_pick_steps import m1_close_lid

    unnamed = {"type": "box", "conf": 0.0, "edge": False, "from_depth": True, "u": 79.0, "v": 562.0, "box": (10.0, 475.0, 150.0, 650.0)}
    places = [None, None, [-10.0, 266.0, 98.0], [229.0, 99.0, 105.0], [222.0, 228.0, 110.0], [225.0, 95.0, 105.0]]  # the model's box, 6 mm off; the depth box last
    ctx = base.context(base.POINTS, depth_things=lambda frame, objects: [dict(unnamed)], m1_lid_mm=(2.0, -3.0),
                       locate=lambda robot, frame, objects: places[:len(objects)] if robot == "m1pro" else base.POINTS[robot])
    ctx.vision.detect = lambda frame: [*base.SEEN[:3], {**base.SEEN[3], "u": 100.0}, base.SEEN[4]]
    box = BoxState(1)
    m1_close_lid(ctx, box)
    assert [round(number) for number in box.box_at["m1pro"][:2]] == [225, 95]  # the depth picture's box, not the mean with the model's
    assert (227, 92, 125) in ctx.m1.calls and (225, 95, 200) in ctx.m1.calls  # set down 2 mm and -3 mm beside the measured middle; the way goes over the middle


def test_only_a_thing_shaped_like_a_box_is_taken_as_one_and_the_lid_is_never_turned_far():
    """Run 20261210_160919: a depth shape wider than long was taken as the box, the card lay 5 mm off and the lid was turned 89 deg."""
    from cell_live.control.v2_turn import lid_turn
    from cell_live.control.vision_v2 import box_shaped

    assert box_shaped((0.0, 475.0, 157.0, 655.0)) and box_shaped((10.0, 465.0, 150.0, 650.0))  # the snapshot of 10 Dec, and the box by eye
    assert not box_shaped((0.0, 480.0, 200.0, 650.0)) and not box_shaped((0.0, 445.0, 296.0, 655.0)) and not box_shaped((20.0, 520.0, 150.0, 640.0))
    ctx = base.context(base.POINTS, m1_turn_sign=1, direction=lambda frame, found: 0.0,
                       locate=lambda robot, frame, objects: [[one["u"], -one["v"], 100.0] for one in objects])
    lid = {"type": "lid", "u": 232.0, "v": 556.0, "box": (158.0, 460.0, 308.0, 655.0), "outline": (0.0, (232.0, 556.0), [(158.0, 460.0), (308.0, 460.0), (308.0, 655.0), (158.0, 655.0)])}
    assert lid_turn(ctx, ctx.m1_spec, "frame", lid, -88.0) == 0.0  # 88 deg between lid and box: not believed
    assert round(lid_turn(ctx, ctx.m1_spec, "frame", lid, -10.0)) == -10  # a lid 10 deg off its box is turned


def test_the_lid_of_each_box_colour_is_picked_and_set_down_at_the_heights_taught_for_it():
    """10 Dec 2026: four boxes (green, blue, pink, red), each with its own lid height and closed box height."""
    from cell_live.adapters.box_colour import COLOURS, colour_reader
    from cell_live.control.v2_arms import lid_heights
    from cell_live.control.v2_pick_steps import m1_close_lid
    from cell_live.tests.v2_fakes import ready_config

    taught = {"green": (110.0, 122.0), "blue": (None, None), "pink": (108.0, None), "red": (None, None)}
    for colour, lowered in (("green", [110, 122]), ("blue", [115, 125]), ("pink", [115, 125]), ("unknown", [115, 125])):  # 115 and 125: the general heights
        ctx = base.context(base.POINTS, lid_heights=taught, box_colour=lambda frame, found, colour=colour: colour)
        m1_close_lid(ctx, BoxState(1))
        assert [call[2] for call in ctx.m1.calls if isinstance(call, tuple) and call[2] != 200] == lowered, colour
    config = ready_config()
    assert set(lid_heights(config)) == set(COLOURS) and all(len(pair) == 2 for pair in lid_heights(config).values())
    assert colour_reader("no such file.py")("frame", {"box": (0, 0, 10, 10)}) == "unknown"  # never a reason for a run to stop


def test_the_teach_tool_has_a_key_for_each_colours_lid_height_and_closed_box_height():
    import importlib

    tool = importlib.import_module("tools.teach_heights")
    for lower, colour in (("g", "green"), ("b", "blue"), ("p", "pink"), ("r", "red")):
        assert tool.KEYS[lower][1] == f"m1_lid_pick_z_{colour}_mm" and tool.KEYS[lower.upper()][1] == f"m1_lid_place_z_{colour}_mm"
    assert {"1", "2", "3", "4", "5", "6"} <= set(tool.KEYS) and "s" not in tool.KEYS and "m" not in tool.KEYS and "q" not in tool.KEYS


def test_an_arm_does_not_travel_over_a_box_that_is_too_tall_for_its_travel_height():
    """10 Dec 2026: the red box was taught 192.2 mm tall when closed, the M1 Pro's travel height was 179.0 mm."""
    import pytest

    from cell_live.control.states import StepPause
    from cell_live.control.v2_clear import m1_over_box, notes, nova_over_box
    from cell_live.control.v2_pick_steps import m1_close_lid, nova_place_candy

    taught = {"green": (100.8, 119.5), "blue": (100.2, 135.3), "pink": (107.7, 148.6), "red": (112.5, 192.2)}
    ctx = base.context(base.POINTS, lid_heights=taught, m1_floor_z_mm=75.0)
    from dataclasses import replace

    spec = replace(base.spec("m1pro", {}, (254.0, -157.0)), travel_z_mm=179.0)
    m1_over_box(ctx, spec, "green", True, 75.0)  # 119.5 + 20.8 + 5 = 145: clear
    m1_over_box(ctx, spec, "blue", True, 75.0)
    m1_over_box(ctx, spec, "unknown", True, 75.0)  # no heights for it: not checked
    with pytest.raises(StepPause, match="the red box is 192.2 mm tall when closed"):
        m1_over_box(ctx, spec, "red", False, 75.0)  # even the card: 192.2 + 5 is above 179
    with pytest.raises(StepPause, match="needs a travel height of 181 mm"):
        m1_over_box(ctx, spec, "pink", True, 75.0)  # 148.6 + 27.7 + 5
    said = notes(taught, 179.0, 75.0)
    assert len(said) == 2 and "the red box needs an M1 Pro travel height of 230 mm" in said[1] and "pink" in said[0]
    nova = replace(base.spec("nova2", {}, (-400.0, 0.0)), travel_z_mm=222.2)
    nova_over_box(nova, [-200.0, -390.0, 175.0])  # the green box: 175 + 17 = 192
    with pytest.raises(StepPause, match="needs a travel height of 265 mm"):
        nova_over_box(nova, [-200.0, -390.0, 248.0])
    run = base.context(base.POINTS, lid_heights=taught, m1_floor_z_mm=75.0, box_colour=lambda frame, found: "red")
    with pytest.raises(StepPause):
        m1_close_lid(run, BoxState(1))
    assert run.m1.calls == []  # nothing moved
    tall = {**base.POINTS, "nova2": [*base.NOVA_POINTS[:3], [-450.0, 200.0, 290.0], None]}  # the box's top 10 mm under the Nova 2's travel height of the test
    run = base.context(tall)
    with pytest.raises(StepPause):
        nova_place_candy(run, BoxState(1))
    assert run.nova.calls == []
    from cell_live.control.v2_clear import nova_place_z
    assert nova_place_z(207.1, [-200.0, -390.0, 175.0]) == 207.1 and nova_place_z(207.1, [-200.0, -390.0, 204.0]) == 231.0  # green as taught; a taller box from its top
