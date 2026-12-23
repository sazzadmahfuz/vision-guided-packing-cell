"""The arms' steps of the V2 box cycle: the Nova 2 puts the two candies into the box, the M1 Pro the card and the lid.
Also the Nova 2's hover test. The M1 Pro's hover test is v2_arm_steps.py.

Every place comes from the camera through that robot's 3D calibration, taken while the arm stands at its park
place (outside the camera's view of its belt and the box). Heights are taught settings (v2.heights_from = taught),
or come from the D435's depth (camera, chosen at the cell on 8 Dec 2026): the pick height is the measured top of the
item less v2.pick_press_mm, the place height the measured top of what is in the box plus v2.place_clear_mm, both
kept between a floor (just under the lowest cross the cup touched in the calibration) and the travel height. The
lid's place height is always taught: the camera's top of an open box can be its bottom, not its rim. Before the first move of a step the whole way is checked (the M1 Pro's reach ring and
J1 range, the Nova 2's workspace box); if something does not fit, the step pauses and nothing has moved.

One pick and place: above the item, down, suction on, up, above the box, down, let go, up; then back to the park
place. Pause and Abort take effect before a pick starts or after the item is let go, never while it is carried.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable

from ..adapters.box_middle import with_length
from .pause_picture import keep_step
from .run_context import robot_call
from .states import LID_NOT_FOUND, MOVE_REFUSED, StepFault, StepPause
from .v2_states import BOX_NOT_SEEN, CANDY_MISSING, CARD_MISSING, V2State
from .v2_moves import _go, _over, _park, _park_first, park_arms, way, way_to_park  # noqa: F401 (park_arms is used by v2_arms.py)
from .v2_clear import box_top, lid_heights, m1_over_box, nova_over_box, nova_place_z
from .v2_find import box_place as _box_place, nearest as _nearest, not_seen, still_there
from .v2_flat import flat_place, lid_and_turn as _lid_and_turn
from .v2_steps import _feed, in_zone
from .v2_turn import box_direction, candy_turn, gap_along, lid_turn, middle, with_tool
from .vision_v2 import one_frame_per_box

VACUUM_ON_S, VACUUM_OFF_S = 0.6, 0.3  # notebooks/week-06/Choton/code/config/settings.json robot.vacuum_on_s, vacuum_off_s
Point = list[float]


@dataclass(frozen=True)
class ArmSpec:
    name: str  # "M1 Pro" or "Nova 2"
    robot: str  # "m1pro" or "nova2": whose 3D calibration gives the places
    travel_z_mm: float
    park_xy: tuple[float, float]
    heights: dict[str, float]  # the taught heights of this arm's picks and places, by name
    way: Callable[[Any, Any, str], str]  # '' or why the straight move start -> end must not be made
    in_reach: Callable[[Any], bool]  # may the arm go to this x, y at all


def _see(ctx: Any, spec: ArmSpec, box: Any = None) -> tuple[Any, list[dict[str, Any]], list[Any]]:
    ctx.vision.read()  # a picture taken before now may still show the arm
    frame = ctx.vision.read()
    objects = one_frame_per_box(ctx.vision.detect(frame))  # one box, one frame (blue box, 16 Dec 2026)
    unnamed = ctx.depth_things(frame, objects) if ctx.depth_things is not None else []
    if unnamed:  # 10 Dec 2026: a filled box got no label at all; it still stands 30 mm above the belt
        ctx.log.event(f"the depth picture shows {len(unnamed)} thing(s) on the long conveyor: taken as box(es), whatever the camera calls them")
        objects = [*objects, *unnamed]
    with_length(objects, box.box_at.get("long mm") if box is not None else None)  # measured where it stood whole in the picture
    ctx.seen = (frame, objects, ctx.clock())
    return frame, objects, ctx.locate(spec.robot, frame, objects)


def _look(ctx: Any, spec: ArmSpec) -> tuple[list[dict[str, Any]], list[Any]]:
    return _see(ctx, spec)[1:]


def _pairs_in_area(ctx: Any, spec: ArmSpec, objects: list[dict[str, Any]], points: list[Any], kind: str) -> list[tuple[dict[str, Any], Point]]:
    """The whole items of this kind in their area that the arm can reach, the one nearest the end of its belt first
    (the lower edge of the area in the picture). 8 Dec 2026, run 20261208_163441: the Nova 2 took the second in line first."""
    zone = ctx.limits.zones.get(kind)
    found = [(one, point) for one, point in zip(objects, points)
             if zone is not None and point is not None and in_zone(one, kind, zone) and spec.in_reach(point)]
    return sorted(found, key=lambda pair: -pair[0]["v"])


def _in_area(ctx: Any, spec: ArmSpec, objects: list[dict[str, Any]], points: list[Any], kind: str) -> list[Point]:
    return [point for _one, point in _pairs_in_area(ctx, spec, objects, points, kind)]


def _start(ctx: Any, arm: Any, spec: ArmSpec, stops: list[tuple[str, Any]]) -> None:
    """Check the whole way before the first move (pause if it does not fit), then hold the tool's direction."""
    pose = arm.pose()
    if not pose or len(pose) < 4:
        raise StepFault(f"the {spec.name} does not report where it stands")
    start = pose
    for name, end in stops:
        way(spec, start, end, name)  # straight, or round the robot's own axis: a pause when neither fits
        start = end
    way_to_park(spec, start)
    arm.hold_from(pose)
    if pose[2] < spec.travel_z_mm - 5.0:  # left lower than it travels: straight up first, at the place it stands
        _go(ctx, arm, spec, pose[0], pose[1], spec.travel_z_mm, "lifts straight up to its travel height")


