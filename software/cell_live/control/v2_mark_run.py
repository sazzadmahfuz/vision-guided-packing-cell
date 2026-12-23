"""The calibration drive of the V2 cell: one arm carries its printed mark from place to place and the camera reads it.

Asked for by the user on 13 Dec 2026, who stated the teacher's approval in the same message ("teacher approved. write
and finish"). It is a run like the arms' hover tests: its own gate (v2_mark_gate.py), a one-time arm token, Start;
Pause, Abort and the SOFTWARE STOP are the run controller's. It is started from the Calibration screen
(calibration_drive.py) for the robot chosen there, and its readings go into that screen's work.

What the arm does, and nothing else: to its park place (straight up first if it stands low), then at its travel
height only, in checked straight moves (round its own axis where the straight line is refused: v2_moves.way), to each
place of mark_places.plan, the tool turned about the vertical by at most 60 deg from its taught direction; at each
place it stands still and the mark is read (calibration_marks.take); then back to its park place.
What cannot be sent at all: a move below the travel height (the arm's own floor is set there), a joint move, a
gripper output switched on, a conveyor output. The speed is DRIVE_SPEED_PERCENT, or the run's own setting where that is lower.
A place where the camera does not find the mark is left out and the drive goes on.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from ..dobot_link import dobot_api_loader
from . import calibration_files as files, calibration_marks, mark_picture
from .calibration_crosses import Refused
from .calibration_picture import NoPicture
from .calibration_robot import KINDS, STILL_GAP_S, STILL_MM, RobotProblem
from .runlog import RunLog
from .states import StepFault, StepPause
from .v2_arm_steps import hover_limits, way_problem
from .v2_arms import Session, _approvals, _numbers, _refused, nova_spec, tool_direction
from .v2_cycle import V2RunController
from .v2_devices import NovaInputs
from .v2_m1 import ARM_CODES, M1Arm
from .v2_moves import _go, _park, _park_first, way
from .v2_nova import OUTPUT, NovaArm, limits_from
from .v2_pick_steps import ArmSpec
from .v2_states import V2State
from .v2_steps import V2Context, V2Limits

DRIVE_SPEED_PERCENT = 20  # SETTING: slow: the plate with the mark must stand still when it is read, and a person stands at the stop
STILL_S = 0.8  # SETTING: the arm stands this long at a place before it is read
FLOOR_BELOW_MM = 0.5  # the arm's own floor lies this far under its travel height (a number's last digit must not refuse a move)
STEPS = {"m1": V2State.M1_MARKS, "nova": V2State.NOVA_MARKS}
NOT_FROM_HERE = "the calibration drive is started on the Calibration screen, for the robot chosen there"


def drive_spec(config: Any, key: str) -> ArmSpec | None:
    """The arm's travel height, park place and limits; None while one of them is missing (the gate names it)."""
    if key == "nova":
        return nova_spec(config, pick=False)
    values, limits = _numbers(config, ["m1_travel_z_mm", "m1_park_x_mm", "m1_park_y_mm"]), hover_limits(config)
    if values is None or limits is None:
        return None
    return ArmSpec("M1 Pro", "m1pro", values[0], (values[1], values[2]), {}, lambda start, end, name: way_problem(limits, start, end, name),
                   lambda point: limits.reach_min_mm <= math.hypot(point[0], point[1]) <= limits.reach_max_mm)


def drive_speed(config: Any, key: str) -> int:
    setting = config.value("v2", "nova_speed_percent" if key == "nova" else "m1_speed_percent")
    cap = config.value("nova", "speed_cap_percent") if key == "nova" else config.value("control", "speed_percent_max")
    return max(1, min([DRIVE_SPEED_PERCENT, *(int(value) for value in (setting, cap) if isinstance(value, (int, float)))]))


class MarkNova(NovaArm):
    """The Nova 2 as this drive may use it: its gripper's outputs can only be switched off. It is built without the
    taught park joints, so no joint move at all can be sent: an interrupted drive parks it by straight moves or says
    that it could not (the Run screen's park stage, v2.run_stage = nova_park, is the way out then)."""

    def _refusal(self, command: str) -> str:
        output = OUTPUT.match(command)
        if output is not None and output.group(1) == "ToolDOInstant" and output.group(3).strip() not in ("0", "0.0"):
            return "the calibration drive never switches the gripper on"
        return super()._refusal(command)


