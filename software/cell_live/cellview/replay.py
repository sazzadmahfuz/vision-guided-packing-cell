"""A HARDWARE RUN log as a timeline that the views can play again. Standard library only.

The log says when a straight move was sent and when the robot reported that the queued moves had
ended. Between those two times the arm is DRAWN along the lines it was sent on, the time shared by
distance; where it really was at each instant was not recorded. Everything else changes exactly at
the time of its log row: the step, the vacuum, what the cup holds, the object belt, the box, the
objects of the last picture. Rows that say nothing a view shows are counted and left out.
A log is never changed, and nothing is sent to a robot.
"""

from __future__ import annotations

import re
from typing import Any

from .arm import path_keys, scara_joints
from .log_rows import LogReader
from .timeline import SENSOR_UNKNOWN, Timeline

ROBOT = "m1pro"  # the robot whose commands a run log holds
DRAWN = "positions between logged rows are drawn, not measured"
HARDWARE_BANNER = "# HARDWARE RUN"  # how control/runlog.py begins the first line of a real run's log
ROW_PROBLEMS = (ValueError, KeyError, IndexError, TypeError, AttributeError)  # a damaged row is skipped, never raised


def replay_label(name: str, banner: str) -> str:
    """Only a log whose first line says so is called a HARDWARE RUN."""
    return f"REPLAY of HARDWARE RUN {name}" if banner.startswith(HARDWARE_BANNER) else f"REPLAY of {name} (not a HARDWARE RUN log)"


def _write(timeline: Timeline, reader: LogReader, t_s: float) -> None:
    """Every track that holds its value; Timeline.set keeps a key only when the value changed."""
    timeline.set("run", t_s, reader.run)
    timeline.set(f"robots.{ROBOT}.target", t_s, reader.target)
    timeline.set(f"robots.{ROBOT}.holding", t_s, reader.holding)
    timeline.set(f"robots.{ROBOT}.vacuum", t_s, reader.vacuum)
    timeline.set(f"robots.{ROBOT}.action", t_s, reader.action)
    timeline.set("conveyors.object_belt", reader.belt_s, reader.belt)
    timeline.set("box", t_s, reader.box)
    timeline.set("objects", t_s, reader.objects)


def _arrive(timeline: Timeline, arm: Any, arrival: tuple[float, float, list[float] | None, list[list[float]]]) -> None:
    sent_s, arrived_s, before, targets = arrival
    if before is None:  # the first arrival of the log: where the arm came from is not in it
        joints = scara_joints(arm, targets[-1][0], targets[-1][1])
        timeline.ramp(f"robots.{ROBOT}.pose", [[arrived_s, targets[-1]]])
        timeline.ramp(f"robots.{ROBOT}.joints", [[arrived_s, joints]] if joints else [])
        return
    pose_keys, joint_keys = path_keys(arm, before, targets, sent_s, arrived_s)
    timeline.ramp(f"robots.{ROBOT}.pose", pose_keys)  # its first key holds the arm still until the move was sent
    timeline.ramp(f"robots.{ROBOT}.joints", joint_keys)


def timeline_from_log(layout: dict[str, Any], name: str, banner: str, rows: list[dict[str, Any]], arm: Any) -> dict[str, Any]:
    """The timeline of README.md for one run log. banner and rows as analysis/run_times.read_rows gives them;
    arm: the M1 Pro's ArmReach for the joint angles (None: no joint track). Never raises on a log row."""
    boxes = re.search(r"boxes requested (\d+)", banner or "")
    reader, timeline = LogReader(layout, int(boxes.group(1)) if boxes else 0), Timeline()
    _write(timeline, reader, 0.0)
    for conveyor in layout.get("conveyors", []):
        if conveyor["id"] != "object_belt":
            words = conveyor.get("not_observable") or "not in the run log"
            timeline.set(f"conveyors.{conveyor['id']}", 0.0, {"running": None, "words": words, "state": "NOT_OBSERVABLE"})
    for sensor in layout.get("sensors", []):
        timeline.set(f"sensors.{sensor['id']}", 0.0, dict(SENSOR_UNKNOWN, words=sensor.get("not_observable") or "not in the run log"))
    used, end_s = 0, 0.0
    for row in rows:
        try:
            took = reader.feed(row)
        except ROW_PROBLEMS:
            continue
        end_s = max(end_s, reader.now_s)
        if took:
            used += 1
            if reader.arrival is not None:
                _arrive(timeline, arm, reader.arrival)
            _write(timeline, reader, reader.now_s)
    notes = [DRAWN, f"{used} of {len(rows)} log rows are used; the others say nothing that the view shows",
             "the arm is drawn on the straight lines it was sent along, from the time a move was sent to the time the robot "
             "reported the end of its queued moves, the time shared by distance",
             "before its first arrival the arm is drawn where it first arrived",
             "the object belt follows the log rows 'object belt running' and 'object belt commanded off'; that the belt "
             "really ran is not in the log"]
    return timeline.to_dict(name=name, label=replay_label(name, banner or ""), kind="replay", banner=banner or "",
                            duration_s=end_s, layout=layout, rows_read=len(rows), rows_used=used, notes=notes)
