"""The middle of a box by its sides (adapters/box_middle.py): a lid against it, the picture's border, its kept length."""

import numpy as np
import pytest

from cell_live.adapters import box_middle

INTRINSICS = {"fx_px": 900.0, "fy_px": 900.0, "ppx_px": 640.0, "ppy_px": 360.0}
STRAIGHT = {"R": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "t": [0, 0, 0]}  # the robot's mm are the camera's
BELT_MM, TALL_MM = 750.0, 50.0


def u_of(x_mm, depth_mm):
    return 640.0 + x_mm * 900.0 / depth_mm


def v_of(y_mm, depth_mm):
    return 360.0 + y_mm * 900.0 / depth_mm


def scene(*things):
    """A level belt 750 mm below the camera; things (frame, depth of its top in mm) show their top along the frame's rim,
    and the wall toward the picture's middle from its foot (the frame's upper side) up to its top."""
    depth = np.full((720, 1280), BELT_MM, np.float32)
    for (x1, y1, x2, y2), top_mm, solid in things:
        x1, y1, x2, y2 = (max(0, int(value)) for value in (x1, y1, x2, y2))
        if solid:
            depth[y1:y2, x1:x2] = top_mm
        else:
            depth[y1:y2, x1:x1 + 14] = depth[y1:y2, x2 - 14:x2] = depth[y1:y1 + 14, x1:x2] = depth[y2 - 14:y2, x1:x2] = top_mm
        for row in range(y1, min(y2, y1 + 14)):  # an upright wall: every point of it stands above its foot
            depth[row, x1:x2] = max(top_mm, BELT_MM * (y1 - 360.0) / (row - 360.0))
    return depth


def box_frame(middle_x_mm, long_mm=150.0, lid_mm=0.0):
    """The frame of an open box 150 mm wide and 50 mm tall with its middle at (middle_x, 150) mm, left of the picture's
    middle: the top of its far (left) wall, the foot of its near (right) wall, or that wall at the lid's height."""
    top = BELT_MM - TALL_MM
    return (u_of(middle_x_mm - long_mm / 2, top), v_of(75.0, BELT_MM), u_of(middle_x_mm + long_mm / 2, BELT_MM - lid_mm), v_of(225.0, top))


def test_a_lid_whose_frame_meets_the_boxs_hides_the_foot_of_that_side():
    box = box_frame(-300.0, lid_mm=17.0 + box_middle.ABOVE_LID_MM)  # the box's near side as the model frames it above a lid that stands against it
    lid = (box[2] + 2, box[1] - 4, u_of(-75.0, BELT_MM), box[3] + 4)
    depth = scene((box, BELT_MM - TALL_MM, False), (lid, BELT_MM - 17.0, True))
    objects = [{"type": "box", "box": box}, {"type": "lid", "box": lid}]
    alone = box_middle.places(np, depth, 1.0, INTRINSICS, STRAIGHT, objects[:1], [[0.0, 0.0, 5.0]], 445, 655)
    both = box_middle.places(np, depth, 1.0, INTRINSICS, STRAIGHT, objects, [[0.0, 0.0, 5.0], [0.0, 0.0, 6.0]], 445, 655)
    assert abs(both[0][0] + 300.0) < 0.5 and abs(both[0][1] - 150.0) < 1.0 and both[0][2] == 5.0
    assert abs(alone[0][0] + 300.0) > 2.0  # taken at the belt's height, the middle stands 2.6 mm off for a lid 17 mm tall
    own_top = box_middle.measure(np, depth, 1.0, INTRINSICS, STRAIGHT, box, lambda v: BELT_MM, (0.0, TALL_MM))[0]
    assert abs(own_top[0] + 300.0) > 3.5  # at the box's own top, the rule of one afternoon: 4 mm for this box, 20 to 26 mm for the tall ones at the cell
    apart = [{"type": "box", "box": box}, {"type": "lid", "box": (lid[0] + 20, lid[1], lid[2], lid[3])}]  # a clear gap: the foot is seen
    assert box_middle.places(np, depth, 1.0, INTRINSICS, STRAIGHT, apart, [[0.0, 0.0, 5.0], [0.0, 0.0, 6.0]], 445, 655)[0] == alone[0]
    assert abs(objects[0]["long_mm"] - 150.0) < 1.5  # whole in the picture: its length is measured


