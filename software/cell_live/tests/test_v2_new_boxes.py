"""Four boxes (10 Dec 2026): the model of that day called the red box and its lid 'candy' and the pink box 'card', the
larger boxes stop further along the long conveyor, and the red box stands taller than both travel heights."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from cell_live.control import vision_v2
from cell_live.control.run_context import BoxState
from cell_live.control.states import StepPause
from cell_live.control.v2_clear import box_top, lid_heights, m1_over_box, nova_over_box
from cell_live.control.v2_find import box_place, lid_place, not_seen, still_there
from cell_live.control.v2_pick_steps import m1_place_card
from cell_live.tests import test_v2_arms as base
from cell_live.tests.v2_fakes import thing

TAUGHT = {"green": (100.8, 119.5), "blue": (100.2, 135.3), "pink": (107.7, 148.6), "red": (112.5, 192.2)}


def large(kind, u, v, half=110.0, edge=False):
    return {**thing(kind, u, v, edge=edge), "box": (u - half, v - half, u + half, v + half)}


def said(ctx):
    return " | ".join(row["event"] for row in ctx.log.events)


def test_a_box_the_camera_calls_candy_is_placed_by_its_own_frame_not_by_the_mean_of_what_lies_in_it():
    ctx, box = base.context(base.POINTS), BoxState(1)
    objects = [thing("candy", 276, 567), large("candy", 300, 560), thing("candy", 330, 580)]
    points = [[200.0, 190.0, 100.0], [230.0, 210.0, 112.0], [245.0, 215.0, 100.0]]
    centre = box_place(ctx, ctx.m1_spec, objects, points, box)
    assert [round(value) for value in centre[:2]] == [230, 210] and "the camera calls the box 'candy'" in said(ctx)


def test_a_lid_the_camera_calls_candy_is_found_behind_the_box_and_a_loose_candy_is_not():
    ctx = base.context(base.POINTS)
    objects = [thing("box", 276, 567), thing("candy", 500, 560), large("candy", 700, 560)]
    points = [[215.0, 203.0, 112.0], [215.0, 0.0, 100.0], [215.0, -150.0, 105.0]]
    assert lid_place(ctx, ctx.m1_spec, objects, points, points[0]) == points[2] and "is taken as the lid" in said(ctx)
    assert lid_place(ctx, ctx.m1_spec, objects[:2], points[:2], points[0]) is None
    assert still_there(objects, points, "lid", points[2]) and not still_there(objects[:2], points[:2], "lid", points[2])


def test_a_box_half_outside_the_picture_is_named_with_the_way_to_push_it():
    ctx = base.context(base.POINTS)
    right = {**large("card", 1190, 560, edge=True), "box": (1098.0, 455.0, 1280.0, 670.0)}
    left = {**large("box", 60, 560, edge=True), "box": (0.0, 455.0, 150.0, 640.0)}
    assert "push it a few centimetres toward the M1 Pro" in not_seen(ctx, ctx.nova_spec, [thing("candy", 800, 250), right])
    assert "toward the Nova 2" in not_seen(ctx, ctx.m1_spec, [left])
    assert not_seen(ctx, ctx.nova_spec, [thing("candy", 800, 250, edge=True)]) == "the camera gives no box with a place inside the Nova 2's reach"


def test_the_m1_pro_goes_round_its_own_axis_between_the_box_and_the_card_when_the_straight_line_is_refused():
    """Runs 20261210_170004 and 171132: 'the straight move to the card passes 163 mm from the M1 Pro's axis'."""
    def way(start, end, name):
        return "passes 163 mm from the M1 Pro's axis" if {round(start[0]), round(end[0])} == {215, -10} and round(start[1]) != 100 else ""

    ctx, box = base.context(base.POINTS), BoxState(1)
    ctx.m1_spec = replace(ctx.m1_spec, way=way)
    m1_place_card(ctx, box)
    moves = [call for call in ctx.m1.calls if isinstance(call, tuple)]
    assert moves[:3] == [(215, 203, 200), (106, 260, 200), (-10, 266, 200)] and moves.count((106, 260, 200)) == 2, moves
    assert box.placed == [{"type": "card"}]
    ctx.m1_spec = replace(ctx.m1_spec, way=lambda start, end, name: "too near" if round(end[0]) in (-10, 106) else "")
    with pytest.raises(StepPause, match="M1 Pro: too near"):  # no way round either: nothing moves
        m1_place_card(ctx, BoxState(2))


