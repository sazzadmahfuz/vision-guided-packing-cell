"""The middle of a box or a lid on the long conveyor, from its frame in the picture and the depth picture.

The camera looks down from about 760 mm, so a thing that stands up leans away from the picture's middle: the top of a
wall 50 mm tall lies up to 35 px further out than its foot. A frame round the whole thing therefore runs from the foot
of the wall nearest the picture's middle to the top of the wall farthest from it, and the frame's own middle is not the
thing's middle. Snapshot testing/depth_snapshots/20261210_181941 (four open boxes side by side): the frame's middle
lay 17 mm from the middle of the blue box's rim, 14 mm for the pink box and 32 mm for the red one.

Here each side of the frame is placed at its own height: a side that lies beyond the picture's middle at the height of
the thing's top, the other sides at the belt's. Walls stand upright for the robot, so each side is turned into the
robot's mm first and the middle is taken there. The height (z) of the place is not changed.

Two more things hide a side. A lower thing whose frame meets or overlaps it (the lid behind its box, at the M1 Pro's
stop) hides its foot: the frame round the box ends where its wall goes out of sight behind the lid, and that is the
wall at the height of the lid's face when the two stand against each other (Choton's labelled pictures of 10 Dec 2026
frame the whole wall that is seen, down to its foot: img_2026-12-10_18-47-56, the pink box). That side is taken at the
lid's face, plus ABOVE_LID_MM. History: half the lid's height from 12 Dec; the box's own top on the afternoon of 14 Dec,
which fitted the green box (rim 42 mm, lid 25; pause pictures 20261214_161909 and 161848) and was wrong for the tall
ones: runs 20261214_171412 and 171542 put the pink and the blue box so far toward their lids that the pink box's back
wall, by the run's own numbers, stood 26 mm inside its lid, and card and lid were set that far off (the user: the lid
"was closed in the side with every box"). With a small gap that still hides the foot the wall shows a little lower: up
to 0.6 mm off for each mm of the lid's height that the gap uncovers. So box and lid ride either against each other or
two fingers apart. With a clear gap between the frames nothing is hidden. And the picture's border: at the M1 Pro's stop the box's leading wall stands at
the picture's left border or beyond it (its foot at u = 0 to 45, its top up to 57 px further out for the pink box). A
side cut by the border is not a side; the middle is then worked out from the other side and the box's length, which is
measured where the box stands whole in the picture (the Nova 2's stop) and kept for that box. A run that begins with
the box at the M1 Pro's stop has no such length: it takes the length of the lid behind the box, which stands whole in
the picture (green: lid 122 mm, box 119). Checked on the snapshot 20261210_155615, taken 4 minutes before run
20261210_160000 set card and lid into that very box at the M1 Pro's (224, 62) mm: with the length the box is read at
y = 63 mm, by the part that is seen at y = 73.

numpy comes in through the caller (the camera source has it).
"""

from __future__ import annotations

import math
from typing import Any

from . import box_outline, calib3d

TOP_PERCENT = 2.0  # the nearest 2 % of the depths in the frame are the thing's top: an open box's rim, a lid's face
LEAST_VALUES = 200  # fewer depth values in the frame: no middle from it
FLAT_MM = 12.0  # a thing whose top is lower than this above the belt needs no such care (box_outline.ABOVE_MM)
BORDER_PX = 3  # a frame this near the picture's left or right border is cut by it (Choton's yolo_lib.detect marks an edge the same way)
TOUCH_PX = 3  # a neighbour's frame that begins this near this thing's side, or inside it, hides that side's foot
INTO_PX = 40  # ...up to this far inside: further in, it is not a neighbour but a second frame of the same thing
# ASSUMED: how far above the lid's face the frame's side lies on the box's wall. The frames of the camera's model end some px
# before the place where the wall goes out of sight. Two readings of 14 Dec 2026: the green box, 15 mm (pause pictures 161909
# and 161848, against the middle of its opening); the pink box, 1 to 9 mm (run 171412, against its lid). No picture of a tall
# box at the M1 Pro's stop exists yet; every card step keeps one from now on (control/pause_picture.keep_step).
ABOVE_LID_MM = 6.0
NEAR_ROWS = 7  # the rows just inside an upper or lower side in which the depth picture places the wall
LEAST_STRIP = 60  # fewer depth values there: the side is taken at the belt's height
LOWER_MM = 4.0  # ...and only when its face is this much lower than this thing's top (the green lid's face stands 25 mm above the belt, its box's rim 42: taught 100.8 and 119.5 mm, the belt's crosses at 73 to 79)


