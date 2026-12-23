"""An arm of the V2 cell moved by the operator's own presses: Home, and the jog pad.

Asked for by the user at the cell on 14 Dec 2026 ("add home button for both arms ... a circle type position change
button for each arm, like dobot studio to control and change axis of each arm"); asked whether the teacher had
approved this new motion code, he answered the same afternoon: "Teacher approved both". Each is a run like the arms'
hover tests: its own gate (v2_hand_gate.py), a one-time arm token, Start; Pause, Abort and the SOFTWARE STOP are the
run controller's. The page's side (the presses, what it shows) is hand_presses.py.

Home: the arm goes to its taught park place. Straight up first when it stands low, then at its travel height in
checked straight moves (round its own axis where the straight line is refused: v2_moves.way). The Nova 2 has its
ONE joint move for what no straight move solves (it stands on the far side of its base, or its wrist is wound), at
15 % speed, as the Run screen's park stage does it.
Jog: the arm is enabled and stands. Each press is ONE straight move of at most MAX_STEP_MM along x, y or z, or a
turn of the tool about the vertical, and the next press is taken only when that move has ended. A step is checked
before it is sent by the rules of a run: x and y by the arm's own way rule (M1 Pro: reach ring and J1 range; Nova 2:
workspace box and 300 mm from its base), z from just under the lowest height taught for that arm up to its ceiling
(M1 Pro: its travel height; Nova 2: the top of its workspace box), the tool at most a quarter turn from its taught
direction. A press that is refused moves nothing and the jog goes on.
What cannot be sent at all: a gripper output switched on, a conveyor output, a move below that floor, and any
joint move but the Nova 2's one to its park place. NOTHING looks at what stands under or beside the tool: the
operator does, before each press. The speed is the calibration drive's (20 %), or the run's own setting where that
is lower. An interruption (Pause, Abort, a fault) leaves the arm where it stands: nothing is carried, so nothing
is put down and no arm drives to its park place by itself. A jog without a press for IDLE_END_S ends by itself,
and the arm is disabled when the run ends.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from .calibration_robot import KINDS
from .run_context import robot_call
from .runlog import RunLog
from .states import MOVE_REFUSED, StepFault, StepPause
from .v2_arms import Session, _approvals, _refused
from .v2_cycle import V2RunController
from .v2_devices import NovaInputs
from .v2_hand_arms import HOME_BELOW_MM, build_m1, build_nova, z_range
from .v2_mark_run import drive_spec, drive_speed
from .v2_moves import _go, _park_first
from .v2_states import V2State
from .v2_steps import V2Context, V2Limits

MAX_STEP_MM = 50.0  # SETTING: the longest step one press may ask for
MAX_STEP_DEG = 30.0  # SETTING: the largest turn of the tool one press may ask for
QUARTER_DEG = 90.0  # the arms' own limit of a tool turn (v2_m1.move_to, v2_nova.move_to)
IDLE_END_S = 180.0  # SETTING: a jog without a press ends by itself after this long, and the arm is disabled
WAIT_S = 0.05  # how often the jog looks for a press
TURN_WAIT_S, TURN_NEAR_DEG = 10.0, 1.0  # the Nova 2's tool has turned when it reports the angle this near
AXES = {"x": 0, "y": 1, "z": 2}
STATES = {("m1", "home"): V2State.M1_HOME, ("nova", "home"): V2State.NOVA_HOME,
          ("m1", "jog"): V2State.M1_JOG, ("nova", "jog"): V2State.NOVA_JOG}


@dataclass
class HandRun:
    key: str  # m1 or nova
    what: str  # home or jog
    arm: Any
    spec: Any  # v2_pick_steps.ArmSpec: travel height, park place, the arm's own way rule
    floor_z_mm: float
    ceiling_z_mm: float
    turn_deg: float = 0.0  # where the tool stands from the direction the arm's moves keep
    begun: bool = False
    last_s: float = 0.0  # when the last press was taken: IDLE_END_S later the jog ends by itself
    said: dict[str, Any] = field(default_factory=dict)  # the answer to the last press, for the page
    _lock: Any = field(default_factory=threading.Lock)
    _answered: Any = field(default_factory=threading.Event)
    _press: Any = None  # the press that is asked or being done: no second one is taken meanwhile
    _taken: bool = False

    def ask(self, press: tuple) -> bool:
        """Hand one press to the run. False while the one before is not done: one step per press, none waits in a queue."""
        with self._lock:
            if self._press is not None:
                return False
            self._press, self._taken = press, False
            self._answered.clear()
            return True

    def take(self) -> tuple | None:
        with self._lock:
            if self._press is None or self._taken:
                return None
            self._taken = True
            return self._press

    def answer(self, ok: bool, message: str) -> None:
        said = {"ok": ok, "message": message, "pose": where(self)}
        with self._lock:
            self.said, self._press = said, None
        self._answered.set()

    def wait(self, timeout_s: float) -> bool:
        return self._answered.wait(timeout_s)


def where(hand: HandRun) -> list[float] | None:
    """The arm's own position right now, for the page; None when it does not report one."""
    try:
        pose = hand.arm.pose()
    except Exception:
        return None
    return [round(float(value), 1) for value in pose[:6]] if pose and len(pose) >= 4 and None not in pose[:4] else None


