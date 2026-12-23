"""The M1 Pro's arm for the drawing: its two joint angles at a tool point, and keys along a straight tool line.

Standard library only. The angles come from control/arm_reach.py (the two-link model that gave the
robot's own J1 and J2 to 0.01 deg on 17 Nov). Between two logged points the arm is DRAWN on the
straight line the robot was sent along, with the time shared by distance: that is a drawing, not a
measurement of where the arm was.
"""

from __future__ import annotations

import math
from typing import Any

from ..control.arm_reach import ArmReach

Keys = list[list[Any]]  # [[t_s, value], ...]


def arm_from_layout(layout: dict[str, Any]) -> ArmReach | None:
    """The arm of the layout's SCARA robot (links_mm, arm_side), or None when the layout has none."""
    for robot in layout.get("robots", []):
        links = robot.get("links_mm")
        if robot.get("kind") == "scara" and links and None not in links:
            return ArmReach(float(links[0]), float(links[1]), robot.get("arm_side", "left") == "left", 180.0)
    return None


def scara_joints(arm: ArmReach | None, x_mm: float, y_mm: float) -> list[float] | None:
    """[J1, J2] in degrees at the tool point, or None when there is no arm or the links cannot reach it."""
    joints = arm.joints_deg(x_mm, y_mm) if arm is not None else None
    return None if joints is None else [round(joints[0], 2), round(joints[1], 2)]


def line_keys(arm: ArmReach | None, start_xyzr: list[float], end_xyzr: list[float], t0_s: float, t1_s: float,
              step_mm: float = 15.0) -> tuple[Keys, Keys]:
    """(pose keys, joint keys) for one straight tool line from t0 to t1. The pose is linear in time, so its two
    ends are enough; the joints are not, so they get a key every step_mm of the way in x and y."""
    start, end = [float(value) for value in start_xyzr], [float(value) for value in end_xyzr]
    pose_keys = [[round(t0_s, 3), start], [round(t1_s, 3), end]]
    steps = max(1, math.ceil(math.hypot(end[0] - start[0], end[1] - start[1]) / step_mm))
    joint_keys = []
    for step in range(steps + 1):
        share = step / steps
        joints = scara_joints(arm, start[0] + share * (end[0] - start[0]), start[1] + share * (end[1] - start[1]))
        if joints is not None:
            joint_keys.append([round(t0_s + share * (t1_s - t0_s), 3), joints])
    return pose_keys, joint_keys


def path_keys(arm: ArmReach | None, start_xyzr: list[float], targets: list[list[float]], t0_s: float, t1_s: float,
              step_mm: float = 15.0) -> tuple[Keys, Keys]:
    """line_keys for a chain of straight moves that begins at t0 and ends at t1: each move gets the share of
    the time that its length has of the whole way (equal shares when nothing moves in x, y or z)."""
    points = [start_xyzr, *targets]
    lengths = [math.dist(a[:3], b[:3]) for a, b in zip(points, points[1:])]
    whole = sum(lengths)
    pose_keys: Keys = []
    joint_keys: Keys = []
    begin_s = t0_s
    for index, length in enumerate(lengths):
        share = length / whole if whole > 0 else 1 / len(lengths)
        end_s = t1_s if index == len(lengths) - 1 else begin_s + share * (t1_s - t0_s)
        poses, joints = line_keys(arm, points[index], points[index + 1], begin_s, end_s, step_mm)
        pose_keys += poses
        joint_keys += joints
        begin_s = end_s
    return pose_keys, joint_keys
