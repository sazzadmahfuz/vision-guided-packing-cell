"""The real cell as it is now, as one scene. Standard library only. Read-only: it uses what the checks, the run and
the camera have already read, and sends nothing.

- M1 Pro: tool position and turn from the feedback check, the two joint angles worked out from it; "old" when the
  reading is older than three check intervals. Target, action and what the cup holds come from the rows of the
  active run (the reader of the replay), the vacuum from the robot's own output bit.
- Nova 2: its tool position from its feedback check, moved into the cell frame with the layout's base pose.
- Conveyors and sensors: only what an output or input bit says. A level whose meaning is not confirmed gives
  running = null and the raw bit in words; a device with no link to this PC says so. Nothing is guessed.
- Box: at the layout's box slot while the run says a box is there, else none. Objects: the camera's detections.
"""

from __future__ import annotations

import math
from typing import Any

from .arm import arm_from_layout, scara_joints
from .log_rows import BOX_IS_THERE, LogReader
from .timeline import BOX_NONE, run_value

LABEL = "LIVE: the real cell"
STALE_INTERVALS = 3  # a reading older than this many check intervals is old (as checks/__init__.py does for the outputs)
FEEDBACK = {"m1pro": ("dobot_feedback", "pose_xyzr", "digital_outputs_on", "digital_inputs_on"),
            "nova2": ("nova_feedback", "pose_mm_deg", "outputs_on", "digital_inputs")}  # check id and its data keys
READABLE = ("OK", "WARN")
NOT_PROOF = "commanded state only, not proof that the belt runs"


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _channels(value: Any) -> list[int] | None:
    """The channels that are on, from a list of channels or from the bits of a number (bit 0 = channel 1)."""
    if isinstance(value, int) and not isinstance(value, bool):
        return [channel for channel in range(1, 65) if value >> (channel - 1) & 1]
    return list(value) if isinstance(value, list) else None


def _bits(checks: dict[str, Any]) -> dict[str, dict[str, list[int] | None]]:
    """Per robot whose feedback is readable: the output and input channels that are on."""
    bits = {}
    for robot, (check_id, _pose, outputs, inputs) in FEEDBACK.items():
        check = checks.get(check_id) or {}
        if check.get("state") in READABLE:
            data = check.get("data") or {}
            bits[robot] = {"DO": _channels(data.get(outputs)), "DI": _channels(data.get(inputs))}
    return bits


def _level(row: dict[str, Any], checks: dict[str, Any], bits: dict[str, Any]) -> int | None:
    """The level of one io row as the robot reports it, or None when it cannot be read."""
    if row.get("check"):
        check = checks.get(row["check"]) or {}
        level = (check.get("data") or {}).get("commanded_level")
        return level if check.get("state") == "OK" and level in (0, 1) else None
    on = (bits.get(row.get("robot")) or {}).get(row.get("kind"))
    return None if on is None or row.get("channel") is None else int(row["channel"] in on)


def _raw(row: dict[str, Any], level: int | None) -> str:
    name = f"{row.get('kind')}{row.get('channel') if row.get('channel') is not None else '?'}"
    return f"{name} not readable" if level is None else f"{name} {'ON' if level else 'OFF'}"


def _old(check: dict[str, Any], now_s: float) -> bool:
    checked_at, interval_s = check.get("checked_at"), check.get("interval_s") or 0
    return _number(checked_at) and interval_s > 0 and now_s - checked_at > STALE_INTERVALS * interval_s