def _pose(hand: HandRun) -> list[float]:
    pose = hand.arm.pose()
    if not pose or len(pose) < (6 if hand.key == "nova" else 4) or any(value is None for value in pose[:4]):
        raise StepFault(f"the {hand.spec.name} does not report where it stands")
    return [float(value) for value in pose]


def _turn_now(hand: HandRun, pose: list[float]) -> float:
    """Where the tool stands from the direction the arm's moves keep, deg; never more than the quarter turn."""
    angle = pose[5] - hand.arm.orientation[2] if hand.key == "nova" else pose[3] - hand.arm.r_deg
    return round(max(-QUARTER_DEG, min(QUARTER_DEG, (angle + 180.0) % 360.0 - 180.0)), 1)


def _turned(ctx: Any, hand: HandRun) -> bool:
    """The Nova 2 reports a place as reached while its tool still turns there: wait until the tool stands as asked."""
    if hand.key != "nova":
        return True  # the M1 Pro's move is done when its controller says so
    wanted, deadline_s = hand.arm.orientation[2] + hand.turn_deg, ctx.clock() + TURN_WAIT_S
    while ctx.clock() < deadline_s:
        if abs((_pose(hand)[5] - wanted + 180.0) % 360.0 - 180.0) <= TURN_NEAR_DEG:
            return True
        ctx.sleep(WAIT_S)
    return False


def _step(ctx: Any, hand: HandRun, axis: str, amount: float) -> str:
    """One checked step. StepPause with the reason when it is refused: nothing was sent then."""
    pose, spec = _pose(hand), hand.spec
    end, turn, unit = pose[:3], hand.turn_deg, "deg" if axis == "r" else "mm"
    if axis == "r":
        turn = round(turn + amount, 1)
        if abs(turn) > QUARTER_DEG:
            raise StepPause(MOVE_REFUSED, f"the tool would stand {turn:+g} deg from its taught direction: at most a quarter turn each way")
    else:
        end[AXES[axis]] += amount
        if axis == "z" and not hand.floor_z_mm <= end[2] <= hand.ceiling_z_mm:
            raise StepPause(MOVE_REFUSED, f"z = {end[2]:.1f} mm is outside what a jog of the {spec.name} may reach: {hand.floor_z_mm:g} mm "
                                          f"(just under its lowest taught height) to {hand.ceiling_z_mm:g} mm")
        problem = "" if axis == "z" else spec.way(pose, end, "the place of that step")
        if problem:
            raise StepPause(MOVE_REFUSED, problem)
    _go(ctx, hand.arm, spec, end[0], end[1], end[2], f"jog, {axis} {amount:+g} {unit}:", turn)
    hand.turn_deg = turn
    late = "" if axis != "r" or _turned(ctx, hand) else f"; it had not reported the end of the turn after {TURN_WAIT_S:g} s: wait before the next press"
    return f"{spec.name}: {axis} {amount:+g} {unit} done{late}"


def _home(ctx: Any, hand: HandRun) -> str:
    """To the park place. The Nova 2 by its joint move when its wrist is wound or no straight way is accepted, after a
    lift straight up where that can be sent; the M1 Pro has no joint move: its refused way pauses or is answered."""
    arm, spec = hand.arm, hand.spec
    joints, how = bool(getattr(arm, "park_joints", None)), ""
    if joints and arm.wrist_wound():
        why = "its wrist was wound"
    else:
        try:
            _park_first(ctx, arm, spec)
            why = ""
        except StepPause as refused:
            if not joints:
                raise
            why = f"no straight way was accepted ({refused.detail})"
    if why:
        pose = _pose(hand)
        if pose[2] < spec.travel_z_mm - 5.0:
            try:
                _go(ctx, arm, spec, pose[0], pose[1], spec.travel_z_mm, "lifts straight up to its travel height before its joint move")
            except StepPause:  # outside its workspace box no straight move can be sent: the joint move starts where it stands
                pass
        robot_call(ctx, arm.to_park_joints)
        how = f", by its joint move: {why}"
    hand.turn_deg = _turn_now(hand, _pose(hand))
    ctx.log.event(f"{spec.name} at its park place{how}")
    return f"{spec.name} at its park place{how}"


