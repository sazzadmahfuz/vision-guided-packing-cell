"""The safety gate of an arm test on the V2 cell (v2.run_stage = m1_hover), and the choice of gate by stage.
Standard library only, no network.

An arm moves here, so the gate asks for what a real-robot run must have: the teacher's approval, a speed inside
its cap, the workspace limits (reach ring, hover height, the arm's side and its J1 range), and the vacuum channel
(it is only ever switched off). On top of that: the M1 Pro's 3D calibration is usable, the arm stands in the
posture and at the height the test starts from, and the camera gives a card and a box whose straight moves stay
inside the limits. A value that is missing, or still CONFIRM or ASSUMED, refuses the start.
"""

from __future__ import annotations

from typing import Any

from . import v2_gate, v2_nova_gate
from .gate import GateReport, _is_number, confirmed, looks_like_approval
from .v2_gate import V2Facts, _raw, _v2, check_operator, check_vision
from .v2_states import STAGES

CLEAR_MM = 40.0  # the hover height must be this far above the highest thing the camera sees
BELOW_MM = 5.0
HOVER_NOTE = ("M1 Pro hover test: the arm moves at one height above the box, above the card, back above the box and back to "
              "where it began. "
              "It never goes down and switches no vacuum; no conveyor moves")
OTHER_SIDE = ("Belt B and the box are reached only in the {side}-arm posture on this cell. Put the arm there by hand (hand-guide "
              "it so the elbow lies on the other side). Leave the cup away from the box and from Belt B, so the camera sees both, for "
              "example near where it stands now, and not lower than the hover height")