def _heights(spec: ArmSpec, kind: str, item: Any, centre: Any) -> tuple[float, float]:
    """(pick height, place height) for one carry: taught, or from the measured tops inside the taught limits."""
    if "floor" not in spec.heights:
        return spec.heights[f"{kind}_pick"], spec.heights[f"{kind}_place"]
    low, high = spec.heights["floor"], spec.travel_z_mm - 10.0
    pick = min(max(item[2] - spec.heights["press"], low), high)
    place = spec.heights[f"{kind}_place"] if f"{kind}_place" in spec.heights else min(max(centre[2] + spec.heights["clear"], low), high)
    return pick, place


def _carry(ctx: Any, arm: Any, spec: ArmSpec, what: str, pick: Any, pick_z: float, place: Any, place_z: float, via: Any = None,
           turn: float = 0.0, placed: Any = None) -> None:
    """via: a place to pass over first, at the travel height. The M1 Pro goes over the box on its way to Belt B: the
    straight line from its park side to the card passes too near its own axis (8 Dec 2026: 162 mm, limit 175)."""
    ctx.checkpoint()  # the last point at which Pause or Abort is taken before the item is in the air
    top = spec.travel_z_mm
    if via is not None:
        _over(ctx, arm, spec, via, "above the box, on its way")
    _over(ctx, arm, spec, pick, f"above the {what}")
    _go(ctx, arm, spec, pick[0], pick[1], pick_z, f"down to the {what}")
    robot_call(ctx, arm.grip)
    ctx.carried = {"arm": arm, "spec": spec, "what": what, "pick": pick, "pick_z": pick_z}  # from here an interruption puts it back (v2_settle.py)
    ctx.sleep(VACUUM_ON_S)
    _go(ctx, arm, spec, pick[0], pick[1], top, f"lifts the {what}")
    ctx.sleep(0.0)  # an Abort asked for by now puts the item back where it was (v2_settle.py); a Pause waits for the place
    _over(ctx, arm, spec, place, "above the box" + (f", tool turned {turn:+.0f} deg" if turn else ""), turn)
    _go(ctx, arm, spec, place[0], place[1], place_z, f"lowers the {what}", turn)
    robot_call(ctx, arm.release)
    ctx.carried = None
    if placed is not None:
        placed()  # counted when it is let go: a move that fails after this must not make a retry place it twice
    ctx.sleep(VACUUM_OFF_S)
    _go(ctx, arm, spec, place[0], place[1], top, "up, clear of the box", turn)