def home(ctx: Any, box: Any) -> None:
    """The Home run's one step."""
    hand = ctx.hand
    hand.arm.hold_from(_pose(hand))
    words = _home(ctx, hand)
    hand.said = {"ok": True, "message": words, "pose": where(hand)}


def jog(ctx: Any, box: Any) -> None:
    """The jog run's one step: the operator's presses one at a time, until End jog, an Abort or IDLE_END_S without one."""
    hand = ctx.hand
    name = hand.spec.name
    if not hand.begun:
        pose = _pose(hand)
        hand.arm.hold_from(pose)
        hand.turn_deg, hand.begun = _turn_now(hand, pose), True
        ctx.log.event(f"jog of the {name}: enabled, it stands at ({pose[0]:.0f}, {pose[1]:.0f}, {pose[2]:.0f}) mm; "
                      f"z from {hand.floor_z_mm:g} to {hand.ceiling_z_mm:g} mm")
    hand.last_s = ctx.clock()
    while True:
        ctx.checkpoint()
        press = hand.take()
        if press is None:
            if ctx.clock() - hand.last_s > IDLE_END_S:
                ctx.log.event(f"jog of the {name}: no press for {IDLE_END_S:g} s, ended by itself")
                hand.said = {"ok": True, "message": f"the jog of the {name} ended by itself after {IDLE_END_S:g} s without a press", "pose": where(hand)}
                return
            ctx.sleep(WAIT_S)
            continue
        hand.last_s = ctx.clock()
        ok, words = False, "the press was interrupted before it was done"
        try:
            if press[0] == "done":
                ok, words = True, f"the jog of the {name} is ended: the arm is switched off where it stands"
            elif press[0] == "home":
                ok, words = True, _home(ctx, hand)
            else:
                ok, words = True, _step(ctx, hand, press[0], press[1])
        except StepPause as refused:
            words = f"not done: {refused.detail}"
            ctx.log.event(f"jog of the {name}: {' '.join(str(part) for part in press)} not done: {refused.detail}")
        finally:
            hand.answer(ok, words)
        if press[0] == "done":
            ctx.log.event(f"jog of the {name}: ended by the operator")
            return


def launch(service: Any, ask: dict[str, str], notes: list[str]) -> dict[str, Any]:
    """Start Home or the jog of one arm (the gate has just passed, so the spec and its values are there)."""
    key, what = ask["robot"], ask["what"]
    config, spec, name, speed = service.config, drive_spec(service.config, key), KINDS[key].name, drive_speed(service.config, key)
    floor, ceiling = z_range(config, key, spec) if what == "jog" else (spec.travel_z_mm - HOME_BELOW_MM, spec.travel_z_mm)
    words = (f"V2 cell, {name} to its park place on the operator's press (Home): at its travel height {spec.travel_z_mm:g} mm, no going down, "
             f"no vacuum, no conveyor; speed {speed} %" if what == "home" else
             f"V2 cell, jog of the {name}: one checked step per press of the operator, z from {floor:g} to {ceiling:g} mm; no vacuum, "
             f"no conveyor; speed {speed} %")
    log = RunLog(service.out_dir, speed, _approvals(config), 1, {"live_config": config.path}, on_row=service._publish("trace"), what=words)
    inputs = NovaInputs(service.nova_link(), service.clock) if key == "nova" else SimpleNamespace(stop=lambda: None)
    session = Session(None, [], inputs)
    try:
        if key == "nova":
            inputs.start()
            inputs.wait_first()
        arm = build_nova(service, inputs, log, speed, floor) if key == "nova" else build_m1(service, log, speed, floor)
        session.arms.append(arm)  # before it is opened: whatever fails in there, _refused closes and disables it
        arm.open()
    except Exception as fault:  # not only StepFault: nothing may leave the robot enabled and held
        return _refused(log, session, fault)
    try:
        hand, step = HandRun(key, what, arm, spec, floor, ceiling), STATES[(key, what)]

        def build(controller: V2RunController) -> V2Context:  # no arm in the context: an interruption moves nothing (v2_cycle._settle)
            return V2Context(None, service.vision, V2Limits(0.0, 0.0, 0.0, 1, 0.0, 1, {}), log, controller.checkpoint, controller.sleep,
                             service.clock, session=session, hand=hand)

        service.hand = hand
        service.controller = V2RunController(build, 1, session, log, on_change=service._publish("run"), steps=(step,),
                                             actions={step: home if what == "home" else jog})
        service.controller.start()
    except Exception as error:
        return _refused(log, session, error)
    return {"started": True, "run_log": str(log.path), "notes": notes}
