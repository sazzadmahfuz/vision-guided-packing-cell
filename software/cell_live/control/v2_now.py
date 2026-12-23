"""What the V2 cell reads right now, in the run's own terms, for the gate list on the Run screen. Standard library only.

Before Arm the operator sees what a Start would find: whether each box sensor sees a box with the levels entered in
Settings, and how many items lie inside each pick area. These lines never block Arm. They are there because a level
or an area that was typed in wrongly shows at once as a line that does not fit what stands on the conveyors
(3 Dec 2026: the M1 Pro sensor's level was entered the wrong way round, and the run would have seen a box that was
not there).
"""

from __future__ import annotations

from typing import Any

from ..v2_cell import pick_zones
from .v2_steps import in_zone

SENSORS = (("nova", "Box sensor at the Nova 2"), ("m1", "Box sensor at the M1 Pro"))
AREAS = (("candy", "Candy area"), ("card", "Card area"))
WRONG_WAY = "if nothing stands there, its level in Settings is the wrong way round"
TAKE_AWAY = "take that box away before Start, or the run will not bring the next box to the M1 Pro"


def _line(name: str, where: str, ok: bool, words: str) -> dict[str, Any]:
    return {"name": name, "title": f"{name} {where}", "ok": ok, "words": words}


LONG_SPEED_NOTE = "3 Dec 2026: 0 V to 1.5 V gave the same speed; higher voltages are not tried"


def speeds(config: Any) -> dict[str, dict[str, Any]]:
    """The three speeds the Run screen shows before a run, each with the highest value its limit allows."""
    def raw(section: str, key: str) -> Any:
        return ((config.raw.get(section) or {}).get(key) or {}).get("value")

    return {"m1": {"value": raw("v2", "m1_speed_percent"), "max": raw("control", "speed_percent_max"), "note": "limit: control.speed_percent_max"},
            "nova": {"value": raw("v2", "nova_speed_percent"), "max": raw("nova", "speed_cap_percent"), "note": "limit: nova.speed_cap_percent"},
            "long": {"value": raw("v2", "long_speed_ao_v"), "max": raw("v2", "long_speed_ao_max_v"), "note": LONG_SPEED_NOTE}}


def sensor_lines(config: Any, input_bits: Any) -> list[dict[str, Any]]:
    """One line per box sensor. input_bits: the Nova 2's digital inputs as it last reported them, or None."""
    lines = []
    for key, name in SENSORS:
        channel, active = config.value("v2", f"sensor_{key}_di"), config.value("v2", f"sensor_{key}_active_value")
        if not isinstance(channel, int) or not isinstance(input_bits, int):
            why = f"v2.sensor_{key}_di is not set" if not isinstance(channel, int) else "the Nova 2's inputs were not read yet"
            lines.append(_line(name, "now", False, f"not known: {why}"))
            continue
        level = input_bits >> (channel - 1) & 1
        state = f"input {channel} of the Nova 2 is {'ON' if level else 'OFF'}"
        if active not in (0, 1):
            lines.append(_line(name, "now", False, f"{state}; what that means is not entered (v2.sensor_{key}_active_value)"))
        elif level != active:
            lines.append(_line(name, "now", True, f"{state}: it sees nothing"))
        else:
            hint = f"{WRONG_WAY}; {TAKE_AWAY}" if key == "m1" else WRONG_WAY
            lines.append(_line(name, "now", key != "m1", f"{state}: it sees a box ({hint})"))
    return lines


def area_lines(config: Any, objects: list[dict[str, Any]] | None, candies_per_box: Any) -> list[dict[str, Any]]:
    """One line per pick area: how many of that belt's items the camera has inside it now."""
    zones, needed, lines = pick_zones(config), {"candy": candies_per_box, "card": 1}, []
    for kind, name in AREAS:
        zone = zones.get(kind)
        if zone is None:
            lines.append(_line(name, "in the camera picture now", False, f"not entered yet (v2.{kind}_zone_*_px)"))
        elif objects is None:
            lines.append(_line(name, "in the camera picture now", False, "no detections yet"))
        else:
            seen = [found for found in objects if found.get("type") == kind]
            inside = sum(1 for found in seen if in_zone(found, kind, zone))
            lines.append(_line(name, "in the camera picture now", True,
                               f"{inside} of the {len(seen)} {kind} in the picture inside the area (u {zone[0]:g} to {zone[2]:g}, "
                               f"v {zone[1]:g} to {zone[3]:g}); the run waits for {needed[kind]}"))
    return lines
