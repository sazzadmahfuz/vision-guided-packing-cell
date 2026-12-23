"""One box after another on the V2 cell: the run controller of control/cycle.py with the V2 steps.

Pause, fault, abort, the software e-stop and the snapshot for the screens are the shared controller's. What is
different here: the steps (v2_steps.py), a hand step (Resume goes on with the next step, because a person has
done this one), and Skip box, which sends the unfinished box out on the long conveyor instead of leaving it there.
And every interruption (pause, abort, fault) first lets the arms put down what they hold and go to their park
places (v2_settle.py); after a fault the operator's Abort clears an arm's alarm and does that once more.
"""

from __future__ import annotations

import time
from typing import Any

from .cycle import RunController
from .states import MOVE_REFUSED, OPERATOR_PAUSE, AbortRequested, Action, CycleState, PauseRequested, StepFault, StepPause
from . import pause_picture
from .v2_states import BY_HAND, V2_STEPS, HandStep, V2State
from .v2_settle import settle
from .v2_steps import STEPS

class V2RunController(RunController):
    def __init__(self, *args: Any, steps: Any = V2_STEPS, actions: Any = STEPS, first_steps: Any = None, **more: Any) -> None:
        """steps and actions: the box cycle by default; an arm test brings its own (v2_arm_steps.py)."""
        self.steps, self.actions = tuple(steps), dict(actions)
        self.first_steps = tuple(first_steps) if first_steps else None  # box 1 only: it already stands further on (v2_arms.launch_cycle)
        super().__init__(*args, **more)

    def start(self) -> None:
        """A SOFTWARE STOP or an Abort pressed while the run was starting (v2_service.py notes it) is done here,
        before the first step: after the stop nothing moves, after the Abort the run ends at once."""
        asked = getattr(self, "asked_while_starting", lambda: "")()
        if asked == "estop":
            self.estop()
        elif asked == "abort":
            self._abort.set()
        super().start()

    def _settle(self, revive: bool = False) -> list[str]:
        """The arms put down what they hold and go to their park places. Never raises; nothing moves after the software stop."""
        ctx = self.context
        if self._estopped or (getattr(ctx, "nova", None) is None and getattr(ctx, "m1", None) is None):
            return []
        kept = ctx.checkpoint, ctx.sleep
        ctx.checkpoint, ctx.sleep = (lambda: None), time.sleep  # an abort that is already asked for must not stop this
        try:
            notes = settle(ctx, revive)
        except Exception as error:  # never the reason a run cannot end
            notes = [f"the arms were not brought to their park places: {type(error).__name__}: {error}"]
        finally:
            ctx.checkpoint, ctx.sleep = kept
        if hasattr(self.session, "keeps"):
            self.session.keeps = [ctx.carried["arm"]] if ctx.carried is not None else []
        for note in notes:
            self.log.event(note)
        return notes

    def _paused(self, step: Any, reason: str, detail: str) -> Action:
        picture = None if reason in pause_picture.NOT_FOR else pause_picture.grab(self.context)  # before the arms move into it
        notes = self._settle()
        pause_picture.save(picture, self.log, str(getattr(step, "value", step)), f"{reason}: {detail}" if detail else reason)
        return super()._paused(step, reason, "; ".join(part for part in (detail, *notes) if part))

    def _stopped(self, box: Any, result: str) -> str:
        self._settle()
        return super()._stopped(box, result)

    def _faulted(self, box: Any, reason: str) -> str:
        """The arms that can, put down and park; one in alarm waits. Abort then clears the alarm and settles once more."""
        notes = self._settle()
        if any("was not moved" in note for note in notes):
            notes.append("Abort clears the alarm, lets that arm put down what it holds and sends it to its park place: keep clear of it")
        result = super()._faulted(box, "; ".join([reason, *notes]))
        self._settle(revive=True)
        return result

    def _run_box(self, box: Any) -> str:
        index, skipped = 0, False
        steps = self.first_steps if self.first_steps and box.number == 1 else self.steps
        out = steps.index(V2State.BOX_OUT) if V2State.BOX_OUT in steps else len(steps)
        while index < len(steps):
            step, by_hand = steps[index], False
            try:
                self._enter(step)
                if getattr(self.context, "carried", None) is not None:  # a put-down that failed: tried again (by the pause) before anything goes on
                    raise StepPause(MOVE_REFUSED, "an arm still holds an item: it is set down before the run goes on")
                self.actions[step](self.context, box)
                index += 1
                continue
            except HandStep as hand:
                decision, by_hand = self._paused(step, BY_HAND, hand.words), True
            except PauseRequested:
                decision = self._paused(step, OPERATOR_PAUSE, "")
            except StepPause as pause:
                decision = self._paused(step, pause.reason, pause.detail)
            except AbortRequested:
                return self._stopped(box, "aborted")
            except StepFault as fault:
                return self._faulted(box, str(fault))
            except Exception as error:  # camera lost, or anything unexpected: never carry on
                return self._faulted(box, f"{type(error).__name__}: {error}")
            if decision is Action.ABORT:
                return self._stopped(box, "aborted")
            if decision is Action.SKIP_BOX:
                if index >= out:  # it would not leave (or this is not the box cycle): the operator takes it off by hand
                    self._box_result(box, "skipped by the operator; the box did not leave by itself")
                    return "next"
                index, skipped = out, True
                box.skipped = True  # box_out first brings it to the M1 Pro's sensor
            elif by_hand:
                index += 1
        try:
            self._enter(CycleState.BOX_DONE)
        except AbortRequested:
            return self._stopped(box, "aborted")
        self._box_result(box, "skipped by the operator, sent out unfinished" if skipped else "done")
        return "next"
