"""What the arms of the V2 cell do when a run is interrupted: nothing is dropped, and both end at their park places.

Asked for by Sazzad on 10 Dec 2026: "when we will click abort the robots will release candy or card or box lid and
will go to park position. It will not release from up but place it ... it will always go to park". Until then an
abort or a fault left an arm where it stood, and a fault switched the suction off: on 10 Dec a candy fell from
the travel height when the Nova 2 reported an alarm (run 20261210_140756).

- An item in the air is put back where it was picked: up to the travel height, over the place it came from, down
  to its pick height, let go, up. The conveyors stand still by then, so that place is free.
- Then each arm goes to its park place: straight up first if it stands low, then the checked straight move (the
  Nova 2 by its joint move when its wrist is wound, which no straight move turns back).
- An arm that reports an alarm, or does not answer, is not moved by itself. It keeps its suction, so nothing
  falls, and the pause or fault line says so. After a fault the operator's Abort clears the alarm, enables the arm
  again and does the same: put down, park.
- The SOFTWARE STOP is not this: it stops everything where it is and switches every output off.

settle() runs in the cycle thread, from the run controller (v2_cycle.py). It never raises.
"""

from __future__ import annotations

import math
from typing import Any

from .run_context import robot_call
from .states import StepFault
from .v2_moves import _go, _park_first
from .v2_pick_steps import VACUUM_OFF_S

AT_PLACE_MM = 5.0  # an arm this near the pick place stands on it


def in_alarm(arm: Any) -> str:
    """'' when the arm answers and reports no error, else what it says (also when it does not answer)."""
    text = arm.alarm_text()
    return "" if text == "no error" else text


def put_back(ctx: Any, carried: dict[str, Any]) -> str:
    """The item goes back where it was picked, set down at its pick height. Raises when the arm cannot do it."""
    arm, spec, what, pick, pick_z = (carried[key] for key in ("arm", "spec", "what", "pick", "pick_z"))
    pose, top = arm.pose(), spec.travel_z_mm
    if not pose or len(pose) < 3:
        raise StepFault(f"the {spec.name} does not report where it stands")
    if math.hypot(pose[0] - pick[0], pose[1] - pick[1]) > AT_PLACE_MM:
        problem = spec.way(pose, pick, f"the place the {what} came from")
        if problem:
            raise StepFault(problem)
        arm.hold_from(pose)
        if pose[2] < top - 5.0:
            _go(ctx, arm, spec, pose[0], pose[1], top, f"lifts the {what} straight up to its travel height")
        _go(ctx, arm, spec, pick[0], pick[1], top, f"back above the place the {what} came from")
    _go(ctx, arm, spec, pick[0], pick[1], pick_z, f"sets the {what} down where it was picked")
    robot_call(ctx, arm.release)
    ctx.carried = None  # it is down: a lift that fails after this must not make a later try set it down again
    ctx.sleep(VACUUM_OFF_S)
    _go(ctx, arm, spec, pick[0], pick[1], top, f"up, clear of the {what}")
    return f"the {spec.name} put the {what} back where it was picked"


def settle(ctx: Any, revive: bool = False) -> list[str]:
    """Put down what is carried and bring both arms to their park places. revive: clear an alarm and enable the arm
    first (the operator's Abort after a fault). Returns what a person must know: an item put back, an arm that was
    not moved. ctx.carried stays set when the item could not be put down (the caller keeps that arm's suction on)."""
    notes: list[str] = []
    for arm, spec in ((ctx.nova, ctx.nova_spec), (ctx.m1, ctx.m1_spec)):
        if arm is None or spec is None:
            continue
        mine = ctx.carried if ctx.carried is not None and ctx.carried["arm"] is arm else None
        held = f": it keeps its suction on the {mine['what']}" if mine is not None else ""
        try:
            alarm = in_alarm(arm)
            if revive:  # also when Clear alarm was pressed before: a cleared robot can still be disabled
                if alarm:
                    ctx.log.event(f"{spec.name}: {arm.clear_alarm()}")
                arm.enable_again()
                alarm = in_alarm(arm)
            if alarm:
                notes.append(f"the {spec.name} reports an alarm ({alarm}) and was not moved{held}")
                continue
            if mine is not None:
                notes.append(put_back(ctx, mine))
                mine = None
            if getattr(arm, "wrist_wound", lambda: False)():
                robot_call(ctx, arm.to_park_joints)
                ctx.log.event(f"{spec.name} at its park place by its joint move: its wrist was wound")
            else:
                try:
                    _park_first(ctx, arm, spec)
                except Exception as refused:  # 10 Dec 2026: at a joint's limit the Nova 2 refuses every straight move (-7)
                    if not getattr(arm, "park_joints", None):
                        raise
                    robot_call(ctx, arm.to_park_joints)
                    ctx.log.event(f"{spec.name} at its park place by its joint move: the straight way was refused ({refused})")
        except Exception as error:  # a refused way, a move that did not arrive, a lost connection: said, never raised
            doing = f"put the {mine['what']} down" if mine is not None else "go to its park place"
            notes.append(f"the {spec.name} could not {doing} ({error})" + (held if mine is not None else ""))
    return notes
