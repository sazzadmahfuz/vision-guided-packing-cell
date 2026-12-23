"""One robot held by the Calibration tab: enabled, so that a person can guide its tool tip onto a tape cross by hand.

What is sent, on the robot's dashboard port, and never anything else: ClearError, Stop (Nova 2 only), EnableRobot,
StartDrag and StopDrag (M1 Pro only), DisableRobot. No move of any kind: every command that is not on ALLOWED is
refused before a byte goes out. The sequences are the ones that ran on the cell: tools/teach_heights.py for the
M1 Pro (8 Dec 2026: ClearError, EnableRobot, a wait, StartDrag) and tools/nova_free.py for the Nova 2 (10 Dec 2026:
ClearError, Stop, EnableRobot; its drag button works only while it is enabled and has no alarm).
Where the robot stands is read from its feedback port, as the checks read it.

While this object holds the robot it is link.control_session, as a run's arm is (v2_m1.py, v2_nova.py): the
dashboard check leaves the port alone, the idle switches wait, and no run starts (calibration_routes.run_action).
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from cell_sim.drivers.dobot_connect_check import ROBOT_MODE_NAMES
from cell_sim.drivers.dobot_tcp_robot import parse_reply

from ..checks.nova import ROBOT_MODES, decode
from ..status import FAIL, OK, WARN
from .idle_stop import _reply

ALLOWED = ("ClearError()", "Stop()", "EnableRobot()", "StartDrag()", "StopDrag()", "DisableRobot()")
ENABLE_WAIT_S = 1.5  # the wait after EnableRobot that both tools use
STILL_MM = 1.0  # SETTING: two readings of the position this far apart mean the arm still moves
STILL_GAP_S = 0.15  # SETTING: the time between those two readings
ENABLED_MODES = (5, 6)  # enabled and idle; drag mode (the mode tables of both robots)
NOVA_HINT = "press the drag button on its arm and push the tool there; this software switches no hand-guiding on the Nova 2"


class RobotProblem(RuntimeError):
    """The robot did not do what was asked, or could not be read. The text is the sentence for the page."""


@dataclass(frozen=True)
class RobotKind:
    key: str  # m1 or nova: as in the calibration's file name and the v2 settings
    name: str
    start: tuple[str, ...]  # what Connect sends, in order
    software_drag: bool  # hand-guiding is switched by this software (M1 Pro); the Nova 2 has a button on its arm
    mode_names: dict[int, str]
    stopped_modes: tuple[int, ...]  # modes that need a person: an alarm, a collision


KINDS = {
    "m1": RobotKind("m1", "M1 Pro", ("ClearError()", "EnableRobot()"), True, ROBOT_MODE_NAMES, (9,)),
    "nova": RobotKind("nova", "Nova 2", ("ClearError()", "Stop()", "EnableRobot()"), False, ROBOT_MODES, (9, 11)),
}


class HeldRobot:
    for_calibration = True  # read on link.control_session by the idle switches and the run actions

    def __init__(self, kind: RobotKind, link: Any, sleep: Callable[[float], None] = time.sleep,
                 on_command: Callable[[str, str], None] | None = None, reply_timeout_s: float = 5.0) -> None:
        self.kind, self.name, self.link, self.sleep = kind, kind.name, link, sleep
        self.on_command, self.reply_timeout_s = on_command, reply_timeout_s
        self.dragging = False  # hand-guiding as this software switched it (M1 Pro)
        self.problem = ""  # read by the dashboard check while this object holds the robot (checks/dobot.py)
        self._connection: Any = None
        self._lock = threading.Lock()

    # What may be sent

    def _send(self, command: str) -> str:
        if command not in ALLOWED:
            raise RobotProblem(f"{command} is not sent by the Calibration tab: it only enables, disables and switches hand-guiding")
        with self._lock:
            try:
                self._connection.sendall(command.encode("utf-8"))
                reply = _reply(self._connection)
            except (OSError, ConnectionError, AttributeError) as error:
                self.problem = f"no answer to {command}: {error}"
                raise RobotProblem(f"the {self.name} did not answer {command}: {error}") from error
        self.problem = ""
        if self.on_command is not None:
            self.on_command(command, reply)
        return reply

    def _do(self, command: str) -> None:
        reply = self._send(command)
        if parse_reply(reply)[0] != 0:
            raise RobotProblem(f"the {self.name} refused {command}: {reply} (emergency stop pressed? an alarm? another program?)")

    # Holding and letting go

    def open(self) -> None:
        """Connect's commands, in order. RobotProblem with the reason when the robot does not start; it is let go then."""
        self.link.control_session = self  # first: from now on the dashboard check leaves the port to this connection
        try:
            with self.link._lock:  # a check that talks to the robot right now finishes first: it keeps one dashboard client
                self._connection = self.link.open_control_socket(self.link.dashboard_port, self.reply_timeout_s)
        except (OSError, ConnectionError) as error:
            self.close()
            raise RobotProblem(f"the {self.name}'s dashboard port was not reached: {error}") from error
        try:
            for command in self.kind.start:
                if command == "EnableRobot()":
                    self._do(command)
                else:
                    self._send(command)  # clears what an earlier run left; whether it worked shows in the robot's state
            self.sleep(ENABLE_WAIT_S)
            if self.kind.software_drag:
                self.drag(True)
        except RobotProblem as error:
            reports = self.close()
            raise RobotProblem(f"{error}. Let go again: {'; '.join(reports)}") from error

    def drag(self, on: bool) -> None:
        if not self.kind.software_drag:
            raise RobotProblem(f"the {self.name} is guided by hand with its own button: {NOVA_HINT}")
        self._do("StartDrag()" if on else "StopDrag()")
        self.dragging = on

    def close(self) -> list[str]:
        """Hand-guiding off (if this software switched it on), DisableRobot, connection closed. Never raises: the
        reports say what was done and, with NOT, what was not."""
        reports = []
        if self._connection is not None:
            for command, words in ([("StopDrag()", "hand-guiding off")] if self.dragging else []) + [("DisableRobot()", "disabled")]:
                try:
                    self._do(command)
                    reports.append(f"{self.name} {words}")
                except Exception as error:
                    reports.append(f"{self.name} NOT {words}: {error}")
            try:
                self._connection.close()
            except Exception:
                pass
        if getattr(self.link, "control_session", None) is self:
            self.link.control_session = None
        self._connection, self.dragging = None, False
        return reports

    def rebind(self, link: Any) -> None:
        """A Settings save built new link objects: the new one knows that this connection still holds the robot."""
        self.link = link
        link.control_session = self

    def describe(self) -> str:
        guiding = " (hand-guiding on)" if self.dragging else ""
        return f"in use by the Calibration tab{guiding}" + (f"; last problem: {self.problem}" if self.problem else "")

    # Reading (the feedback port; nothing is sent)

    def read(self) -> dict[str, Any]:
        return read_robot(self.kind, self.link)

    def still_pose(self) -> dict[str, Any]:
        """One reading of a robot that stands still: two readings a moment apart must agree."""
        first = self.read()
        self.sleep(STILL_GAP_S)
        second = self.read()
        moved_mm = math.dist(first["pose"][:3], second["pose"][:3])
        if moved_mm > STILL_MM:
            raise RobotProblem(f"the {self.name} moved {moved_mm:.1f} mm while its position was read: hold the tip still and press again")
        return second


