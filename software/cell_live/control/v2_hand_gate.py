"""The safety gate of an arm moved by the operator's presses (v2_hand.py: Home and the jog pad), and its facts.
Standard library only.

An arm moves here, so the gate asks for what every arm run of this cell must have: the teacher's approval for that
robot, a speed inside its cap, its workspace limits, its gripper outputs (known, so that they can only be switched
off), its travel height and park place, a robot that answers, and the operator's hand on the emergency stop. The
camera and the 3D calibrations are not asked for: nothing here uses them. For Home the Nova 2 need not stand inside
its workspace box, because Home is the way back from outside it; for a jog it must, and its wrist must not be wound.
"""

from __future__ import annotations

from typing import Any

from . import v2_arm_gate, v2_mark_gate, v2_nova_gate
from .calibration_robot import KINDS
from .gate import GateReport
from .v2_gate import V2Facts, check_operator
from .v2_hand import IDLE_END_S, MAX_STEP_DEG, MAX_STEP_MM
from .v2_hand_arms import z_range
from .v2_hover import _fields
from .v2_mark_run import drive_spec, drive_speed
from .v2_nova import PARK_SPEED_PERCENT

WHATS = ("home", "jog")
LOOK = "Keep everyone out of the arm's reach"


def asked(value: Any) -> dict[str, str] | None:
    """{"robot": m1 or nova, "what": home or jog} from a request's body, or None when it is not that."""
    if not isinstance(value, dict) or value.get("robot") not in KINDS or value.get("what") not in WHATS:
        return None
    return {"robot": value["robot"], "what": value["what"]}


def hand_facts(service: Any, key: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """(the M1 Pro's facts, the Nova 2's) for this gate: where the arm stands as its feedback was last read. Nothing is sent."""
    if key == "m1":
        fields = _fields(service)
        return {"pose": fields.get("pose_xyzr"), "joints": fields.get("joints_deg"), "error": fields.get("error_status")}, {}
    last = getattr(getattr(service.poller, "checks", {}).get("nova_feedback"), "last", None)
    return {}, {"fields": last[1] if last and isinstance(last[1], dict) else None}


def check_what(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    hand, config = facts.operator["hand"], facts.config
    key, name, spec = hand["robot"], KINDS[hand["robot"]].name, drive_spec(config, hand["robot"])
    speed = drive_speed(config, key)
    if hand["what"] == "home":
        joint = ("" if key == "m1" else f" When no straight way is safe (it stands on the far side of its base, or its wrist is wound) it "
                 f"makes its ONE joint move to the park place at {PARK_SPEED_PERCENT} %: the whole arm swings round its base.")
        notes.append(f"Home of the {name}: it lifts straight up to its travel height if it stands low, then goes to its park place in checked "
                     f"straight moves, round its own axis where the straight line is refused.{joint} It never goes down and never switches "
                     f"the gripper on; no conveyor moves; speed {speed} %. {LOOK}")
        return
    reach = "" if spec is None else " z from {:g} to {:g} mm.".format(*z_range(config, key, spec))
    reach += " Its first step also brings the tool to its taught tilt (rx, ry), if it stands otherwise." if key == "nova" else ""
    notes.append(f"Jog of the {name}: the arm is switched on and stands. Each press is ONE straight step of at most {MAX_STEP_MM:g} mm along "
                 f"x, y or z, or a turn of the tool of at most {MAX_STEP_DEG:g} deg, checked by the limits of a run.{reach} NOTHING looks at "
                 f"what stands under or beside the tool: you do, before each press. It never switches the gripper on; no conveyor "
                 f"moves; speed {speed} %. It ends with End jog, or by itself after {IDLE_END_S / 60:g} minutes without a press. {LOOK}")


M1_CHECKS = ((v2_arm_gate.check_teacher, "Teacher approval recorded for the M1 Pro"), (check_what, "What this does"),
             (v2_arm_gate.check_speed, "M1 Pro: speed set and within the maximum"), (v2_arm_gate.check_workspace, "M1 Pro: reach ring, arm side"),
             (v2_arm_gate.check_gripper, "M1 Pro: vacuum and blow-off outputs known (switched off only)"),
             (v2_arm_gate.check_arm_now, "M1 Pro: stands in its working posture, not too low"),
             (v2_mark_gate.check_m1_travel, "M1 Pro: travel height and park place taught"))
NOVA_FIRST = ((v2_nova_gate.check_teacher, "Teacher approval recorded for the Nova 2"), (check_what, "What this does"),
              (v2_nova_gate.check_limits, "Nova 2: speed cap, workspace box, gripper outputs"),
              (v2_nova_gate.check_heights_hover, "Nova 2: travel height and park place taught"))
NOVA_LAST = {"home": (v2_nova_gate.check_park, "Nova 2: park joints taught, robot answers"),
             "jog": (v2_mark_gate.check_nova_ready, "Nova 2: robot answers, stands inside its box, wrist not wound")}
OPERATOR = (check_operator, "Operator: hand on the emergency stop")  # its box count is always 1 here (hand_presses.begin)


def check(facts: V2Facts) -> GateReport:
    """The gate of Home or the jog of the robot named in facts.operator["hand"]."""
    hand = facts.operator["hand"]
    checks = (*(M1_CHECKS if hand["robot"] == "m1" else (*NOVA_FIRST, NOVA_LAST[hand["what"]])), OPERATOR)
    return v2_arm_gate._run([item for item, _title in checks], [title for _item, title in checks], facts, GateReport([], [], []))
