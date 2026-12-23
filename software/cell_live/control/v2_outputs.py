"""The output test of the V2 cell: one command for one conveyor output. Standard library only; nothing is sent here.

For the first hours on the rebuilt cell: which level runs the long conveyor, which way it turns, how fast, and which
output really turns Belt B round. The operator sets ONE output of a conveyor to a level and watches; idle_stop.py
sends the command, and only while no run is active. Allowed by the user with the teacher's approval for both robots
on this cell (3 Dec 2026).

- Only the outputs that the v2 settings name for a conveyor: its start-and-stop output, its direction output and,
  for the long conveyor, its speed output. Never an output of a gripper, never a move, never enabling.
- M1 Pro: DOExecute(channel, level). Nova 2 (V4 controller): DOInstant(channel, level) and AOInstant(channel, volts),
  the immediate commands of Dobot's TCP-IP-Python-V4 dobot_api.py.
- Nothing goes to the Nova 2 before nova.teacher_approval holds the teacher's name and a date, and no speed before
  v2.long_speed_ao_max_v says how many volts the conveyor's speed input may get.
"""

from __future__ import annotations

from typing import Any

from ..v2_cell import ROBOTS, is_v2
from .gate import looks_like_approval
from .v2_belts import DO_RANGE

OUTPUTS = {  # name -> (settings prefix, key of its channel, kind, what it is)
    "belt_a_run": ("belt_a", "run_do", "DO", "Belt A (candy) start and stop"),
    "belt_a_dir": ("belt_a", "dir_do", "DO", "Belt A (candy) direction"),
    "belt_b_run": ("belt_b", "run_do", "DO", "Belt B (cards) start and stop"),
    "belt_b_dir": ("belt_b", "dir_do", "DO", "Belt B (cards) direction"),
    "long_run": ("long", "run_do", "DO", "Long conveyor start and stop"),
    "long_dir": ("long", "dir_do", "DO", "Long conveyor direction"),
    "long_speed": ("long", "speed_ao", "AO", "Long conveyor speed"),
}
AO_RANGE = (1, 2)
AO_LIMIT_V = 10.0  # the most an analog output of the controller gives (dobot_api.py: voltage [0, 10])


def _value(config: Any, section: str, key: str) -> Any:
    return ((config.raw.get(section) or {}).get(key) or {}).get("value")


def _whole(value: Any, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def output_command(config: Any, name: Any, value: Any) -> tuple[str, str, str, list[str]]:
    """(robot id, command text, words, problems). With problems nothing may be sent: robot and command are ''."""
    if name not in OUTPUTS:
        return "", "", "", [f"unknown output {name!r}: choose from {', '.join(OUTPUTS)}"]
    if not is_v2(config):
        return "", "", "", ["the V2 cell is not selected (cell.layout): its output test is not used"]
    prefix, channel_key, kind, what = OUTPUTS[name]
    robot, channel, problems = _value(config, "v2", f"{prefix}_robot"), _value(config, "v2", f"{prefix}_{channel_key}"), []
    if robot not in ROBOTS:
        problems.append(f"v2.{prefix}_robot is not set: which robot's output this is")
    if not _whole(channel, *(DO_RANGE if kind == "DO" else AO_RANGE)):
        problems.append(f"v2.{prefix}_{channel_key} is not set")
    if kind == "DO" and (isinstance(value, bool) or value not in (0, 1)):
        problems.append("the level must be 0 or 1")
    if robot == "m1pro" and kind == "DO" and channel in (config.value("dobot", "vacuum_do"), config.value("dobot", "blow_do")):
        problems.append(f"v2.{prefix}_{channel_key} = {channel} is an output of the gripper (dobot.vacuum_do, dobot.blow_do): not a conveyor")
    if robot == "nova2" and not looks_like_approval(_value(config, "nova", "teacher_approval")):
        problems.append("nova.teacher_approval is not set: enter the teacher's name and the date on the Settings screen "
                        "before anything is sent to the Nova 2")
    if kind == "AO":
        problems += _speed_problems(config, robot, value)
    if problems:
        return "", "", "", problems
    if kind == "AO":
        return robot, f"AOInstant({channel},{float(value):.2f})", f"{what}: AO{channel} = {float(value):.2f} V", []
    command = f"DOInstant({channel},{value})" if robot == "nova2" else f"DOExecute({channel},{value})"
    return robot, command, f"{what}: {ROBOTS[robot]} DO{channel} = {value}", []


def _speed_problems(config: Any, robot: Any, value: Any) -> list[str]:
    if robot == "m1pro":
        return ["a speed output on the M1 Pro is not supported: the long conveyor's speed is on the Nova 2"]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ["the speed must be a number of volts"]
    limit = _value(config, "v2", "long_speed_ao_max_v")
    if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not 0 < limit <= AO_LIMIT_V:
        return ["v2.long_speed_ao_max_v is not set: the highest voltage the conveyor's speed input may get "
                "(ask who built its interface board), from 0 to 10"]
    return [] if 0 <= value <= limit else [f"the speed must be from 0 to {limit:g} V (v2.long_speed_ao_max_v)"]