def test_a_frame_drawn_at_the_rim_of_a_dark_box_is_not_taken_at_the_belts_height():
    """Step picture 20261214_182744: the camera's model drew the blue box's frame at its rim on the side toward the
    picture's middle (the dark wall does not show on the black belt), and the box read 7 mm beside its middle."""
    whole = box_frame(-300.0)
    depth = scene((whole, BELT_MM - TALL_MM, False))
    at_foot = box_middle.measure(np, depth, 1.0, INTRINSICS, STRAIGHT, whole, lambda v: BELT_MM)[0]
    assert abs(at_foot[1] - 150.0) < 1.0  # a frame drawn at the wall's foot stays where it was
    at_rim = (whole[0], v_of(75.0, BELT_MM - TALL_MM), whole[2], whole[3])
    placed = box_middle.measure(np, depth, 1.0, INTRINSICS, STRAIGHT, at_rim, lambda v: BELT_MM)[0]
    by_the_belt = (v_of(75.0, BELT_MM - TALL_MM) - 360.0) * BELT_MM / 900.0  # where that side stood for the rule before
    assert abs(placed[1] - 150.0) < abs((by_the_belt + 225.0) / 2.0 - 150.0) - 1.0 and placed[1] >= 150.0
    none = np.zeros_like(depth)
    none[int(whole[1]) + 20:, :] = depth[int(whole[1]) + 20:, :]  # no depth just inside that side: the belt's height, as before
    assert box_middle.measure(np, none, 1.0, INTRINSICS, STRAIGHT, whole, lambda v: BELT_MM)[0][1] == pytest.approx((75.0 + 225.0) / 2.0, abs=0.5)


def test_a_box_cut_by_the_pictures_border_is_placed_by_its_other_side_and_its_known_length():
    """The M1 Pro's stop: the leading wall stands at the picture's left border or beyond it."""
    whole = box_frame(-480.0)
    assert whole[0] < 0  # the far wall's top lies outside the picture
    seen = (0.0, whole[1], whole[2], whole[3])
    depth = scene((seen, BELT_MM - TALL_MM, False))
    model_box = {"type": "box", "box": seen, "edge": True}
    assert box_middle.places(np, depth, 1.0, INTRINSICS, STRAIGHT, [model_box], [[1.0, 2.0, 3.0]], 445, 655) == [[1.0, 2.0, 3.0]]  # nothing known: not a place
    assert model_box["edge"] is True
    from_depth = {"type": "box", "from_depth": True, "edge": False, "box": seen}
    guessed = box_middle.places(np, depth, 1.0, INTRINSICS, STRAIGHT, [from_depth], [[1.0, 2.0, 3.0]], 445, 655)[0]
    assert from_depth["cut"] == "left" and "long_mm" not in from_depth and abs(guessed[0] + 480.0) > 15.0  # the part that is seen: far off for a box this size
    assert "the part that is seen" in box_middle.cut_words(from_depth)
    mirrored = {"type": "box", "from_depth": True, "edge": False, "box": (1280.0 - seen[2], seen[1], 1280.0, seen[3])}
    far = scene((mirrored["box"], BELT_MM - TALL_MM, False))
    assert box_middle.places(np, far, 1.0, INTRINSICS, STRAIGHT, [mirrored], [[1.0, 2.0, 3.0]], 445, 655) == [[1.0, 2.0, 3.0]]
    assert mirrored["edge"] is True and mirrored["cut"] == "right"  # at the Nova 2's stop a cut box is not a place: the pause says to push it
    for one in (model_box, from_depth):
        one["known_long_mm"] = 150.0
        placed = box_middle.places(np, depth, 1.0, INTRINSICS, STRAIGHT, [one], [[1.0, 2.0, 3.0]], 445, 655)[0]
        assert abs(placed[0] + 480.0) < 1.0 and abs(placed[1] - 150.0) < 1.0 and placed[2] == 3.0 and one["edge"] is False and one["cut"] == "left"
        assert "its length, 150 mm, measured where it stood whole" in box_middle.cut_words(one)


def test_a_cut_box_with_no_length_of_its_own_takes_the_length_of_the_lid_behind_it():
    """A run that begins with the box at the M1 Pro's stop: the box was never seen whole, its lid is."""
    whole = box_frame(-480.0)
    seen = (0.0, whole[1], whole[2], whole[3])
    lid_top = BELT_MM - 17.0
    lid = (u_of(-365.0, lid_top), seen[1], u_of(-215.0, BELT_MM), seen[3])  # 150 mm long, 40 mm behind the box
    depth = scene((seen, BELT_MM - TALL_MM, False), (lid, lid_top, True))
    box, cover = {"type": "box", "box": seen, "edge": True}, {"type": "lid", "box": lid}
    placed = box_middle.places(np, depth, 1.0, INTRINSICS, STRAIGHT, [box, cover], [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]], 445, 655)
    assert abs(cover["long_mm"] - 150.0) < 1.5 and box["cut_from"] == "lid" and box["edge"] is False
    assert abs(placed[0][0] + 480.0) < 1.5 and abs(placed[1][0] + 290.0) < 1.5
    assert "the length of the lid behind it, 15" in box_middle.cut_words(box)