def read_robot(kind: RobotKind, link: Any) -> dict[str, Any]:
    """{"pose": x, y, z and the tool angles, "joints": deg, "mode": the robot's mode number} from one fresh packet."""
    try:
        if kind.key == "nova":
            fields = decode(link.read_feedback_bytes()[0])
            pose = fields.get("pose_mm_deg")
        else:
            fields = link.read_feedback().fields
            pose = fields.get("pose_xyzr")
    except (OSError, ValueError, RuntimeError, ModuleNotFoundError) as error:  # RobotHeld and RobotUnreachable are OSErrors
        raise RobotProblem(f"the {kind.name}'s position was not read: {error}") from error
    if not fields.get("valid") or not pose or len(pose) < 3 or any(value is None for value in pose):
        raise RobotProblem(f"the {kind.name} sent a state packet without a usable position")
    return {"pose": [float(value) for value in pose], "joints": list(fields.get("joints_deg") or []), "mode": fields.get("robot_mode")}


def state_words(kind: RobotKind, mode: Any) -> tuple[str, str]:
    """(lamp, words) for the mode the robot reports: OK only while it is enabled."""
    name = kind.mode_names.get(mode, "unknown mode")
    if mode in ENABLED_MODES:
        return OK, f"enabled (mode {mode} {name})"
    if mode in kind.stopped_modes:
        return FAIL, f"mode {mode} {name}: press Let go, look at the robot, then Connect again (it clears an alarm)"
    return WARN, f"not enabled (mode {mode} {name})"


def held_for_calibration(*links: Any) -> str:
    """'' or the sentence that refuses a run while the Calibration tab holds one of these robots."""
    for link in links:
        session = getattr(link, "control_session", None)
        if getattr(session, "for_calibration", False):
            return f"the Calibration tab holds the {session.name}: press Let go there first"
    return ""
