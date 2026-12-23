"""The V2 cell as the settings describe it: three conveyors and two box sensors. Standard library only.

V2 is in use when cell.layout names a V2 layout. Every channel and level is a lab value in the "v2"
section of live_config.json: null with status CONFIRM until the final I/O list and a lab test give it.
This module only describes the signals; nothing here reads or writes a robot.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

ROBOTS = {"m1pro": "M1 Pro", "nova2": "Nova 2"}
CONVEYORS = (  # (id in the layout, name, prefix of its settings)
    ("long_conveyor", "Long conveyor", "long"),
    ("candy_belt", "Belt A (candy)", "belt_a"),
    ("card_belt", "Belt B (cards)", "belt_b"),
)
SENSORS = (
    ("s1_nova", "Box sensor at the Nova 2", "sensor_nova"),
    ("s2_m1", "Box sensor at the M1 Pro", "sensor_m1"),
)
NO_RUN_YET = ("the V2 cell is selected (cell.layout): the V1 cycle of 17 Nov, for one robot and the old wiring, is "
              "never run on it. The V2 cell has its own run and its own gate (control/v2_service.py)")


@dataclass(frozen=True)
class Signal:
    """One output or input of a V2 device, with the settings that name it."""
    id: str  # the check id
    device: str  # the id of the conveyor or sensor in the layout
    name: str
    kind: str  # "DO" or "DI"
    robot: str | None  # "m1pro" or "nova2"; None while v2.<prefix>_robot is not set
    channel: int | None
    level: int | None  # the level that means level_words[0]; None while the lab has not confirmed it
    level_words: tuple[str, str]
    keys: tuple[str, str, str]  # the settings of robot, channel and level

    def unset(self) -> list[str]:
        """The settings this signal still needs before its bit can be read."""
        return [key for key, value in zip(self.keys[:2], (self.robot, self.channel)) if value is None]


def is_v2(config: Any) -> bool:
    """True when the settings say the V2 cell is the one in use."""
    entry = (getattr(config, "raw", None) or {}).get("cell", {}).get("layout") or {}
    return str(entry.get("value") or "").startswith("v2")


def _value(section: dict[str, Any], key: str) -> Any:
    return (section.get(key) or {}).get("value")


ZONE_KINDS = ("candy", "card")  # what Belt A (candy) and Belt B (cards) bring
ZONE_EDGES = ("u_min", "v_min", "u_max", "v_max")


def pick_zones(config: Any) -> dict[str, tuple[float, float, float, float] | None]:
    """kind -> (u min, v min, u max, v max) in picture pixels: the part of the camera picture in which the run
    waits for that small belt's items (v2.<kind>_zone_<edge>_px). None while an edge is not entered; {} when the
    V2 cell is not the one in use."""
    if not is_v2(config):
        return {}
    section = config.raw.get("v2") or {}
    found: dict[str, tuple[float, float, float, float] | None] = {}
    for kind in ZONE_KINDS:
        edges = [_value(section, f"{kind}_zone_{edge}_px") for edge in ZONE_EDGES]
        found[kind] = None if any(edge is None for edge in edges) else tuple(float(edge) for edge in edges)
    return found


def signals(config: Any) -> list[Signal]:
    """Every signal of the V2 conveyors and sensors, in the order the console shows them."""
    section = (getattr(config, "raw", None) or {}).get("v2") or {}
    found = []
    for device, name, prefix in CONVEYORS:
        robot = _value(section, f"{prefix}_robot")
        found.append(Signal(f"{prefix}_run", device, f"{name} start and stop", "DO", robot, _value(section, f"{prefix}_run_do"),
                            _value(section, f"{prefix}_run_on_value"), ("the level that should run it", "it should be stopped"),
                            (f"v2.{prefix}_robot", f"v2.{prefix}_run_do", f"v2.{prefix}_run_on_value")))
        found.append(Signal(f"{prefix}_dir", device, f"{name} direction", "DO", robot, _value(section, f"{prefix}_dir_do"),
                            _value(section, f"{prefix}_dir_forward_value"), ("forward: the way the cycle needs", "reverse"),
                            (f"v2.{prefix}_robot", f"v2.{prefix}_dir_do", f"v2.{prefix}_dir_forward_value")))
    for device, name, prefix in SENSORS:
        found.append(Signal(prefix, device, name, "DI", _value(section, f"{prefix}_robot"), _value(section, f"{prefix}_di"),
                            _value(section, f"{prefix}_active_value"), ("sees a box", "sees nothing"),
                            (f"v2.{prefix}_robot", f"v2.{prefix}_di", f"v2.{prefix}_active_value")))
    return found