NOT_LIFTED = "it still lies where it was. Check the suction cup and its hose, then Resume: the step is done again"


def nova_place_candy(ctx: Any, box: Any) -> None:
    """The candies go into the box one after another, each turned to lie right in it (v2_turn.py). Every candy gets a
    fresh picture right before its pick (the one before may have moved it: they lie against each other) and is taken
    at the middle of its own outline. When none lies in the area and the box still needs one, Belt A brings the next
    (8 Dec 2026: candies lying far apart never were in the area together). After each carry the next picture must show
    that the candy left its place (v2.pick_check), or it is not counted and the run pauses. A retry goes on where it
    stopped."""
    arm, spec, needed, last, fed, away, missed = ctx.nova, ctx.nova_spec, ctx.limits.candies_per_box, None, False, False, 0
    while (done := sum(1 for item in box.placed if item.get("type") == "candy")) < needed or last is not None:
        if not away:  # after a candy the arm stays above the box: Belt A is clear in the camera's picture from there (10 Dec 2026)
            _park_first(ctx, arm, spec)
        frame, objects, points = _see(ctx, spec, box)
        if last is not None and still_there(objects, points, "candy", last):
            box.placed.remove(next(item for item in reversed(box.placed) if item.get("type") == "candy"))
            last, missed = None, missed + 1
            if missed >= 2:
                raise StepPause(CANDY_MISSING, f"the Nova 2 did not lift the candy in two tries: {NOT_LIFTED}")
            ctx.log.event("the Nova 2 did not lift the candy: it still lies where it was. One more try from where the arm stands, with a new picture")
            continue  # no pause and no way to the park place for one missed pick (14 Dec 2026: "the arm goes to rest place ... reduce that")
        last, missed = None, 0 if last is not None else missed
        if done >= needed:
            break
        seen, centre = _pairs_in_area(ctx, spec, objects, points, "candy")[:1], _box_place(ctx, spec, objects, points, box, fresh=not away)
        if not seen and ctx.cell is not None and done and not fed:
            ctx.log.event(f"{done} of {needed} candies in the box: Belt A brings the next")
            _feed(ctx, "belt_a", "candy", needed - done, CANDY_MISSING, before=f"{done} of {needed} candies are in the box; ")
            fed = True
            continue
        if not seen and fed:  # the belt says a candy is at its end, but no place comes for it: never feed and look for ever
            raise StepPause(CANDY_MISSING, f"{done} of {needed} candies are in the box; a candy lies at the end of Belt A, but the camera gives "
                                           "no place for it inside the Nova 2's reach (no depth there, or outside its limits): move it, then Resume")
        if not seen:
            raise StepPause(CANDY_MISSING, f"0 of {needed - done} whole candies with a place inside the candy area and the Nova 2's reach")
        if centre is None:
            raise StepPause(BOX_NOT_SEEN, not_seen(ctx, spec, objects))
        where = seen[0][1]  # the camera's place of this candy: the next picture is compared with it
        seen = [(found, with_tool(middle(ctx, spec, frame, found, candy), ctx.nova_tool_mm)) for found, candy in seen]
        nova_over_box(spec, centre, box_top(ctx, spec, frame, objects, points, box, centre, not away))  # too tall for the travel height: pause before anything moves over it
        box_deg = box_direction(ctx, spec, frame, objects, points, box)
        gap = gap_along(ctx.candy_gap_mm, box_deg)
        places = [[centre[0] + gap[0] * (index - (needed - 1) / 2), centre[1] + gap[1] * (index - (needed - 1) / 2)]
                  for index in range(done, done + len(seen))]
        turns = [candy_turn(ctx, spec, frame, found, box_deg) for found, _candy in seen]
        places = [with_tool(place, ctx.nova_tool_mm, turn) for place, turn in zip(places, turns)]  # the cup's offset turns with the tool
        _start(ctx, arm, spec, [stop for (_found, candy), place in zip(seen, places) for stop in (("a candy", candy), ("the box", place))])
        for (_found, candy), place, turn in zip(seen, places, turns):
            pick_z, place_z = _heights(spec, "candy", candy, centre)
            place_z = nova_place_z(place_z, centre)
            _carry(ctx, arm, spec, "candy", candy, pick_z, place, place_z, turn=turn, placed=lambda: box.placed.append({"type": "candy"}))
        last, fed, away = (where if ctx.pick_check else None), False, True
    _park(ctx, arm, spec)


