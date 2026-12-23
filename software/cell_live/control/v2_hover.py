"""The M1 Pro hover test from the run service's side: the facts for its gate, and its start.

Kept apart from v2_service.py (the conveyor run) so each file stays short. The test is one run of one step
(v2_arm_steps.m1_hover) with the M1 Pro as its session (v2_m1.M1Arm); Pause, Abort and the software e-stop are
the run controller's. Nothing is sent before Start with a one-time arm token.
"""

from __future__ import annotations

from typing import Any

from ..dobot_link import dobot_api_loader
from .runlog import RunLog
from .states import StepFault
from .v2_arm_steps import ARM_STEPS, HOVER_STEPS, HoverContext, hover_facts, hover_limits
from .v2_cycle import V2RunController
from .v2_m1 import ARM_CODES, M1Arm
from .vision_v2 import calibrations, robot_points


def _fields(service: Any) -> dict[str, Any]:
    packet = getattr(service.link, "last_packet", None)
    return dict(getattr(packet, "fields", None) or {})


def arm_facts(service: Any) -> dict[str, Any]:
    """Where the arm stands and what the camera gives it to fly to, for the gate. Values only: nothing is sent."""
    config, session = service.config, service.vision
    latest = getattr(session, "latest", None) if session is not None else None
    objects = [dict(found) for found in latest[1]] if latest else None
    points, note = robot_points(session, config, latest[0], objects) if latest else (None, "no camera picture with detections yet")
    facts = hover_facts(hover_limits(config), _fields(service), objects, points, note)
    facts["calibration"] = calibrations(config)[1].get("m1pro")
    return facts


def _pose_now(service: Any) -> list[float] | None:
    try:
        return service.link.read_feedback().fields.get("pose_xyzr")  # one fresh packet from the feedback port (read only)
    except Exception:
        return _fields(service).get("pose_xyzr")


def nova_facts(service: Any) -> dict[str, Any]:
    """The Nova 2 as its feedback check last read it, and what its 3D calibration check says. Nothing is sent."""
    last = getattr(getattr(service.poller, "checks", {}).get("nova_feedback"), "last", None)
    return {"fields": last[1] if last and isinstance(last[1], dict) else None, "calibration": calibrations(service.config)[1].get("nova2")}


def launch_hover(service: Any, notes: list[str]) -> dict[str, Any]:
    config = service.config
    limits = hover_limits(config)  # the gate has just passed: every value is there
    speed = int(config.value("v2", "m1_speed_percent"))
    words = f"V2 cell, M1 Pro hover test at {limits.hover_z_mm:g} mm: no going down, no vacuum, no conveyor; speed {speed} %"
    hashed = {"live_config": config.path, "calib3d_m1": config.path_value("v2", "calib3d_m1_file")}
    log = RunLog(service.out_dir, speed, f"M1 Pro: {config.value('dobot', 'teacher_approval')}", 1, hashed,
                 on_row=service._publish("trace"), what=words)
    gripper_off = {int(config.value("dobot", key)): 0 for key in ("vacuum_do", "blow_do")}
    arm = M1Arm(service.link, speed, (limits.reach_min_mm, limits.reach_max_mm), limits.hover_z_mm - 0.5, gripper_off,
                int(config.value("dobot", "move_port")), float(config.value("control", "move_reply_timeout_s")), log.command,
                dobot_api_loader(config.path_value("dobot", "api_path")), arm_code=ARM_CODES[config.value("v2", "m1_arm_side")])
    try:
        arm.open()
    except StepFault as fault:
        log.event("start refused", fault=str(fault), state="IDLE")
        log.close()
        return {"started": False, "problems": [str(fault)]}

    def build(controller: V2RunController) -> HoverContext:
        locate = lambda frame, objects: robot_points(service.vision, config, frame, objects)[0]  # noqa: E731 (short local helper)
        return HoverContext(arm, service.vision, locate, lambda: _pose_now(service), limits, log, controller.checkpoint,
                            controller.sleep, service.clock)

    service.controller = V2RunController(build, 1, arm, log, on_change=service._publish("run"), steps=HOVER_STEPS, actions=ARM_STEPS)
    service.controller.start()
    return {"started": True, "run_log": str(log.path), "notes": notes}
