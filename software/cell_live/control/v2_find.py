"""Where the box and the lid stand for an arm of the V2 cell.

The camera's label is not trusted for the box. A filled box is labelled by what lies in it (8 Dec 2026, run
20261208_160939: 'candy 0.82' and no box), and the lid lying behind a filled box has been labelled 'box' (run
20261208_164444: 'box 0.89'; the M1 Pro laid the card on the lid). What holds is the team's rule for the long
conveyor: the box leads and the lid rides behind it. So the box is the leading thing (box, candy or card) on the
long conveyor that the arm can reach. Forward, things travel from right to left in the picture (measured on
3 Dec 2026), so leading means the smallest u.

Four boxes since 10 Dec 2026. The model of that day (train_2026-12-10_14-58-56) had 19 pictures of the green box and
4 or 5 of each new one: at the cell it called the red box and its lid 'candy' and the pink box 'card'. A thing on the
long conveyor whose frame is box-sized is therefore a box or a lid whatever it is called: no candy and no card is
that wide and that tall, and nothing else rides there.
"""

from __future__ import annotations

import math
from typing import Any

from ..adapters import box_middle
from .v2_level import away_from, camera_eye, level_points, rectangle

IN_BOX_MM = 90.0  # ASSUMED from the picture of 8 Dec 2026 (box about 105 by 140 mm): things this near each other are one box and what lies in it
BIG_PX = 100.0  # camera pictures of 10 Dec 2026: a candy's frame is 75 to 90 px on its short side, the smallest lid (green) about 128, the red box 225
SAME_PLACE_MM = 15.0  # a thing of the same kind this near the pick place after the carry is the same thing: it was not lifted
RIM_BELOW_CLOSED_MM = 1.5  # the lid's top lies this far above the rim it sits on: green box, closed 119.5 mm as taught, its rim about 118 mm by touch (10 Dec 2026)
# Box colours whose inside differs from the rim, so that the opening shows in the colour picture: the green box is white inside.
# Blue, pink and red are one colour inside and out (snapshot testing/depth_snapshots/20261210_181941).
OPENING_COLOURS = ("green",)
# The lid's face is this much longer and wider than the inside of its box. Read on step picture 20261214_182926, on the level of
# the rim: the green lid's face 144 by 105 mm (three pictures); along the box the near rim's inner edge at x = 169.5 mm and the far
# rim's outer edge at 306.0, so an inside of about 135 mm with walls of 1.5 mm. ASSUMED the same across the box.
INSIDE_LID_MM = 9.5
FAR_MAX_MM = 16.0  # more of the opening than this cannot be hidden: the lid and the box do not belong together, or one was read wrong
OPENING_MAX_MM = 40.0  # an opening whose middle lies further than this from the place by the frame's sides is another thing (seen on 14 Dec 2026: up to 20 mm)
ON_LONG = ("box", "candy", "card")


def big(one: dict[str, Any]) -> bool:
    """Box-sized in the picture: a box or a lid, whatever the camera calls it."""
    frame = one.get("box")
    return frame is not None and min(frame[2] - frame[0], frame[3] - frame[1]) >= BIG_PX


def _area(one: dict[str, Any]) -> float:
    frame = one.get("box") or (0.0, 0.0, 0.0, 0.0)
    return (frame[2] - frame[0]) * (frame[3] - frame[1])


def nearest(spec: Any, objects: list[dict[str, Any]], points: list[Any], kind: str) -> Any:
    """The object of this kind nearest the robot that it can reach, as x, y, z; None if there is none."""
    found = [point for one, point in zip(objects, points) if one.get("type") == kind and point is not None and spec.in_reach(point)]
    return min(found, key=lambda point: math.hypot(point[0], point[1]), default=None)


def _ends(ctx: Any) -> float | None:
    """The picture row below which the small belts end: what lies lower is on the long conveyor."""
    return max((zone[3] for zone in ctx.limits.zones.values() if zone is not None), default=None)