def m1_place_card(ctx: Any, box: Any) -> None:
    """The card into the box. When the lid is this arm's too, it is found in the same picture, and the arm stays above
    the box afterwards: it goes on to the lid without its park place in between (asked for on 10 Dec 2026)."""
    arm, spec = ctx.m1, ctx.m1_spec
    _park_first(ctx, arm, spec)
    frame, objects, points = _see(ctx, spec, box)
    keep_step(ctx, "M1_PLACE_CARD")  # box, lid and card as this step sees them, with the depth: what a later look needs
    cards, centre = _pairs_in_area(ctx, spec, objects, points, "card"), _box_place(ctx, spec, objects, points, box)
    if not cards:
        raise StepPause(CARD_MISSING, "no whole card with a place inside the card area and the M1 Pro's reach")
    if centre is None:
        raise StepPause(BOX_NOT_SEEN, not_seen(ctx, spec, objects))
    (found, card), _kept = cards[0], box.box_at.pop("m1pro lid", None)
    lid, turn, colour = _lid_and_turn(ctx, spec, frame, objects, points, box, centre) if "lid_pick" in spec.heights else (None, 0.0, "unknown")
    m1_over_box(ctx, spec, colour, False, ctx.m1_floor_z_mm, box_top(ctx, spec, frame, objects, points, box, centre))  # also with no lid in the picture
    centre = box.box_at.get(spec.robot, centre)  # by the box's opening where it has one (v2_find.by_opening)
    if lid is not None:
        box.box_at["m1pro lid"] = (lid, turn, colour)
    pick_z, place_z = _heights(spec, "card", card, centre)
    seen_at, (card, own_deg, _size) = card, flat_place(ctx, spec, frame, found, card, spec.heights.get("card_pick"), "card")  # its own middle (v2_flat.py)
    turned = lid_turn(ctx, spec, frame, found, box_direction(ctx, spec, frame, objects, points, box, bool(ctx.m1_turn_sign)), "card", own_deg)
    _start(ctx, arm, spec, [("the box", centre), ("the card", card), ("the box", centre)])
    _carry(ctx, arm, spec, "card", card, pick_z, centre, place_z, via=centre, turn=turned, placed=lambda: box.placed.append({"type": "card"}))
    if ctx.pick_check and still_there(*_look(ctx, spec), "card", seen_at):  # the arm stands above the box: Belt B is clear in the picture
        box.placed.pop()
        raise StepPause(CARD_MISSING, f"the M1 Pro did not lift the card: {NOT_LIFTED}")
    if "m1pro lid" not in box.box_at:
        _park(ctx, arm, spec)


