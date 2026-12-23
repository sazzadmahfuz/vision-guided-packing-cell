"""The safety gate of the calibration drive (v2_mark_run.py), and the facts it asks for. Standard library only.

An arm moves by itself here, so the gate asks for what every arm run of this cell must have: the teacher's approval
for that robot, a speed inside its cap, its workspace limits, its gripper outputs (known, so that they can be switched
off), its travel height and park place, and a robot that answers and stands where the drive can begin. On top of
that: enough places for the mark, each with a checked way; nothing the camera names stands as high as the travel
height where the arm goes; the camera gives fresh pictures with depth and this PC can read the printed codes; and the
operator's hand is on the emergency stop. The calibration in use is NOT asked to be good: this drive makes a new one.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from ..adapters import calib3d, tool_mark
from ..adapters.mark_fit import MIN_MARK_READINGS
from ..adapters.rigid_fit import MIN_PAIRS
from . import calibration_files as files, mark_places, v2_arm_gate, v2_nova_gate
from .calibration_robot import KINDS
from .depth_stream import depth_state
from .gate import GateReport, _is_number
from .v2_gate import V2Facts, _v2, check_operator
from .v2_mark_run import DRIVE_SPEED_PERCENT, drive_spec, drive_speed
from .vision_v2 import ROBOTS, robot_points

CLEAR_MM = 20.0  # SETTING: what must stay free between the travel height and the highest thing the camera names there
FIRST_TIME = ("where the mark sits on the tool is not known yet (first time): after the drive, connect the robot on the Calibration "
              "screen, freeze a picture and touch ONE tape cross with the tool's tip. That gives the mark's height above the tip; "
              "it is saved with the calibration and every later drive needs no cross")
BY_HAND_FIRST = "Calibrate this robot once by hand on the Calibration screen (tape crosses, or the mark read by hand): the drive goes to those places"


def _top(service: Any, spec: Any, key: str) -> tuple[float | None, str]:
    """(z of the highest thing the camera names where this arm may go, in the robot's mm, by the calibration in use;
    why the camera could not look, '' when it did)."""
    latest = getattr(service.vision, "latest", None)
    if spec is None:
        return None, ""
    if not latest:
        return None, "the camera's model gave no picture with names"
    try:
        points, why = robot_points(service.vision, service.config, latest[0], [dict(found) for found in latest[1]], ROBOTS[key])
    except Exception as error:
        return None, str(error) or type(error).__name__
    tops = [point[2] for point in points or [] if point is not None and spec.in_reach(point)]
    return (max(tops) if tops else None), why


def mark_facts(service: Any, key: str) -> dict[str, Any]:
    """What the gate needs to know for this robot's drive. Values only: nothing is sent."""
    config, vision = service.config, service.vision_service
    spec = drive_spec(config, key)
    try:
        content = calib3d.load(config.path_value("v2", f"calib3d_{key}_file"))
    except (ValueError, KeyError, TypeError, AttributeError):
        content = None
    points = mark_places.tip_points(content)
    places, left_out = mark_places.plan(spec, points) if spec is not None and points else ([], [])
    depth, (top, top_why) = depth_state(vision), _top(service, spec, key)
    cv2 = getattr(getattr(getattr(vision, "choton", None), "vision_lib", None), "cv2", None)
    return {"robot": key, "points": len(points), "places": places, "left_out": left_out, "known_mark": files.saved_mark(config, key) is not None,
            "detector": tool_mark.detector_problem(cv2), "camera": "" if depth["available"] else depth["reason"],
            "travel_z_mm": None if spec is None else spec.travel_z_mm, "top_z_mm": top, "top_why": top_why,
            "speed_percent": drive_speed(config, key)}