def test_the_rim_of_the_box_is_measured_and_kept_and_no_arm_travels_over_a_box_too_tall_for_it():
    ctx = base.context(base.POINTS, lid_heights=TAUGHT, m1_floor_z_mm=75.0, box_top=lambda robot, frame, found: 243.0 if found.get("type") == "candy" else None)
    box, objects, points = BoxState(1), [large("candy", 894, 552)], [[-322.0, -363.0, 160.0]]
    nova = replace(base.spec("nova2", {}, (-400.0, 0.0)), travel_z_mm=222.2)
    top = box_top(ctx, nova, "frame", objects, points, box, points[0])
    assert top == 243.0 and box_top(ctx, nova, "frame", [], [], box, points[0], fresh=False) == 243.0  # kept while the arm hides the box
    nova_over_box(nova, points[0])  # the middle of a large open box shows its floor: 160 + 17 is clear
    with pytest.raises(StepPause, match="stands up to z = 243 mm .* needs a travel height of 260 mm"):
        nova_over_box(nova, points[0], top)
    m1 = replace(base.spec("m1pro", {}, (254.0, -157.0)), travel_z_mm=179.0)
    m1_over_box(ctx, m1, "green", True, 75.0, 128.0)  # 128 + 20.8 + 5
    with pytest.raises(StepPause, match="the box at the M1 Pro stands up to z = 200 mm"):
        m1_over_box(ctx, m1, "unknown", False, 75.0, 200.0)  # no colour read: the measured top decides
    with pytest.raises(StepPause, match="needs a travel height of 238 mm"):
        m1_over_box(ctx, m1, "unknown", True, 75.0, 200.0)  # with the tallest lid that is taught under the cup: 200 + 32.5 + 5
    with pytest.raises(StepPause, match="the red box is 192.2 mm tall when closed"):
        m1_over_box(ctx, m1, "red", False, 75.0, 150.0)


def test_a_lid_is_not_pressed_into_a_box_that_stands_far_taller_than_the_height_in_use():
    ctx = base.context(base.POINTS, lid_heights=TAUGHT)
    assert lid_heights(ctx, "red", 101.7, 118.5, 200.0) == (112.5, 192.2)
    assert lid_heights(ctx, "blue", 101.7, 118.5, 143.0) == (100.2, 135.3)
    assert lid_heights(ctx, "unknown", 101.7, 118.5) == (101.7, 118.5)
    with pytest.raises(StepPause, match="the lid's colour was read as 'unknown'.*the lid would be pressed into the box"):
        lid_heights(ctx, "unknown", 101.7, 118.5, 200.0)
    with pytest.raises(StepPause, match="taught for the colour read on the lid, green"):
        lid_heights(ctx, "green", 101.7, 118.5, 200.0)


def test_the_highest_part_of_a_thing_comes_from_the_nearest_depths_in_its_frame(monkeypatch):
    np = pytest.importorskip("numpy")
    depth = np.full((720, 1280), 800, dtype=np.uint16)  # the belt, 800 mm from the camera
    depth[450:650, 800:1000] = 790  # an open box: its floor
    depth[450:650, 800:806] = depth[450:650, 994:1000] = depth[450:456, 800:1000] = depth[644:650, 800:1000] = 690  # its rim, 110 mm above the belt
    intrinsics = {"fx_px": 900.0, "fy_px": 900.0, "ppx_px": 640.0, "ppy_px": 360.0, "width_px": 1280, "height_px": 720}
    source = SimpleNamespace(np=np, depth_unit_m=0.001, depth_for=lambda frame: depth, color_intrinsics=lambda: intrinsics)
    calibration = {"R": [[1, 0, 0], [0, 1, 0], [0, 0, -1]], "t": [0.0, 0.0, 900.0]}  # z up, the belt at 100 mm
    monkeypatch.setattr(vision_v2, "calibrations", lambda config: ({"nova2": calibration}, {}))
    top = vision_v2.highest(SimpleNamespace(source=lambda: source), None)
    found = {"u": 900.0, "v": 550.0, "box": (800.0, 450.0, 1000.0, 650.0)}
    assert top("nova2", "frame", found) == 210.0 and top("m1pro", "frame", found) is None  # no calibration for that robot
    assert top("nova2", "frame", {"u": 900.0, "v": 550.0}) is None