def _depths(np: Any, depth: Any, unit_mm: float, frame: Any) -> tuple[float, float] | None:
    """(the thing's top, the middle of all its depths) in mm from the camera; None with too little depth in the frame."""
    x1, y1, x2, y2 = (max(0, int(value)) for value in frame)
    part = depth[y1:y2, x1:x2]
    valid = part[part > 0]
    if valid.size < LEAST_VALUES:
        return None
    return float(np.percentile(valid, TOP_PERCENT)) * float(unit_mm), float(np.median(valid)) * float(unit_mm)


def measure(np: Any, depth: Any, unit_mm: float, intrinsics: dict[str, Any], calibration: dict[str, Any], frame: Any, belt_at: Any,
            hidden_mm: tuple[float, float] = (0.0, 0.0), cut: str = "", long_mm: float | None = None) -> tuple[list[float], float] | None:
    """([x, y] of the thing's middle, its length along the conveyor) in the robot's mm; None with too little depth or
    for a flat thing. belt_at(v) is the belt's depth in mm at picture row v. hidden_mm: how much of its left and of
    its right side is hidden from the belt upward by a lower thing standing against it. cut ('left' or 'right') with
    long_mm: that side is cut by the picture's border, and the middle lies half the known length from the other side."""
    depths = _depths(np, depth, unit_mm, frame)
    x1, y1, x2, y2 = (float(value) for value in frame)
    u_mid, v_mid = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    if depths is None or belt_at(v_mid) - depths[0] < FLAT_MM:
        return None
    top_mm = depths[0]

    def side(u: float, v: float, beyond: bool, hidden: float = 0.0) -> list[float]:
        """Where this side of the frame stands for the robot: its top when it lies beyond the picture's middle."""
        return calib3d.robot_point(calibration, calib3d.camera_point(intrinsics, u, v, top_mm if beyond else belt_at(v) - hidden))[:2]

    def wall(v: float, inward: int, beyond: bool) -> list[float]:
        """An upper or lower side that lies toward the picture's middle: the wall as the depth picture places it just
        inside that side, across the frame's middle half, and never beyond where the side stands at the belt's height
        or at the thing's top. A wall stands upright, so each of its points lies above its foot, at whatever height
        the frame was drawn. The camera's model draws the frame of a dark box on the black belt at its rim, not at its
        foot: step picture 20261214_182744, the blue box, read 7 mm beside its middle across the conveyor with that
        side taken at the belt's height (the rule before 14 Dec 2026, kept where the depth picture shows too little)."""
        foot = side(u_mid, v, beyond)
        first, last = sorted((max(0, int(v)), max(0, int(v) + inward * NEAR_ROWS)))
        first_u = max(0, int(u_mid - (x2 - x1) / 4.0))
        strip = depth[first:last, first_u:max(0, int(u_mid + (x2 - x1) / 4.0))].astype(np.float64) * float(unit_mm)
        if beyond or int((strip > 0).sum()) < LEAST_STRIP:
            return foot
        us, vs = np.arange(first_u, first_u + strip.shape[1])[None, :], np.arange(first, first + strip.shape[0])[:, None]
        seen = np.stack([(us - intrinsics["ppx_px"]) / intrinsics["fx_px"] * strip, (vs - intrinsics["ppy_px"]) / intrinsics["fy_px"] * strip, strip], axis=-1)
        placed = (seen @ np.asarray(calibration["R"], np.float64).T + np.asarray(calibration["t"], np.float64))[strip > 0]
        rim = calib3d.robot_point(calibration, calib3d.camera_point(intrinsics, u_mid, v, top_mm))[:2]
        return [min(max(float(np.median(placed[:, axis])), min(foot[axis], rim[axis])), max(foot[axis], rim[axis])) for axis in (0, 1)]

    left, right = side(x1, v_mid, x1 < intrinsics["ppx_px"], hidden_mm[0]), side(x2, v_mid, x2 > intrinsics["ppx_px"], hidden_mm[1])
    upper, lower = wall(y1, 1, y1 < intrinsics["ppy_px"]), wall(y2, -1, y2 > intrinsics["ppy_px"])
    level = [calib3d.robot_point(calibration, calib3d.camera_point(intrinsics, u, v_mid, belt_at(v_mid)))[:2] for u in (x1, x2)]
    span = math.hypot(level[1][0] - level[0][0], level[1][1] - level[0][1])
    if span < 1.0:
        return None
    # the picture's u direction in the robot's mm, taken at one height: a side seen at its top and one seen at its foot do not tilt it
    along = ((level[1][0] - level[0][0]) / span, (level[1][1] - level[0][1]) / span)
    across = (-along[1], along[0])
    s_left, s_right = left[0] * along[0] + left[1] * along[1], right[0] * along[0] + right[1] * along[1]
    s = (s_left + s_right) / 2.0
    if long_mm and cut == "left":
        s = s_right - float(long_mm) / 2.0
    elif long_mm and cut == "right":
        s = s_left + float(long_mm) / 2.0
    t = (upper[0] + lower[0]) / 2.0 * across[0] + (upper[1] + lower[1]) / 2.0 * across[1]
    return [round(along[0] * s + across[0] * t, 1), round(along[1] * s + across[1] * t, 1)], round(s_right - s_left, 1)


