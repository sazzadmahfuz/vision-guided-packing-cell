"""The M1 Pro hover test of the V2 cell: the arm shows where it would pick the card and where it would place it.

At one height (v2.m1_hover_z_mm), slowly, in straight moves: from where the arm stands to above the box at the
M1 Pro stop, to above the card at the end of Belt B (cards), back to above the box, and back to where it began
(so it does not stay between the camera and the box). It never goes down and switches no vacuum. Both places come from the camera through the M1 Pro's 3D calibration, so the test shows
whether that calibration, the reach and the arm's side are right before any real pick is tried.

On this cell the M1 Pro works in its right-arm posture (v2.m1_arm_side): the calibration crosses of 3 Dec can
only be reached that way, and a straight move keeps the side the arm is in.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable

from .arm_reach import ArmReach
from .run_context import robot_call
from .states import MOVE_REFUSED, StepFault, StepPause
from .v2_states import BOX_NOT_SEEN, CARD_MISSING, V2State
from .v2_steps import Zone, in_zone

J1_MARGIN_DEG = 0.5  # a straight move must stay this far inside the J1 range (way_home.py: alarm 23 on 17 Nov)
BELOW_MM = 5.0  # the arm may stand this much below the hover height at the start (it is lifted on the first move)
RING_MM = 5.0  # the place the arm returns to is kept this far inside the reach ring
ARRIVED_MM = 5.0  # after a move the robot's own position must be this near the target
Point = list[float] | None


@dataclass(frozen=True)
class HoverLimits:
    hover_z_mm: float
    wait_s: float
    reach_min_mm: float
    reach_max_mm: float
    j1_range_deg: float
    arm: ArmReach
    card_zone: Zone | None


@dataclass
class HoverContext:
    arm: Any  # v2_m1.M1Arm (or a test stand-in)
    vision: Any  # VisionSession: read() and detect(frame)
    locate: Callable[[Any, list[dict[str, Any]]], list[Point]]  # the M1 Pro's x, y, z of each object's top, or None
    pose: Callable[[], list[float] | None]  # where the M1 Pro stands now: x, y, z, r
    limits: HoverLimits
    log: Any
    checkpoint: Callable[[], None]
    sleep: Callable[[float], None]
    clock: Callable[[], float]

    @property
    def session(self) -> Any:  # robot_call asks the session for the alarm text
        return self.arm


def hover_limits(config: Any) -> HoverLimits | None:
    """From the settings; None while one of them is missing (the gate names it)."""
    from ..v2_cell import pick_zones

    values = [config.value("v2", "m1_hover_z_mm"), config.value("v2", "m1_hover_wait_s"), config.value("control", "reach_min_mm"),
              config.value("control", "reach_max_mm"), config.value("dobot", "j1_range_deg"), config.value("dobot", "link1_mm"),
              config.value("dobot", "link2_mm"), config.value("control", "arm_j1_max_deg")]
    side = config.value("v2", "m1_arm_side")
    if any(value is None for value in values) or side not in ("left", "right"):
        return None
    hover_z, wait_s, low, high, j1_range, link1, link2, j1_max = (float(value) for value in values)
    return HoverLimits(hover_z, wait_s, low, high, j1_range, ArmReach(link1, link2, side == "left", j1_max), pick_zones(config).get("card"))


def targets(limits: HoverLimits, objects: list[dict[str, Any]], points: list[Point]) -> dict[str, Point]:
    """The card to hover over (a whole card inside the card area) and the box (the one nearest the robot, in reach)."""
    card = box = None
    for found, point in zip(objects, points):
        if point is None:
            continue
        radius = math.hypot(point[0], point[1])
        if found.get("type") == "card" and limits.card_zone is not None and in_zone(found, "card", limits.card_zone):
            card = card or list(point)
        elif found.get("type") == "box" and limits.reach_min_mm <= radius <= limits.reach_max_mm:
            if box is None or radius < math.hypot(box[0], box[1]):
                box = list(point)
    return {"card": card, "box": box}


def way_problem(limits: HoverLimits, start: Any, end: Any, name: str) -> str:
    """'' when the straight move start -> end stays inside the reach ring and the J1 range; else why not."""
    radius = math.hypot(end[0], end[1])
    if not limits.reach_min_mm <= radius <= limits.reach_max_mm:
        return f"{name} is {radius:.0f} mm from the M1 Pro, allowed {limits.reach_min_mm:g} to {limits.reach_max_mm:g} mm"
    nearest = min(math.hypot(start[0] + part / 100 * (end[0] - start[0]), start[1] + part / 100 * (end[1] - start[1])) for part in range(101))
    if nearest < limits.reach_min_mm:
        return f"the straight move to {name} passes {nearest:.0f} mm from the M1 Pro's axis, nearer than {limits.reach_min_mm:g} mm"
    peak = limits.arm.j1_peak_on_line_deg((start[0], start[1]), (end[0], end[1]))
    if peak > limits.j1_range_deg - J1_MARGIN_DEG:
        need = "the links cannot reach a point on it" if peak == math.inf else f"J1 would have to go to {peak:.1f} deg"
        return (f"on the straight move to {name} {need} (range +/-{limits.j1_range_deg:g} deg) in the arm's "
                f"{'left' if limits.arm.left else 'right'}-arm posture")
    return ""


def plan(limits: HoverLimits, pose: Any, card: Any, box: Any) -> tuple[list[tuple[str, list[float]]], str]:
    """(the moves in order, '' or why the plan cannot be flown). Via the box: it lies between the arm's side and Belt B.
    The last move goes back to where the arm began, pulled inside the reach ring if it stood outside it."""
    radius = math.hypot(pose[0], pose[1]) or 1.0
    kept = min(max(radius, limits.reach_min_mm + RING_MM), limits.reach_max_mm - RING_MM)
    home = [pose[0] * kept / radius, pose[1] * kept / radius]
    legs = [("above the box", list(box[:2])), ("above the card", list(card[:2])), ("above the box", list(box[:2])), ("back at its start", home)]
    start = pose
    for name, end in legs:
        problem = way_problem(limits, start, end, name.replace("above ", "").replace("back at ", ""))
        if problem:
            return legs, problem
        start = end
    return legs, ""


def hover_facts(limits: HoverLimits | None, fields: dict[str, Any], objects: list[dict[str, Any]] | None,
                points: list[Point] | None, note: str) -> dict[str, Any]:
    """What the gate needs to know about the arm and its targets right now. Values only: nothing is sent."""
    facts: dict[str, Any] = {"pose": fields.get("pose_xyzr"), "joints": fields.get("joints_deg"), "error": fields.get("error_status"),
                             "card": None, "box": None, "way": "", "tops_z_mm": None, "note": note}
    if limits is None or objects is None or points is None:
        return facts
    facts.update(targets(limits, objects, points))
    # only what lies where this arm can go: on 8 Dec the camera took the Nova 2's arm, 800 mm away, for a candy 380 mm high
    tops = [point[2] for point in points if point is not None and math.hypot(point[0], point[1]) <= limits.reach_max_mm]
    facts["tops_z_mm"] = max(tops) if tops else None
    if facts["card"] and facts["box"] and facts["pose"]:
        facts["way"] = plan(limits, facts["pose"], facts["card"], facts["box"])[1]
    return facts


def _arrived(ctx: HoverContext, what: str, x_mm: float, y_mm: float, z_mm: float) -> None:
    """After a move the robot's own position must be the target: a move the controller refused shows here, with its alarm."""
    now = ctx.pose()
    if now and math.dist(now[:3], (x_mm, y_mm, z_mm)) > ARRIVED_MM:
        raise StepFault(f"the M1 Pro reports ({now[0]:.0f}, {now[1]:.0f}, {now[2]:.0f}) after {what}, not ({x_mm:.0f}, {y_mm:.0f}, {z_mm:.0f}): "
                        f"it did not arrive; robot alarm: {ctx.arm.alarm_text()}")