def test_the_rims_taught_with_chotons_script_are_read_and_the_higher_of_rim_and_depth_counts(tmp_path):
    """His settings.json, box_types: null until taught with keys b and i of 21_realsense_calibrate.py (all null on 10 Dec 2026)."""
    import json

    from cell_live.adapters.box_types import rims

    file = tmp_path / "settings.json"
    file.write_text(json.dumps({"box_types": {
        "green": {"m1": {"rim_z": None, "inside_z": None}, "nova": {"rim_z": 171.5, "inside_z": 140.0}},
        "red": {"m1": {"rim_z": 190.4, "inside_z": 84.0}, "nova": {"rim_z": 252.0, "inside_z": None}},
        "_note": "PLAN B, used only when the depth fails for a box"}}), encoding="utf-8")
    assert rims(file) == {"green": {"nova2": 171.5}, "red": {"m1pro": 190.4, "nova2": 252.0}}
    assert rims(tmp_path / "none.json") == {} and rims(None) == {}
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    assert rims(tmp_path / "broken.json") == {}
    ctx = base.context(base.POINTS, box_top=lambda robot, frame, found: 243.0, box_colour=lambda frame, found: "red", box_rims=rims(file))
    box, objects, points = BoxState(1), [large("candy", 894, 552)], [[-322.0, -363.0, 160.0]]
    nova = replace(base.spec("nova2", {}, (-400.0, 0.0)), travel_z_mm=222.2)
    assert box_top(ctx, nova, "frame", objects, points, box, points[0]) == 252.0  # the taught rim is the higher one here
    assert "measured by the depth camera: 243, the rim taught for a red box: 252" in said(ctx)
    ctx.box_top = None  # no depth picture: the taught rim alone
    assert box_top(ctx, nova, "frame", objects, points, BoxState(2), points[0]) == 252.0
    ctx.box_colour = lambda frame, found: "blue"  # no rim taught for blue and no depth: nothing is known
    assert box_top(ctx, nova, "frame", objects, points, BoxState(3), points[0]) is None


def test_a_tall_box_is_placed_by_its_sides_not_by_the_middle_of_its_leaning_frame():
    """Snapshot 20261210_181941: the frame's middle lay 17 mm from the blue box's middle and 14 mm from the pink one's."""
    import numpy as np

    from cell_live.adapters import box_middle

    intrinsics, straight = {"fx_px": 900.0, "fy_px": 900.0, "ppx_px": 640.0, "ppy_px": 360.0}, {"R": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "t": [0, 0, 0]}
    depth = np.full((720, 1280), 750.0, np.float32)  # a level belt 750 mm below the camera
    # a box 150 mm square and 50 mm tall with its middle at x = -300, y = 150 mm: its near walls' feet and its far walls' tops in the picture
    left, right = 640 + (-375.0) * 900 / 700, 640 + (-225.0) * 900 / 750  # the far (left) wall's top, the near (right) wall's foot
    upper, lower = 360 + 75.0 * 900 / 750, 360 + 225.0 * 900 / 700
    depth[int(upper):int(lower), int(left):int(left) + 12] = 700.0  # the far wall's top is in the frame
    frame = (left, upper, right, lower)
    x, y = box_middle.middle(np, depth, 1.0, intrinsics, straight, frame, lambda v: 750.0)
    assert abs(x + 300.0) < 1.0 and abs(y - 150.0) < 1.0
    plain = ((left + right) / 2 - 640) * 750 / 900
    assert abs(plain + 300.0) > 10.0  # the frame's own middle at the belt's depth lies more than 10 mm off
    one = {"type": "candy", "u": (left + right) / 2, "v": (upper + lower) / 2, "box": frame}  # whatever the camera calls it
    small = {"type": "candy", "u": 800.0, "v": 200.0, "box": (760.0, 170.0, 840.0, 230.0)}
    moved = box_middle.places(np, depth, 1.0, intrinsics, straight, [one, small], [[plain, 160.0, 5.0], [1.0, 2.0, 3.0]], 445, 655)
    assert abs(moved[0][0] + 300.0) < 1.0 and moved[0][2] == 5.0 and moved[1] == [1.0, 2.0, 3.0]  # the height stays; a candy on its belt is left alone
    assert box_middle.middle(np, np.full((720, 1280), 750.0, np.float32), 1.0, intrinsics, straight, frame, lambda v: 750.0) is None  # flat: nothing to correct


