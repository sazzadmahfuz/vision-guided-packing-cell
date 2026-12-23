"""The wall of a tall box toward its lid, and the box's place by it (adapters/box_wall.py, control/v2_flat.by_wall; 14 Dec 2026)."""

from types import SimpleNamespace

import numpy as np
import pytest

from cell_live.adapters import box_wall
from cell_live.control import v2_flat
from cell_live.control.run_context import BoxState
from cell_live.tests.control_fakes import FakeLog

INTRINSICS = {"fx_px": 900.0, "fy_px": 900.0, "ppx_px": 640.0, "ppy_px": 360.0}
DOWN = {"R": [[1, 0, 0], [0, -1, 0], [0, 0, -1]], "t": [0, 0, 800]}  # a camera 800 mm above the robot's z = 0, looking straight down
BELT_Z = 75.0
SPEC = SimpleNamespace(robot="m1pro", name="M1 Pro", heights={"lid_pick": 101.7}, in_reach=lambda point: True)


def depth_of(blocks):
    """The depth picture (mm, 1 mm steps) of upright blocks ((x, y, z) low, (x, y, z) high, robot mm) on the belt."""
    us, vs = np.meshgrid(np.arange(1280.0), np.arange(720.0))
    way, start = [(us - 640.0) / 900.0, -(vs - 360.0) / 900.0, -np.ones(us.shape)], (0.0, 0.0, 800.0)
    depth = np.full(us.shape, 800.0 - BELT_Z)
    for low, high in blocks:
        near, far = np.full(us.shape, -np.inf), np.full(us.shape, np.inf)
        for axis in range(3):
            with np.errstate(divide="ignore", invalid="ignore"):
                one, two = (low[axis] - start[axis]) / way[axis], (high[axis] - start[axis]) / way[axis]
            near, far = np.maximum(near, np.minimum(one, two)), np.minimum(far, np.maximum(one, two))
        depth = np.where((near <= far) & (near > 0), np.minimum(depth, near), depth)
    return np.round(depth).astype(np.uint16)


def pink_box(gap_mm=0.0, wall_x=-220.0):
    """A pink box 72 mm tall cut by the picture's left border, its wall toward the lid with its outer face at x = wall_x,
    and its lid (face 32 mm above the belt, 137 mm long) behind it; with the lid's frame as the camera's model draws it."""
    box = [((-400.0, -65.0, BELT_Z), (wall_x, 65.0, BELT_Z + 3.0)), ((wall_x - 3.0, -65.0, BELT_Z), (wall_x, 65.0, 147.0))]
    lid_low = wall_x + gap_mm
    lid = ((lid_low, -68.5, BELT_Z), (lid_low + 137.0, 68.5, 107.0))
    frame = (640.0 + 900.0 * lid_low / 693.0 - 6.0, 360.0 - 900.0 * 68.5 / 693.0 - 5.0, 640.0 + 900.0 * (lid_low + 137.0) / 693.0 + 8.0, 360.0 + 900.0 * 68.5 / 693.0 + 6.0)
    return box, [lid], frame


@pytest.mark.parametrize("gap_mm", [0.0, 10.0])
def test_the_outer_face_of_the_wall_before_the_lid_is_found_in_the_depth_picture(gap_mm):
    """Step picture 20261214_195547 (run 195510): the wall stood at about 134 mm, the place by the frame's side was 115."""
    box, lid, frame = pink_box(gap_mm)
    found = box_wall.find(np, depth_of(box + lid), 1.0, INTRINSICS, DOWN, frame)
    assert found["along"] == pytest.approx((1.0, 0.0), abs=1e-6) and found["at_mm"] == pytest.approx(-220.0, abs=1.0)
    assert found["points"] >= box_wall.LEAST_POINTS


def test_a_lid_with_no_taller_thing_before_it_has_no_wall():
    _box, lid, frame = pink_box()
    assert box_wall.find(np, depth_of(lid), 1.0, INTRINSICS, DOWN, frame) is None
    assert box_wall.find(np, depth_of([]), 1.0, INTRINSICS, DOWN, frame) is None


def test_only_a_large_thing_the_model_found_keeps_the_wall_before_it():
    box, lid, frame = pink_box()
    depth = depth_of(box + lid)
    rows = [{"type": "lid", "box": frame}, {"type": "candy", "box": frame}, {"type": "lid", "box": frame, "as_point": True},
            {"type": "box", "box": frame, "from_depth": True}, {"type": "lid", "box": (frame[0], frame[1], frame[0] + 80.0, frame[3])}]
    box_wall.mark(np, depth, 1.0, INTRINSICS, DOWN, rows, 100)
    assert rows[0]["wall_before"]["at_mm"] == pytest.approx(-220.0, abs=1.0)
    assert all("wall_before" not in row for row in rows[1:])