def on_long(ctx: Any, spec: Any, objects: list[dict[str, Any]], points: list[Any], kinds: tuple[str, ...]) -> list[tuple[dict[str, Any], Any]]:
    """Whole things of these kinds beyond the ends of the small belts (on the long conveyor) that the arm can reach,
    the leading one first."""
    ends = _ends(ctx)
    rows = [(one, point) for one, point in zip(objects, points)
            if ends is not None and one.get("type") in kinds and not one.get("edge") and (one.get("v") or 0.0) > ends
            and point is not None and spec.in_reach(point)]
    return sorted(rows, key=lambda pair: pair[0].get("u") or 0.0)


def _own(same: list[tuple[dict[str, Any], Any]]) -> list[tuple[dict[str, Any], Any]]:
    """The box itself among the things at one place: what the depth picture found (the same measure every time), else
    what the camera calls a box, else the largest box-sized frame. [] when only its contents are seen."""
    cut = [pair for pair in same if pair[0].get("type") == "box" and not pair[0].get("from_depth") and pair[0].get("cut") and not pair[0].get("edge")]
    if cut:  # at the picture's border the depth frame ends where the lid's frame was cut out of it, not at the box's wall (14 Dec 2026)
        return cut
    return ([pair for pair in same if pair[0].get("from_depth")] or [pair for pair in same if pair[0].get("type") == "box"]
            or sorted((pair for pair in same if big(pair[0])), key=lambda pair: -_area(pair[0]))[:1])


def box_place(ctx: Any, spec: Any, objects: list[dict[str, Any]], points: list[Any], box: Any, fresh: bool = True) -> Any:
    """Where the box stands for this robot: the leading thing on the long conveyor, by its own frame when the camera
    shows it, else by what lies in it; kept for the box's next step at this stop (it does not move there), and the
    kept place is used when nothing is seen, or when only the contents are seen at the same place."""
    rows, remembered = on_long(ctx, spec, objects, points, ON_LONG), box.box_at.get(spec.robot)
    if not fresh and remembered is not None:  # the picture was taken with the arm above the box: the arm hides it
        return remembered
    centre = remembered
    if rows:
        lead = rows[0][1]
        same = [(one, point) for one, point in rows if math.dist(point[:2], lead[:2]) <= IN_BOX_MM]
        own = _own(same)
        if own and own[0][0].get("long_mm"):  # whole in the picture: its length is kept for a stop where the border cuts it
            box.box_at["long mm"] = float(own[0][0]["long_mm"])
        elif own and own[0][0].get("cut"):
            ctx.log.event(box_middle.cut_words(own[0][0]))
        chosen = [point for _one, point in own or same]
        seen = [sum(point[axis] for point in chosen) / len(chosen) for axis in range(3)]
        if own or remembered is None or math.dist(seen[:2], remembered[:2]) > IN_BOX_MM:
            centre = seen
            called = own[0][0].get("type") if own else None
            if not own:
                ctx.log.event(f"no box in the picture: its place ({centre[0]:.0f}, {centre[1]:.0f}) mm is taken from {len(chosen)} item(s) seen in it "
                              "(the camera labels a filled box by what lies in it)")
            elif called != "box" and not own[0][0].get("from_depth"):
                ctx.log.event(f"the camera calls the box '{called}': its frame is box-sized, so its middle ({centre[0]:.0f}, {centre[1]:.0f}) mm is the box's place")
    if centre is not None:
        box.box_at[spec.robot] = centre
    return centre


def rim_height(ctx: Any, colour: str) -> float | None:
    """The rim of the open box in the M1 Pro's mm: just under the closed box height taught for its colour. The depth
    camera is not asked: it read the same rim at 107 to 118 mm on the pictures of 10 and 14 Dec 2026, and each mm
    moves the place 0.5 to 0.9 mm."""
    closed = (getattr(ctx, "lid_heights", None) or {}).get(colour, (None, None))[1]
    return float(closed) - RIM_BELOW_CLOSED_MM if closed is not None else None