def test_the_wide_sizes_count_only_for_a_thing_taller_than_the_green_box_and_a_spur_is_not_a_side():
    import numpy as np

    from cell_live.adapters.box_outline import things
    from cell_live.control.vision_v2 import box_shaped

    assert not box_shaped((0.0, 480.0, 200.0, 650.0)) and not box_shaped((0.0, 480.0, 200.0, 650.0), 38.0)  # a green box with a strip of its lid
    assert box_shaped((211.0, 488.0, 425.0, 682.0), 52.0) and box_shaped((744.0, 476.0, 938.0, 670.0), 59.0)  # blue and pink on 10 Dec
    depth = np.zeros((720, 1280), np.float32)
    depth[445:720] = 750.0
    depth[480:690, 300:500] -= 52.0  # a tall box that reaches 35 px below the band
    depth[600:612, 500:540] -= 52.0  # a thin spur beside it
    (box,) = things(np, depth, 1.0, 445, 655)
    assert abs(box["box"][3] - 690) <= 3 and abs(box["box"][2] - 500) <= 3 and abs(box["top_mm"] - 52.0) < 1.0


def test_a_box_and_its_lid_that_touch_are_two_things_in_the_depth_picture_and_the_pause_says_what_was_left_out():
    """Run 20261210_184446: the camera named no box and no lid, the depth picture gave nothing it took as a box, and
    the pause said only 'box not seen'."""
    import numpy as np

    from cell_live.adapters.box_outline import things
    from cell_live.control.v2_find import not_seen
    from cell_live.control.vision_v2 import box_shaped

    depth = np.zeros((720, 1280), np.float32)
    depth[445:720] = 750.0
    depth[480:680, 300:510] -= 52.0  # an open box 52 mm tall: its four walls ...
    depth[500:660, 320:490] += 49.0  # ... and its floor, 3 mm above the belt
    depth[478:684, 510:725] -= 17.0  # its lid, flat, against the box
    box, lid = things(np, depth, 1.0, 445, 655)
    assert abs(box["box"][0] - 300) <= 3 and abs(box["box"][2] - 510) <= 4 and abs(box["top_mm"] - 52.0) < 2.0 and abs(box["meets_mm"] - 17.0) < 2.0
    assert abs(lid["box"][0] - 510) <= 4 and abs(lid["box"][2] - 725) <= 3 and abs(lid["top_mm"] - 17.0) < 2.0
    assert box_shaped(lid["box"], lid["top_mm"], True) and not box_shaped(lid["box"], lid["top_mm"])  # a large low thing alone is not taken as a box
    (alone,) = things(np, np.where(np.arange(1280)[None, :] >= 510, np.where(depth > 0, 750.0, 0.0), depth), 1.0, 445, 655)
    assert "meets_mm" not in alone and abs(alone["box"][2] - 510) <= 3  # the box alone is one thing

    class Ctx:
        class limits:
            zones = {"candy": (750, 40, 890, 345), "card": (295, 40, 420, 345)}

        def depth_things(frame, objects):
            return []

    class Spec:
        name = "Nova 2"

    assert not_seen(Ctx, Spec, []) == "the camera gives no box with a place inside the Nova 2's reach"
    Ctx.depth_things.left_out = [{"box": (960.0, 480.0, 1280.0, 680.0), "top_mm": 52.0}]
    said = not_seen(Ctx, Spec, [])
    assert "320 px along the conveyor" in said and "52 mm tall" in said and "gap" in said


def test_the_taught_rims_are_found_when_the_calibration_was_saved_in_the_consoles_own_folder(tmp_path):
    """His settings.json lies beside the calibration file his script made; a calibration saved on the console's
    Calibration tab lies in software/cell_live/calibration, so the rims then come from his code folder."""
    import json
    from types import SimpleNamespace

    from cell_live.control.v2_clear import taught_rims

    his, own = tmp_path / "his_code", tmp_path / "console_calibration"
    (his / "config").mkdir(parents=True)
    own.mkdir()
    (his / "config" / "settings.json").write_text(json.dumps({"box_types": {"pink": {"nova": {"rim_z": 215.0, "inside_z": None}}}}), encoding="utf-8")
    places = {("v2", "calib3d_nova_file"): his / "config" / "calib3d_nova.json", ("vision", "box_colour_lib"): his / "yolo_lib.py"}
    config = SimpleNamespace(path_value=lambda section, key: places.get((section, key)))
    assert taught_rims(config) == {"pink": {"nova2": 215.0}}  # beside his calibration file, as before
    places[("v2", "calib3d_nova_file")] = own / "calib3d_nova.json"
    assert taught_rims(config) == {"pink": {"nova2": 215.0}}  # the console's own file: the rims of his code folder
    (own / "settings.json").write_text(json.dumps({"box_types": {"red": {"m1": {"rim_z": 190.0}}}}), encoding="utf-8")
    assert taught_rims(config) == {"red": {"m1pro": 190.0}}  # a settings.json beside the calibration file comes first
    places.clear()
    assert taught_rims(config) == {}
