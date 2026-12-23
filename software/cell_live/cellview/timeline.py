"""A timeline (tracks of [time, value] keys) and the scene at one instant of it. Standard library only.

The shapes are in README.md. A track holds its last value; the tracks named in "linear" are
interpolated between two neighbours when both are lists of numbers of the same length:

    key = the last key whose time is <= t    (before the first key: the first key's value)
    value = a + (b - a) * ((t - time_a) / (time_b - time_a))    for every number, not rounded

web/js/cell_scene.js works in exactly this way, so that both give the same scene.
"""

from __future__ import annotations

import bisect
import copy
from typing import Any

RUN_WORDS = {  # the states of control/states.py, in plain words
    "IDLE": "No run", "WAIT_BOX": "Wait for an open box", "FEED_OBJECTS": "Object belt brings the objects",
    "LOOK": "Take pictures", "PICK_PLACE": "Pick and place", "CLOSE_LID": "Close the lid",
    "RELEASE_BOX": "The closed box is taken away", "BOX_DONE": "Box done", "PAUSED": "Paused: waits for the operator",
    "FAULT": "Fault: only Abort is possible",
}
BOX_NONE = {"at_mm": None, "angle_deg": 0, "state": "none", "contents": [], "lid": "none", "lid_at_mm": None}
CONVEYOR_UNKNOWN = {"running": None, "words": "", "state": "UNKNOWN"}
SENSOR_UNKNOWN = {"active": None, "words": ""}
RUN_NONE = {"state": "IDLE", "step": "", "words": "", "box": 0, "boxes": 0, "pause_reason": "", "fault": ""}  # no "run" track
ROBOT_PARTS = {"joints": "joints_deg", "target": "target_mm", "holding": "holding", "vacuum": "vacuum", "action": "action",
               "state": "state"}  # the last word of a robot track -> the key in the scene ("pose" gives tool_mm and r_deg)


def run_value(state: str, step: str | None = None, box: int = 0, boxes: int = 0, pause_reason: str = "", fault: str = "",
              words: str | None = None) -> dict[str, Any]:
    """The "run" part of a scene."""
    return {"state": state, "step": step, "words": RUN_WORDS.get(state, state) if words is None else words,
            "box": box, "boxes": boxes, "pause_reason": pause_reason, "fault": fault}


class Timeline:
    """Collects the keys of every track; a time never goes back inside a track."""

    def __init__(self) -> None:
        self.tracks: dict[str, list[list[Any]]] = {}
        self.linear: set[str] = set()

    def set(self, track: str, t_s: float, value: Any) -> None:
        """A new key when the value differs from the track's last one."""
        keys = self.tracks.setdefault(track, [])
        if keys and keys[-1][1] == value:
            return
        keys.append([max(round(t_s, 3), keys[-1][0] if keys else 0.0), copy.deepcopy(value)])

    def ramp(self, track: str, keys: list[list[Any]]) -> None:
        """Keys of an interpolated track (lists of numbers); a key equal to the one before it is left out."""
        self.linear.add(track)
        own = self.tracks.setdefault(track, [])
        for t_s, value in keys:
            key = [max(round(t_s, 3), own[-1][0] if own else 0.0), list(value)]
            if not own or own[-1] != key:
                own.append(key)

    def to_dict(self, **meta: Any) -> dict[str, Any]:
        """The timeline of README.md; duration_s is the latest time of meta["duration_s"] and every key."""
        last_s = max([float(meta.pop("duration_s", 0.0))] + [keys[-1][0] for keys in self.tracks.values() if keys])
        notes = meta.pop("notes", [])
        return {**meta, "duration_s": round(last_s, 3), "tracks": self.tracks, "linear": sorted(self.linear), "notes": notes}


def _numbers(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value)


def value_at(keys: list[list[Any]] | None, t_s: float, linear: bool = False, default: Any = None) -> Any:
    """The value of one track at t_s (see the rule at the top of this file)."""
    if not keys:
        return default
    index = bisect.bisect_right(keys, t_s, key=lambda key: key[0]) - 1
    if index < 0:
        return copy.deepcopy(keys[0][1])
    time_a, a = keys[index]
    if linear and index + 1 < len(keys):
        time_b, b = keys[index + 1]
        if _numbers(a) and _numbers(b) and len(a) == len(b) and time_b > time_a:
            share = (t_s - time_a) / (time_b - time_a)
            return [first + (second - first) * share for first, second in zip(a, b)]
    return copy.deepcopy(a)


def new_robot() -> dict[str, Any]:
    """A robot of a scene before any of its tracks says something (the defaults of the scene example)."""
    return {"tool_mm": None, "r_deg": None, "joints_deg": None, "target_mm": None, "holding": None, "vacuum": "off",
            "action": "", "state": "OK", "old": False}


def scene_at(timeline: dict[str, Any], t_s: float) -> dict[str, Any]:
    """The scene of README.md at t_s, built as sceneAt in web/js/cell_scene.js builds it: every robot, conveyor and
    sensor of the timeline's layout with its default, then every track "robots.<id>.<part>", "conveyors.<id>" and
    "sensors.<id>" with its value at t_s."""
    tracks, linear, layout = timeline.get("tracks", {}), set(timeline.get("linear", ())), timeline.get("layout") or {}

    def at(name: str, default: Any) -> Any:
        value = value_at(tracks.get(name), t_s, name in linear)
        return default if value is None else value

    scene: dict[str, Any] = {
        "source": {"kind": timeline.get("kind"), "label": timeline.get("label"), "notes": list(timeline.get("notes", []))},
        "t_s": t_s,
        "run": at("run", dict(RUN_NONE)),
        "robots": {robot["id"]: new_robot() for robot in layout.get("robots", [])},
        "conveyors": {belt["id"]: dict(CONVEYOR_UNKNOWN) for belt in layout.get("conveyors", [])},
        "sensors": {sensor["id"]: dict(SENSOR_UNKNOWN) for sensor in layout.get("sensors", [])},
        "box": at("box", copy.deepcopy(BOX_NONE)),
        "objects": at("objects", []),
    }
    for name, keys in tracks.items():
        group, name_id, part = (name.split(".") + ["", ""])[:3]
        if not keys or not name_id:
            continue
        value = value_at(keys, t_s, name in linear)
        if group in ("conveyors", "sensors"):
            scene[group][name_id] = value
        elif group == "robots" and part == "pose":
            if isinstance(value, list):
                scene["robots"].setdefault(name_id, new_robot()).update(tool_mm=value[:3], r_deg=value[3] if len(value) > 3 else None)
        elif group == "robots" and part in ROBOT_PARTS:
            scene["robots"].setdefault(name_id, new_robot())[ROBOT_PARTS[part]] = value
    return scene
