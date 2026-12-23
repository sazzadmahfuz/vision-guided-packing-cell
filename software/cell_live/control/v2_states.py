"""States, pause reasons and the hand steps of the V2 cycle. Standard library only.

The names are the ones of the model (cell_sim/v2_events.py), so the Cell view and the screens show one cycle.
PAUSED, FAULT, IDLE and BOX_DONE are the states of control/states.py: the run controller is shared.
"""

from __future__ import annotations

from enum import Enum


class V2State(str, Enum):
    BOX_TO_NOVA = "BOX_TO_NOVA"
    FEED_CANDY = "FEED_CANDY"
    PLACE_CANDY = "NOVA_PLACE_CANDY"
    BOX_TO_M1 = "BOX_TO_M1"
    FEED_CARD = "FEED_CARD"
    PLACE_CARD = "M1_PLACE_CARD"
    CLOSE_LID = "M1_CLOSE_LID"
    BOX_OUT = "BOX_OUT"
    M1_HOVER = "M1_HOVER"  # the arm test of v2_arm_steps.py: not a step of the box cycle
    NOVA_HOVER = "NOVA_HOVER"  # the arm test of v2_pick_steps.nova_hover
    NOVA_PARK = "NOVA_PARK"  # the Nova 2 to its taught park place, by its joint angles
    M1_MARKS = "M1_MARKS"  # the calibration drive of v2_mark_run.py: the arm carries its printed mark from place to place
    NOVA_MARKS = "NOVA_MARKS"
    M1_HOME = "M1_HOME"  # v2_hand.py: an arm to its park place on the operator's press
    NOVA_HOME = "NOVA_HOME"
    M1_JOG = "M1_JOG"  # v2_hand.py: one checked step of an arm per press of the operator
    NOVA_JOG = "NOVA_JOG"


V2_STEPS: tuple[V2State, ...] = (
    V2State.BOX_TO_NOVA, V2State.FEED_CANDY, V2State.PLACE_CANDY, V2State.BOX_TO_M1,
    V2State.FEED_CARD, V2State.PLACE_CARD, V2State.CLOSE_LID, V2State.BOX_OUT,
)
STAGES = ("conveyors", "m1_hover", "m1_card", "nova_hover", "nova_park")  # v2.run_stage: the box cycle, or one arm's hover test (no going down, no vacuum)

# Pause reasons (shown to the operator and written to the run log); the words of cell_sim/v2_faults.py
BOX_NOT_AT_NOVA = "box did not reach the Nova 2"
BOX_NOT_AT_M1 = "box did not reach the M1 Pro"
CANDY_MISSING = "candy missing"
CARD_MISSING = "card missing"
BOX_DID_NOT_LEAVE = "box did not leave"
BY_HAND = "by hand"
BOX_NOT_SEEN = "box not seen"


class HandStep(Exception):
    """A step an arm will do later: for now a person does it, then presses Resume. Unlike a pause after a
    problem, Resume goes on with the NEXT step."""

    def __init__(self, words: str) -> None:
        self.words = words
        super().__init__(words)
