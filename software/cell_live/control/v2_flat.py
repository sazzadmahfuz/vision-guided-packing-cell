"""The flat things the M1 Pro carries, the card and the lid: each by its own face, on the level of its taught height.

Asked for on 14 Dec 2026 (the user, after runs 20261214_182711 and 182854: "still both card and lid error few mm").
Measured on the pictures those runs kept (testing/step_pictures):

- The card was picked at (8, 254) mm where its own middle lay at (4, 248): the camera's frame reached 17 px past the
  card's end, and the depth picture read the flat card 14 mm too high. It was then set down as far beside the box's
  middle as it had been picked beside its own.
- The blue lid was picked 5 mm beside the middle of its face for the same two reasons (its frame 6 to 11 px loose on
  every side, its height read 8 mm too high), the green lid 2 mm.

A thing's own face is found in the colour picture (adapters/flat_face.py); where that gives none, the outline Choton's
code measures is used when it fits the camera's frame; else the place stays the one by the frame. The face's corners
are taken on the level plane at the height taught for the pick (control/v2_level.py), where its middle, its sides and
its direction are measured in mm.

The lid's size also places a tall box that the picture's left border cuts (by_wall): run 20261214_195510 set card and
lid about 32 mm toward the M1 Pro on a pink box, placed by its frame's side toward the lid (where the lid's frame was cut
out of the depth picture's, not at the wall) and a length of 161 mm kept from the Nova 2's stop, for a box of about 131.
"""

from __future__ import annotations

import math
from typing import Any

from .v2_find import IN_BOX_MM, by_opening, lid_place
from .v2_level import level_points, rectangle
from .v2_turn import _fits, box_direction, lid_turn

FLAT_MAX_MM = 12.0  # a middle further than this from the place by the camera's frame is not used (pictures of 14 Dec 2026: up to 8 mm). Under the 15 mm
# within which the pick check takes a thing in the next picture, placed by its frame, as the one that was picked (v2_find.SAME_PLACE_MM)
SQUARE = 1.08  # long side over short side below which either side may lie along the box (the blue lid: 145 by 143 mm)
# ASSUMED: how much longer a lid's face is than its box's outside. The pink lid's face measures 136 to 137 mm along the
# conveyor, its box about 131 (step pictures 20261214_195547, 193408, 193814: the wall toward the lid by the depth picture,
# the far wall where it meets the floor in the colour picture); the blue lid 142 mm, its box about 134 (182744, its rim's
# colour edges). Each mm off here moves the box's middle half a mm.
LID_OVER_BOX_MM = 6.0
WALL_MAX_MM = 45.0  # a place by the wall further than this from the place by the frame's sides is not used (195547: 30 mm)


def flat_place(ctx: Any, spec: Any, frame: Any, found: dict[str, Any], point: Any, z_mm: Any, what: str) -> tuple[Any, float | None, Any]:
    """(the place of the thing's own middle, where its long side points in the robot's X/Y, its (long, short) mm);
    (`point`, None, None) when it is not measured: `point` is the place by the camera's frame around it."""
    outline, by = (found.get("face") or {}).get("hull"), "its face in the colour picture"
    if not outline and getattr(ctx, "direction", None) is not None and "box" in found:
        ctx.direction(frame, found)  # Choton's outline, measured once and kept in found["outline"]
        outline, by = (found["outline"][2] if found.get("outline") and _fits(found) else None), "its outline"
    level = level_points(ctx, spec.robot, frame, found, outline, float(z_mm)) if outline and z_mm is not None else None
    flat = rectangle(level) if level else None
    if flat is None:
        ctx.log.event(f"{what}: neither its face nor its outline is measured on the level of its height: its place is the one by the camera's frame around it")
        return point, None, None
    (x, y), deg, size = flat
    if math.dist((x, y), point[:2]) > FLAT_MAX_MM:
        ctx.log.event(f"{what}: the middle of {by} would be ({x:.0f}, {y:.0f}) mm, too far from ({point[0]:.0f}, {point[1]:.0f}) by its frame: not used")
        return point, None, None
    ctx.log.event(f"{what}: the middle of {by}, on the level of its taught height z = {float(z_mm):.0f} mm, is ({x:.0f}, {y:.0f}) mm; it measures "
                  f"{size[0]:.0f} by {size[1]:.0f} mm, long side at {deg:+.1f} deg ({spec.name} X/Y) (its frame gave ({point[0]:.0f}, {point[1]:.0f}))")
    return [round(x, 1), round(y, 1), *point[2:]], deg, size


