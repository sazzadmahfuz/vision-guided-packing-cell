"""Settings screen: read live_config.json and save the lab fields, validated. Standard library only.

Only the lab fields can be changed (the ones that were CONFIRM when the console was built, the
object belt outputs added with the 17 Nov wiring, and the layout the Cell view draws). A save
must bring a new source, and a status that is not CONFIRM (unless the value is null). The edited
file must pass the LiveConfig loader; the old file is kept as live_config.json.bak.
Choton's settings.json is never written: it belongs to his folder.
"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path
from typing import Any, Callable

from .cellview.layout import LAYOUT_NAMES
from .control.gate import BOX_RESTART_MODES, looks_like_approval
from .live_config import ALLOWED_STATUS, LiveConfig, LiveConfigError, load_live_config
from .v2_cell import is_v2

# The three levels of the V1 object belt. Unset, they keep the V1 cycle from being armed on the rebuilt cell
# (tests/test_rewired_cell_lock.py). On 3 Dec 2026 they were filled in at the V2 cell, twice, because this screen
# counted them as still CONFIRM: on the V2 cell they are not lab fields and not counted.
V1_RUN_LOCK = ("dobot.belt_on_value", "dobot.belt_dir_forward_value", "dobot.belt_enable_on_value")
V1_RUN_LOCK_WHY = ("it belongs to the V1 cycle of the old wiring and the V2 run does not use it. It stays unset while "
                   "cell.layout names the V2 cell: unset, it keeps the V1 cycle from being armed on the rebuilt cell")


def v1_locked(config: LiveConfig, name: str) -> bool:
    return name in V1_RUN_LOCK and is_v2(config)


def unknowns(config: LiveConfig) -> list[str]:
    """Every CONFIRM entry that is a thing to find out for the cell in use (on the V2 cell: not the V1 lock)."""
    return [name for name in config.unknowns() if not v1_locked(config, name)]

LAB_FIELDS: dict[str, tuple] = {  # section.key -> type rule
    "dobot.speed_percent": ("int", 1, 100),
    "control.speed_percent_max": ("int", 1, 100),
    "dobot.teacher_approval": ("approval",),
    "camera.index": ("int", 0, 9),
    "dobot.belt_on_value": ("int", 0, 1),
    "dobot.box_belt_do": ("int", 1, 24),
    "dobot.belt_dir_do": ("int", 1, 24),
    "dobot.belt_dir_forward_value": ("int", 0, 1),
    "dobot.belt_enable_do": ("int", 1, 24),
    "dobot.belt_enable_on_value": ("int", 0, 1),
    "dobot.do_bit_order": ("text",),
    "dobot.feedback_readable_while_held": ("bool",),
    "control.box_wait_timeout_s": ("number", 1, 3600),
    "control.box_leave_timeout_s": ("number", 1, 3600),
    "control.feed_stop_y_mm": ("number", -400, 400),
    "belts.box_restart": ("choice", BOX_RESTART_MODES),
    "arduino.serial_port": ("text",),
    "arduino.baud": ("int", 300, 2_000_000),
    "arduino.status_command": ("text",),
    "arduino.sensor_active_level": ("int", 0, 1),
    "nova.ip": ("text",),
    "nova.controller": ("choice", ("V3", "V4")),
    "cell.layout": ("choice", LAYOUT_NAMES),
    "v2.long_speed_ao": ("int", 1, 2),
    "v2.long_speed_ao_max_v": ("number", 0, 10),
    "v2.long_speed_ao_v": ("number", 0, 10),
    "nova.teacher_approval": ("approval",),
    "v2.run_stage": ("choice", ("conveyors", "m1_hover", "m1_card", "nova_hover", "nova_park")), "v2.nova_park_joints": ("text",), "v2.nova_tool_rxryrz_deg": ("text",), "v2.long_band_v_min_px": ("int", 0, 720), "v2.long_band_v_max_px": ("int", 0, 720),
    "v2.m1_lid_dx_mm": ("number", -30, 30), "v2.m1_lid_dy_mm": ("number", -30, 30), "v2.m1_turn_sign": ("int", -1, 1), "v2.m1_tool_r_deg": ("number", -360, 360),
    "v2.heights_from": ("choice", ("taught", "camera")), "v2.pick_press_mm": ("number", 0, 10), "v2.place_clear_mm": ("number", 0, 60),
    "v2.m1_floor_z_mm": ("number", 0, 245), "v2.nova_floor_z_mm": ("number", -200, 900),
    "v2.candy_by": ("choice", ("hand", "arm")), "v2.card_by": ("choice", ("hand", "arm")), "v2.lid_by": ("choice", ("hand", "arm")),
    "v2.nova_vacuum_tool_do": ("int", 1, 2), "v2.nova_release_tool_do": ("int", 1, 2), "nova.workspace_limits_mm": ("text",),
    "v2.candy_gap_x_mm": ("number", -150, 150), "v2.candy_gap_y_mm": ("number", -150, 150),
    "v2.nova_speed_percent": ("int", 1, 100), "v2.feed_cycles": ("int", 1, 5), "v2.pick_check": ("choice", ("on", "off")),
    "v2.candy_long_side": ("choice", ("across", "along", "as_it_lies")), "v2.nova_turn_sign": ("int", -1, 1),
    "v2.nova_tool_dx_mm": ("number", -40, 40), "v2.nova_tool_dy_mm": ("number", -40, 40),
    **{f"v2.m1_{_key}_mm": ("number", 0, 245) for _key in ("travel_z", "card_pick_z", "card_place_z", "lid_pick_z", "lid_place_z")},
    **{f"v2.m1_lid_{_what}_z_{_colour}_mm": ("number", 0, 245) for _what in ("pick", "place") for _colour in ("green", "blue", "pink", "red")},
    "vision.box_colour_lib": ("text",),
    "v2.calib3d_m1_file": ("text",), "v2.calib3d_nova_file": ("text",),  # the Calibration tab names the file it saved
    **{f"v2.nova_{_key}_mm": ("number", -200, 900) for _key in ("travel_z", "candy_pick_z", "candy_place_z")},
    **{f"v2.{_robot}_park_{_axis}_mm": ("number", -900, 900) for _robot in ("m1", "nova") for _axis in ("x", "y")},
    "v2.m1_arm_side": ("choice", ("left", "right")), "v2.m1_hover_z_mm": ("number", 100, 245),
    "v2.m1_speed_percent": ("int", 1, 100), "v2.m1_hover_wait_s": ("number", 0, 30),
    "v2.box_travel_timeout_s": ("number", 1, 600), "v2.feed_timeout_s": ("number", 1, 600), "v2.settle_s": ("number", 0, 10),
    "v2.feed_frames": ("int", 1, 30), "v2.box_out_extra_s": ("number", 0, 60),
    "nova.speed_cap_percent": ("int", 1, 100),
}
V2_ROBOT = ("choice", ("m1pro", "nova2"))  # the V2 cell: the final I/O list, typed in at the lab
for _prefix in ("long", "belt_a", "belt_b"):
    LAB_FIELDS.update({f"v2.{_prefix}_robot": V2_ROBOT, f"v2.{_prefix}_run_do": ("int", 1, 24), f"v2.{_prefix}_run_on_value": ("int", 0, 1),
                       f"v2.{_prefix}_dir_do": ("int", 1, 24), f"v2.{_prefix}_dir_forward_value": ("int", 0, 1)})
for _zone in ("candy", "card"):  # the part of the camera picture in which an item counts as ready (control/v2_steps.py)
    LAB_FIELDS.update({f"v2.{_zone}_zone_{_edge}_px": ("int", 0, 1920) for _edge in ("u_min", "v_min", "u_max", "v_max")})
for _prefix in ("sensor_nova", "sensor_m1"):
    LAB_FIELDS.update({f"v2.{_prefix}_robot": V2_ROBOT, f"v2.{_prefix}_di": ("int", 1, 24), f"v2.{_prefix}_active_value": ("int", 0, 1)})


def check_type(rule: tuple, value: Any) -> str:
    """'' if the value fits the rule; otherwise why not. null is always allowed (status CONFIRM)."""
    if value is None:
        return ""
    kind = rule[0]
    if kind in ("int", "number"):
        whole = isinstance(value, int) and not isinstance(value, bool)
        number = whole or (kind == "number" and isinstance(value, float))
        if not number:
            return f"must be a {'whole number' if kind == 'int' else 'number'}"
        if not rule[1] <= value <= rule[2]:
            return f"must be from {rule[1]} to {rule[2]}"
    elif kind == "bool" and not isinstance(value, bool):
        return "must be true or false"
    elif kind == "text" and not (isinstance(value, str) and value.strip()):
        return "must be a non-empty text"
    elif kind == "approval" and not looks_like_approval(value):
        return "must hold the teacher's name and the date, for example 'Name, 2026-11-17'"
    elif kind == "choice" and value not in rule[1]:
        return f"must be one of {list(rule[1])}"
    return ""


def format_config(raw: dict[str, Any]) -> str:
    """The same layout as the committed file: one entry per line."""
    lines = ["{"]
    sections = list(raw.items())
    for index, (section, entries) in enumerate(sections):
        comma = "," if index < len(sections) - 1 else ""
        if section.startswith("_"):
            lines.append(f"  {json.dumps(section)}: {json.dumps(entries, ensure_ascii=False)}{comma}")
            continue
        lines.append(f"  {json.dumps(section)}: {{")
        items = list(entries.items())
        for position, (key, entry) in enumerate(items):
            inner = "," if position < len(items) - 1 else ""
            lines.append(f"    {json.dumps(key)}: {json.dumps(entry, ensure_ascii=False)}{inner}")
        lines.append(f"  }}{comma}")
    lines.append("}")
    return "\n".join(lines) + "\n"


class ConfigStore:
    def __init__(self, config_source: Callable[[], LiveConfig]) -> None:
        self.config_source = config_source

    def describe(self) -> dict[str, Any]:
        config = self.config_source()
        entries = []
        for section, keys in config.raw.items():
            if section.startswith("_"):
                continue
            for key, entry in keys.items():
                name = f"{section}.{key}"
                rule = LAB_FIELDS.get(name)
                entries.append({"section": section, "key": key, **entry, "editable": rule is not None and not v1_locked(config, name),
                                "type": rule[0] if rule else None,
                                "choices": list(rule[1]) if rule and rule[0] == "choice" else None})
        return {"file": str(config.path), "entries": entries, "allowed_status": list(ALLOWED_STATUS),
                "unconfirmed": unknowns(config)}

    def save(self, body: dict[str, Any]) -> dict[str, Any]:
        """Apply one edit to the file as it is on disk now, so changes made to the file after the
        backend loaded it are kept (the backend's own copy may be older)."""
        try:
            config = load_live_config(self.config_source().path)
        except LiveConfigError as error:
            return {"saved": False, "problems": [f"live_config.json on disk does not load: {error}"]}
        section, key = body.get("section"), body.get("key")
        name = f"{section}.{key}"
        problems = []
        rule = LAB_FIELDS.get(name)
        if rule is None:
            return {"saved": False, "problems": [f"{name} is not a lab field: it cannot be changed from the UI"]}
        if v1_locked(config, name) and body.get("value") is not None:
            return {"saved": False, "problems": [f"{name} is not changed on the V2 cell: {V1_RUN_LOCK_WHY}"]}
        old = config.raw[section][key]
        value, status, source = body.get("value"), body.get("status"), (body.get("source") or "").strip()
        problem = check_type(rule, value)
        if problem:
            problems.append(f"{name} {problem}")
        if status not in ALLOWED_STATUS:
            problems.append(f"status must be one of {list(ALLOWED_STATUS)}")
        elif value is not None and status == "CONFIRM":
            problems.append("a value from the lab needs a status other than CONFIRM (for example VERIFIED)")
        if not source or source == old["source"]:
            problems.append("write where the value comes from (new source, for example 'lab 17 Nov, Rashmika')")
        if problems:
            return {"saved": False, "problems": problems}
        raw = copy.deepcopy(config.raw)
        raw[section][key] = {"value": value, "unit": old["unit"], "source": source, "status": status if value is not None else "CONFIRM"}
        try:
            LiveConfig(raw, config.path)
        except LiveConfigError as error:
            return {"saved": False, "problems": [str(error)]}
        backup = Path(str(config.path) + ".bak")
        shutil.copy2(config.path, backup)
        Path(config.path).write_text(format_config(raw), encoding="utf-8")
        return {"saved": True, "entry": name, "backup": backup.name, "problems": []}
