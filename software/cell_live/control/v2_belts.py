"""Which outputs the switch of a small conveyor of the V2 cell sets. Standard library only; nothing is sent here.

On the rebuilt cell the two small conveyors run as soon as they have power: the M1 Pro's outputs "Stop Conveyor 1"
and "Stop Conveyor 2" are off then (lab, 3 Dec 2026). So the console has one switch per small conveyor (decided by
Sazzad at the lab, 3 Dec 2026). This file only works out the levels from the v2 settings; idle_stop.py
sends them, and only while no run is active.

- Run: the conveyor's direction output to its forward level first (when that level is set), then its run level.
- Stop: the other level of its start-and-stop output. Its direction is left alone.
- Only outputs of the M1 Pro. The long conveyor is on the Nova 2's outputs, and nothing is ever sent to the Nova 2.
"""

from __future__ import annotations

from typing import Any

from ..v2_cell import is_v2

BELTS = {"belt_a": "Belt A (candy)", "belt_b": "Belt B (cards)"}
ACTIONS = ("stop", "run")
DO_RANGE = (1, 24)
LONG_NOTE = ("the long conveyor is not switched by this: it is on the Nova 2's outputs. The SOFTWARE STOP stops it once "
             "v2.long_run_on_value is entered, and so does its own Stop on the Run screen; otherwise use the physical emergency stop or its power supply")
Outputs = list[tuple[int, int, str]]  # (channel, level, words)


def _value(config: Any, key: str) -> Any:
    return ((config.raw.get("v2") or {}).get(key) or {}).get("value")


def _channel(config: Any, key: str, problems: list[str]) -> int | None:
    """An output of the M1 Pro that a conveyor may use: set, in range and not one of the gripper's."""
    channel = _value(config, key)
    gripper = [config.value("dobot", name) for name in ("vacuum_do", "blow_do")]
    if not (isinstance(channel, int) and not isinstance(channel, bool) and DO_RANGE[0] <= channel <= DO_RANGE[1]):
        problems.append(f"v2.{key} is not set")
        return None
    if channel in gripper:
        problems.append(f"v2.{key} = {channel} is an output of the gripper (dobot.vacuum_do, dobot.blow_do): not a conveyor")
        return None
    return channel


def belt_outputs(config: Any, belt: str, action: str) -> tuple[Outputs, list[str]]:
    """The outputs to set for one small conveyor, in order, and why it cannot be switched (then nothing is sent)."""
    if belt not in BELTS or action not in ACTIONS:
        return [], [f"unknown conveyor or action: {belt!r}, {action!r}"]
    if not is_v2(config):
        return [], ["the V2 cell is not selected (cell.layout): its conveyor switches are not used"]
    name, problems = BELTS[belt], []
    if _value(config, f"{belt}_robot") != "m1pro":
        return [], [f"v2.{belt}_robot is not m1pro: {name} is switched only through the M1 Pro, and nothing is sent to the Nova 2"]
    run_do, run_level = _channel(config, f"{belt}_run_do", problems), _value(config, f"{belt}_run_on_value")
    if run_level not in (0, 1):
        problems.append(f"v2.{belt}_run_on_value is not set: which level runs {name} is not known")
    if problems:
        return [], problems
    if action == "stop":
        return [(run_do, 1 - run_level, f"{name} stopped")], []
    outputs: Outputs = []
    forward = _value(config, f"{belt}_dir_forward_value")
    if forward in (0, 1) and _value(config, f"{belt}_dir_do") is not None:  # direction first, as the V1 run did
        dir_do = _channel(config, f"{belt}_dir_do", problems)
        if dir_do is None or dir_do == run_do:
            return [], problems or [f"v2.{belt}_dir_do and v2.{belt}_run_do are the same output"]
        outputs.append((dir_do, forward, f"{name} direction forward"))
    return outputs + [(run_do, run_level, f"{name} runs")], []


def stop_outputs(config: Any) -> tuple[Outputs, list[str]]:
    """Both small conveyors to their stop level, for the SOFTWARE STOP; and what is left out, in words."""
    outputs, left_out = [], []
    for belt, name in BELTS.items():
        found, problems = belt_outputs(config, belt, "stop")
        outputs += found
        left_out += [f"{name} not stopped: {problem}" for problem in problems]
    return outputs, left_out
