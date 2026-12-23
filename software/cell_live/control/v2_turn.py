"""Turning a candy to the box (asked for by Sazzad at the cell on 8 Dec 2026: "place the candy in the box in the
correct manner while rotating").

The camera gives the direction of a candy's long side in the picture (Choton's yolo_lib.object_angle, through
vision_v2.picture_direction). Two points on that line go through the robot's 3D calibration, which gives the same
direction in the robot's own X/Y. The rule is the V1 cell's (control/turn.py, Choton's straighten_turn): box
direction minus candy direction, so the candy lies ALONG the box (v2.candy_long_side = along), and the box's
direction is measured on the open box when it has arrived, the same way as the candy's, and kept for that box.
The measured direction is believed only when the outline fits the camera's frame around the box and lies within
TURNED_MAX_DEG of the frame's long side (the box nearly fills the long conveyor's width); else the long side of
the frame is used, and the run log says which. On the way to the box the Nova 2 turns its tool about the vertical,
never more than a quarter turn, and turns back on the way to the next candy. v2.nova_turn_sign = 0 or
as_it_lies: no turn. (8 Dec 2026: built with the frame's long side only and 'across'; 10 Dec: as V1.)

Not yet seen on the robot: the way the tool turns for a positive angle (v2.nova_turn_sign), and whether the cup
sits on the wrist's axis (if it does not, a turned candy lands beside its place by the cup's offset).
"""

from __future__ import annotations

import math
from typing import Any

from .v2_find import on_long
from .v2_level import camera_eye, on_level

MANNERS = {"across": 90.0, "along": 0.0}  # the candy's long side against the box's long side, deg
TURNED_MAX_DEG = 35.0  # ASSUMED from the picture of 8 Dec 2026: the box is 128 by 170 px on a conveyor 220 px wide, so it cannot lie turned further
BOX_ACROSS_DEG = 90.0  # in the picture the box's long side lies across the long conveyor, which runs along the picture's x axis
FITS_MIN = 0.6  # the outline's own frame and the camera's frame must share this part of their joint area
HALF_PX = 30.0  # the two points lie this far from the item's centre along its long side (a candy is about 125 px long, picture of 8 Dec 2026)


def wrap90(angle_deg: float) -> float:
    """The direction of a line: a and a + 180 are the same, kept in (-90, 90]."""
    angle = (angle_deg + 90.0) % 180.0 - 90.0
    return 90.0 if angle == -90.0 else angle


def turning(ctx: Any) -> bool:
    return ctx.candy_manner in MANNERS and bool(ctx.turn_sign) and ctx.direction is not None


def _in_robot(ctx: Any, robot: str, frame: Any, found: dict[str, Any], picture_deg: float, read: bool = True) -> float | None:
    """A direction in the picture (deg from its x axis, y down) as a direction in the robot's X/Y. read = False: the
    direction was not read on the thing but assumed, across the long conveyor. The conveyor runs along the picture's
    rows and the camera is tilted about that direction only, so across it is the camera's own up-and-down laid flat:
    the two ends at one camera depth, as they come. Put on a level plane, the picture's up-and-down at the M1 Pro's
    stop is a line 4 deg off (found on the step pictures of 14 Dec 2026, 19:32 to 19:40, before any run used it)."""
    du, dv = HALF_PX * math.cos(math.radians(picture_deg)), HALF_PX * math.sin(math.radians(picture_deg))
    # as_point: each end is a point of its own. Without it both ends of a box or lid on the long conveyor came back as the
    # thing's one middle (adapters/box_middle.py, since 10 Dec 2026 evening), the direction read 0 deg for every box, and
    # no candy was turned to its box (runs of 14 Dec 2026: candies lying across Belt A were laid across the box).
    ends = [{**found, "u": found["u"] - du, "v": found["v"] - dv, "as_point": True}, {**found, "u": found["u"] + du, "v": found["v"] + dv, "as_point": True}]
    points = ctx.locate(robot, frame, ends)
    if len(points) != 2 or points[0] is None or points[1] is None or math.dist(points[0][:2], points[1][:2]) < 1.0:
        return None  # two ends at one place give no direction
    eye = camera_eye(ctx, robot) if read else None
    if eye is not None:  # both ends on one level plane. Without it the picture's own lean counted as a turn: 4 deg for a box at the M1 Pro's stop (v2_level.py)
        level = [on_level(eye, point, (points[0][2] + points[1][2]) / 2.0) for point in points]
        points = points if None in level else level
    return wrap90(math.degrees(math.atan2(points[1][1] - points[0][1], points[1][0] - points[0][0])))


def long_side(ctx: Any, robot: str, frame: Any, found: dict[str, Any]) -> float | None:
    """Where the item's long side points in this robot's X/Y, deg in (-90, 90]; None when it is not measured."""
    picture = ctx.direction(frame, found) if ctx.direction is not None and found.get("u") is not None else None
    return None if picture is None else _in_robot(ctx, robot, frame, found, float(picture))


# An outline whose middle lies further than this from the middle of the camera's frame is not believed. 30 px until 14 Dec
# 2026: run 20261214_161621 took a candy 19 px (15 mm) beside its frame's middle; the outlines that fit lay 1 to 6 px off.
MIDDLE_MAX_PX = 12.0


