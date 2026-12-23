"""The arms of a V2 run: built from the settings, opened for the run, and one session for the run controller.

Who does each of the arms' steps is a setting (v2.candy_by, v2.card_by, v2.lid_by: hand or arm), so the cell can be
brought up one arm step at a time. A robot is opened only when one of its steps is its own. While an arm holds its
robot's dashboard port, that robot's conveyor outputs go through the arm's connection (v2_devices.Sender channels).
"""

from __future__ import annotations

import math
import threading
from typing import Any

from ..adapters.choton import model_in_use
from ..adapters.box_colour import COLOURS, colour_reader
from ..dobot_link import dobot_api_loader
from ..v2_cell import pick_zones
from .runlog import RunLog
from .states import StepFault
from .v2_arm_steps import hover_limits, way_problem
from .v2_clear import notes as clearance_notes, taught_rims
from .v2_cycle import V2RunController
from .v2_devices import NovaInputs, Sender, V2Cell, conveyors_from, sensors_from
from .v2_m1 import ARM_CODES, M1Arm
from .v2_nova import NovaArm, limits_from, outside
from .v2_pick_steps import ARM_ACTIONS, NOVA_HOVER_ACTIONS, NOVA_HOVER_STEPS, NOVA_PARK_ACTIONS, ArmSpec, park_arms
from .v2_states import V2_STEPS, V2State
from .v2_steps import STEPS, V2Context, V2Limits
from .vision_v2 import camera_place, depth_things, highest, picture_direction, robot_points

STEP_KEYS = ("candy", "card", "lid")
M1_HEIGHTS = {"card": ("card_pick", "card_place"), "lid": ("lid_pick", "lid_place")}


def who(config: Any) -> dict[str, str]:
    """candy, card, lid -> "hand" or "arm"."""
    return {key: ("arm" if config.value("v2", f"{key}_by") == "arm" else "hand") for key in STEP_KEYS}


def robots_used(config: Any) -> set[str]:
    by = who(config)
    return ({"nova2"} if by["candy"] == "arm" else set()) | ({"m1pro"} if "arm" in (by["card"], by["lid"]) else set())


def _numbers(config: Any, keys: list[str]) -> list[float] | None:
    values = [config.value("v2", key) for key in keys]
    return None if any(value is None for value in values) else [float(value) for value in values]


def m1_spec(config: Any, steps: tuple[str, ...] = ("card", "lid")) -> ArmSpec | None:
    """The M1 Pro's taught values for these steps; None while one is missing (the gate names it)."""
    if config.value("v2", "heights_from") == "camera":  # measured tops inside taught limits; the lid's place height stays taught
        base = _numbers(config, ["m1_travel_z_mm", "m1_park_x_mm", "m1_park_y_mm", "m1_floor_z_mm", "pick_press_mm", "place_clear_mm",
                                 *(["m1_lid_place_z_mm"] if "lid" in steps else [])])
        limits = hover_limits(config)
        if base is None or limits is None:
            return None
        heights = {"floor": base[3], "press": base[4], "clear": base[5], **({"lid_place": base[6]} if "lid" in steps else {})}
        return ArmSpec("M1 Pro", "m1pro", base[0], (base[1], base[2]), heights, lambda start, end, name: way_problem(limits, start, end, name),
                       lambda point: limits.reach_min_mm <= math.hypot(point[0], point[1]) <= limits.reach_max_mm)
    names = [name for step in steps for name in M1_HEIGHTS[step]]
    values, limits = _numbers(config, ["m1_travel_z_mm", "m1_park_x_mm", "m1_park_y_mm", *(f"m1_{name}_z_mm" for name in names)]), hover_limits(config)
    if values is None or limits is None:
        return None
    return ArmSpec("M1 Pro", "m1pro", values[0], (values[1], values[2]), dict(zip(names, values[3:])),
                   lambda start, end, name: way_problem(limits, start, end, name),
                   lambda point: limits.reach_min_mm <= math.hypot(point[0], point[1]) <= limits.reach_max_mm)


def nova_spec(config: Any, pick: bool = True) -> ArmSpec | None:
    camera = pick and config.value("v2", "heights_from") == "camera"
    names = ["candy_pick", "candy_place"] if pick and not camera else []
    values = _numbers(config, ["nova_travel_z_mm", "nova_park_x_mm", "nova_park_y_mm", *(f"nova_{name}_z_mm" for name in names)])
    limits = limits_from(config.value("nova", "workspace_limits_mm"))
    if values is None or limits is None:
        return None
    travel = values[0]
    measured = _numbers(config, ["nova_floor_z_mm", "pick_press_mm", "place_clear_mm"]) if camera else []
    if measured is None:
        return None
    heights = dict(zip(("floor", "press", "clear"), measured)) if camera else dict(zip(names, values[3:]))
    return ArmSpec("Nova 2", "nova2", travel, (values[1], values[2]), heights,
                   lambda start, end, name: _nova_way(limits, travel, start, end, name),
                   lambda point: not outside(limits, [point[0], point[1], travel]))