def test_the_boxs_length_is_kept_from_where_it_stood_whole_and_handed_to_the_next_picture():
    from cell_live.control.run_context import BoxState
    from cell_live.control.v2_find import box_place

    class Log:
        said = []

        def event(self, text, **more):
            self.said.append(text)

    class Ctx:
        log = Log()

        class limits:
            zones = {"candy": (750, 40, 890, 345), "card": (295, 40, 420, 345)}

    class Spec:
        robot, name = "nova2", "Nova 2"
        in_reach = staticmethod(lambda point: True)

    box = BoxState(1)
    whole = {"type": "box", "conf": 0.9, "u": 1050.0, "v": 560.0, "box": (980.0, 470.0, 1120.0, 650.0), "long_mm": 151.2}
    assert box_place(Ctx, Spec, [whole], [[-205.0, -380.0, 160.0]], box)[:2] == [-205.0, -380.0] and box.box_at["long mm"] == 151.2
    cut = {"type": "box", "from_depth": True, "u": 100.0, "v": 560.0, "box": (0.0, 470.0, 200.0, 650.0), "cut": "left", "cut_from": "box", "cut_long_mm": 151.2}
    Spec.robot, Spec.name = "m1pro", "M1 Pro"
    box_place(Ctx, Spec, [cut], [[225.0, 70.0, 100.0]], box)
    assert box.box_at["long mm"] == 151.2 and "its length, 151 mm" in Ctx.log.said[-1] and "worked out from its other side" in Ctx.log.said[-1]


def test_a_point_of_a_line_on_a_box_keeps_its_own_place_so_the_box_has_a_direction():
    """14 Dec 2026: both ends of the box's long side came back as the box's one middle, every box read 0 deg, and no
    candy was turned to its box."""
    from types import SimpleNamespace

    from cell_live.adapters import calib3d
    from cell_live.control import v2_turn

    box = box_frame(-300.0)
    depth = scene((box, BELT_MM - TALL_MM, False))
    found = {"type": "box", "box": box, "u": (box[0] + box[2]) / 2, "v": (box[1] + box[3]) / 2}

    def locate(robot, frame, objects):
        plain = [calib3d.robot_point(STRAIGHT, calib3d.camera_point(INTRINSICS, one["u"], one["v"], BELT_MM - TALL_MM)) for one in objects]
        return box_middle.places(np, depth, 1.0, INTRINSICS, STRAIGHT, objects, plain, 445, 655)

    ends = [{**found, "u": found["u"], "v": found["v"] - 30.0}, {**found, "u": found["u"], "v": found["v"] + 30.0}]
    assert locate("nova2", None, ends)[0] == locate("nova2", None, ends)[1]  # as rows of the box itself: one middle for both
    ctx = SimpleNamespace(locate=locate)
    assert abs(abs(v2_turn._in_robot(ctx, "nova2", None, found, 90.0)) - 90.0) < 0.5  # down the picture is the robot's y here
    assert abs(v2_turn._in_robot(ctx, "nova2", None, found, 0.0)) < 0.5
    assert v2_turn._in_robot(SimpleNamespace(locate=lambda robot, frame, objects: [[1.0, 2.0, 3.0]] * 2), "nova2", None, found, 90.0) is None  # one place twice: no direction


def test_at_the_pictures_border_the_cameras_own_frame_of_the_box_is_used_before_the_depth_pictures():
    from cell_live.control.v2_find import _own

    depth = ({"type": "box", "from_depth": True, "cut": "left", "edge": False}, [246.7, 24.7, 114.0])
    model = ({"type": "box", "cut": "left", "edge": False}, [247.9, 52.0, 114.0])
    assert _own([depth, model]) == [model] and _own([depth]) == [depth]
    whole = ({"type": "box"}, [0.0, 0.0, 0.0])
    assert _own([depth, whole]) == [depth] and _own([({"type": "box", "cut": "left", "edge": True}, [0, 0, 0]), depth]) == [depth]  # not placed: not used
