"""The cards and candies of a run log's pictures, and which object of one picture is which of the next.

Standard library only. A log row lists its detections as text ('candy 0.9 (198.4, -46.9) +89deg AT
THE EDGE; ...'). A view that shows an object travelling on the belt needs the same id for the same
object in two pictures, so follow() gives a detection the id of the object of the picture before
that lies where the belt would have carried it: first the ones that did not move, then the best
single travel along the belt for all the others. That pairing is a DRAWING aid, not a measurement:
two objects of one kind that follow each other closely can be mixed up. A picture whose row has no
angles (the pictures taken while the belt runs) keeps the angle its object had in the picture before.
"""

from __future__ import annotations

import math
import re
from typing import Any

DETECTION = re.compile(r"^(\w+) [\d.]+ \((-?[\d.]+), (-?[\d.]+)\)(?: ([+-]?\d+)deg)?(.*)$")
NOT_USABLE = ("OUT OF REACH", "ARM CANNOT REACH", "NOT IN THE PICK AREA", "AT THE EDGE")
STILL_MM = 8.0  # an object this close to where it was has not moved
SAME_MM = 20.0  # after the belt's travel: how far a detection may lie from where its object should be
TRAVEL_MAX_MM = 400.0  # the longest travel along the belt looked for between two pictures


def detections(text: str | None) -> list[dict[str, Any]]:
    """The "detections" column of a log row as dicts. A detection without robot X/Y is left out."""
    found = []
    for part in (text or "").split("; "):
        match = DETECTION.match(part.strip())
        if match:
            kind, x_mm, y_mm, angle, rest = match.groups()
            found.append({"type": kind, "x_mm": float(x_mm), "y_mm": float(y_mm), "angle_deg": int(angle) if angle else None,
                          "usable": not any(flag in rest for flag in NOT_USABLE), "note": rest.strip()})
    return found


def _pair(previous: list[dict[str, Any]], found: list[dict[str, Any]], shift: tuple[float, float], within_mm: float,
          pairs: dict[int, dict[str, Any]]) -> None:
    """Give each free detection the nearest free earlier object of its kind that lies within reach after the shift."""
    for index, one in enumerate(found):
        if index in pairs:
            continue
        taken = {id(old) for old in pairs.values()}
        near = [(math.hypot(old["x_mm"] + shift[0] - one["x_mm"], old["y_mm"] + shift[1] - one["y_mm"]), number)
                for number, old in enumerate(previous) if old["type"] == one["type"] and id(old) not in taken]
        if near and min(near)[0] <= within_mm:
            pairs[index] = previous[min(near)[1]]


def follow(previous: list[dict[str, Any]], found: list[dict[str, Any]], flow_deg: float, numbers: dict[str, int]) -> list[dict[str, Any]]:
    """The objects of this picture in the scene's shape. previous: the objects of the picture before; flow_deg: the
    direction the belt carries them; numbers: the last number given per kind, kept by the caller for new ids."""
    along = (math.cos(math.radians(flow_deg)), math.sin(math.radians(flow_deg)))
    pairs: dict[int, dict[str, Any]] = {}
    _pair(previous, found, (0.0, 0.0), STILL_MM, pairs)
    moved = [old for old in previous if all(old is not paired for paired in pairs.values())]
    free = [one for index, one in enumerate(found) if index not in pairs]
    travels = sorted({round((one["x_mm"] - old["x_mm"]) * along[0] + (one["y_mm"] - old["y_mm"]) * along[1], 1)
                      for old in moved for one in free if old["type"] == one["type"]})
    best, best_count = 0.0, 0
    for travel in (travel for travel in travels if 0 <= travel <= TRAVEL_MAX_MM):
        trial: dict[int, dict[str, Any]] = dict(pairs)
        _pair(previous, found, (travel * along[0], travel * along[1]), SAME_MM, trial)
        if len(trial) - len(pairs) > best_count:
            best, best_count = travel, len(trial) - len(pairs)
    _pair(previous, found, (best * along[0], best * along[1]), SAME_MM, pairs)
    objects = []
    for index, one in enumerate(found):
        old = pairs.get(index)
        if old is None:
            numbers[one["type"]] = numbers.get(one["type"], 0) + 1
        objects.append({"id": old["id"] if old else f"{one['type']}_{numbers[one['type']]}", "type": one["type"],
                        "color": old["color"] if old else None, "x_mm": one["x_mm"], "y_mm": one["y_mm"],
                        "angle_deg": old["angle_deg"] if old and one["angle_deg"] is None else one["angle_deg"],
                        "usable": one["usable"], "note": one["note"]})
    return objects
