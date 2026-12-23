"""The single-arm runs of the V2 cell: the M1 Pro's card test, the Nova 2 to its park place, the Nova 2's hover test.
Each is one step with one arm as its session and no conveyor. The box cycle is v2_arms.launch_cycle."""

from __future__ import annotations

from typing import Any

from ..v2_cell import pick_zones
from .runlog import RunLog
from .states import StepFault
from .v2_arms import Session, _approvals, _refused, build_m1, build_nova, m1_spec, nova_spec
from .v2_cycle import V2RunController
from .v2_devices import NovaInputs
from .v2_pick_steps import ARM_ACTIONS, NOVA_HOVER_ACTIONS, NOVA_HOVER_STEPS, NOVA_PARK_ACTIONS
from .v2_states import V2State
from .v2_steps import V2Context, V2Limits
from .vision_v2 import robot_points


def launch_m1_card(service: Any, notes: list[str]) -> dict[str, Any]:
    """The M1 Pro alone: the card from Belt B into the box, where both lie now. No conveyor moves."""
    from types import SimpleNamespace

    config, spec = service.config, m1_spec(service.config, ("card",))
    speed = int(config.value("v2", "m1_speed_percent"))
    words = f"V2 cell, M1 Pro card test: the card from Belt B into the box, heights from {config.value('v2', 'heights_from')}; no conveyor; speed {speed} %"
    log = RunLog(service.out_dir, speed, _approvals(config), 1, {"live_config": config.path, "calib3d_m1": config.path_value("v2", "calib3d_m1_file")},
                 on_row=service._publish("trace"), what=words)
    session = Session(None, [], SimpleNamespace(stop=lambda: None))
    try:
        m1 = build_m1(service, log, spec)
        m1.open()
        session.arms.append(m1)
    except StepFault as fault:
        return _refused(log, session, fault)
    limits = V2Limits(0.0, 0.0, 0.0, 1, 0.0, 1, pick_zones(config))

    def build(controller: V2RunController) -> V2Context:
        return V2Context(None, service.vision, limits, log, controller.checkpoint, controller.sleep, service.clock, m1=m1, m1_spec=spec,
                         locate=lambda robot, frame, objects: robot_points(service.vision, config, frame, objects, robot)[0], session=session)

    step = next(iter(ARM_ACTIONS["card"]))
    service.controller = V2RunController(build, 1, session, log, on_change=service._publish("run"), steps=(step,), actions=ARM_ACTIONS["card"])
    service.controller.start()
    return {"started": True, "run_log": str(log.path), "notes": notes}


PARK_SPEED_PERCENT = 15  # the joint move to the park place sweeps the whole arm round its base: slowly


def launch_nova_park(service: Any, notes: list[str]) -> dict[str, Any]:
    config = service.config
    speed = min(PARK_SPEED_PERCENT, int(config.value("nova", "speed_cap_percent")))
    log = RunLog(service.out_dir, speed, _approvals(config), 1, {"live_config": config.path}, on_row=service._publish("trace"),
                 what=f"V2 cell, Nova 2 to its taught park place by its joint angles; no conveyor, no gripper; speed {speed} %")
    inputs = NovaInputs(service.nova_link(), service.clock)
    session = Session(None, [], inputs)
    try:
        inputs.start()
        inputs.wait_first()
        nova = build_nova(service, inputs, log, speed)
        nova.open()
        session.arms.append(nova)
    except StepFault as fault:
        return _refused(log, session, fault)
    limits = V2Limits(0.0, 0.0, 0.0, 1, 0.0, 1, {})

    def build(controller: V2RunController) -> V2Context:
        return V2Context(None, service.vision, limits, log, controller.checkpoint, controller.sleep, service.clock, nova=nova, session=session)

    service.controller = V2RunController(build, 1, session, log, on_change=service._publish("run"), steps=(V2State.NOVA_PARK,),
                                         actions=NOVA_PARK_ACTIONS)
    service.controller.start()
    return {"started": True, "run_log": str(log.path), "notes": notes}


def launch_nova_hover(service: Any, notes: list[str]) -> dict[str, Any]:
    config, spec = service.config, nova_spec(service.config, pick=False)
    speed = int(config.value("nova", "speed_cap_percent"))
    words = f"V2 cell, Nova 2 hover test at {spec.travel_z_mm:g} mm: no going down, no vacuum, no conveyor; speed {speed} %"
    log = RunLog(service.out_dir, speed, _approvals(config), 1, {"live_config": config.path, "calib3d_nova": config.path_value("v2", "calib3d_nova_file")},
                 on_row=service._publish("trace"), what=words)
    inputs = NovaInputs(service.nova_link(), service.clock)
    session = Session(None, [], inputs)
    try:
        inputs.start()
        inputs.wait_first()
        nova = build_nova(service, inputs, log)
        nova.open()
        session.arms.append(nova)
    except StepFault as fault:
        return _refused(log, session, fault)
    limits = V2Limits(0.0, 0.0, 0.0, 1, 0.0, 1, pick_zones(config))

    def build(controller: V2RunController) -> V2Context:
        return V2Context(None, service.vision, limits, log, controller.checkpoint, controller.sleep, service.clock, nova=nova, nova_spec=spec,
                         locate=lambda robot, frame, objects: robot_points(service.vision, config, frame, objects, robot)[0],
                         session=session, hover_wait_s=float(config.value("v2", "m1_hover_wait_s") or 0.0))

    service.controller = V2RunController(build, 1, session, log, on_change=service._publish("run"), steps=NOVA_HOVER_STEPS, actions=NOVA_HOVER_ACTIONS)
    service.controller.start()
    return {"started": True, "run_log": str(log.path), "notes": notes}