def pink(**more):
    """Step picture 20261214_195547, as the run read it: the box cut by the left border at (233, 39) mm by its frame, its
    lid's face 138 by 136 mm with its long side across the conveyor, the wall before the lid at 134.2 mm."""
    box_row = {"type": "box", "cut": "left", "box": (0, 484, 186, 686), "u": 233.0, "v": 39.0}
    lid_row = {"type": "lid", "box": (189, 480, 392, 679), "u": 235.0, "v": 207.0, "face": {"hull": [(166.0, 139.0), (304.0, 139.0), (304.0, 275.0), (166.0, 275.0)]},
               "wall_before": {"along": (0.0, 1.0), "at_mm": 134.2, "points": 841}, **more}
    return [box_row, lid_row], [[233.0, 39.0, 100.0], [235.0, 207.0, 108.0]]


def test_a_tall_box_cut_by_the_left_border_is_placed_by_its_wall_toward_the_lid_and_its_lids_size():
    ctx, box = SimpleNamespace(log=FakeLog()), BoxState(1)
    box.box_at["long mm"] = 161.0  # what the run kept from the Nova 2's stop
    objects, points = pink()
    place = v2_flat.by_wall(ctx, SPEC, objects, points, box, points[0], objects[1], (138.0, 136.0), -1.6)
    assert place == [233.0, 69.2, 100.0] and box.box_at["m1pro"] == place  # 134.2 - (136 - 6) / 2: about 67 to 69 by the far wall and the floor
    assert "the box about 130 mm: its middle is (233, 69) mm (the sides of its frame gave (233, 39)" in str(ctx.log.rows[-1])
    assert "161 mm, is longer than its lid and is not used" in str(ctx.log.rows[-1])
    assert v2_flat.by_wall(ctx, SPEC, objects, points, BoxState(2), points[0], objects[1], (138.0, 136.0), 88.4)[1] == 68.2  # the long side along: 138
    whole = [{**objects[0], "cut": ""}, objects[1]]
    assert v2_flat.by_wall(ctx, SPEC, whole, points, BoxState(3), points[0], objects[1], (138.0, 136.0), -1.6) is points[0]
    outline = {**objects[1], "face": None}  # its size by an outline is not believed
    assert v2_flat.by_wall(ctx, SPEC, objects, points, BoxState(4), points[0], outline, (158.0, 120.0), -2.2) is points[0]
    far = {**objects[1], "wall_before": {"along": (0.0, 1.0), "at_mm": 200.0, "points": 500}}
    assert v2_flat.by_wall(ctx, SPEC, objects, points, BoxState(5), points[0], far, (138.0, 136.0), -1.6) is points[0]
    assert "not used" in str(ctx.log.rows[-1])


def test_the_lid_step_places_the_pink_box_by_its_wall_and_the_green_box_by_its_opening():
    """Through v2_flat.lid_and_turn, as the card step calls it: the box's place for the card and the lid is the one by its wall."""
    def cell(colour):
        return SimpleNamespace(log=FakeLog(), eye=lambda robot: [-15.0, 472.0, 823.0], direction=None, m1_turn_sign=-1,
                               locate=lambda robot, frame, objects: [[one["u"], one["v"], 108.0] for one in objects],
                               box_colour=lambda frame, found: colour, lid_heights={"pink": (107.7, 148.6), "green": (100.8, 119.5)})

    ctx, box = cell("pink"), BoxState(1)
    objects, points = pink()
    box.box_at["m1pro"] = points[0]
    lid, _turn, colour = v2_flat.lid_and_turn(ctx, SPEC, "picture", objects, points, box, points[0])
    assert colour == "pink" and lid[:2] == pytest.approx([235.0, 207.0], abs=0.2) and box.box_at["m1pro"] == [233.0, 69.2, 100.0]
    opened, box = {"centre": (100.0, 580.0), "long_deg": 90.0, "ray": ([233.0, 52.0, 500.0], [0.0, 0.0, -1.0])}, BoxState(2)
    objects, points = pink()
    objects[0]["opening"] = opened
    v2_flat.lid_and_turn(cell("green"), SPEC, None, objects, points, box, points[0])
    assert box.box_at["m1pro"][:2] == [233.0, 52.0]  # a green box with its opening seen keeps the opening's place