def _robot(robot: dict[str, Any], layout: dict[str, Any], checks: dict[str, Any], bits: dict[str, Any], now_s: float) -> dict[str, Any]:
    check_id, pose_key, _outputs, _inputs = FEEDBACK.get(robot["id"], ("", "", "", ""))
    check = checks.get(check_id) or {}
    data = check.get("data") or {}
    pose = data.get(pose_key) if check.get("state") in READABLE else None
    scene = {"tool_mm": None, "r_deg": None, "joints_deg": None, "target_mm": None, "holding": None, "vacuum": "unknown",
             "action": "", "state": check.get("state") or "UNKNOWN", "old": False}
    if isinstance(pose, list) and len(pose) >= 4 and all(_number(value) for value in pose[:3]):
        turn = math.radians(robot.get("base_deg") or 0)  # the robot's own frame -> the cell frame
        base = robot.get("base_mm") or [0, 0]
        x_mm = base[0] + pose[0] * math.cos(turn) - pose[1] * math.sin(turn)
        y_mm = base[1] + pose[0] * math.sin(turn) + pose[1] * math.cos(turn)
        r_deg = pose[-1] + (robot.get("base_deg") or 0) if _number(pose[-1]) else None
        scene.update(tool_mm=[round(x_mm, 2), round(y_mm, 2), pose[2]], r_deg=r_deg, old=_old(check, now_s))
        if robot.get("kind") == "scara":
            scene["joints_deg"] = scara_joints(arm_from_layout(layout), x_mm, y_mm)
        elif isinstance(data.get("joints_deg"), list) and all(_number(value) for value in data["joints_deg"]):
            scene["joints_deg"] = list(data["joints_deg"])
    gripper = next((row for row in layout.get("io", []) if row.get("id") in (f"{robot['id']}.vacuum", f"{robot['id']}.gripper")), {})
    level = _level(gripper, checks, bits) if gripper else None
    if level is not None and gripper.get("on_level") is not None:
        scene["vacuum"] = "on" if level == gripper["on_level"] else "off"
    return scene


def _conveyor(conveyor: dict[str, Any], layout: dict[str, Any], checks: dict[str, Any], bits: dict[str, Any]) -> dict[str, Any]:
    if conveyor.get("not_observable"):
        return {"running": None, "words": conveyor["not_observable"], "state": "NOT_OBSERVABLE"}
    rows = {row["id"].rsplit(".", 1)[-1]: row for row in layout.get("io", []) if row.get("device") == conveyor["id"]}
    run = rows.get("run")
    if run is None or not run.get("check"):  # a draft channel, or none: the raw bits and nothing more
        devices = [conveyor["id"]] if rows else conveyor.get("io_unknown") or []
        texts = [f"{device}: " + ", ".join(_raw(row, _level(row, checks, bits)) for row in layout.get("io", []) if row.get("device") == device)
                 for device in devices]
        words = ("; ".join(texts) + " (levels not confirmed on the cell)") if texts else "no output of this conveyor is known"
        if not rows and devices:
            words += f"; which of {' and '.join(devices)} switches this conveyor is not known"
        return {"running": None, "words": words, "state": "UNKNOWN"}
    level, name = _level(run, checks, bits), f"DO{run.get('channel')}"
    if level is None:
        check = checks.get(run["check"]) or {}
        return {"running": None, "words": check.get("detail") or f"{name} cannot be read", "state": check.get("state") or "UNKNOWN"}
    if run.get("on_level") is None:
        return {"running": None, "state": "UNKNOWN",
                "words": f"{name} commanded {'ON' if level else 'OFF'}; what that level does is not confirmed on the rewired cell"}
    if level != run["on_level"]:
        return {"running": False, "words": f"commanded off ({name} = {level}); {NOT_PROOF}", "state": "OK"}
    enable = rows.get("enable")
    if enable is not None:
        enabled, enable_name = _level(enable, checks, bits), f"DO{enable.get('channel')}"
        if enabled is None or enable.get("on_level") is None:
            return {"running": None, "state": "UNKNOWN",
                    "words": f"{name} commanded to run, but the enable output {enable_name} is not confirmed or not readable"}
        if enabled != enable["on_level"]:
            return {"running": False, "words": f"{name} commanded to run, but {enable_name} = {enabled}: not enabled", "state": "OK"}
    return {"running": True, "words": f"commanded to run ({name} = {level}); {NOT_PROOF}", "state": "OK"}


def _sensor(sensor: dict[str, Any], layout: dict[str, Any], checks: dict[str, Any], bits: dict[str, Any]) -> dict[str, Any]:
    if sensor.get("not_observable"):
        return {"active": None, "words": sensor["not_observable"]}
    row = next((row for row in layout.get("io", []) if row.get("device") == sensor["id"]), None)
    if row is None:
        return {"active": None, "words": "no input of this sensor is known"}
    names = {robot["id"]: robot.get("name", robot["id"]) for robot in layout.get("robots", [])}
    readers = [row["robot"]] if row.get("robot") else list(names)  # not known which robot reads it: every robot's bit
    texts = [f"{names.get(robot, robot)} {_raw(row, _level({**row, 'robot': robot}, checks, bits))}" for robot in readers]
    level = _level(row, checks, bits) if row.get("robot") else None
    known = level is not None and row.get("on_level") is not None
    doubts = ([] if known else ["level not confirmed on the cell"]) + ([] if row.get("robot") else ["which robot reads it is not known"])
    return {"active": level == row["on_level"] if known else None,
            "words": "; ".join(texts) + (f" ({'; '.join(doubts)})" if doubts else "")}


