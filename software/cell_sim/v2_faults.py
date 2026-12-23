"""The failures of the planned V2 packing cycle, one row each: where it strikes, what the cell does, what the person does.
SIMULATION, assumed parameters: the table behind the model in v2_cycle.py (team plan, DRAFT). It sends nothing to any device.

kind "pause": the cell switches all three conveyors off and waits for the operator (retry, skip_box or abort).
kind "fault": the whole cell stops; only abort is possible.
kind "repeat": the cell handles it by itself, without a stop.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class V2State(Enum):
    IDLE = "IDLE"
    BOX_TO_NOVA = "BOX_TO_NOVA"
    FEED_CANDY = "FEED_CANDY"
    NOVA_PLACE_CANDY = "NOVA_PLACE_CANDY"
    BOX_TO_M1 = "BOX_TO_M1"
    FEED_CARD = "FEED_CARD"
    M1_PLACE_CARD = "M1_PLACE_CARD"
    M1_CLOSE_LID = "M1_CLOSE_LID"
    BOX_OUT = "BOX_OUT"
    BOX_DONE = "BOX_DONE"
    PAUSED = "PAUSED"
    FAULT = "FAULT"


@dataclass(frozen=True)
class V2Fault:
    name: str  # snake_case id, the key in FAULTS
    state: V2State  # where it strikes
    kind: str  # "pause", "fault" or "repeat"
    reason: str  # the text the operator reads
    cell_does: str  # what the cell does by itself
    operator_does: str  # what the person does
    recovery: tuple[str, ...]  # the operator actions that are possible


ACTIONS = ("retry", "skip_box", "abort")
RETRY_OR_ABORT = ("retry", "abort")
ABORT_ONLY = ("abort",)
S = V2State
ACTOR_LANE = {  # who acts in each working state: the lane (v2_events.LANES) that shows a stop in that state
    S.BOX_TO_NOVA: "long conveyor", S.FEED_CANDY: "candy belt", S.NOVA_PLACE_CANDY: "Nova 2", S.BOX_TO_M1: "long conveyor",
    S.FEED_CARD: "card belt", S.M1_PLACE_CARD: "M1 Pro", S.M1_CLOSE_LID: "M1 Pro", S.BOX_OUT: "long conveyor",
}

_ROWS = (
    V2Fault("box_not_arriving_nova", S.BOX_TO_NOVA, "pause", "box did not reach the Nova 2",
            "Runs the long conveyor until the timeout, then switches all three conveyors off and waits.",
            "Puts the box back on the long conveyor before the Nova 2 stop and chooses retry.", ACTIONS),
    V2Fault("sensor_s1_stuck_on", S.BOX_TO_NOVA, "pause", "sensor stuck on",
            "Does not start the long conveyor, because sensor s1_nova is on before any box can be there, and waits.",
            "Takes away what covers sensor s1_nova, or cleans it, and chooses retry.", ACTIONS),
    V2Fault("box_not_seen_at_nova", S.BOX_TO_NOVA, "pause", "box not at the stop",
            "Stops the long conveyor at sensor s1_nova, looks with the camera, sees no box at the Nova 2 and waits.",
            "Puts the box back on the long conveyor before the Nova 2 stop and chooses retry.", ACTIONS),
    V2Fault("candy_missing", S.FEED_CANDY, "pause", "candy missing",
            "Runs the candy belt until the timeout without the camera seeing a candy, then switches the conveyors off and waits.",
            "Puts candies on the candy belt and chooses retry.", ACTIONS),
    V2Fault("one_candy_only", S.NOVA_PLACE_CANDY, "repeat", "only one candy arrived",
            "Places the one candy, then goes back to FEED_CANDY for the second one without a pause.",
            "Nothing.", ()),
    V2Fault("candy_pick_failed", S.NOVA_PLACE_CANDY, "pause", "candy pick failed",
            "Parks the Nova 2, looks with the camera, still sees the candy in the pick area and waits.",
            "Checks the gripper of the Nova 2 and the candy, and chooses retry.", ACTIONS),
    V2Fault("box_not_arriving_m1", S.BOX_TO_M1, "pause", "box did not reach the M1 Pro",
            "Runs the long conveyor until the timeout, then switches all three conveyors off and waits.",
            "Puts the box back on the long conveyor before the M1 Pro stop and chooses retry.", ACTIONS),
    V2Fault("sensor_s2_stuck_on", S.BOX_TO_M1, "pause", "sensor stuck on",
            "Does not start the long conveyor, because sensor s2_m1 is on while the box is still at the Nova 2, and waits.",
            "Takes away what covers sensor s2_m1, or cleans it, and chooses retry.", ACTIONS),
    V2Fault("box_not_seen_at_m1", S.BOX_TO_M1, "pause", "box not at the stop",
            "Stops the long conveyor at sensor s2_m1, looks with the camera, sees no box at the M1 Pro and waits.",
            "Puts the box back on the long conveyor before the M1 Pro stop and chooses retry.", ACTIONS),
    V2Fault("card_missing", S.FEED_CARD, "pause", "card missing",
            "Runs the card belt until the timeout without the camera seeing a card, then switches the conveyors off and waits.",
            "Puts cards on the card belt and chooses retry.", ACTIONS),
    V2Fault("card_move_refused", S.M1_PLACE_CARD, "pause", "move refused",
            "Leaves the M1 Pro at park, because the robot refused the move to the card, and waits.",
            "Checks that the card and the box are within reach of the M1 Pro and chooses retry.", ACTIONS),
    V2Fault("lid_not_found", S.M1_CLOSE_LID, "pause", "lid not found or out of reach",
            "Looks for the lid with the camera, leaves the M1 Pro at park and waits.",
            "Puts the lid beside the box, within reach of the M1 Pro, and chooses retry.", ACTIONS),
    V2Fault("box_did_not_leave", S.BOX_OUT, "pause", "box did not leave",
            "Runs the long conveyor until the timeout with the box still at the M1 Pro, then switches the conveyors off and waits.",
            "Frees the box and chooses retry.", RETRY_OR_ABORT),
    V2Fault("operator_pause", S.NOVA_PLACE_CANDY, "pause", "paused by the operator",
            "Finishes the running step, so that no arm holds an object, then switches the conveyors off and waits.",
            "Chooses retry to go on with the next step, skip_box to send the box out unfinished, or abort.", ACTIONS),
    V2Fault("robot_alarm_nova", S.NOVA_PLACE_CANDY, "fault", "robot alarm (Nova 2)",
            "Leaves the Nova 2 where the alarm stopped it, with the candy in its gripper, and keeps all three conveyors off.",
            "Chooses abort, then clears the alarm at the robot and takes the candy out of the gripper by hand.", ABORT_ONLY),
    V2Fault("robot_alarm_m1", S.M1_PLACE_CARD, "fault", "robot alarm (M1 Pro)",
            "Leaves the M1 Pro where the alarm stopped it, with the card in its gripper, and keeps all three conveyors off.",
            "Chooses abort, then clears the alarm at the robot and takes the card out of the gripper by hand.", ABORT_ONLY),
    V2Fault("camera_lost", S.FEED_CANDY, "fault", "camera lost",
            "Switches all three conveyors off and starts no robot move, because it can no longer see candy, card or box.",
            "Chooses abort, then checks the camera and its cable and starts again.", ABORT_ONLY),
    V2Fault("connection_lost", S.BOX_TO_M1, "fault", "robot connection lost",
            "Switches all three conveyors off, because it can no longer tell whether both arms are at park.",
            "Chooses abort, then checks the network cable and the robot and starts again.", ABORT_ONLY),
    V2Fault("emergency_stop", S.M1_CLOSE_LID, "fault", "emergency stop",
            "Stops both robots where they are, the M1 Pro with the lid in its gripper, and switches all three conveyors off.",
            "Chooses abort; when the danger is over, releases the button, takes the lid out of the gripper and starts again.",
            ABORT_ONLY),
)
FAULTS: dict[str, V2Fault] = {row.name: row for row in _ROWS}


def faults_in(state: V2State | str) -> list[V2Fault]:
    """The failures that strike in this state (a V2State or its name), in table order."""
    wanted = V2State[state] if isinstance(state, str) else state
    return [row for row in FAULTS.values() if row.state is wanted]