def middle(ctx: Any, spec: Any, frame: Any, found: dict[str, Any], point: Any) -> Any:
    """The candy's place by the middle of its own outline (asked for by Sazzad at the cell on 8 Dec 2026: "detect its
    middle point and then nova 2 pick from the middle"). `point`, the middle of the camera's frame around the candy,
    stays when no outline is found or the two lie too far apart."""
    if ctx.direction is None or found.get("u") is None:
        return point
    ctx.direction(frame, found)  # measures the outline once and keeps it in found["outline"]
    outline = found.get("outline")
    if outline is None:
        ctx.log.event("candy: no outline found, the pick is at the middle of the camera's frame around it")
        return point
    (u, v), off_px = outline[1], math.dist(outline[1], (found["u"], found["v"]))
    points = ctx.locate(spec.robot, frame, [{**found, "u": u, "v": v}]) if off_px <= MIDDLE_MAX_PX else []
    if len(points) != 1 or points[0] is None:
        ctx.log.event(f"candy: the middle of its outline lies {off_px:.0f} px from the middle of its frame and is not used")
        return point
    ctx.log.event(f"candy: middle of its outline at picture ({u:.0f}, {v:.0f}), {off_px:.0f} px from the middle of its frame: "
                  f"pick at ({points[0][0]:.0f}, {points[0][1]:.0f}) mm, not ({point[0]:.0f}, {point[1]:.0f})")
    return points[0]


def _fits(found: dict[str, Any]) -> bool:
    """The measured outline lies where the camera's frame around the thing lies (their shared part of their joint area)."""
    outline, frame = found.get("outline"), found.get("box")
    if not outline or len(outline) < 3 or frame is None:
        return False
    us, vs = [corner[0] for corner in outline[2]], [corner[1] for corner in outline[2]]
    mine = (min(us), min(vs), max(us), max(vs))
    shared = max(0.0, min(mine[2], frame[2]) - max(mine[0], frame[0])) * max(0.0, min(mine[3], frame[3]) - max(mine[1], frame[1]))
    joint = (mine[2] - mine[0]) * (mine[3] - mine[1]) + (frame[2] - frame[0]) * (frame[3] - frame[1]) - shared
    return joint > 0 and shared / joint >= FITS_MIN


def box_picture_deg(ctx: Any, frame: Any, found: dict[str, Any]) -> float:
    """Where the box's long side points in the picture: measured on its outline when that is believed, else straight
    across the long conveyor. On that conveyor the box always rides with its long side across it (every picture of 8
    and 10 Dec 2026), and it nearly fills the belt's width. Run 20261210_160919: the depth picture gave a box that was
    wider than long, the check compared that reading with itself, and the lid was turned a quarter turn onto the box."""
    of_frame, opening = BOX_ACROSS_DEG, found.get("opening")
    if opening and opening.get("used") and abs(wrap90(opening["long_deg"] - of_frame)) <= TURNED_MAX_DEG:  # the opening's own sides (v2_find.by_opening)
        ctx.log.event(f"box: long side of its opening at {opening['long_deg']:+.0f} deg in the picture (across the long conveyor is {of_frame:+.0f})")
        return float(opening["long_deg"])
    if found.get("cut"):  # no whole outline at the border. (Pause picture 20261214_165808: that box did stand turned by 8 deg, as its opening shows.)
        ctx.log.event(f"box: cut by the picture's {found['cut']} border, its outline is not whole there, so its long side is taken as "
                      f"lying across the long conveyor ({of_frame:+.0f} deg in the picture)")
        found["long_assumed"] = True
        return of_frame
    measured = ctx.direction(frame, found) if ctx.direction is not None else None
    if measured is not None and _fits(found) and abs(wrap90(measured - of_frame)) <= TURNED_MAX_DEG:
        ctx.log.event(f"box: long side measured on its outline at {measured:+.0f} deg in the picture (across the long conveyor is {of_frame:+.0f})")
        return float(measured)
    why = "no outline found" if measured is None else "its outline does not fit its frame" if not _fits(found) else f"measured {measured:+.0f} deg is too far off"
    ctx.log.event(f"box: {why}, so its long side is taken as lying across the long conveyor ({of_frame:+.0f} deg in the picture)")
    found["long_assumed"] = True
    return of_frame