def check_teacher(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    approval = confirmed(facts.config, "dobot", "teacher_approval", problems)
    if approval is not None and not looks_like_approval(approval):
        problems.append(f"dobot.teacher_approval = {approval!r} must hold the teacher's name and the date")
    elif approval is not None:
        notes.append(f"the M1 Pro moves under the approval recorded as {approval!r} (dobot.teacher_approval): if the teacher "
                     "approved it on the V2 cell on another day, enter that on the Settings screen")


def check_stage(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    stage = _v2(facts, "run_stage", problems)
    if stage is not None and stage not in STAGES:
        problems.append(f"v2.run_stage = {stage!r}: this console can run {', '.join(STAGES)}")
    notes.append(HOVER_NOTE)


def check_speed(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    speed, cap = _v2(facts, "m1_speed_percent", problems), confirmed(facts.config, "control", "speed_percent_max", problems)
    if _is_number(speed) and _is_number(cap) and not 1 <= speed <= cap:
        problems.append(f"v2.m1_speed_percent = {speed:g} % must be from 1 to control.speed_percent_max = {cap:g} %")


def check_workspace(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    low, high = (confirmed(facts.config, "control", key, problems) for key in ("reach_min_mm", "reach_max_mm"))
    if _is_number(low) and _is_number(high) and not 0 < low < high:
        problems.append(f"control.reach_min_mm = {low:g} must be below control.reach_max_mm = {high:g}")
    for key in ("link1_mm", "link2_mm", "j1_range_deg"):
        confirmed(facts.config, "dobot", key, problems)
    side = _v2(facts, "m1_arm_side", problems)
    if side is not None and side not in ("left", "right"):
        problems.append(f"v2.m1_arm_side = {side!r} must be left or right")
    hover, top = _v2(facts, "m1_hover_z_mm", problems), facts.arm.get("tops_z_mm")
    _v2(facts, "m1_hover_wait_s", problems)
    if _is_number(hover) and _is_number(top) and hover < top + CLEAR_MM:
        problems.append(f"v2.m1_hover_z_mm = {hover:g} mm is less than {CLEAR_MM:g} mm above the highest thing the camera sees "
                        f"(its top at {top:.0f} mm in the M1 Pro's mm)")


def check_gripper(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    for key in ("vacuum_do", "blow_do"):  # known so they can be switched OFF; the hover test never switches them on
        confirmed(facts.config, "dobot", key, problems)


def check_calibration(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    said = facts.arm.get("calibration")
    if not said:
        problems.append("the M1 Pro's 3D calibration was not checked (v2.calib3d_m1_file)")
    elif said.get("state") == "FAIL":
        problems.append(f"the M1 Pro's 3D calibration cannot be used: {said.get('words')}")
    elif said.get("state") != "OK":
        notes.append(f"3D calibration of the M1 Pro: {said.get('words')}")


def check_arm_now(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    row = facts.robots.get("m1pro")
    if row is None:
        problems.append("the M1 Pro was not checked yet (robot dashboard check)")
    elif (row.get("data") or {}).get("reason") == "held":
        problems.append("the M1 Pro is held by another program (close DobotStudio or the other script)")
    elif row.get("state") not in ("OK", "WARN"):
        problems.append(f"the M1 Pro does not answer: {row.get('state')} - {row.get('detail')}")
    pose, joints, side = facts.arm.get("pose"), facts.arm.get("joints"), _raw(facts, "m1_arm_side")
    if not pose or not joints or len(joints) < 2:
        problems.append("the M1 Pro's position and joint angles are not known yet (feedback check)")
        return
    if facts.arm.get("error"):
        problems.append("the M1 Pro reports an error: clear it on the robot first")
    if side in ("left", "right") and (joints[1] < 0) != (side == "left"):
        now = "left" if joints[1] < 0 else "right"
        problems.append(f"the M1 Pro stands in its {now}-arm posture (J2 = {joints[1]:.1f} deg). " + OTHER_SIDE.format(side=side))
    hover, low, high = _raw(facts, "m1_hover_z_mm"), facts.config.value("control", "reach_min_mm"), facts.config.value("control", "reach_max_mm")
    if _is_number(hover) and pose[2] < hover - BELOW_MM:  # the run lifts it straight up first, which needs a place inside the ring
        radius = (pose[0] ** 2 + pose[1] ** 2) ** 0.5
        if _is_number(low) and _is_number(high) and not low <= radius <= high:
            problems.append(f"the arm stands low ({pose[2]:.0f} mm) and {radius:.0f} mm from its axis, outside its reach ring: move it inside by hand")
        else:
            notes.append(f"the M1 Pro stands at {pose[2]:.0f} mm: its first move is straight up to {hover:g} mm")


def check_targets(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    if _raw(facts, "card_zone_u_min_px") is None:
        problems.append("the card area is not entered (v2.card_zone_*_px)")
    if facts.arm.get("note"):
        problems.append(f"no positions from the camera: {facts.arm['note']}")
        return
    if not facts.arm.get("card"):
        problems.append("no whole card with a position inside the card area: lay one at the end of Belt B (cards)")
    if not facts.arm.get("box"):
        problems.append("the camera gives no box with a position inside the M1 Pro's reach: bring the box to the M1 Pro stop")
    if facts.arm.get("way"):
        problems.append(facts.arm["way"])


HOVER_CHECKS = (check_teacher, check_stage, check_speed, check_workspace, check_gripper, check_calibration, check_arm_now,
                check_vision, check_targets, check_operator)
HOVER_TITLES = (
    "Teacher approval recorded for the M1 Pro", "What this run does", "Speed set and within the maximum",
    "Workspace: reach ring, hover height, arm side", "Vacuum and blow-off outputs known (switched off only)",
    "3D calibration of the M1 Pro usable", "The arm stands where the test can start",
    "Vision: model knows candy and card, fresh frame", "Card and box seen, straight moves inside the limits",
    "Operator: hand on the e-stop, box count",
)


M1_HEIGHTS = {"card": ("m1_card_pick_z_mm", "m1_card_place_z_mm"), "lid": ("m1_lid_pick_z_mm", "m1_lid_place_z_mm")}


def _by(facts: V2Facts) -> dict[str, bool]:
    if _raw(facts, "run_stage") == "m1_card":  # the M1 Pro's own test: the card, whatever the cycle's settings say
        return {"candy": False, "card": True, "lid": False}
    return {key: _raw(facts, f"{key}_by") == "arm" for key in ("candy", "card", "lid")}


def check_m1_heights(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    """The M1 Pro's taught heights for the steps it does, and its park place inside the reach ring."""
    by = _by(facts)
    travel = _v2(facts, "m1_travel_z_mm", problems)
    keys = [name for step in ("card", "lid") if by[step] for name in M1_HEIGHTS[step]]
    if _raw(facts, "heights_from") == "camera":  # measured tops inside taught limits; the lid's place height stays taught
        keys = ["m1_lid_place_z_mm"] if by["lid"] else []
        floor = _v2(facts, "m1_floor_z_mm", problems)
        for key in ("pick_press_mm", "place_clear_mm"):
            _v2(facts, key, problems)
        if _is_number(floor) and _is_number(travel) and floor >= travel - 20:
            problems.append(f"v2.m1_floor_z_mm = {floor:g} mm must be at least 20 mm below the travel height {travel:g} mm")
        notes.append("heights from the depth camera (v2.heights_from): the pick height is the measured top less v2.pick_press_mm, never below "
                     "v2.m1_floor_z_mm")
    for key in keys:
        height = _v2(facts, key, problems)
        if _is_number(height) and _is_number(travel) and height >= travel:
            problems.append(f"v2.{key} = {height:g} mm must be below the travel height v2.m1_travel_z_mm = {travel:g} mm")
    park = (_v2(facts, "m1_park_x_mm", problems), _v2(facts, "m1_park_y_mm", problems))
    low, high = facts.config.value("control", "reach_min_mm"), facts.config.value("control", "reach_max_mm")
    if all(_is_number(value) for value in (*park, low, high)) and not low <= (park[0] ** 2 + park[1] ** 2) ** 0.5 <= high:
        problems.append(f"the park place ({park[0]:g}, {park[1]:g}) is not {low:g} to {high:g} mm from the M1 Pro's axis")


M1_PICK_CHECKS = (check_teacher, check_speed, check_workspace, check_gripper, check_calibration, check_arm_now, check_m1_heights)
M1_PICK_TITLES = ("M1 Pro: teacher approval", "M1 Pro: speed set and within the maximum", "M1 Pro: reach ring, arm side",
                  "M1 Pro: vacuum and blow-off outputs known", "M1 Pro: 3D calibration usable",
                  "M1 Pro: stands in its working posture, not too low", "M1 Pro: heights and park place taught")


def _run(checks: Any, titles: Any, facts: V2Facts, report: GateReport) -> GateReport:
    for item, title in zip(checks, titles):
        before = len(report.problems)
        item(facts, report.problems, report.notes)
        report.items.append({"number": len(report.items) + 1, "title": title, "ok": len(report.problems) == before,
                             "problems": report.problems[before:]})
    return report


def check(facts: V2Facts) -> GateReport:
    """The gate of what the settings ask for: an arm's hover test, or the box cycle with the items of each arm
    that does a step of its own (v2.candy_by, v2.card_by, v2.lid_by). The calibration drive, armed on the Calibration
    screen, has its own gate whatever the stage is (v2_mark_gate.py), and so have Home and the jog of an arm (v2_hand_gate.py)."""
    if facts.operator.get("calibrate"):
        from . import v2_mark_gate  # it uses this file's items

        return v2_mark_gate.check(facts)
    if facts.operator.get("hand"):  # Home or the jog of one arm, pressed on the Run screen (v2_hand.py)
        from . import v2_hand_gate

        return v2_hand_gate.check(facts)
    stage, by = _raw(facts, "run_stage"), _by(facts)
    if stage == "m1_hover":
        return _run(HOVER_CHECKS, HOVER_TITLES, facts, GateReport([], [], []))
    if stage == "m1_card":
        report = GateReport([], ["M1 Pro card test: the arm picks the card at the end of Belt B and puts it into the box, where both lie now. "
                                 "No conveyor moves"], [])
        # the card and the box are looked for by the step itself, after the arm has gone to its park place
        return _run((*M1_PICK_CHECKS, check_vision, check_operator), (*M1_PICK_TITLES, HOVER_TITLES[7], HOVER_TITLES[9]), facts, report)
    if stage == "nova_park":
        return _run((*v2_nova_gate.PARK_CHECKS, check_operator), (*v2_nova_gate.PARK_TITLES, HOVER_TITLES[9]), facts, GateReport([], [], []))
    if stage == "nova_hover":
        checks = (*v2_nova_gate.HOVER_CHECKS, check_vision, check_operator)
        return _run(checks, (*v2_nova_gate.HOVER_TITLES, HOVER_TITLES[7], HOVER_TITLES[9]), facts, GateReport([], [], []))
    report = v2_gate.check(facts)
    if not any(by.values()):
        return report
    report.notes[:] = [note for note in report.notes if note != v2_gate.NO_ARM_NOTE]
    report.notes.append("arms in this run: " + ", ".join(f"{key} by {'its arm' if by[key] else 'hand'}" for key in by)
                        + ". Keep everyone out of the arms' reach; a step by hand still waits for Resume")
    if by["card"] or by["lid"]:
        _run(M1_PICK_CHECKS, M1_PICK_TITLES, facts, report)
    if by["candy"]:
        _run(v2_nova_gate.PICK_CHECKS, v2_nova_gate.PICK_TITLES, facts, report)
    return report