def check_what(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    marks, name = facts.marks, KINDS[facts.marks["robot"]].name
    notes.append(f"Calibration drive of the {name}: the arm goes to its park place, carries its printed mark (code "
                 f"{tool_mark.MARK_IDS[marks['robot']]}) to {len(marks['places'])} places at its travel height, turning the tool by at most 60 deg, "
                 f"stands still at each for the camera and goes back to its park place. It never goes down and never switches "
                 f"the gripper on; no conveyor moves; speed {marks['speed_percent']} % (never above {DRIVE_SPEED_PERCENT} %). "
                 "Keep everyone out of the arm's reach")


def check_m1_travel(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    travel, park = _v2(facts, "m1_travel_z_mm", problems), (_v2(facts, "m1_park_x_mm", problems), _v2(facts, "m1_park_y_mm", problems))
    low, high = facts.config.value("control", "reach_min_mm"), facts.config.value("control", "reach_max_mm")
    if all(_is_number(value) for value in (*park, low, high)) and not low <= (park[0] ** 2 + park[1] ** 2) ** 0.5 <= high:
        problems.append(f"the park place ({park[0]:g}, {park[1]:g}) is not {low:g} to {high:g} mm from the M1 Pro's axis")
    if _is_number(travel) and travel <= 0:
        problems.append(f"v2.m1_travel_z_mm = {travel:g} mm is not a height")


def check_nova_ready(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    """The Nova 2's own items for a run at its travel height, without the one about the calibration in use."""
    asked = replace(facts, nova={**facts.nova, "calibration": {"state": "OK", "words": "not asked for: this drive makes a new one"}})
    v2_nova_gate.check_ready(asked, problems, notes)


def check_places(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    marks = facts.marks
    name, needed = KINDS[marks["robot"]].name, MIN_PAIRS if marks["known_mark"] else MIN_MARK_READINGS
    if not marks["points"]:
        problems.append(f"the calibration in use for the {name} (v2.calib3d_{marks['robot']}_file) names no place its tool stood at. {BY_HAND_FIRST}")
    elif len(marks["places"]) < needed:
        why = "; ".join(marks["left_out"][:4])
        problems.append(f"the drive would have only {len(marks['places'])} places (the calibration in use names {marks['points']}), and {needed} are "
                        f"needed: {why}")
    elif marks["left_out"]:
        notes.append(f"{name}: left out of the drive: {'; '.join(marks['left_out'])}")
    if not marks["known_mark"]:
        notes.append(FIRST_TIME)


def check_clear(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    marks = facts.marks
    name, travel, top = KINDS[marks["robot"]].name, marks["travel_z_mm"], marks["top_z_mm"]
    if facts.operator.get("clear") is not True:
        problems.append(f"switch on 'Nothing stands where the arm goes': a person looks at the long conveyor and the small belt where the {name} "
                        "works and takes every box and lid away")
    if marks.get("top_why"):
        notes.append(f"{name}: the camera did not look at what stands where the arm goes ({marks['top_why']}): only the person's look counts")
    if _is_number(travel) and _is_number(top) and top + CLEAR_MM > travel:
        problems.append(f"the camera names a thing {top:.0f} mm high where the {name} goes (in its own mm): less than {CLEAR_MM:g} mm under its "
                        f"travel height {travel:g} mm. Take it off the conveyor")
    notes.append(f"{name}: take every box and lid off the long conveyor where this arm works. The arm crosses it at its travel "
                 "height, and the camera does not name everything that stands there")


def check_camera(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    marks, vision = facts.marks, facts.vision
    max_age_s, age_s = facts.config.value("control", "camera_frame_max_age_s"), vision.get("frame_age_s")
    if age_s is None or age_s > max_age_s:
        reason = vision.get("camera_error") or ("no frame yet" if age_s is None else f"last frame {age_s:.1f} s old")
        problems.append(f"camera has no frame in the last {max_age_s:g} s: {reason}")
    if marks["camera"]:
        problems.append(f"no camera picture with depth: {marks['camera']}")
    if marks["detector"]:
        problems.append(marks["detector"])


TITLES = {
    check_what: "What this drive does", check_places: "Places for the mark: enough, each with a checked way",
    check_clear: "Nothing stands where the arm goes: a person looked, the camera names nothing that high", check_camera: "Camera: fresh pictures with depth, printed codes can be read",
    check_operator: "Operator: hand on the emergency stop",
}
M1_CHECKS = ((v2_arm_gate.check_teacher, "Teacher approval recorded for the M1 Pro"), (check_what, ""),
             (v2_arm_gate.check_speed, "M1 Pro: speed set and within the maximum"), (v2_arm_gate.check_workspace, "M1 Pro: reach ring, arm side"),
             (v2_arm_gate.check_gripper, "M1 Pro: vacuum and blow-off outputs known (switched off only)"),
             (v2_arm_gate.check_arm_now, "M1 Pro: stands in its working posture, not too low"),
             (check_m1_travel, "M1 Pro: travel height and park place taught"))
NOVA_CHECKS = ((v2_nova_gate.check_teacher, "Teacher approval recorded for the Nova 2"), (check_what, ""),
               (v2_nova_gate.check_limits, "Nova 2: speed cap, workspace box, gripper outputs"),
               (v2_nova_gate.check_heights_hover, "Nova 2: travel height and park place taught"),
               (check_nova_ready, "Nova 2: robot answers, stands inside its box, wrist not wound"))
LAST_CHECKS = ((check_places, ""), (check_clear, ""), (check_camera, ""), (check_operator, ""))


def check(facts: V2Facts) -> GateReport:
    """The gate of the drive of the robot named in facts.marks["robot"] (the operator's "calibrate")."""
    own = NOVA_CHECKS if facts.marks.get("robot") == "nova" else M1_CHECKS
    checks = (*own, *LAST_CHECKS)
    return v2_arm_gate._run([item for item, _title in checks], [title or TITLES[item] for item, title in checks], facts, GateReport([], [], []))
