"""The gate items of the Nova 2 on the V2 cell: for its hover test and for the candies in the box cycle.
Standard library only, no network.

The Nova 2 moves only with: the teacher's approval (nova.teacher_approval), a speed cap (nova.speed_cap_percent),
its workspace box (nova.workspace_limits_mm), the gripper's two tool outputs confirmed, taught heights and a park
place inside that box, a 3D calibration that is not above the limit, and a robot that answers without an error.
"""

from __future__ import annotations

from typing import Any

from .gate import _is_number, confirmed, looks_like_approval
from .v2_gate import V2Facts, _raw, _v2
from .v2_nova import limits_from

HOVER_NOTE = ("Nova 2 hover test: the arm moves at its travel height above a candy, above the box and back to where it began. "
              "It never goes down and switches no vacuum; no conveyor moves")
PICK_KEYS = ("nova_candy_pick_z_mm", "nova_candy_place_z_mm", "candy_gap_x_mm", "candy_gap_y_mm")
OK_MODES = (4, 5)  # disabled or enabled and idle: the run enables it itself
ALARM_MODES = (9, 10)  # an alarm, or the PAUSE an alarm leaves behind: every run starts with ClearError and Stop; if that does not help, the run stops with the robot's own words
ALARM_NOTE = "the Nova 2 reports an alarm or a paused move (mode 9 or 10): the run starts with clearing it"
WOUND_DEG = 100.0  # the wrist may stand a quarter turn from its taught direction (a candy being turned), not more


def _numbers(text: Any, count: int) -> list[float] | None:
    try:
        numbers = [float(part) for part in str(text).split(",")]
    except ValueError:
        return None
    return numbers if len(numbers) == count else None