def _far_sides(ctx: Any, spec: Any, flat: Any, place: list[float], cover: Any) -> tuple[list[float], str]:
    """The opening's middle with its two far sides set right, and the words for the run log. The inside of the green
    box is white, but the top of each wall's inner face is green: on the two walls beyond the opening (seen from the
    camera) that strip counts as rim, and the white part ends short of the real opening there (step picture
    20261214_182926: 10 mm across the box, 3 mm along it; run 182854 set card and lid 5 mm toward the lid for it). The
    two near sides are exact, and the opening's real size follows from the lid's face, which is measured whole."""
    (middle, deg, (long_mm, short_mm)), eye, moved, hidden = flat, camera_eye(ctx, spec.robot), list(place), []
    if cover is None or eye is None:
        return place, f"; it measures {long_mm:.0f} by {short_mm:.0f} mm"
    for seen_mm, lid_mm, along_deg in ((long_mm, cover[0], deg), (short_mm, cover[1], deg + 90.0)):
        hidden.append(lid_mm - INSIDE_LID_MM - seen_mm)
        if 0.0 < hidden[-1] <= FAR_MAX_MM:
            step = away_from(eye, middle, along_deg)
            moved[0], moved[1] = moved[0] + step[0] * hidden[-1] / 2.0, moved[1] + step[1] * hidden[-1] / 2.0
    moved = [round(moved[0], 1), round(moved[1], 1), *place[2:]]
    return moved, (f"; it measures {long_mm:.0f} by {short_mm:.0f} mm and its lid {cover[0]:.0f} by {cover[1]:.0f} mm, so its far walls hide {hidden[0]:.0f} and "
                   f"{hidden[1]:.0f} mm of it: its middle is ({moved[0]:.0f}, {moved[1]:.0f}) mm")


def by_opening(ctx: Any, spec: Any, objects: list[dict[str, Any]], points: list[Any], box: Any, centre: Any, colour: str, frame: Any = None,
               cover: Any = None) -> Any:
    """The box's place by the middle of its opening, taken at the rim's height (asked for on 14 Dec 2026: card and lid
    "in the middle"); `centre`, the place by the sides of its frame, when no opening is found or the box's colour (read
    on its lid) is not one with a contrasting inside. The opening is then marked as used, and the box's direction is
    read on it (v2_turn.box_picture_deg). Kept for the box's next step: when the card covers the opening by then, the
    place of the card's picture holds if the box still stands there. frame: the picture, so the opening is measured in
    mm on the level of its rim (v2_level.py); cover: the (long, short) mm of the lid's face, for the far sides."""
    key, kept = f"{spec.robot} opening", box.box_at.get(f"{spec.robot} opening")
    rim_z_mm = rim_height(ctx, colour) if colour in OPENING_COLOURS else None
    rows = [one for one, point in zip(objects, points) if one.get("opening") and point is not None and centre is not None
            and math.dist(point[:2], centre[:2]) <= IN_BOX_MM]
    if centre is None or rim_z_mm is None or not rows or abs(rows[0]["opening"]["ray"][1][2]) < 1e-6:
        if centre is not None and kept is not None and math.dist(kept[:2], centre[:2]) <= SAME_PLACE_MM:
            ctx.log.event(f"box: no opening is seen now; its place by its opening in the picture before, ({kept[0]:.0f}, {kept[1]:.0f}) mm, is kept")
            box.box_at[spec.robot] = kept
            return kept
        return centre
    (start, way), (u, v) = rows[0]["opening"]["ray"], rows[0]["opening"]["centre"]
    along = (float(rim_z_mm) - start[2]) / way[2]
    place = [round(start[0] + way[0] * along, 1), round(start[1] + way[1] * along, 1), *centre[2:]]
    level = level_points(ctx, spec.robot, frame, rows[0], rows[0]["opening"].get("hull"), rim_z_mm) if frame is not None else None
    flat = rectangle(level) if level else None
    if flat is not None:
        place = [round(flat[0][0], 1), round(flat[0][1], 1), *centre[2:]]
    if math.dist(place[:2], centre[:2]) > OPENING_MAX_MM:
        ctx.log.event(f"box: the opening found at picture ({u:.0f}, {v:.0f}) would be ({place[0]:.0f}, {place[1]:.0f}) mm, too far from "
                      f"({centre[0]:.0f}, {centre[1]:.0f}) by the sides of its frame: not used")
        return centre
    words = (f"box: the middle of its opening, picture ({u:.0f}, {v:.0f}), at its rim's height z = {rim_z_mm:.0f} mm is ({place[0]:.0f}, {place[1]:.0f}) mm "
             f"(the sides of its frame gave ({centre[0]:.0f}, {centre[1]:.0f}))")
    if flat is not None:
        place, more = _far_sides(ctx, spec, flat, place, cover)
        words += more
        if abs((rows[0]["opening"]["long_deg"] - 90.0 + 90.0) % 180.0 - 90.0) <= 35.0:  # near across the long conveyor in the picture, as every box rides (v2_turn.py)
            rows[0]["opening"]["robot_deg"] = flat[1]
    ctx.log.event(words)
    box.box_at[spec.robot] = box.box_at[key] = place
    rows[0]["opening"]["used"] = True
    return place


