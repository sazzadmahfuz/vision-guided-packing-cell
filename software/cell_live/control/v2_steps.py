"""The eight steps of one box on the V2 cell, for the run that drives the conveyors only.

The long conveyor brings the box to each stop on its box sensor, and each small belt runs until the camera sees
what it brings inside its area of the picture. The steps an arm will do later (two candies, the card, the lid) are
hand steps: the run stops there with every conveyor standing, a person does the step, and Resume goes on.
No arm is moved from here. A conveyor a step started is always stopped when the step ends, however it ends.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .states import StepPause
from .v2_states import BOX_DID_NOT_LEAVE, BOX_NOT_AT_M1, BOX_NOT_AT_NOVA, CANDY_MISSING, CARD_MISSING, HandStep, V2State

SENSOR_POLL_S = 0.02
Zone = tuple[float, float, float, float]  # u min, v min, u max, v max in picture pixels


@dataclass(frozen=True)
class V2Limits:
    box_travel_timeout_s: float
    feed_timeout_s: float
    settle_s: float
    feed_frames: int
    box_out_extra_s: float
    candies_per_box: int
    zones: dict[str, Zone]  # "candy" and "card"
    feed_cycles: int = 1  # v2.feed_cycles: how often a small belt runs for feed_timeout_s before the run pauses


@dataclass
class V2Context:
    cell: Any  # v2_devices.V2Cell (or a test stand-in)
    vision: Any  # VisionSession: read() and detect(frame)
    limits: V2Limits
    log: Any  # RunLog
    checkpoint: Callable[[], None]
    sleep: Callable[[float], None]
    clock: Callable[[], float]
    # Only when an arm does a step of its own (v2_pick_steps.py, built by v2_arms.py):
    m1: Any = None  # v2_m1.M1Arm
    m1_spec: Any = None  # v2_pick_steps.ArmSpec: its taught heights, park place and limits
    nova: Any = None  # v2_nova.NovaArm
    nova_spec: Any = None
    locate: Any = None  # (robot, frame, objects) -> each object's x, y, z in that robot's mm, or None
    eye: Any = None  # (robot) -> the camera's own place in that robot's mm, or None (vision_v2.camera_place; v2_level.py)
    session: Any = None  # the run's session: a failed move asks it for the robots' alarm text
    candy_gap_mm: tuple[float, float] = (0.0, 0.0)  # from the first candy's place in the box to the second one's
    hover_wait_s: float = 0.0
    direction: Any = None  # (frame, found) -> where the item's long side points in the picture, deg; None: nothing is turned
    candy_manner: str = "as_it_lies"  # v2.candy_long_side: across or along the box's long side (v2_turn.py)
    turn_sign: int = 1  # v2.nova_turn_sign
    m1_turn_sign: int = 0  # v2.m1_turn_sign: the M1 Pro turns the lid to the box (0: it does not)
    m1_lid_mm: tuple[float, float] = (0.0, 0.0)  # v2.m1_lid_dx_mm, dy: added to the place the lid is set on the box
    box_colour: Any = None  # (frame, found) -> green, blue, pink, red or unknown (adapters/box_colour.py)
    m1_floor_z_mm: Any = None  # v2.m1_floor_z_mm: just under the long conveyor's belt for the M1 Pro (v2_clear.py)
    lid_heights: Any = None  # colour -> (lid height, closed box height) taught for that box, mm; None where not taught
    depth_things: Any = None  # (frame, objects) -> boxes on the long conveyor the camera did not name (vision_v2.depth_things)
    box_top: Any = None  # (robot, frame, found) -> z of that thing's highest part in the robot's mm, or None (vision_v2.highest)
    box_rims: Any = None  # colour -> robot -> the rim's z taught with Choton's script (adapters/box_types.py); {} when none is
    nova_tool_mm: tuple[float, float] = (0.0, 0.0)  # v2.nova_tool_dx_mm, dy: added to every place the camera gives the Nova 2
    carried: Any = None  # what an arm holds in the air (v2_pick_steps._carry sets it; v2_settle.py puts it back)
    pick_check: bool = False  # v2.pick_check: after a carry the camera must show that the item left its place
    seen: Any = None  # (frame, objects, time) of the last picture an arm step looked at: kept when the run pauses (pause_picture.py)
    mark_drive: Any = None  # v2_mark_run.MarkDrive: the calibration drive's places, and where its readings go
    hand: Any = None  # v2_hand.HandRun: the arm the operator moves by presses (Home, jog), and what was asked


def in_zone(found: dict[str, Any], kind: str, zone: Zone) -> bool:
    """A whole object of this kind whose centre lies in the area of the picture."""
    u, v = found.get("u"), found.get("v")
    return (found.get("type") == kind and not found.get("edge") and u is not None and v is not None
            and zone[0] <= u <= zone[2] and zone[1] <= v <= zone[3])


def _wait_for_sensor(ctx: V2Context, sensor: str, wanted: bool, timeout_s: float) -> bool:
    start_s = ctx.clock()
    while ctx.cell.sees_box(sensor) != wanted:
        ctx.checkpoint()
        if ctx.clock() - start_s > timeout_s:
            return False
        ctx.sleep(SENSOR_POLL_S)
    return True


def _box_to(ctx: V2Context, sensor: str, where: str, reason: str) -> None:
    if ctx.cell.sees_box(sensor):
        ctx.log.event(f"a box is already at the {where}: the long conveyor stays off")
        return
    ctx.cell.run("long")
    try:
        arrived = _wait_for_sensor(ctx, sensor, True, ctx.limits.box_travel_timeout_s)
    finally:
        ctx.cell.stop("long")
    if not arrived:
        raise StepPause(reason, f"its box sensor saw nothing within {ctx.limits.box_travel_timeout_s:g} s of the long conveyor running. "
                                "No box stands before that sensor, or the long conveyor does not run: check that it moves when it is "
                                "switched on (its power supply and driver), put the box on it, then Resume")
    ctx.log.event(f"the box is at the {where}: its box sensor sees it")
    ctx.sleep(ctx.limits.settle_s)


END_PART = 0.25  # the last quarter of a pick area counts as the end of its belt (our choice, 8 Dec 2026)


def at_end(found: dict[str, Any], kind: str, zone: Zone) -> bool:
    """A whole item in the last part of its area. Beyond the area's lower edge the belt ends (team camera picture of
    8 Dec 2026: both small belts run down the picture to the long conveyor)."""
    return in_zone(found, kind, zone) and found["v"] >= zone[3] - END_PART * (zone[3] - zone[1])


BELTS = {"belt_a": "Belt A (candy)", "belt_b": "Belt B (cards)"}


def _feed(ctx: V2Context, belt: str, kind: str, needed: int, reason: str, before: str = "", to_end: bool = False) -> None:
    """Run the belt until `needed` whole items of this kind are in their area, or one has come to the end of the belt,
    for feed_frames pictures in a row. 8 Dec 2026 (run 20261208_161640): with only the first rule, candies lying further
    apart than the area is long kept the belt running for 33 s. The belt stops at once, and once it has stopped for an
    item it starts again only after feed_frames pictures in a row without it: one such picture must not carry the
    item off the end. A belt that brings nothing within feed_timeout_s stops and runs again, feed_cycles times in all
    (10 Dec 2026: \"belt will run for two cycle then it will stopped and system will show error message\"); then the run
    pauses and says what to check. before: words put in front of that (what the box already holds). to_end: the item
    must come to the end of its area (cards, 14 Dec 2026: Belt B stopped a card as it came into the top of its area,
    at the M1 Pro's (-129, 247) and (-172, 246) mm, where its J1 is at its limit; run 20261214_161810 paused there)."""
    zone, running, started_s, streak, misses, held, cycle = ctx.limits.zones[kind], False, None, 0, 0, False, 1
    name, cycles = BELTS.get(belt, belt), max(1, int(ctx.limits.feed_cycles))
    began_s, longest_s = ctx.clock(), (max(1, int(ctx.limits.feed_cycles)) + 1) * ctx.limits.feed_timeout_s
    try:
        while streak < ctx.limits.feed_frames:
            ctx.checkpoint()
            if ctx.clock() - began_s > longest_s:  # seen in some pictures and not in others: never look for ever with the belt standing
                raise StepPause(reason, f"{before}the camera sees the {kind} at the end of {name} in some pictures and not in others "
                                        f"({longest_s:g} s): lay it whole inside its area, then Resume")
            frame = ctx.vision.read()
            objects = ctx.vision.detect(frame)
            ready = [found for found in objects if in_zone(found, kind, zone)]
            if (len(ready) >= needed and not to_end) or any(at_end(found, kind, zone) for found in ready):
                if running:
                    ctx.cell.stop(belt)
                    running = False
                streak, misses, held = streak + 1, 0, True
                continue
            streak, misses = 0, misses + 1
            if not running and (not held or misses >= ctx.limits.feed_frames):
                ctx.cell.run(belt)
                running, started_s = True, started_s if started_s is not None else ctx.clock()
            if started_s is not None and ctx.clock() - started_s > ctx.limits.feed_timeout_s:
                if running:
                    ctx.cell.stop(belt)
                    running = False
                if cycle >= cycles:
                    raise StepPause(reason, f"{before}{len(ready)} of {needed} in the area after {ctx.limits.feed_timeout_s:g} s: {name} ran "
                                            f"{cycles} time(s) and brought no {kind} to its pick end. No {kind} lies on the belt, or the belt "
                                            f"does not run: check that it moves when it is switched on (its power supply and driver), lay "
                                            f"the {kind} on it, then Resume")
                ctx.log.event(f"{name} ran {ctx.limits.feed_timeout_s:g} s and brought no {kind} to its pick end: it runs once more "
                              f"({cycle + 1} of {cycles})")
                cycle, started_s, held, misses = cycle + 1, None, False, 0
    finally:
        if running:
            ctx.cell.stop(belt)
    words = (f"{needed} {kind}" + (", at the end of its belt," if to_end else "")) if len(ready) >= needed else f"{len(ready)} of {needed} {kind}, at the end of the belt, so it stops;"
    ctx.log.event(f"{words} in the pick area, seen in {ctx.limits.feed_frames} pictures in a row", detections=objects)
    ctx.sleep(ctx.limits.settle_s)


def box_to_nova(ctx: V2Context, box: Any) -> None:
    _box_to(ctx, "nova", "Nova 2", BOX_NOT_AT_NOVA)


def feed_candy(ctx: V2Context, box: Any) -> None:
    _feed(ctx, "belt_a", "candy", ctx.limits.candies_per_box, CANDY_MISSING)


def place_candy(ctx: V2Context, box: Any) -> None:
    raise HandStep(f"put the {ctx.limits.candies_per_box} candies into the box (the Nova 2 does not move in this run), then Resume")


def box_to_m1(ctx: V2Context, box: Any) -> None:
    _box_to(ctx, "m1", "M1 Pro", BOX_NOT_AT_M1)


def feed_card(ctx: V2Context, box: Any) -> None:
    _feed(ctx, "belt_b", "card", 1, CARD_MISSING, to_end=True)


def place_card(ctx: V2Context, box: Any) -> None:
    raise HandStep("put the card into the box (the M1 Pro does not move in this run), then Resume")


def close_lid(ctx: V2Context, box: Any) -> None:
    box.lid = "by hand"
    raise HandStep("put the lid on the box (the M1 Pro does not move in this run), then Resume")


def box_out(ctx: V2Context, box: Any) -> None:
    if getattr(box, "skipped", False) and not ctx.cell.sees_box("m1"):  # skipped further back: it must come past this sensor first
        _box_to(ctx, "m1", "M1 Pro", BOX_NOT_AT_M1)
    ctx.cell.run("long")
    try:
        left = _wait_for_sensor(ctx, "m1", False, ctx.limits.box_travel_timeout_s)
        if left:
            ctx.sleep(ctx.limits.box_out_extra_s)
    finally:
        ctx.cell.stop("long")
    if not left:
        raise StepPause(BOX_DID_NOT_LEAVE, f"the sensor at the M1 Pro still sees it after {ctx.limits.box_travel_timeout_s:g} s")
    ctx.log.event("the box has left the M1 Pro stop")


STEPS: dict[V2State, Callable[[V2Context, Any], None]] = {
    V2State.BOX_TO_NOVA: box_to_nova, V2State.FEED_CANDY: feed_candy, V2State.PLACE_CANDY: place_candy,
    V2State.BOX_TO_M1: box_to_m1, V2State.FEED_CARD: feed_card, V2State.PLACE_CARD: place_card,
    V2State.CLOSE_LID: close_lid, V2State.BOX_OUT: box_out,
}
