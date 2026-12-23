"""The opening of an open box in the colour picture, and the box's place by it (adapters/box_opening.py, v2_find.by_opening)."""

from types import SimpleNamespace

import numpy as np
import pytest

from cell_live.adapters import box_opening, calib3d
from cell_live.control import v2_find
from cell_live.control.run_context import BoxState
from cell_live.tests.control_fakes import FakeLog

cv2 = pytest.importorskip("cv2")

INTRINSICS = {"fx_px": 900.0, "fy_px": 900.0, "ppx_px": 640.0, "ppy_px": 360.0}
STRAIGHT = {"R": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "t": [0, 0, 0]}  # the robot's mm are the camera's
BELT, GREEN, WHITE = (38, 42, 36), (48, 78, 40), (236, 236, 232)  # blue, green, red: a dark belt and a dark green rim, as the camera shows them


def drawn(centre=(300.0, 570.0), turned_deg=82.0, inside=WHITE):
    """A dark belt with one open box on it: a rim 190 by 140 px round an opening 164 by 116 px, and a candy in it."""
    picture = np.full((720, 1280, 3), BELT, np.uint8)
    for size, colour in (((190.0, 140.0), GREEN), ((164.0, 116.0), inside), ((90.0, 50.0), (40, 40, 200))):
        cv2.fillPoly(picture, [np.round(cv2.boxPoints((centre, size, turned_deg))).astype(np.int32)], colour)
    corners = cv2.boxPoints((centre, (190.0, 140.0), turned_deg))
    frame = (corners[:, 0].min() - 4, corners[:, 1].min() - 3, corners[:, 0].max() + 5, corners[:, 1].max() + 2)  # the model's frame: a few px loose
    return picture, tuple(float(value) for value in frame)


def depths(frame, opening, rim_mm=718.0, inside_mm=750.0):
    depth = np.full((720, 1280), 760, np.uint16)
    x1, y1, x2, y2 = (int(value) for value in frame)
    depth[y1 + 6:y2 - 6, x1 + 6:x2 - 6] = int(rim_mm)
    mask = np.zeros(depth.shape, np.uint8)
    cv2.fillPoly(mask, [np.round(np.array(opening["corners"])).astype(np.int32)], 1)
    depth[mask > 0] = int(inside_mm)
    return depth


def test_the_opening_of_a_turned_box_is_found_to_the_pixel():
    picture, frame = drawn()
    found = box_opening.find(np, cv2, picture, frame)
    assert abs(found["centre"][0] - 300.0) < 1.0 and abs(found["centre"][1] - 570.0) < 1.0
    assert abs(found["long_deg"] - 82.0) < 1.0 and abs(found["size_px"][0] - 164.0) < 3.0 and abs(found["size_px"][1] - 116.0) < 3.0
    assert abs((frame[0] + frame[2]) / 2 - 300.0) > 0.4  # the frame's own middle is not it


def lab(light, a, b):
    return tuple(int(value) for value in cv2.cvtColor(np.uint8([[[light, a, b]]]), cv2.COLOR_LAB2BGR)[0, 0])


def test_a_candy_that_lies_against_the_rim_does_not_break_the_opening(monkeypatch):
    """Step pictures 20261214_193256 and 193615: the red candy lay against two walls of the green box, the white that was left
    was an L, no opening was found and the box was placed by its frame, 15 and 8 mm from its middle. Colours as read there."""
    belt, rim, white, red = lab(9, 126, 128), lab(35, 123, 132), lab(200, 128, 128), lab(62, 160, 150)
    picture = np.full((720, 1280, 3), belt, np.uint8)
    for size, colour in (((190.0, 140.0), rim), ((164.0, 116.0), white)):  # the opening: u 42 to 158, v 498 to 662
        cv2.fillPoly(picture, [np.round(cv2.boxPoints(((100.0, 580.0), size, 90.0))).astype(np.int32)], colour)
    cv2.rectangle(picture, (82, 530), (158, 662), red, -1)  # the candy, against the wall toward the lid and the lower one
    cv2.ellipse(picture, (120, 596), (22, 40), 0, 0, 360, white, -1)  # its white logo
    frame = (27.0, 482.0, 174.0, 678.0)
    found = box_opening.find(np, cv2, picture, frame)
    assert found["centre"] == pytest.approx((100.0, 580.0), abs=1.5) and found["size_px"] == pytest.approx((164.0, 116.0), abs=3.0)
    monkeypatch.setattr(box_opening, "COLOUR_UNLIKE", 1000.0)  # as it was looked for until that evening
    assert box_opening.find(np, cv2, picture, frame) is None