def thing_at(objects: list[dict[str, Any]], points: list[Any], centre: Any) -> dict[str, Any] | None:
    """The box's own row in a picture: the largest thing at its place that is a box by depth, by name or by size."""
    rows = [one for one, point in zip(objects, points)
            if point is not None and "box" in one and not one.get("edge") and math.dist(point[:2], centre[:2]) <= IN_BOX_MM
            and (one.get("from_depth") or one.get("type") == "box" or big(one))]
    return max(rows, key=_area, default=None)


def not_seen(ctx: Any, spec: Any, objects: list[dict[str, Any]]) -> str:
    """What the pause says when no box is found. A box that stands partly outside the camera's picture is named as
    that (10 Dec 2026: a box set down by hand at the Nova 2's sensor stood half outside the picture's right edge)."""
    ends = _ends(ctx)
    cut = [one for one in objects if one.get("edge") and big(one) and ends is not None and (one.get("v") or 0.0) > ends]
    if not cut:
        left_out = getattr(getattr(ctx, "depth_things", None), "left_out", None) or []
        shown = "; ".join(f"a thing {one['box'][2] - one['box'][0]:.0f} px along the conveyor and {one['box'][3] - one['box'][1]:.0f} px across, "
                          f"{one.get('top_mm', 0.0):.0f} mm tall, from u = {one['box'][0]:.0f} to {one['box'][2]:.0f}" for one in left_out[:3])
        return (f"the camera gives no box with a place inside the {spec.name}'s reach" + (
            f". The depth picture shows {shown}: not the size of one box. If a box and its lid stand there, leave a gap of two fingers "
            "between them, whole in the picture, then Resume" if shown else ""))
    toward = "Nova 2" if cut[0]["box"][0] < 20.0 else "M1 Pro"  # the M1 Pro stands at the picture's left, the Nova 2 at its right
    return (f"a box stands at the edge of the camera's picture, partly outside it (the camera calls it '{cut[0].get('type')}'): push it a few "
            f"centimetres toward the {toward}, until it is whole in the picture, then Resume")


def still_there(objects: list[dict[str, Any]], points: list[Any], kind: str, pick: Any) -> bool:
    """After a carry, in a picture taken with the arm at its park place: the item still lies where the camera saw it.
    A lid is also any box-sized thing at that place (the camera does not call every lid a lid)."""
    return any((one.get("type") == kind or (kind == "lid" and big(one))) and point is not None and math.dist(point[:2], pick[:2]) <= SAME_PLACE_MM
               for one, point in zip(objects, points))


def lid_place(ctx: Any, spec: Any, objects: list[dict[str, Any]], points: list[Any], centre: Any) -> Any:
    """The lid: what the camera calls a lid; else the leading thing behind the box, clear of it, that the camera calls
    a box or that is box-sized."""
    lid = nearest(spec, objects, points, "lid")
    if lid is None and centre is not None:
        clear = [(one, point) for one, point in on_long(ctx, spec, objects, points, ON_LONG)
                 if math.dist(point[:2], centre[:2]) > IN_BOX_MM and (one.get("type") == "box" or big(one))]
        if clear:
            one, lid = clear[0]
            ctx.log.event(f"no lid in the picture: the thing the camera calls a {one.get('type')} at ({lid[0]:.0f}, {lid[1]:.0f}) mm, clear of the box, is taken as the lid")
    return lid