BASE_CLEAR_MM = 300.0  # a straight move of the Nova 2 must stay this far from its own base axis. 10 Dec 2026, run 20261210_145632:
# at 252 mm (travel height 222 mm) its Joint 3 reached its limit, alarm 69; 254 to 259 mm had worked on 8 Dec. Was 200.


def _nova_way(limits: Any, travel: float, start: Any, end: Any, name: str) -> str:
    problem = outside(limits, [end[0], end[1], travel])
    if problem:
        return f"{name}: {problem}"
    nearest = min(math.hypot(start[0] + part / 50 * (end[0] - start[0]), start[1] + part / 50 * (end[1] - start[1])) for part in range(51))
    if nearest < min(BASE_CLEAR_MM, math.hypot(start[0], start[1]) - 1.0):  # an arm that stands nearer may move away, not nearer  # 8 Dec 2026: it stood at (302, -336), and the line to its park place passes 15 mm from the base
        return f"the straight move to {name} passes {nearest:.0f} mm from the Nova 2's own base, nearer than {BASE_CLEAR_MM:g} mm"
    return ""


def park_joints(config: Any) -> list[float] | None:
    try:
        angles = [float(part) for part in str(config.value("v2", "nova_park_joints")).split(",")]
    except ValueError:
        return None
    return angles if len(angles) == 6 else None


def tool_direction(config: Any) -> list[float] | None:
    try:
        angles = [float(part) for part in str(config.value("v2", "nova_tool_rxryrz_deg")).split(",")]
    except (ValueError, KeyError):
        return None
    return angles if len(angles) == 3 else None


def lid_heights(config: Any) -> dict[str, tuple[Any, Any]]:
    """colour -> (lid height, closed box height) for the M1 Pro, as taught (v2.m1_lid_pick_z_<colour>_mm, _place_); None where not."""
    raw = config.raw.get("v2") or {}
    return {colour: tuple((raw.get(f"m1_lid_{what}_z_{colour}_mm") or {}).get("value") for what in ("pick", "place")) for colour in COLOURS}


def build_m1(service: Any, log: Any, spec: ArmSpec) -> M1Arm:
    config, limits = service.config, hover_limits(service.config)
    value = lambda key: config.value("v2", key)  # noqa: E731 (short local helper)
    stop = {int(value(f"{belt}_run_do")): 1 - int(value(f"{belt}_run_on_value")) for belt in ("belt_a", "belt_b")}
    forward = {int(value(f"{belt}_dir_do")): int(value(f"{belt}_dir_forward_value")) for belt in ("belt_a", "belt_b")
               if value(f"{belt}_dir_do") is not None}
    coloured = [height for pair in lid_heights(config).values() for height in pair if height is not None]  # no move below any taught height
    lowest = spec.heights["floor"] if "floor" in spec.heights else min([spec.travel_z_mm, *spec.heights.values(), *coloured])
    floor = lowest - 1.0  # no move below the lowest taught height (or the floor of the measured heights) can be sent
    return M1Arm(service.link, int(value("m1_speed_percent")), (limits.reach_min_mm, limits.reach_max_mm), floor,
                 {int(config.value("dobot", "vacuum_do")): 0, int(config.value("dobot", "blow_do")): 0},
                 int(config.value("dobot", "move_port")), float(config.value("control", "move_reply_timeout_s")), log.command,
                 dobot_api_loader(config.path_value("dobot", "api_path")), grip=True, conveyor_stop=stop, conveyor_forward=forward,
                 arm_code=ARM_CODES[value("m1_arm_side")])


def build_nova(service: Any, inputs: Any, log: Any, speed_percent: int | None = None) -> NovaArm:
    config = service.config
    value = lambda key: config.value("v2", key)  # noqa: E731 (short local helper)
    run_do, on = int(value("long_run_do")), int(value("long_run_on_value"))
    conveyor = {"do": {run_do, int(value("long_dir_do"))}, "ao": value("long_speed_ao"), "ao_max_v": value("long_speed_ao_max_v"),
                "stop": {run_do: 1 - on}}
    cap = int(config.value("nova", "speed_cap_percent"))
    return NovaArm(service.nova_link(), inputs, min(cap, int(speed_percent or value("nova_speed_percent") or cap)),
                   limits_from(config.value("nova", "workspace_limits_mm")), (int(value("nova_vacuum_tool_do")), int(value("nova_release_tool_do"))),
                   conveyor, float(config.value("control", "move_reply_timeout_s")), log.command, clock=service.clock,
                   park_joints=park_joints(config), tool_direction=tool_direction(config))