def check_teacher(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    approval = confirmed(facts.config, "nova", "teacher_approval", problems)
    if approval is not None and not looks_like_approval(approval):
        problems.append(f"nova.teacher_approval = {approval!r} must hold the teacher's name and the date")


def check_stage(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    _v2(facts, "run_stage", problems)
    notes.append(HOVER_NOTE)


def check_limits(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    cap = confirmed(facts.config, "nova", "speed_cap_percent", problems)
    if _is_number(cap) and not 1 <= cap <= 100:
        problems.append(f"nova.speed_cap_percent = {cap:g} must be from 1 to 100")
    text = confirmed(facts.config, "nova", "workspace_limits_mm", problems)
    if text is not None and limits_from(text) is None:
        problems.append(f"nova.workspace_limits_mm = {text!r} must be six numbers: x min, x max, y min, y max, z min, z max")
    vacuum, release = _v2(facts, "nova_vacuum_tool_do", problems), _v2(facts, "nova_release_tool_do", problems)
    if vacuum is not None and vacuum == release:
        problems.append(f"v2.nova_vacuum_tool_do and v2.nova_release_tool_do are both {vacuum}")


def _heights(facts: V2Facts, problems: list[str], pick: bool) -> None:
    camera = _raw(facts, "heights_from") == "camera"
    picks = (("nova_floor_z_mm", "pick_press_mm", "place_clear_mm", "candy_gap_x_mm", "candy_gap_y_mm") if camera else PICK_KEYS) if pick else ()
    keys = ["nova_travel_z_mm", "nova_park_x_mm", "nova_park_y_mm", *picks]
    values = {key: _v2(facts, key, problems) for key in keys}
    limits = limits_from(_raw_nova(facts, "workspace_limits_mm"))
    travel = values["nova_travel_z_mm"]
    if limits is None or not _is_number(travel):
        return
    if not limits[4] <= travel <= limits[5]:
        problems.append(f"v2.nova_travel_z_mm = {travel:g} mm is outside the workspace's z {limits[4]:g} to {limits[5]:g} mm")
    for key in ("nova_candy_pick_z_mm", "nova_candy_place_z_mm"):
        height = values.get(key)
        if _is_number(height) and not limits[4] <= height < travel:
            problems.append(f"v2.{key} = {height:g} mm must be from the workspace's z min {limits[4]:g} mm to below the travel height {travel:g} mm")
    park = (values["nova_park_x_mm"], values["nova_park_y_mm"])
    if all(_is_number(value) for value in park) and not (limits[0] <= park[0] <= limits[1] and limits[2] <= park[1] <= limits[3]):
        problems.append(f"the park place ({park[0]:g}, {park[1]:g}) is outside the workspace box (nova.workspace_limits_mm)")


def _raw_nova(facts: V2Facts, key: str) -> Any:
    return ((facts.config.raw.get("nova") or {}).get(key) or {}).get("value")


def check_heights_hover(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    _heights(facts, problems, pick=False)


def check_heights_pick(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    _heights(facts, problems, pick=True)


def check_ready(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    said = facts.nova.get("calibration")
    if not said:
        problems.append("the Nova 2's 3D calibration was not checked (v2.calib3d_nova_file)")
    elif said.get("state") == "FAIL":
        problems.append(f"the Nova 2's 3D calibration cannot be used: {said.get('words')}")
    elif said.get("state") != "OK":
        notes.append(f"3D calibration of the Nova 2: {said.get('words')}")
    fields = facts.nova.get("fields")
    if not fields:
        problems.append("the Nova 2's state is not known yet (Nova 2 feedback check)")
        return
    mode = fields.get("robot_mode")
    if mode in ALARM_MODES:
        notes.append(ALARM_NOTE)
    elif mode not in OK_MODES:
        problems.append(f"the Nova 2 reports mode {mode}: it must be disabled (4) or enabled and idle (5)")
    speed, cap = _v2(facts, "nova_speed_percent", problems), _raw_nova(facts, "speed_cap_percent")
    if _is_number(speed) and _is_number(cap) and not 1 <= speed <= cap:
        problems.append(f"v2.nova_speed_percent = {speed:g} % must be from 1 to nova.speed_cap_percent = {cap:g} %")
    if _numbers(_v2(facts, "nova_tool_rxryrz_deg", problems), 3) is None:
        problems.append("v2.nova_tool_rxryrz_deg must be the tool's three taught angles rx, ry, rz")
    joints, park = fields.get("joints_deg") or [], _numbers(_raw(facts, "nova_park_joints"), 6)
    if park is not None and len(joints) >= 6 and None not in joints[:6]:
        wound = (joints[5] - park[5]) - (joints[0] - park[0])  # the tool's rz follows J1 - J6 while it points down
        if abs(wound) > WOUND_DEG:  # 10 Dec 2026: 166 deg after run 20261210_140916, J6 at 246 deg
            problems.append(f"the Nova 2's wrist is turned {wound:+.0f} deg away from its taught direction: send it to its park place "
                            "first (v2.run_stage = nova_park), which turns it back")
    pose, limits, travel = fields.get("pose_mm_deg") or [], limits_from(_raw_nova(facts, "workspace_limits_mm")), _raw(facts, "nova_travel_z_mm")
    if limits is not None and len(pose) >= 3 and None not in pose[:3]:
        if not (limits[0] <= pose[0] <= limits[1] and limits[2] <= pose[1] <= limits[3]):
            problems.append(f"the Nova 2 stands at ({pose[0]:.0f}, {pose[1]:.0f}), outside its workspace box: move it inside by hand first")
        elif _is_number(travel) and pose[2] < travel - 5.0:
            notes.append(f"the Nova 2 stands at {pose[2]:.0f} mm: its first move is straight up to {travel:g} mm")


def check_park(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    """For the joint move to the park place: the six taught angles, and a robot that answers without an error."""
    text = _v2(facts, "nova_park_joints", problems)
    if text is not None and len(str(text).split(",")) != 6:
        problems.append(f"v2.nova_park_joints = {text!r} must be the six joint angles of the taught park place")
    mode = (facts.nova.get("fields") or {}).get("robot_mode")
    if mode in ALARM_MODES:
        notes.append(ALARM_NOTE)
    elif mode not in OK_MODES:
        problems.append(f"the Nova 2 reports mode {mode}: it must be disabled (4) or enabled and idle (5)")
    notes.append("Nova 2 to its park place: ONE joint move at low speed. The whole arm swings round its base: keep everyone and "
                 "everything out of its reach")


PARK_CHECKS = (check_teacher, check_limits, check_park)
PARK_TITLES = ("Teacher approval recorded for the Nova 2", "Nova 2: speed cap, workspace box, gripper outputs",
               "Nova 2: park joint angles taught, robot answers")
PICK_CHECKS = (check_limits, check_heights_pick, check_ready)
PICK_TITLES = ("Nova 2: speed cap, workspace box, gripper outputs", "Nova 2: heights, park place and candy places taught",
               "Nova 2: calibration usable, robot answers, stands inside its box")
HOVER_CHECKS = (check_teacher, check_stage, check_limits, check_heights_hover, check_ready)
HOVER_TITLES = ("Teacher approval recorded for the Nova 2", "What this run does", PICK_TITLES[0],
                "Nova 2: travel height and park place taught", PICK_TITLES[2])