def build_nova(service: Any, inputs: Any, log: Any, spec: ArmSpec, speed_percent: int) -> MarkNova:
    config = service.config
    limits = limits_from(config.value("nova", "workspace_limits_mm"))
    box = (*limits[:4], max(limits[4], spec.travel_z_mm - FLOOR_BELOW_MM), limits[5])  # no move below the travel height can be sent
    gripper = (int(config.value("v2", "nova_vacuum_tool_do")), int(config.value("v2", "nova_release_tool_do")))
    no_conveyor = {"do": set(), "ao": None, "ao_max_v": None, "stop": {}}
    return MarkNova(service.nova_link(), inputs, speed_percent, box, gripper, no_conveyor, float(config.value("control", "move_reply_timeout_s")),
                    log.command, clock=service.clock, park_joints=None, tool_direction=tool_direction(config))


def build_m1(service: Any, log: Any, spec: ArmSpec, speed_percent: int) -> M1Arm:
    """grip is left off: its policy lets the gripper's outputs be switched off only (v2_m1.HoverPolicy)."""
    config, limits = service.config, hover_limits(service.config)
    arm = M1Arm(service.link, speed_percent, (limits.reach_min_mm, limits.reach_max_mm), spec.travel_z_mm - FLOOR_BELOW_MM,
                {int(config.value("dobot", name)): 0 for name in ("vacuum_do", "blow_do")}, int(config.value("dobot", "move_port")),
                float(config.value("control", "move_reply_timeout_s")), log.command, dobot_api_loader(config.path_value("dobot", "api_path")),
                arm_code=ARM_CODES[config.value("v2", "m1_arm_side")])
    arm.tool_r_deg = ((config.raw.get("v2") or {}).get("m1_tool_r_deg") or {}).get("value")
    return arm


# Reading the arm that stands at a place (the feedback port; nothing is sent)


def reading(key: str, arm: Any) -> dict[str, Any]:
    """{"pose", "joints"} as the arm reports itself right now."""
    name = KINDS[key].name
    try:
        fields = arm.inputs.fields() if key == "nova" else arm.link.read_feedback().fields
    except Exception as error:
        raise RobotProblem(f"the {name}'s position was not read: {error}") from error
    pose = fields.get("pose_mm_deg" if key == "nova" else "pose_xyzr")
    if not pose or len(pose) < 4 or any(value is None for value in pose):
        raise RobotProblem(f"the {name} reported no usable position")
    return {"pose": [float(value) for value in pose], "joints": list(fields.get("joints_deg") or [])}


def standing(key: str, arm: Any, sleep: Any) -> dict[str, Any]:
    """One reading of an arm that stands still: two readings a moment apart must agree."""
    first = reading(key, arm)
    sleep(STILL_GAP_S)
    second = reading(key, arm)
    moved_mm = math.dist(first["pose"][:3], second["pose"][:3])
    if moved_mm > STILL_MM:
        raise RobotProblem(f"the {KINDS[key].name} still moved {moved_mm:.1f} mm when it was read")
    return second


# The step


@dataclass
class MarkDrive:
    key: str  # m1 or nova
    places: list[dict[str, Any]]  # mark_places.plan
    tab: Any  # the Calibration tab's session: its work takes the readings, its lock guards them
    vision: Any  # the backend's vision service: the picture with its own depth
    done: int = 0  # places dealt with: a Resume goes on with the next one
    taken: int = 0
    missed: list[str] = field(default_factory=list)

    def tell(self, ended: bool = False) -> None:
        self.tab.drive["report"] = {"places": len(self.places), "done": self.done, "taken": self.taken, "missed": list(self.missed), "ended": ended}


def _at_place(ctx: Any, drive: MarkDrive, arm: Any, spec: ArmSpec, place: dict[str, Any]) -> str:
    """Drive to one place and read the mark there. The sentence of the reading; Refused and its kin say why there is none."""
    label, end, turn = f"place {place['number']} of {len(drive.places)}", (place["x_mm"], place["y_mm"]), place["turn_deg"]
    pose = arm.pose()
    if not pose or len(pose) < 4:
        raise StepFault(f"the {spec.name} does not report where it stands")
    try:
        stops = way(spec, pose, end, label)
    except StepPause as refused:
        raise Refused(f"not driven to: {refused.detail}") from refused
    for stop in stops[:-1]:
        _go(ctx, arm, spec, stop[0], stop[1], spec.travel_z_mm, "round its own axis, on its way", turn)
    _go(ctx, arm, spec, end[0], end[1], spec.travel_z_mm, f"with its mark at {label}", turn)
    ctx.sleep(STILL_S)
    tab = drive.tab
    with tab._lock:
        try:
            return calibration_marks.take(tab.work, drive.key, spec.name, lambda: standing(drive.key, arm, ctx.sleep), lambda: reading(drive.key, arm),
                                          drive.vision, tab.config, getattr(tab, "find_mark", None))
        except (Refused, NoPicture, RobotProblem):
            raise
        except Exception as error:  # the camera's or the detector's own error: one place without a reading, not a fault of the run
            refused = Refused(f"the reading failed ({type(error).__name__}: {error})")
            refused.frame = getattr(error, "frame", None)
            raise refused from error