def m1_hover(ctx: HoverContext, box_state: Any) -> None:
    frame = ctx.vision.read()
    objects = ctx.vision.detect(frame)
    found = targets(ctx.limits, objects, ctx.locate(frame, objects))
    if found["card"] is None:
        raise StepPause(CARD_MISSING, "no whole card with a position inside the card area: lay one at the end of Belt B (cards)")
    if found["box"] is None:
        raise StepPause(BOX_NOT_SEEN, "the camera gives no box with a position inside the M1 Pro's reach")
    pose = ctx.pose()
    if not pose or len(pose) < 4:
        raise StepFault("the M1 Pro does not report where it stands")
    low = pose[2] < ctx.limits.hover_z_mm - BELOW_MM  # 8 Dec: the arm was left 35 mm below; it is lifted straight up first
    radius = math.hypot(pose[0], pose[1])
    if low and not ctx.limits.reach_min_mm <= radius <= ctx.limits.reach_max_mm:
        raise StepPause(MOVE_REFUSED, f"the arm stands low and {radius:.0f} mm from its axis, outside its reach ring: move it inside by hand first")
    legs, problem = plan(ctx.limits, pose, found["card"], found["box"])
    if problem:
        raise StepPause(MOVE_REFUSED, problem)
    ctx.log.event(f"hover plan: box at ({found['box'][0]:.0f}, {found['box'][1]:.0f}), card at ({found['card'][0]:.0f}, {found['card'][1]:.0f}) "
                  f"in the M1 Pro's mm, height {ctx.limits.hover_z_mm:g} mm; the arm starts at ({pose[0]:.0f}, {pose[1]:.0f}, {pose[2]:.0f})",
                  detections=objects)
    if low:
        robot_call(ctx, lambda: ctx.arm.move_to(pose[0], pose[1], ctx.limits.hover_z_mm, pose[3]))
        _arrived(ctx, "the lift", pose[0], pose[1], ctx.limits.hover_z_mm)
        ctx.log.event(f"M1 Pro lifted straight up from {pose[2]:.0f} mm to the hover height")
    for name, (x_mm, y_mm) in legs:
        ctx.checkpoint()
        robot_call(ctx, lambda: ctx.arm.move_to(x_mm, y_mm, ctx.limits.hover_z_mm, pose[3]))
        _arrived(ctx, f"the move {name}", x_mm, y_mm, ctx.limits.hover_z_mm)
        ctx.log.event(f"M1 Pro {name} at ({x_mm:.0f}, {y_mm:.0f}) mm" + (": look where the cup points" if name.startswith("above") else ""))
        ctx.sleep(ctx.limits.wait_s if name.startswith("above") else 0.0)


HOVER_STEPS = (V2State.M1_HOVER,)
ARM_STEPS: dict[V2State, Callable[[HoverContext, Any], None]] = {V2State.M1_HOVER: m1_hover}