def box_direction(ctx: Any, spec: Any, frame: Any, objects: list[dict[str, Any]], points: list[Any], box: Any, wanted: bool | None = None) -> float | None:
    """Where the box's long side points for this robot. Taken once per box and stop: it does not move there. The box is
    the leading thing on the long conveyor (v2_find.py), whatever the camera calls it: at the M1 Pro it is full."""
    key = f"{spec.robot} long side"
    if not (turning(ctx) if wanted is None else wanted) or ctx.direction is None:
        return None
    if key not in box.box_at:
        rows = [one for one, _point in on_long(ctx, spec, objects, points, ("box", "candy", "card")) if "box" in one]
        if rows:
            first = next((one for one in rows if (one.get("opening") or {}).get("used")), rows[0])  # the box whose opening gave its place
            opening = first.get("opening") or {}
            if opening.get("used") and opening.get("robot_deg") is not None:  # measured in mm on the level of its rim (v2_find.by_opening)
                direction = float(opening["robot_deg"])
                ctx.log.event(f"box: long side of its opening at {direction:+.1f} deg ({spec.name} X/Y), measured on the level of its rim")
            else:
                picture_deg = box_picture_deg(ctx, frame, first)
                direction = _in_robot(ctx, spec.robot, frame, first, picture_deg, read=not first.pop("long_assumed", False))
            if direction is not None:
                box.box_at[key] = direction
    return box.box_at.get(key)


def lid_turn(ctx: Any, spec: Any, frame: Any, found: dict[str, Any], box_deg: float | None, what: str = "lid", own_deg: float | None = None,
             square: bool = False) -> float:
    """How far the M1 Pro turns its tool between the lid's pick and its place, so the lid lies as the box does (asked
    for by Sazzad on 10 Dec 2026; the V1 cell did it, control/lid.py). 0 when a direction is not measured or not believed.
    The card is turned the same way since 14 Dec 2026 (what = "card"): it is about as large as the green box's opening,
    and a box that stands 8 deg off (pause picture 20261214_165808) leaves its corners on the rim. own_deg: the thing's
    direction as measured on its own face (v2_flat.flat_place); square: its sides are alike, so either may lie along the
    box's long side and the smaller of the two turns is made."""
    lies = f"the {what} is set on the box as it lies"
    if not ctx.m1_turn_sign or ctx.direction is None:
        return 0.0
    lid_deg = own_deg if own_deg is not None else long_side(ctx, spec.robot, frame, found) if "box" in found else None
    if own_deg is None and lid_deg is not None and not _fits(found):
        lid_deg = None
    if lid_deg is None or box_deg is None:
        ctx.log.event(f"the long side of the {what if lid_deg is None else 'box'} was not measured: {lies}")
        return 0.0
    turn = ctx.m1_turn_sign * ((box_deg - lid_deg + 45.0) % 90.0 - 45.0 if square else wrap90(box_deg - lid_deg))
    if abs(turn) > TURNED_MAX_DEG:  # a lid rides behind its box the same way round: a larger turn is a wrong reading (run 20261210_160919: 89 deg)
        ctx.log.event(f"{what} long side at {lid_deg:+.0f} deg, box at {box_deg:+.0f} deg: a turn of {turn:+.0f} deg is not believed, {lies}")
        return 0.0
    ctx.log.event(f"{what} long side at {lid_deg:+.0f} deg, box long side at {box_deg:+.0f} deg ({spec.name} X/Y): the tool turns {turn:+.0f} deg on the way")
    return turn


def candy_turn(ctx: Any, spec: Any, frame: Any, found: dict[str, Any], box_deg: float | None) -> float:
    """How far the tool turns between this candy's pick and its place, deg; 0 when a direction is not measured."""
    if not turning(ctx):
        return 0.0
    candy_deg = long_side(ctx, spec.robot, frame, found)
    if candy_deg is None or box_deg is None:
        ctx.log.event(f"the long side of the {'candy' if candy_deg is None else 'box'} was not measured: this candy is placed as it lies")
        return 0.0
    turn = ctx.turn_sign * wrap90(box_deg + MANNERS[ctx.candy_manner] - candy_deg)
    ctx.log.event(f"candy long side at {candy_deg:+.0f} deg, box long side at {box_deg:+.0f} deg ({spec.name} X/Y): "
                  f"the tool turns {turn:+.0f} deg on the way, so the candy lies {ctx.candy_manner} the box")
    return turn


def with_tool(place: Any, tool_mm: tuple[float, float], turn_deg: float = 0.0) -> list[float]:
    """A place the camera gives, plus the tool correction (v2.nova_tool_dx_mm, dy). The correction is where the cup
    stands beside the point the robot is sent to, so it turns with the tool: at a place reached with the tool turned by
    turn_deg the correction is turned by the same angle. 8 Dec 2026: the robot reports its tool about 5 deg off the
    vertical at the park pose it holds (rx -175.5, ry -2.4), leaning away from the long conveyor, and the user saw the
    cup come down about 10 mm from the candy's middle on that side."""
    angle = math.radians(turn_deg)
    return [place[0] + tool_mm[0] * math.cos(angle) - tool_mm[1] * math.sin(angle),
            place[1] + tool_mm[0] * math.sin(angle) + tool_mm[1] * math.cos(angle), *place[2:]]


def gap_along(gap: tuple[float, float], box_deg: float | None) -> tuple[float, float]:
    """The step from one candy's place to the next, turned with the box. The settings give it for a box that stands
    square to the robot's axes; a box that stands a few degrees off takes the step with it."""
    if box_deg is None:
        return gap
    skew = math.radians((box_deg + 45.0) % 90.0 - 45.0)
    return (gap[0] * math.cos(skew) - gap[1] * math.sin(skew), gap[0] * math.sin(skew) + gap[1] * math.cos(skew))