def lid_level(ctx: Any, spec: Any, colour: str) -> Any:
    """The height the lid's face lies at: the lid height taught for a box of this colour, else the general one."""
    taught = (getattr(ctx, "lid_heights", None) or {}).get(colour)
    return float(taught[0]) if taught and taught[0] is not None else spec.heights.get("lid_pick")


def lid_and_turn(ctx: Any, spec: Any, frame: Any, objects: list[dict[str, Any]], points: list[Any], box: Any, centre: Any) -> tuple[Any, float, str]:
    """(where the lid lies, how far the tool turns to lay it as the box lies, the lid's colour); (None, 0, unknown)
    when no lid is found. The colour picks the heights taught for that box (four boxes since 10 Dec 2026)."""
    lid = lid_place(ctx, spec, objects, points, centre)
    found = next((one for one, point in zip(objects, points) if point is lid), None)
    if found is None:
        return lid, 0.0, "unknown"
    colour = ctx.box_colour(frame, found) if ctx.box_colour is not None else "unknown"
    lid, own_deg, size = flat_place(ctx, spec, frame, found, lid, lid_level(ctx, spec, colour), "lid")
    if by_opening(ctx, spec, objects, points, box, centre, colour, frame, size) is centre:  # before the box's direction is asked for: it is read on the opening that is used
        by_wall(ctx, spec, objects, points, box, centre, found, size, own_deg)
    box_deg = box_direction(ctx, spec, frame, objects, points, box, bool(ctx.m1_turn_sign))
    return lid, lid_turn(ctx, spec, frame, found, box_deg, own_deg=own_deg, square=bool(size) and size[0] < SQUARE * size[1]), colour


def by_wall(ctx: Any, spec: Any, objects: list[dict[str, Any]], points: list[Any], box: Any, centre: Any, lid: dict[str, Any] | None,
            size: Any, lid_deg: float | None) -> Any:
    """The middle of a box that the picture's left border cuts, along the conveyor: its wall toward the lid, as the depth
    picture places that wall's outer face (adapters/box_wall.py), minus half the box's length, which is the lid's face
    along the conveyor less LID_OVER_BOX_MM. Across the conveyor the place stays. `centre` when the box is whole in the
    picture, or no wall or no face of the lid is measured (an outline's size is not believed: it read 158 by 120 mm for
    the green lid of pause picture 20261214_161653); the place is kept for the box's next step, as by_opening's."""
    wall = (lid or {}).get("wall_before")
    cut = any(one.get("cut") == "left" and point is not None and centre is not None and math.dist(point[:2], centre[:2]) <= IN_BOX_MM
              for one, point in zip(objects, points))
    if not cut or wall is None or not size or lid_deg is None or not (lid or {}).get("face"):
        return centre
    along, turned = wall["along"], (math.cos(math.radians(lid_deg)), math.sin(math.radians(lid_deg)))
    lid_along = size[0] if abs(turned[0] * along[0] + turned[1] * along[1]) >= math.sqrt(0.5) else size[1]
    long_mm = float(lid_along) - LID_OVER_BOX_MM
    now = centre[0] * along[0] + centre[1] * along[1]
    shift = float(wall["at_mm"]) - long_mm / 2.0 - now
    place = [round(centre[0] + along[0] * shift, 1), round(centre[1] + along[1] * shift, 1), *centre[2:]]
    if abs(shift) > WALL_MAX_MM:
        ctx.log.event(f"box: by its wall toward the lid it would stand at ({place[0]:.0f}, {place[1]:.0f}) mm, too far from ({centre[0]:.0f}, {centre[1]:.0f}) "
                      "by the sides of its frame: not used")
        return centre
    kept = box.box_at.get("long mm")
    ctx.log.event(f"box: its wall toward the lid stands at {wall['at_mm']:.0f} mm along the conveyor (depth picture, {wall['points']} points), and the lid's face "
                  f"measures {lid_along:.0f} mm along it, so the box about {long_mm:.0f} mm: its middle is ({place[0]:.0f}, {place[1]:.0f}) mm (the sides of its "
                  f"frame gave ({centre[0]:.0f}, {centre[1]:.0f})" + (f"; the length kept from the Nova 2's stop, {kept:.0f} mm, is longer than its lid and is not used"
                                                                      if kept and kept > lid_along else "") + ")")
    box.box_at[spec.robot] = place
    return place
