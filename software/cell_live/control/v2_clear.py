"""An arm never travels over a box that stands too tall for its travel height: the run pauses and says so.

10 Dec 2026: four boxes of different heights were taught for the M1 Pro (cup on the closed box: green 119.5 mm,
blue 135.3, pink 148.6, red 192.2), with a travel height of 179.0 mm, taught for the green box. Over the red box the
cup would travel 13 mm below the box's top. The checks here use what is known at each stop:

- the highest part of the box (an open box: its rim) as the depth camera measures it at that stop, and the rim Choton's
  script taught for a box of that colour and that robot, when there is one (box_top; adapters/box_types.py). The
  middle of a large open box shows its floor, not its rim, so the height at the box's middle is not enough;
- Nova 2: with that, the candy hanging under the cup;
- M1 Pro: the closed box height taught for the lid's colour, and for the lid its own height (its taught lid height
  less the long conveyor's level) hanging under the cup. The depth camera reads about 10 mm high for the M1 Pro
  (8 Dec 2026), which errs on the safe side here.
"""

from __future__ import annotations

from typing import Any

from ..adapters import box_types
from .states import MOVE_REFUSED, StepPause
from .v2_find import thing_at

CLEAR_MM = 5.0  # what must stay free between what the arm carries and the top of the box
CANDY_MM = 12.0  # a candy's thickness: notebooks/week-06/Choton/code/22_height_report.py (--ruler candy=12); the depth camera gave 12 to 13 mm on 10 Dec
CONVEYOR_ABOVE_FLOOR_MM = 5.0  # the long conveyor's belt lies 2 to 7 mm above v2.m1_floor_z_mm (calibration crosses of 8 Dec: 77.0 to 82.3 mm, floor 75)
TALLER_MM = 30.0  # a box that stands this much above the closed box height in use is another box: the smallest step between two boxes is 13 mm, red is 44 mm above pink, and the depth camera reads about 10 mm high for the M1 Pro
RAISE = "Raise the travel height in Settings (and the heights that depend on it), or take this box off: nothing has moved over it"
BY_DEPTH = "its highest part, by the depth camera or the rim taught for its colour: the run log says which"


def taught_rims(config: Any) -> dict[str, dict[str, float]]:
    """Choton's rims per box colour and robot, from his settings.json: the one beside the 3D calibration file when his
    script made that file, else the one of his code folder (config/ beside vision.box_colour_lib). A calibration
    saved on the console's Calibration tab lies in the console's own folder, where his settings are not."""
    places = [config.path_value("v2", "calib3d_nova_file"), config.path_value("vision", "box_colour_lib")]
    folders = [place.parent / sub if sub else place.parent for place, sub in zip(places, ("", "config")) if place]
    found = next((folder / "settings.json" for folder in folders if (folder / "settings.json").is_file()), None)
    return box_types.rims(found) if found else {}


def box_top(ctx: Any, spec: Any, frame: Any, objects: list[dict[str, Any]], points: list[Any], box: Any, centre: Any, fresh: bool = True) -> float | None:
    """The z of the highest part of the box at this stop in this robot's mm: the higher of what the depth picture
    measures and the rim taught for the box's colour. Kept for the box's next step here (a picture taken with the arm
    above the box does not show it). None when neither is known."""
    key, measure, read = f"{spec.robot} top", getattr(ctx, "box_top", None), getattr(ctx, "box_colour", None)
    one = thing_at(objects, points, centre) if fresh and centre is not None else None
    if one is not None:
        colour = read(frame, one) if read is not None else "unknown"
        known = {"measured by the depth camera": measure(spec.robot, frame, one) if measure is not None else None,
                 f"the rim taught for a {colour} box": ((getattr(ctx, "box_rims", None) or {}).get(colour) or {}).get(spec.robot)}
        known = {words: float(z) for words, z in known.items() if z is not None}
        if known:
            box.box_at[key] = max(known.values())
            ctx.log.event(f"the box at the {spec.name} stands up to z = {box.box_at[key]:.0f} mm (" + ", ".join(f"{words}: {z:.0f}" for words, z in known.items()) + ")")
    return box.box_at.get(key)


def nova_over_box(spec: Any, centre: Any, top: float | None = None) -> None:
    """Pause when the Nova 2's travel height does not clear the box that stands at its stop, with a candy under the cup."""
    seen = [float(value) for value in (top, centre[2] if centre is not None and len(centre) > 2 else None) if value is not None]
    needed = max(seen) + CANDY_MM + CLEAR_MM if seen else None
    if needed is not None and spec.travel_z_mm < needed:
        raise StepPause(MOVE_REFUSED, f"the box at the Nova 2 stands up to z = {max(seen):.0f} mm for it ({BY_DEPTH}): carrying a candy over it "
                                      f"needs a travel height of {needed:.0f} mm, v2.nova_travel_z_mm is {spec.travel_z_mm:g}. {RAISE}")


