"""The moves every arm step of the V2 cell shares: one checked move, and the way to the park place from wherever
the arm stands (the start of a box, a pause, an abort, a fault: v2_pick_steps.py, v2_settle.py)."""

from __future__ import annotations

import math
from typing import Any

from .run_context import robot_call
from .states import MOVE_REFUSED, StepFault, StepPause


STANDS_THERE = {"nova2": "The arm stands there now: send it to its park place first (v2.run_stage = nova_park), or push it to the conveyor side by hand"}


def way(spec: Any, pose: Any, end: Any, name: str) -> list[Any]:
    """The stops of one move at the travel height: the straight line, or two lines round the robot's own axis when
    the straight one is refused; a pause when neither fits. 10 Dec 2026: from above the card the M1 Pro's straight
    line to its park place passes 134 mm from its axis (limit 175), and with the larger boxes, which stop further
    along the long conveyor, so does its line from above the box to the card (163 and 167 mm, runs 20261210_170004
    and 171132: both paused there). 14 Dec 2026, after the robots were moved on their board (runs 20261214_150947 to
    151827): from above the box at (-246, -398) the Nova 2's line to its park place passes 283 mm from its base
    (limit 300), and the one place tried for the way round, on the circle half way between the two, lay at x = -484,
    4 mm outside its limit of -480: the candy step paused before its first move, every time. The place in between
    is now tried on three circles (half way, the nearer one, the farther one); every line is checked by the arm's own
    rule as before, and the pause names the place the refused move starts from and why no way round fits."""
    problem = spec.way(pose, end, name)
    if not problem:
        return [end]
    start, goal = math.atan2(pose[1], pose[0]), math.atan2(end[1], end[0])
    angle = start + ((goal - start + math.pi) % (2 * math.pi) - math.pi) / 2  # half of the shorter way round
    near, far = sorted((math.hypot(pose[0], pose[1]), math.hypot(end[0], end[1])))
    why = ""
    for radius in ((near + far) / 2, near, far):
        via = [radius * math.cos(angle), radius * math.sin(angle)]
        refused = spec.way(pose, via, "a place round its own axis") or spec.way(via, end, name)
        if not refused:
            return [via, end]
        why = why or refused
    raise StepPause(MOVE_REFUSED, f"{spec.name}: {problem} (the move starts at ({pose[0]:.0f}, {pose[1]:.0f}) mm); "
                                  f"no way round its own axis fits either: {why}")


def way_to_park(spec: Any, pose: Any) -> list[Any]:
    """The way to the park place from wherever the arm stands (an interrupted run starts there)."""
    return way(spec, pose, spec.park_xy, "its park place")


def _go(ctx: Any, arm: Any, spec: Any, x_mm: float, y_mm: float, z_mm: float, words: str, turn: float = 0.0) -> None:
    robot_call(ctx, lambda: arm.move_to(x_mm, y_mm, z_mm, turn_deg=turn) if turn else arm.move_to(x_mm, y_mm, z_mm))
    now = arm.pose()  # the robot's own position: a move its controller refused shows here
    if now and math.dist(now[:3], (x_mm, y_mm, z_mm)) > 5.0:
        raise StepFault(f"the {spec.name} reports ({now[0]:.0f}, {now[1]:.0f}, {now[2]:.0f}) after the move, not ({x_mm:.0f}, {y_mm:.0f}, {z_mm:.0f}): "
                        f"it did not arrive; robot alarm: {arm.alarm_text()}")
    ctx.log.event(f"{spec.name} {words} at ({x_mm:.0f}, {y_mm:.0f}, {z_mm:.0f}) mm")


def _over(ctx: Any, arm: Any, spec: Any, place: Any, words: str, turn: float = 0.0) -> None:
    """To above a place, at the travel height: straight, or round the robot's own axis when the straight line is refused."""
    pose = arm.pose()
    for stop in (way(spec, pose, place, words.split(",")[0]) if pose else [place])[:-1]:
        _go(ctx, arm, spec, stop[0], stop[1], spec.travel_z_mm, "round its own axis, on its way", turn)
    _go(ctx, arm, spec, place[0], place[1], spec.travel_z_mm, words, turn)


def _park(ctx: Any, arm: Any, spec: Any) -> None:
    for stop in way_to_park(spec, arm.pose())[:-1]:
        _go(ctx, arm, spec, stop[0], stop[1], spec.travel_z_mm, "round its own axis, on its way to its park place")
    _go(ctx, arm, spec, spec.park_xy[0], spec.park_xy[1], spec.travel_z_mm, "back at its park place")


def _park_first(ctx: Any, arm: Any, spec: Any) -> None:
    """Before the camera is asked: an arm that is not at its park place goes there, or it hides its belt or the box
    (8 Dec 2026: the M1 Pro stood over the box after its heights were taught, and the camera saw no box)."""
    pose = arm.pose()
    if not pose or len(pose) < 4:
        raise StepFault(f"the {spec.name} does not report where it stands")
    if math.hypot(pose[0] - spec.park_xy[0], pose[1] - spec.park_xy[1]) <= 10.0 and pose[2] >= spec.travel_z_mm - 5.0:
        return
    try:
        stops = way_to_park(spec, pose)
    except StepPause as pause:  # the arm stands there now, so a person can help it (not so for a move planned from a later place)
        raise StepPause(pause.reason, f"{pause.detail}. {STANDS_THERE.get(spec.robot, 'Move the arm by hand to a place with a free way')}") from pause
    arm.hold_from(pose)
    if pose[2] < spec.travel_z_mm - 5.0:
        _go(ctx, arm, spec, pose[0], pose[1], spec.travel_z_mm, "lifts straight up to its travel height")
    for stop in stops[:-1]:
        _go(ctx, arm, spec, stop[0], stop[1], spec.travel_z_mm, "round its own axis, on its way to its park place")
    _go(ctx, arm, spec, spec.park_xy[0], spec.park_xy[1], spec.travel_z_mm, "to its park place, out of the camera's view")
    ctx.sleep(1.0)  # the next picture is taken after the arm has left it


def park_arms(ctx: Any) -> None:
    """Before the first conveyor of a box moves: an arm left low over a belt hides it from the camera and stands in the
    way of what the belt brings (8 Dec 2026: the Nova 2 was left at its pick height on Belt A by an aborted run)."""
    for arm, spec in ((ctx.nova, ctx.nova_spec), (ctx.m1, ctx.m1_spec)):
        if arm is not None and spec is not None:
            _park_first(ctx, arm, spec)
