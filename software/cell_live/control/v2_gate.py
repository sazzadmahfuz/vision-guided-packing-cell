"""Safety gate in front of every run of the V2 cell. Standard library only, no network.

check(facts) lists every reason the run must not start. An empty list means the operator may get a one-time arm
token. A value that is missing, or still marked CONFIRM or ASSUMED, refuses the start: every level this run sets
and every input it reads must have been tested on the cell and entered on the Settings screen.

The run it guards (v2.run_stage = conveyors) switches the three conveyors and reads the two box sensors and the
camera. It sends no move and sets no gripper output, so the arms' speed caps, workspace limits and vacuum channels
are not items here. They become items with the first run that moves an arm; until then the gate says in a note
that no arm moves.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..v2_cell import ROBOTS
from .gate import GateReport, _is_int, _is_number, confirmed, looks_like_approval
from .v2_states import STAGES

CONVEYORS = (("long", "Long conveyor"), ("belt_a", "Belt A (candy)"), ("belt_b", "Belt B (cards)"))
SENSORS = (("sensor_nova", "box sensor at the Nova 2"), ("sensor_m1", "box sensor at the M1 Pro"))
ZONES = (("candy", "Belt A (candy)"), ("card", "Belt B (cards)"))
EDGES = ("u_min", "v_min", "u_max", "v_max")
TIMES = ("box_travel_timeout_s", "feed_timeout_s", "settle_s", "feed_frames", "box_out_extra_s", "candies_per_box")
NO_ARM_NOTE = ("no arm moves in this run: it switches the three conveyors on the box sensors and the camera. "
               "Candies, card and lid are put in by hand, and Resume goes on after each")
LEVEL_HINT = "Find levels with the Output test on this screen (under Control), then enter them on the Settings screen"
NO_SPEED_NOTE = ("Long conveyor: v2.long_speed_ao_v is 0 V, so the run does not set its speed: it runs at the speed its "
                 "speed input has now. If it stands still after Start, find the volts with 'Set speed' in the Output test "
                 "and enter them")
SENSOR_HINT = ("Find them on the Live screen: hold a box in front of one sensor and see which input of the Nova 2 "
               "changes, and to which level")
ZONE_HINT = "Lay the item where it should stop, read its u and v on the Vision screen, and enter the edges of the area around it"


@dataclass
class V2Facts:
    config: Any  # cell_live LiveConfig
    vision: dict[str, Any] = field(default_factory=dict)  # model_loaded, model_error, classes, frame_age_s, camera_error, width_px, height_px
    robots: dict[str, dict[str, Any] | None] = field(default_factory=dict)  # "m1pro", "nova2": the status row of its check
    operator: dict[str, Any] = field(default_factory=dict)  # hand_on_estop, boxes
    arm: dict[str, Any] = field(default_factory=dict)  # when the M1 Pro moves: v2_arm_steps.hover_facts and "calibration"
    nova: dict[str, Any] = field(default_factory=dict)  # when the Nova 2 moves: "fields" (its feedback) and "calibration"
    marks: dict[str, Any] = field(default_factory=dict)  # for the calibration drive: v2_mark_run.mark_facts (operator["calibrate"])


def _raw(facts: V2Facts, key: str) -> Any:
    return ((facts.config.raw.get("v2") or {}).get(key) or {}).get("value")


def _v2(facts: V2Facts, key: str, problems: list[str]) -> Any:
    return confirmed(facts.config, "v2", key, problems)


def _hint(problems: list[str], before: int, words: str) -> None:
    if len(problems) > before:
        problems.append(words)


def check_teacher(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    for section, robot in (("dobot", "M1 Pro"), ("nova", "Nova 2")):
        approval = confirmed(facts.config, section, "teacher_approval", problems)
        if approval is not None and not looks_like_approval(approval):
            problems.append(f"{section}.teacher_approval = {approval!r} must hold the teacher's name and the date, for the {robot}")


def check_stage(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    stage = _v2(facts, "run_stage", problems)
    if stage is not None and stage not in STAGES:
        problems.append(f"v2.run_stage = {stage!r}: this console can run {', '.join(STAGES)}")
    notes.append(NO_ARM_NOTE)


def _conveyor(facts: V2Facts, prefix: str, name: str, problems: list[str], notes: list[str]) -> None:
    before = len(problems)
    robot = _v2(facts, f"{prefix}_robot", problems)
    if robot is not None and robot not in ROBOTS:
        problems.append(f"v2.{prefix}_robot = {robot!r} is not one of {', '.join(ROBOTS)}")
    _v2(facts, f"{prefix}_run_do", problems)
    _v2(facts, f"{prefix}_run_on_value", problems)
    if prefix != "long" and _raw(facts, f"{prefix}_dir_do") is None:
        notes.append(f"{name}: no direction output is named (v2.{prefix}_dir_do is empty), so the run does not set its direction")
    else:
        _v2(facts, f"{prefix}_dir_do", problems)
        _v2(facts, f"{prefix}_dir_forward_value", problems)
    _hint(problems, before, LEVEL_HINT)


def check_long(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    _conveyor(facts, "long", "Long conveyor", problems, notes)
    before = len(problems)
    if _raw(facts, "long_speed_ao") is None:
        notes.append("Long conveyor: no speed output is named (v2.long_speed_ao is empty), so the run does not set its speed")
        return
    _v2(facts, "long_speed_ao", problems)
    volts, limit = _v2(facts, "long_speed_ao_v", problems), _v2(facts, "long_speed_ao_max_v", problems)
    if _is_number(volts) and volts == 0:  # no speed command at all: sending 0 V could only stop a conveyor that runs
        notes.append(NO_SPEED_NOTE)
    elif _is_number(volts) and _is_number(limit) and not 0 < volts <= limit:
        problems.append(f"v2.long_speed_ao_v = {volts:g} V must be from 0 to v2.long_speed_ao_max_v = {limit:g} V "
                        "(0: the run sets no speed)")
    _hint(problems, before, "Find the speed with 'Set speed' in the Output test: start low")


def check_belt_a(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    _conveyor(facts, "belt_a", "Belt A (candy)", problems, notes)


def check_belt_b(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    _conveyor(facts, "belt_b", "Belt B (cards)", problems, notes)


def check_outputs_apart(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    """No output is used twice, and none is an output of a gripper."""
    used: dict[tuple[str, int], str] = {}
    gripper = {facts.config.value("dobot", key): key for key in ("vacuum_do", "blow_do")}
    for prefix, _name in CONVEYORS:
        robot = _raw(facts, f"{prefix}_robot")
        for key in (f"{prefix}_run_do", f"{prefix}_dir_do"):
            channel = _raw(facts, key)
            if robot is None or channel is None:
                continue
            if (robot, channel) in used:
                problems.append(f"v2.{key} and v2.{used[robot, channel]} are both output {channel} of the {ROBOTS.get(robot, robot)}")
            used[robot, channel] = key
            if robot == "m1pro" and channel in gripper:
                problems.append(f"v2.{key} = {channel} is the M1 Pro's gripper output (dobot.{gripper[channel]}): not a conveyor")


def check_sensors(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    before, inputs = len(problems), []
    for prefix, name in SENSORS:
        robot = _v2(facts, f"{prefix}_robot", problems)
        if robot is not None and robot != "nova2":
            problems.append(f"v2.{prefix}_robot = {robot!r}: this run reads the box sensors from the Nova 2's inputs only")
        inputs.append(_v2(facts, f"{prefix}_di", problems))
        _v2(facts, f"{prefix}_active_value", problems)
    if inputs[0] is not None and inputs[0] == inputs[1]:
        problems.append(f"both box sensors are input {inputs[0]}: v2.sensor_nova_di and v2.sensor_m1_di must differ")
    _hint(problems, before, SENSOR_HINT)


def check_robots(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    for key, check in (("m1pro", "robot dashboard check"), ("nova2", "Nova 2 feedback check")):
        row = facts.robots.get(key)
        if row is None:
            problems.append(f"the {ROBOTS[key]} was not checked yet ({check})")
        elif (row.get("data") or {}).get("reason") == "held":
            problems.append(f"the {ROBOTS[key]} is held by another program (close DobotStudio or the other script)")
        elif row.get("state") not in ("OK", "WARN"):
            problems.append(f"the {ROBOTS[key]} does not answer: {row.get('state')} - {row.get('detail')}")


def check_vision(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    vision = facts.vision
    if not vision.get("model_loaded"):
        problems.append(f"vision model not loaded: {vision.get('model_error') or 'unknown reason'}")
    else:
        missing = [kind for kind, _belt in ZONES if kind not in (vision.get("classes") or [])]
        if missing:
            problems.append(f"the model does not know {' and '.join(missing)}: its classes are {vision.get('classes')}")
    max_age_s = facts.config.value("control", "camera_frame_max_age_s")
    age_s = vision.get("frame_age_s")
    if age_s is None or age_s > max_age_s:
        reason = vision.get("camera_error") or ("no frame yet" if age_s is None else f"last frame {age_s:.1f} s old")
        problems.append(f"camera has no frame in the last {max_age_s:g} s: {reason}")


def check_zones(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    before = len(problems)
    size = (facts.vision.get("width_px"), facts.vision.get("height_px"))
    for kind, belt in ZONES:
        u_min, v_min, u_max, v_max = (_v2(facts, f"{kind}_zone_{edge}_px", problems) for edge in EDGES)
        if None in (u_min, v_min, u_max, v_max):
            continue
        if not (u_min < u_max and v_min < v_max):
            problems.append(f"the {kind} area at the end of {belt} is empty: u {u_min} to {u_max}, v {v_min} to {v_max}")
        elif all(_is_number(side) for side in size) and (u_max > size[0] or v_max > size[1]):
            problems.append(f"the {kind} area (u to {u_max}, v to {v_max}) is outside the camera picture of {size[0]} x {size[1]}")
    _hint(problems, before, ZONE_HINT)


def check_times(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    for key in TIMES:
        value = _v2(facts, key, problems)
        if value is not None and not (_is_number(value) and value >= 0):
            problems.append(f"v2.{key} = {value!r} must be a number, 0 or more")
    for key in ("feed_frames", "candies_per_box"):
        if _raw(facts, key) is not None and not _is_int(_raw(facts, key), 1, 100):
            problems.append(f"v2.{key} = {_raw(facts, key)!r} must be a whole number, 1 or more")


def check_operator(facts: V2Facts, problems: list[str], notes: list[str]) -> None:
    if facts.operator.get("hand_on_estop") is not True:
        problems.append("tick 'hand on the emergency stop' (the physical button is the real stop)")
    if not _is_int(facts.operator.get("boxes"), 1, 1000):
        problems.append("type the number of boxes (1 or more)")


CHECKS = (check_teacher, check_stage, check_long, check_belt_a, check_belt_b, check_outputs_apart, check_sensors,
          check_robots, check_vision, check_zones, check_times, check_operator)
ITEM_TITLES = (
    "Teacher approval recorded for both robots", "What this run does", "Long conveyor: outputs, levels, speed",
    "Belt A (candy): outputs and levels", "Belt B (cards): outputs and levels", "No output twice, none of a gripper",
    "Box sensors: inputs and levels", "Both robots answer, not held by another program",
    "Vision: model knows candy and card, fresh frame", "Pick areas in the camera picture", "Times of the run set",
    "Operator: hand on the e-stop, box count",
)


def check(facts: V2Facts) -> GateReport:
    problems: list[str] = []
    notes: list[str] = []
    items = []
    for number, (item, title) in enumerate(zip(CHECKS, ITEM_TITLES), start=1):
        before = len(problems)
        item(facts, problems, notes)
        items.append({"number": number, "title": title, "ok": len(problems) == before, "problems": problems[before:]})
    return GateReport(problems, notes, items)