def nova_place_z(taught_z: float, centre: Any, clear_mm: float = 15.0) -> float:
    """The height at which a candy is let go: the taught one (taught for the green box), or higher when the box at the
    Nova 2 stands taller: its measured top plus the candy and a clearance. So the four boxes need no candy height each."""
    top = centre[2] if centre is not None and len(centre) > 2 else None
    return float(taught_z) if top is None else max(float(taught_z), float(top) + CANDY_MM + clear_mm)


def m1_over_box(ctx: Any, spec: Any, colour: str, carrying_lid: bool, floor_z_mm: float | None, top: float | None = None) -> None:
    """Pause when the M1 Pro's travel height does not clear the box (with its lid under the cup): the closed box height
    taught for this colour, or the measured top when that is higher or no height is taught for the colour."""
    heights = ctx.lid_heights or {}
    lid_z, closed_z = heights.get(colour) or (None, None)
    if closed_z is None and top is None:
        return
    hanging = 0.0
    if carrying_lid and floor_z_mm is not None:  # a colour without heights: the tallest lid that is taught
        lids = [lid_z] if lid_z is not None else [pair[0] for pair in heights.values() if pair and pair[0] is not None]
        hanging = max([0.0, *(float(z) - (float(floor_z_mm) + CONVEYOR_ABOVE_FLOOR_MM) for z in lids)])
    high = max(float(value) for value in (closed_z, top) if value is not None)
    needed = high + hanging + CLEAR_MM
    if spec.travel_z_mm < needed:
        what = f"its lid ({hanging:.0f} mm tall) under the cup" if carrying_lid else "the card under the cup"
        tall = (f"the {colour} box is {closed_z:g} mm tall when closed" if closed_z is not None and high == float(closed_z)
                else f"the box at the M1 Pro stands up to z = {high:.0f} mm ({BY_DEPTH})")
        raise StepPause(MOVE_REFUSED, f"{tall}: travelling over it with {what} needs a travel height of "
                                      f"{needed:.0f} mm, v2.m1_travel_z_mm is {spec.travel_z_mm:g}. {RAISE}")


def lid_heights(ctx: Any, colour: str, pick_z: float, place_z: float, top: float | None = None) -> tuple[float, float]:
    """The lid height and the closed box height taught for a box of this colour; the general ones when none are. A
    pause when the box stands far taller than the closed box height in use: the lid would be pressed into it (a red
    box whose lid's colour was not read, or was read as another)."""
    taught = (ctx.lid_heights or {}).get(colour)
    known = bool(taught) and taught[0] is not None and taught[1] is not None
    if known:
        pick_z, place_z = float(taught[0]), float(taught[1])
    if top is not None and float(top) > place_z + TALLER_MM:
        whose = f"taught for the colour read on the lid, {colour}" if known else f"the general one, v2.m1_lid_place_z_mm: the lid's colour was read as '{colour}'"
        raise StepPause(MOVE_REFUSED, f"the box at the M1 Pro stands up to z = {top:.0f} mm ({BY_DEPTH}), far above the closed box height in use, {place_z:g} mm "
                                      f"({whose}): the lid would be pressed into the box. Close this box by hand, then Skip box; nothing has moved")
    ctx.log.event(f"{colour} box: lid height {pick_z:g} mm, closed box height {place_z:g} mm, as taught for this colour" if known else
                  f"no heights are taught for a box of colour '{colour}': the general lid heights are used ({pick_z:g} and {place_z:g} mm)")
    return pick_z, place_z


def notes(lid_heights: dict[str, Any], m1_travel_z_mm: Any, floor_z_mm: Any) -> list[str]:
    """For the gate's notes: which taught box colours the M1 Pro's travel height does not clear, and what each needs."""
    said = []
    for colour, (lid_z, closed_z) in (lid_heights or {}).items():
        if lid_z is None or closed_z is None or m1_travel_z_mm is None or floor_z_mm is None:
            continue
        needed = float(closed_z) + max(0.0, float(lid_z) - (float(floor_z_mm) + CONVEYOR_ABOVE_FLOOR_MM)) + CLEAR_MM
        if float(m1_travel_z_mm) < needed:
            said.append(f"the {colour} box needs an M1 Pro travel height of {needed:.0f} mm (it is {float(m1_travel_z_mm):g}): a run pauses when it meets "
                        "that box, before the arm moves over it")
    return said