def carry_mark(ctx: Any, box: Any) -> None:
    """The whole drive: park place, every place in turn, park place."""
    drive = ctx.mark_drive
    arm, spec = (ctx.nova, ctx.nova_spec) if drive.key == "nova" else (ctx.m1, ctx.m1_spec)
    _park_first(ctx, arm, spec)
    arm.hold_from(arm.pose())
    while drive.done < len(drive.places):
        ctx.checkpoint()
        place = drive.places[drive.done]
        try:
            words = _at_place(ctx, drive, arm, spec, place)
            drive.taken += 1
        except (Refused, NoPicture, RobotProblem) as error:
            kept = mark_picture.keep(getattr(error, "frame", None), mark_picture.cv2_of(drive.vision), getattr(ctx.log, "path", ""), place["number"])
            words = f"no reading: {error}" + (f"; {kept}" if kept else "")
            drive.missed.append(f"place {place['number']}: {error}" + (f" ({kept})" if kept else ""))
        ctx.log.event(f"place {place['number']} of {len(drive.places)}: {words}")
        drive.done += 1
        drive.tell()
    _park(ctx, arm, spec)
    drive.tell(ended=True)
    ctx.log.event(f"calibration drive of the {spec.name}: the mark was read at {drive.taken} of {len(drive.places)} places; "
                  "the result is on the Calibration screen, where a person saves it" + ("" if drive.taken else f"; {mark_picture.LOOK}"))


def launch(service: Any, key: str, notes: list[str]) -> dict[str, Any]:
    """Start the drive (the gate has just passed, so the spec and the places are there)."""
    from .v2_mark_gate import mark_facts

    tab = getattr(service, "calibration", None)
    if tab is None or getattr(tab, "robot_key", None) != key:
        return {"started": False, "problems": [NOT_FROM_HERE]}
    config, spec, name, speed = service.config, drive_spec(service.config, key), KINDS[key].name, drive_speed(service.config, key)
    places = mark_facts(service, key)["places"]
    words = (f"V2 cell, calibration drive of the {name}: it carries its printed mark to {len(places)} places at its travel height "
             f"{spec.travel_z_mm:g} mm; no going down, no vacuum, no conveyor; speed {speed} %")
    log = RunLog(service.out_dir, speed, _approvals(config), 1, {"live_config": config.path, f"calib3d_{key}": config.path_value("v2", f"calib3d_{key}_file")},
                 on_row=service._publish("trace"), what=words)
    inputs = NovaInputs(service.nova_link(), service.clock) if key == "nova" else SimpleNamespace(stop=lambda: None)
    session = Session(None, [], inputs)
    try:
        if key == "nova":
            inputs.start()
            inputs.wait_first()
        arm = build_nova(service, inputs, log, spec, speed) if key == "nova" else build_m1(service, log, spec, speed)
        session.arms.append(arm)  # before it is opened: whatever fails in there, _refused closes and disables it
        arm.open()
    except Exception as fault:  # not only StepFault: nothing may leave the robot enabled and held
        return _refused(log, session, fault)
    try:  # anything that fails from here on must not leave the robot enabled and held
        with tab._lock:  # a drive starts with its own readings; tape crosses touched by hand stay
            tab.work.known_mark = files.saved_mark(config, key)
            tab.work.drop(lambda cross: bool(cross.get("mark")))
        drive = MarkDrive(key, places, tab, service.vision_service)
        drive.tell()
        arms = {"nova": arm, "nova_spec": spec} if key == "nova" else {"m1": arm, "m1_spec": spec}

        def build(controller: V2RunController) -> V2Context:
            return V2Context(None, service.vision, V2Limits(0.0, 0.0, 0.0, 1, 0.0, 1, {}), log, controller.checkpoint, controller.sleep,
                             service.clock, session=session, mark_drive=drive, **arms)

        service.controller = V2RunController(build, 1, session, log, on_change=service._publish("run"), steps=(STEPS[key],),
                                             actions={STEPS[key]: carry_mark})
        service.controller.start()
    except Exception as error:
        return _refused(log, session, error)
    return {"started": True, "run_log": str(log.path), "notes": notes}