STOP_WAIT_S = 3.0  # how long the software stop waits for an arm's answer before it goes on to the conveyors


def arm_name(arm: Any) -> str:
    return {"NovaArm": "Nova 2", "M1Arm": "M1 Pro"}.get(type(arm).__name__, "an arm")


class Session:
    """What the run controller calls its session: the conveyors (if this run has them) and the arms it opened."""

    def __init__(self, cell: Any, arms: list[Any], inputs: Any) -> None:
        self.cell, self.arms, self.inputs = cell, arms, inputs
        self.keeps: list[Any] = []  # arms that still hold an item they could not put down: their suction stays on (v2_settle.py)

    def outputs_off(self) -> list[str]:
        reports = self.cell.outputs_off() if self.cell is not None else []
        for arm in self.arms:
            reports += [f"{arm_name(arm)} keeps its suction on: it holds an item it could not put down"] if arm in self.keeps else arm.outputs_off()
        return reports

    def software_estop(self) -> list[str]:
        """Software e-stop (not the physical emergency stop): both arms are told at the same time, then every conveyor.
        An arm that does not answer does not hold up the other (10 Dec 2026 review: the M1 Pro's socket waits up to 60 s)."""
        answers: dict[int, list[str]] = {}
        for arm in self.arms:
            arm.estopped = True  # from now on the Nova 2's own gate refuses every move
        threads = [threading.Thread(target=lambda arm=arm: answers.__setitem__(id(arm), arm.software_estop()), daemon=True) for arm in self.arms]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(STOP_WAIT_S)
        silent = "no answer to the stop within {:g} s: press the physical emergency stop".format(STOP_WAIT_S)
        reports = [report for arm in self.arms for report in answers.get(id(arm), [f"{arm_name(arm)}: {silent}"])]
        return reports + (self.cell.outputs_off() if self.cell is not None else [])

    def close(self) -> list[str]:
        reports = self.cell.outputs_off() if self.cell is not None else []  # while the arms' connections are still open
        for arm in self.arms:  # an item that could not be put down is not dropped when the run ends: a person takes it off
            kept = arm in self.keeps
            reports += [f"{arm_name(arm)} still holds an item and keeps its suction on: take it off the cup by hand; the suction "
                        "goes off at the next Start"] if kept else []
            reports += arm.close(keep_grip=True) if kept else arm.close()
        self.inputs.stop()
        return reports

    def alarm_text(self) -> str:
        texts = [text for text in (arm.alarm_text() for arm in self.arms) if text != "no error"]
        return "; ".join(texts) or "no error"

    def alarm_that_stopped_a_move(self) -> str:
        """After a move reply that never came: the alarm of the arm that reports one, or '' (run_context.robot_call)."""
        return "; ".join(text for arm in self.arms if (text := getattr(arm, "alarm_that_stopped_a_move", lambda: "")()))

    def clear_alarm(self) -> str:
        return "; ".join(arm.clear_alarm() for arm in self.arms) or "no arm is in use in this run"


def _refused(log: Any, session: Session, fault: Exception) -> dict[str, Any]:
    session.close()
    log.event("start refused", fault=str(fault), state="IDLE")
    log.close()
    return {"started": False, "problems": [str(fault)]}


def _approvals(config: Any) -> str:
    return f"M1 Pro: {config.value('dobot', 'teacher_approval')}; Nova 2: {config.value('nova', 'teacher_approval')}"