def with_length(objects: list[dict[str, Any]], long_mm: Any) -> list[dict[str, Any]]:
    """These labels, every box among them marked with the box's length as it was measured at an earlier stop."""
    for one in objects if long_mm else []:
        if one.get("from_depth") or one.get("type") == "box":
            one["known_long_mm"] = float(long_mm)
    return objects


def middle(np: Any, depth: Any, unit_mm: float, intrinsics: dict[str, Any], calibration: dict[str, Any],
           frame: Any, belt_at: Any, meets_mm: float = 0.0) -> list[float] | None:
    """x, y of the thing's middle in the robot's mm (measure(), with meets_mm hidden on its left and right sides)."""
    found = measure(np, depth, unit_mm, intrinsics, calibration, frame, belt_at, (meets_mm, meets_mm))
    return None if found is None else found[0]


def places(np: Any, depth: Any, unit_mm: float, intrinsics: dict[str, Any], calibration: dict[str, Any], objects: list[dict[str, Any]],
           points: list[Any], v_min: int, v_max: int, least_px: float = 100.0) -> list[Any]:
    """points, with the x and y of every box-sized thing on the long conveyor (the band v_min to v_max of the picture)
    replaced by its middle as measure() gives it. Everything else, and every z, stays as it is (also a row marked
    "as_point": a point of a line on the thing, asked for its own place, v2_turn.py). A thing that stands
    whole in the picture gets its measured length (one["long_mm"]); a thing cut by the left or right border is marked
    (one["cut"]) and placed by its other side and its length: the one the run kept (one["known_long_mm"]), else the
    length of the lid behind it (one["cut_long_mm"] and one["cut_from"] say which). A box the camera's model marked
    as cut is then usable again (its "edge" mark is taken off)."""
    line = box_outline.belt_line(np, depth[v_min:v_max].astype(np.float32) * float(unit_mm)) if depth is not None else None
    if line is None:
        return points
    belt_at, width = (lambda v: line[0] * (v - v_min) + line[1]), depth.shape[1]
    large, tall, face = [], {}, {}
    for index, (one, point) in enumerate(zip(objects, points)):
        frame = one.get("box")
        if point is None or frame is None or one.get("as_point") or min(frame[2] - frame[0], frame[3] - frame[1]) < least_px or (frame[1] + frame[3]) / 2.0 <= v_min:
            continue
        depths = _depths(np, depth, unit_mm, frame)
        if depths is not None:
            belt_mm = belt_at((frame[1] + frame[3]) / 2.0)
            large.append(index)
            tall[index], face[index] = belt_mm - depths[0], max(0.0, belt_mm - depths[1])  # its top, and its face, above the belt
    found = list(points)

    def cut_side(index: int) -> str:
        frame = objects[index]["box"]
        return "left" if frame[0] <= BORDER_PX else "right" if frame[2] >= width - BORDER_PX else ""

    for index in sorted(large, key=lambda index: bool(cut_side(index))):  # the whole ones first: a lid's length may be asked for
        one, frame, cut = objects[index], objects[index]["box"], cut_side(index)
        known, source = (one.get("known_long_mm"), "box") if cut else (None, "")
        if cut and not known:  # the lid rides behind its box and is as long as the box
            behind = [other for other in large if objects[other].get("long_mm") and face[other] <= tall[index] - LOWER_MM
                      and (objects[other]["box"][0] > frame[0] if cut == "left" else objects[other]["box"][2] < frame[2])]
            nearest = min(behind, key=lambda other: abs(objects[other]["box"][0] - frame[0]), default=None)
            known, source = (objects[nearest]["long_mm"], "lid") if nearest is not None else (None, "")
        if cut == "right" and not known:  # set down by hand partly outside the picture at the Nova 2's stop (10 Dec 2026):
            one["cut"], one["edge"] = cut, True  # not a place, whoever found it; the pause says which way to push it.
            continue  # (At the left border, the M1 Pro's stop, the sensor bounds what is outside: the seen part is used.)
        if one.get("edge") and not (known and frame[1] > BORDER_PX and frame[3] < depth.shape[0] - BORDER_PX):
            continue  # cut by the border and nothing known about what is outside: not a place
        hidden = [float(one.get("meets_mm") or 0.0)] * 2
        for other in large if (not cut or known) else []:  # a lower thing standing against a side hides that side's foot
            theirs = objects[other]["box"]
            overlap = min(frame[3], theirs[3]) - max(frame[1], theirs[1])
            if other == index or face[other] > tall[index] - LOWER_MM or overlap < 0.5 * min(frame[3] - frame[1], theirs[3] - theirs[1]):
                continue
            if -INTO_PX <= frame[0] - theirs[2] <= TOUCH_PX and theirs[0] < frame[0]:
                hidden[0] = max(hidden[0], min(tall[index], face[other] + ABOVE_LID_MM))
            if -INTO_PX <= theirs[0] - frame[2] <= TOUCH_PX and theirs[2] > frame[2]:
                hidden[1] = max(hidden[1], min(tall[index], face[other] + ABOVE_LID_MM))
        if cut and not known:
            hidden = [0.0, 0.0]  # as the runs of 10 Dec 2026 took it: the part that is seen
        result = measure(np, depth, unit_mm, intrinsics, calibration, frame, belt_at, (hidden[0], hidden[1]), cut, known)
        if result is None:
            continue
        found[index] = [result[0][0], result[0][1], points[index][2]]
        if cut:
            one["cut"], one["cut_from"], one["cut_long_mm"] = cut, source, known
            if known:
                one["edge"] = False
        else:
            one["long_mm"] = result[1]
    return found


def cut_words(one: dict[str, Any]) -> str:
    """For the run log: how the middle of a box that the picture's border cuts was worked out."""
    how = {"box": "its length, {:.0f} mm, measured where it stood whole in the picture",
           "lid": "the length of the lid behind it, {:.0f} mm (the box was not measured whole in this run)"}.get(one.get("cut_from"))
    return (f"the box is cut by the picture's {one['cut']} border: its middle is worked out from its other side and "
            + (how.format(one["cut_long_mm"]) if how else "the part that is seen: no length of it is known, so it may lie up to half the hidden part off"))