def _objects(vision: dict[str, Any] | None, box_shown: bool) -> list[dict[str, Any]]:
    objects, counts = [], {}
    for found in (vision or {}).get("detections") or []:
        kind, x_mm, y_mm = found.get("type"), found.get("x_robot"), found.get("y_robot")
        if not (_number(x_mm) and _number(y_mm)) or (box_shown and kind in ("box", "lid")):
            continue  # no robot X/Y; or the box and its lid are already in the scene's box
        counts[kind] = counts.get(kind, 0) + 1
        notes = [words for flag, words in (("edge", "at the edge of the picture"), ("out_of_reach_mm", "out of reach"),
                                           ("out_of_reach_j1_deg", "the arm cannot reach it")) if found.get(flag)]
        objects.append({"id": f"{kind}_{counts[kind]}", "type": kind, "color": found.get("color"), "x_mm": x_mm, "y_mm": y_mm,
                        "angle_deg": found.get("angle") if _number(found.get("angle")) else None,
                        "usable": not found.get("edge") and bool(found.get("reachable", True)), "note": "; ".join(notes)})
    return objects


def _reader(layout: dict[str, Any], run: dict[str, Any] | None) -> LogReader | None:
    """The rows of the active run, read as the replay reads a log; None when no run is active."""
    if not run or (run.get("state") or "IDLE") == "IDLE" or run.get("finished"):
        return None
    reader = LogReader(layout, run.get("boxes") or 0)
    for row in run.get("events") or []:
        try:
            reader.feed(row)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            continue
    return reader


def live_scene(layout: dict[str, Any], run: dict[str, Any] | None, components: Any, vision: dict[str, Any] | None,
               now_s: float) -> dict[str, Any]:
    """The scene of README.md for this instant. components: poller.snapshot() (a list of statuses) or the same as a
    dict by check id. A part that is missing gives null and the reason in words; nothing is made up."""
    statuses = components.values() if isinstance(components, dict) else components or []
    checks = {status.get("id"): status for status in statuses if isinstance(status, dict)}
    bits, reader = _bits(checks), _reader(layout, run)
    robots = {robot["id"]: _robot(robot, layout, checks, bits, now_s) for robot in layout.get("robots", [])}
    box = dict(BOX_NONE, contents=[])
    if reader is not None:
        slot = next((zone.get("at_mm") for zone in layout.get("zones", []) if zone.get("id") == "box_slot"), None)
        box = reader.box
        if box["at_mm"] is None and slot and run.get("step") in BOX_IS_THERE:
            box = dict(BOX_NONE, at_mm=list(slot), state="open", contents=list(box["contents"]))
        if "m1pro" in robots:
            robots["m1pro"].update(target_mm=reader.target, action=reader.action, holding=reader.holding)
    state = (run or {}).get("state") or "IDLE"
    notes = ["joint angles of the M1 Pro are worked out from its tool position (two-link model)"]
    if any(robot.get("status") in ("ASSUMED", "CONFIRM") for robot in layout.get("robots", [])):
        notes.append(f"layout {layout.get('name')}: a robot whose base place is not measured is drawn with the draft base pose; "
                     "its height z is in the robot's own frame")
    return {
        "source": {"kind": "live", "label": LABEL, "notes": notes},
        "t_s": now_s,
        "run": run_value(state, (run or {}).get("step"), (run or {}).get("box") or 0, (run or {}).get("boxes") or 0,
                         (run or {}).get("pause_reason") or "", (run or {}).get("fault") or ""),
        "robots": robots,
        "conveyors": {conveyor["id"]: _conveyor(conveyor, layout, checks, bits) for conveyor in layout.get("conveyors", [])},
        "sensors": {sensor["id"]: _sensor(sensor, layout, checks, bits) for sensor in layout.get("sensors", [])},
        "box": box,
        "objects": _objects(vision, box["at_mm"] is not None),
    }