def launch_cycle(service: Any, operator: dict[str, Any], notes: list[str]) -> dict[str, Any]:
    """The box cycle with at least one of the arms' steps done by its arm."""
    config, by, used = service.config, who(service.config), robots_used(service.config)
    done_by = ", ".join(f"{key} by {'its arm' if by[key] == 'arm' else 'hand'}" for key in STEP_KEYS)
    log = RunLog(service.out_dir, int(config.value("v2", "m1_speed_percent")), _approvals(config), operator["boxes"],
                 {"live_config": config.path}, on_row=service._publish("trace"), what=f"V2 cell, box cycle: {done_by}")
    log.event(model_in_use(service.vision))
    inputs = NovaInputs(service.nova_link(), service.clock)
    session, specs, channels = Session(None, [], inputs), {}, {}
    try:
        inputs.start()
        inputs.wait_first()
        if "m1pro" in used:
            specs["m1pro"] = m1_spec(config, tuple(key for key in ("card", "lid") if by[key] == "arm"))
            m1 = build_m1(service, log, specs["m1pro"])
            m1.tool_r_deg = ((config.raw.get("v2") or {}).get("m1_tool_r_deg") or {}).get("value")
            m1.open()
            session.arms.append(m1)
            channels["m1pro"] = m1.channel
        if "nova2" in used:
            specs["nova2"] = nova_spec(config)
            nova = build_nova(service, inputs, log)
            nova.open()
            session.arms.append(nova)
            channels["nova2"] = nova.send
        session.cell = V2Cell(conveyors_from(config), sensors_from(config),
                              Sender({"m1pro": service.link, "nova2": service.nova_link()}, log.command, channels=channels), inputs)
        reports = session.cell.outputs_off()  # every conveyor to its stop level before the first step
        reports += [report for arm in session.arms for report in arm.outputs_off()]  # and no suction left on from a run before
        if any("NOT stopped" in report for report in reports):
            raise StepFault("; ".join(report for report in reports if "NOT stopped" in report))
    except StepFault as fault:
        return _refused(log, session, fault)
    try:  # anything that fails from here on must not leave the robots enabled and held (10 Dec 2026 review)
        log.event(f"outputs at the start: {'; '.join(reports)}", state="IDLE")
        notes = [*notes, *clearance_notes(lid_heights(config), config.value("v2", "m1_travel_z_mm"), config.value("v2", "m1_floor_z_mm"))]
        first_steps = None
        if session.cell.sees_box("m1") and not session.cell.sees_box("nova"):  # the first step would carry it off the end
            first_steps = V2_STEPS[V2_STEPS.index(V2State.FEED_CARD):]
            notes = [*notes, "a box stands at the M1 Pro: the first box begins there (card, lid, out); its candy steps are not done"]
            log.event(notes[-1], state="IDLE")
        value = lambda key: config.value("v2", key)  # noqa: E731 (short local helper)
        limits = V2Limits(float(value("box_travel_timeout_s")), float(value("feed_timeout_s")), float(value("settle_s")), int(value("feed_frames")),
                          float(value("box_out_extra_s")), int(value("candies_per_box")), pick_zones(config), int(value("feed_cycles") or 1))
        arms = {arm.__class__.__name__: arm for arm in session.arms}
        gap = (float(value("candy_gap_x_mm") or 0.0), float(value("candy_gap_y_mm") or 0.0))

        def build(controller: V2RunController) -> V2Context:
            return V2Context(session.cell, service.vision, limits, log, controller.checkpoint, controller.sleep, service.clock,
                             m1=arms.get("M1Arm"), m1_spec=specs.get("m1pro"), nova=arms.get("NovaArm"), nova_spec=specs.get("nova2"),
                             locate=lambda robot, frame, objects: robot_points(service.vision, config, frame, objects, robot)[0],
                             session=session, candy_gap_mm=gap, direction=picture_direction(service.vision), eye=lambda robot: camera_place(config, robot),
                             candy_manner=str(value("candy_long_side")), turn_sign=int(value("nova_turn_sign")),
                             nova_tool_mm=(float(value("nova_tool_dx_mm") or 0.0), float(value("nova_tool_dy_mm") or 0.0)),
                             pick_check=str(value("pick_check")) == "on", m1_turn_sign=int(value("m1_turn_sign") or 0),
                         depth_things=depth_things(service.vision, config), box_top=highest(service.vision, config), box_rims=taught_rims(config), lid_heights=lid_heights(config), m1_floor_z_mm=value("m1_floor_z_mm"),
                         box_colour=colour_reader(config.path_value("vision", "box_colour_lib")),
                         m1_lid_mm=(float(value("m1_lid_dx_mm") or 0.0), float(value("m1_lid_dy_mm") or 0.0)))

        actions = {**STEPS, **{step: action for key in STEP_KEYS if by[key] == "arm" for step, action in ARM_ACTIONS[key].items()}}
        for first in {V2_STEPS[0], (first_steps or V2_STEPS)[0]}:  # each box begins with both arms at their park places
            actions[first] = (lambda action: lambda ctx, box: (park_arms(ctx), action(ctx, box))[1])(actions[first])
        service.controller = V2RunController(build, operator["boxes"], session, log, on_change=service._publish("run"), actions=actions,
                                             first_steps=first_steps)
        service.controller.start()
    except Exception as error:
        return _refused(log, session, error)
    return {"started": True, "run_log": str(log.path), "notes": notes}