def m1_close_lid(ctx: Any, box: Any) -> None:
    """The lid onto the box, turned to lie as the box lies (v2_turn.lid_turn). Straight from above the box when the card
    step found the lid; else from the park place with a picture of its own (also after a pause, which parks the arm)."""
    arm, spec = ctx.m1, ctx.m1_spec
    kept, pose, centre = box.box_at.pop("m1pro lid", None), arm.pose(), box.box_at.get(spec.robot)
    if kept is not None and centre is not None and pose and math.hypot(pose[0] - centre[0], pose[1] - centre[1]) <= 10.0:
        lid, turn, colour = kept
    else:
        _park_first(ctx, arm, spec)
        frame, objects, points = _see(ctx, spec, box)
        centre = _box_place(ctx, spec, objects, points, box)
        lid, turn, colour = _lid_and_turn(ctx, spec, frame, objects, points, box, centre)
        if lid is None:
            raise StepPause(LID_NOT_FOUND, "the camera gives no lid with a place inside the M1 Pro's reach: lay it nearer the M1 Pro")
        if centre is None:
            raise StepPause(BOX_NOT_SEEN, not_seen(ctx, spec, objects))
        box_top(ctx, spec, frame, objects, points, box, centre)
        centre = box.box_at.get(spec.robot, centre)
    top = box.box_at.get("m1pro top")  # the open box's rim, measured in this step's picture or in the card's
    m1_over_box(ctx, spec, colour, True, ctx.m1_floor_z_mm, top)  # too tall for the travel height: pause before the first move
    onto = [centre[0] + ctx.m1_lid_mm[0], centre[1] + ctx.m1_lid_mm[1], *centre[2:]]  # the box's middle as measured, plus the taught correction
    _start(ctx, arm, spec, [("the box", centre), ("the lid", lid), ("the box", onto)])
    pick_z, place_z = lid_heights(ctx, colour, *_heights(spec, "lid", lid, centre), top)
    _carry(ctx, arm, spec, "lid", lid, pick_z, onto, place_z, via=centre, turn=turn, placed=lambda: setattr(box, "lid", "closed by the M1 Pro"))
    _park(ctx, arm, spec)
    seen = _look(ctx, spec)
    keep_step(ctx, "M1_CLOSE_LID")  # the closed box before it leaves: how the lid sits
    if ctx.pick_check and still_there(*seen, "lid", lid):
        box.lid = "not done"
        raise StepPause(LID_NOT_FOUND, f"the M1 Pro did not lift the lid: {NOT_LIFTED}")


def nova_hover(ctx: Any, box: Any) -> None:
    """The Nova 2's hover test: above a candy, above the box and back to where it began, at its travel height."""
    arm, spec = ctx.nova, ctx.nova_spec
    _park_first(ctx, arm, spec)
    objects, points = _look(ctx, spec)
    candies, centre = _in_area(ctx, spec, objects, points, "candy"), _nearest(spec, objects, points, "box")
    if not candies:
        raise StepPause(CANDY_MISSING, "no whole candy with a place inside the candy area and the Nova 2's reach")
    if centre is None:
        raise StepPause(BOX_NOT_SEEN, "the camera gives no box with a place inside the Nova 2's reach")
    pose = arm.pose()
    if not pose or len(pose) < 6:
        raise StepFault("the Nova 2 does not report where it stands")
    stops = [("above the candy", candies[0]), ("above the box", centre), ("back where it began", pose)]
    start = pose
    for name, end in stops:
        problem = spec.way(start, [end[0], end[1], spec.travel_z_mm], name)
        if problem:
            raise StepPause(MOVE_REFUSED, f"Nova 2: {problem}")
        start = end
    arm.hold_from(pose)
    ctx.log.event(f"hover plan: candy at ({candies[0][0]:.0f}, {candies[0][1]:.0f}), box at ({centre[0]:.0f}, {centre[1]:.0f}) in the Nova 2's mm, "
                  f"height {spec.travel_z_mm:g} mm; the arm starts at ({pose[0]:.0f}, {pose[1]:.0f}, {pose[2]:.0f})", detections=objects)
    for name, end in stops:
        ctx.checkpoint()
        _go(ctx, arm, spec, end[0], end[1], spec.travel_z_mm, name)
        ctx.sleep(ctx.hover_wait_s if name.startswith("above") else 0.0)


def nova_park(ctx: Any, box: Any) -> None:
    """The Nova 2 to its taught park place by its joint angles (from the far side of its base no straight line is safe)."""
    robot_call(ctx, ctx.nova.to_park_joints)
    ctx.log.event("Nova 2 at its taught park place (by its joint angles)")


ARM_ACTIONS: dict[str, dict[V2State, Callable[[Any, Any], None]]] = {
    "candy": {V2State.PLACE_CANDY: nova_place_candy},
    "card": {V2State.PLACE_CARD: m1_place_card},
    "lid": {V2State.CLOSE_LID: m1_close_lid},
}
NOVA_HOVER_STEPS = (V2State.NOVA_HOVER,)
NOVA_PARK_ACTIONS = {V2State.NOVA_PARK: nova_park}
NOVA_HOVER_ACTIONS = {V2State.NOVA_HOVER: nova_hover}