def test_a_box_whose_inside_has_its_rims_colour_and_an_opening_cut_by_the_border_give_none():
    picture, frame = drawn(inside=GREEN)
    assert box_opening.find(np, cv2, picture, frame) is None  # one colour inside and out: the whole thing is no opening
    picture, frame = drawn(centre=(50.0, 570.0), turned_deg=90.0)
    assert box_opening.find(np, cv2, picture, (0.0, frame[1], frame[2], frame[3])) is None
    assert box_opening.find(np, cv2, np.full((720, 1280, 3), BELT, np.uint8), (200.0, 480.0, 400.0, 660.0)) is None


def test_only_an_open_box_keeps_its_opening_and_the_line_of_sight_through_its_middle():
    picture, frame = drawn()
    opening = box_opening.find(np, cv2, picture, frame)
    depth = depths(frame, opening)
    assert abs(box_opening.rim_depth(np, cv2, depth, 1.0, frame, opening) - 718.0) < 1.0
    assert box_opening.rim_depth(np, cv2, depths(frame, opening, 735.0, 735.0), 1.0, frame, opening) is None  # a flat face: a lid, not an open box
    box, lid, small = {"type": "box", "box": frame}, {"type": "lid", "box": frame}, {"type": "candy", "box": (280.0, 540.0, 370.0, 600.0)}
    end = {"type": "box", "box": frame, "as_point": True}
    box_opening.mark(np, cv2, picture, depth, 1.0, INTRINSICS, STRAIGHT, [box, lid, small, end], 445)
    assert "opening" not in lid and "opening" not in small and "opening" not in end
    (start, way), (u, v) = box["opening"]["ray"], box["opening"]["centre"]
    at_rim = [start[axis] + way[axis] * (718.0 - start[2]) / way[2] for axis in range(3)]
    assert at_rim == pytest.approx(calib3d.camera_point(INTRINSICS, u, v, 718.0), abs=0.2)
    flat = {"type": "box", "box": frame}
    box_opening.mark(np, cv2, picture, depths(frame, opening, 735.0, 735.0), 1.0, INTRINSICS, STRAIGHT, [flat], 445)
    assert flat["opening"] is None


def test_the_box_stands_where_the_middle_of_its_opening_is_at_the_height_of_its_rim():
    """Pause pictures 20261214_161909 and 165808: the place by the frame's sides lay 9 to 16 mm from the opening's middle."""
    log = FakeLog()
    ctx = SimpleNamespace(log=log, lid_heights={"green": (100.8, 119.5), "pink": (107.7, 148.6), "red": (None, None)})
    spec, box = SimpleNamespace(robot="m1pro", name="M1 Pro"), BoxState(1)
    assert v2_find.rim_height(ctx, "green") == 118.0  # the rim by touch, not the depth camera's 107 to 118 mm
    assert v2_find.rim_height(ctx, "red") is None and v2_find.rim_height(ctx, "unknown") is None
    opened = {"type": "box", "box": (8, 483, 186, 683), "opening": {"centre": (95.0, 577.0), "ray": ([10.0, 20.0, 500.0], [0.1, -0.2, -1.0])}}
    objects, points, centre = [opened, {"type": "lid", "box": (194, 485, 362, 678)}], [[40.0, -50.0, 100.0], [50.0, 90.0, 100.0]], [40.0, -50.0, 100.0]
    for colour in ("pink", "unknown"):  # two candies in a box of one colour look like an opening: only a box known to have one counts
        assert v2_find.by_opening(ctx, spec, objects, points, BoxState(9), centre, colour) == centre and "used" not in opened["opening"]
    place = v2_find.by_opening(ctx, spec, objects, points, box, centre, "green")
    assert place == [48.2, -56.4, 100.0] and box.box_at["m1pro"] == place and opened["opening"]["used"] is True
    assert "the middle of its opening" in str(log.rows[-1]) and "(40, -50)" in str(log.rows[-1])
    covered = [{"type": "box", "box": (8, 483, 186, 683), "opening": None}]  # the card lies in it by now
    assert v2_find.by_opening(ctx, spec, covered, [[45.0, -52.0, 100.0]], box, [45.0, -52.0, 100.0], "green") == place
    assert "is kept" in str(log.rows[-1])
    assert v2_find.by_opening(ctx, spec, covered, [[45.0, 20.0, 100.0]], box, [45.0, 20.0, 100.0], "green") == [45.0, 20.0, 100.0]  # the box was moved
    far = {"type": "box", "box": (8, 483, 186, 683), "opening": {"centre": (95.0, 577.0), "ray": ([10.0, 20.0, 500.0], [0.3, -0.2, -1.0])}}
    assert v2_find.by_opening(ctx, spec, [far], [centre], BoxState(2), centre, "green") == centre and "not used" in str(log.rows[-1])
    ctx.lid_heights = {}
    assert v2_find.by_opening(ctx, spec, [opened], [centre], BoxState(3), centre, "green") == centre  # no height taught for the rim: the sides' place stays
