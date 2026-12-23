"""The Nova 2 on the V2 cell: enable, one speed, straight moves inside a box, the tool's two outputs, disable.

The Nova 2 has a V4 controller: everything, moves too, is a text command on its dashboard port, and there is no
Sync(). So this arm holds ONE connection to that port for the whole run, and a move is finished when the robot's own
feedback packet (v2_devices.NovaInputs, read all the time) reports the target position with mode 5 (enabled, idle).
The command names are those of Dobot's TCP-IP-Python-V4 dobot_api.py; MovL's text was not tried on the robot before
3 Dec 2026, and a text the controller does not take comes back with an error number and moves nothing.

What can be sent is decided here, before anything goes out: MovL only to a point inside nova.workspace_limits_mm,
ToolDOInstant only for the gripper's two outputs, DOInstant and AOInstant only for the long conveyor's outputs
(the box cycle sends those through this connection), and after the software stop nothing that moves or switches on.
"""

from __future__ import annotations

import math
import re
import threading
import time
from typing import Any, Callable

from cell_sim.drivers.dobot_tcp_robot import parse_reply

from .idle_stop import _reply
from .robot_client import ControlRefused
from .states import StepFault

ENABLE_WAIT_S = 1.5
RELEASE_S = 0.2
ARRIVED_MM = 2.0  # the robot's own position this near the target, in 3 packets in a row, with mode 5: the move is done
POLL_S = 0.02
MODES = {4: "disabled", 5: "enabled, idle", 7: "running", 9: "ERROR", 10: "paused", 11: "COLLISION"}
STOPPED = (9, 11)
ALWAYS = ("ClearError", "DisableRobot", "GetErrorID", "RobotMode", "Stop")  # allowed also after the software stop
MOVE = re.compile(r"^MovL\(pose=\{([^}]*)\}\)$")
PARK_SPEED_PERCENT = 15  # the speed of the joint move to the park place
JOINT = re.compile(r"^MovJ\(joint=\{([^}]*)\}\)$")
OUTPUT = re.compile(r"^(ToolDOInstant|DOInstant|AOInstant)\(([^,()]+),([^,()]+)\)$")
Limits = tuple[float, float, float, float, float, float]  # x min, x max, y min, y max, z min, z max


def limits_from(text: Any) -> Limits | None:
    """nova.workspace_limits_mm ('x min, x max, y min, y max, z min, z max') as six numbers; None if it is not that."""
    try:
        numbers = [float(part) for part in str(text).replace(";", ",").split(",")]
    except ValueError:
        return None
    if len(numbers) != 6 or not all(numbers[index] < numbers[index + 1] for index in (0, 2, 4)):
        return None
    return tuple(numbers)  # type: ignore[return-value]


def outside(limits: Limits, point: Any) -> str:
    """'' when x, y, z lie inside the box; else which value is outside."""
    for name, value, low, high in zip("xyz", point[:3], limits[0::2], limits[1::2]):
        if not low <= value <= high:
            return f"{name} = {value:.0f} mm is outside {low:g} to {high:g} mm (nova.workspace_limits_mm)"
    return ""


class NovaArm:
    def __init__(self, link: Any, inputs: Any, speed_percent: int, limits: Limits, tool_outputs: tuple[int, int],
                 conveyor: dict[str, Any], move_timeout_s: float, log: Callable[[int, str, str], None],
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 reply_timeout_s: float = 3.0, park_joints: list[float] | None = None, tool_direction: list[float] | None = None) -> None:
        """inputs: NovaInputs (already started). tool_outputs: (suction, release). conveyor: {"do": outputs of the long
        conveyor, "ao": its speed output or None, "ao_max_v": the most it may get}."""
        self.link, self.inputs, self.speed_percent, self.limits = link, inputs, int(speed_percent), limits
        self.vacuum_do, self.release_do = tool_outputs
        self.conveyor, self.move_timeout_s, self.log = conveyor, move_timeout_s, log
        self.sleep, self.clock, self.reply_timeout_s = sleep, clock, reply_timeout_s
        self.tool_direction = tool_direction  # the taught rx, ry, rz (v2.nova_tool_rxryrz_deg): every move keeps it, a turn is counted from it
        self.orientation = list(tool_direction) if tool_direction else [180.0, 0.0, 0.0]
        self.estopped, self.problem = False, ""
        self.park_joints = park_joints  # the six joint angles of the taught park place (Choton's nova.home_joints)
        self._connection: Any = None
        self._lock = threading.Lock()

    # What may be sent

    def _refusal(self, command: str) -> str:
        name = command.split("(", 1)[0]
        move, output = MOVE.match(command), OUTPUT.match(command)
        if self.estopped and name not in ALWAYS:  # only what switches off: the gripper, and the conveyor to its stop level
            off = output is not None and (
                (output.group(1) == "ToolDOInstant" and float(output.group(3)) == 0)
                or (output.group(1) == "DOInstant"
                    and self.conveyor.get("stop", {}).get(int(float(output.group(2)))) == int(float(output.group(3)))))
            if not off:
                return "the software stop is active"
        if name in ALWAYS or name == "EnableRobot":
            return "" if command.endswith("()") else "it takes no values here"
        if name == "SpeedFactor":
            wanted = command[len("SpeedFactor("):-1]  # this run's speed, or slower (the joint move to the park place)
            return "" if wanted.isdigit() and 1 <= int(wanted) <= self.speed_percent else f"the speed of this run is {self.speed_percent} %"
        if move:
            try:
                pose = [float(part) for part in move.group(1).split(",")]
            except ValueError:
                return "its values are not numbers"
            return outside(self.limits, pose) if len(pose) == 6 else "it needs x, y, z, rx, ry, rz"
        if output:
            kind, channel, value = output.group(1), int(float(output.group(2))), float(output.group(3))
            if kind == "ToolDOInstant":
                return "" if channel in (self.vacuum_do, self.release_do) and value in (0, 1) else "not an output of the gripper"
            if kind == "DOInstant":
                return "" if channel in self.conveyor.get("do", ()) and value in (0, 1) else "not an output of the long conveyor"
            limit = self.conveyor.get("ao_max_v")
            return "" if channel == self.conveyor.get("ao") and limit is not None and 0 <= value <= limit else "not the long conveyor's speed, or above its limit"
        if JOINT.match(command):  # one joint move only: to the taught park place
            return "" if self.park_joints and command == self._park_text() else "the only joint move is the one to the taught park place"
        return "it is not on this run's list of commands"

    def send(self, command: str) -> str:
        """One command and its reply, on this run's one connection. ControlRefused before anything is sent."""
        why = self._refusal(command)
        if why:
            raise ControlRefused(f"{command} refused: {why}")
        with self._lock:
            try:
                self._connection.sendall(command.encode("utf-8"))
                reply = _reply(self._connection)
            except (OSError, ConnectionError, AttributeError) as error:
                self.problem = str(error)
                raise StepFault(f"the Nova 2 was not reached for {command}: {error}") from error
        self.log(self.link.dashboard_port, command, reply)
        return reply

    def _do(self, command: str) -> None:
        reply = self.send(command)
        if parse_reply(reply)[0] != 0:
            raise StepFault(f"the Nova 2 refused {command}: {reply}")

    # Opening and closing

    def open(self) -> None:
        try:
            self._connection = self.link.open_control_socket(self.link.dashboard_port, self.reply_timeout_s)
        except (OSError, ConnectionError, AttributeError) as error:
            raise StepFault(f"the Nova 2's dashboard port was not reached: {error}") from error
        self.link.control_session = self  # the idle switches and the output test wait while this run holds the robot
        try:
            self._do("ClearError()")
            self._do("Stop()")  # drops a move an alarm left paused: else the robot stays in PAUSE and refuses every move (-7), 10 Dec 2026
            self._do("EnableRobot()")
            self.sleep(ENABLE_WAIT_S)
            self._do(f"SpeedFactor({self.speed_percent})")
        except (StepFault, ControlRefused) as error:
            self.close()
            raise StepFault(f"the Nova 2 did not start: {error}") from error

    def close(self, keep_grip: bool = False) -> list[str]:
        """Gripper off (not when it still holds an item it could not put down), DisableRobot, connection closed. Never raises."""
        reports = self.outputs_off() if self._connection is not None and not keep_grip else []
        if self._connection is not None:
            try:
                self._do("DisableRobot()")
                reports.append("Nova 2 disabled")
            except Exception as error:
                reports.append(f"Nova 2 NOT disabled: {error}")
            try:
                self._connection.close()
            except Exception:
                pass
        if getattr(self.link, "control_session", None) is self:
            self.link.control_session = None
        self._connection = None
        return reports

    # Motion and gripper

    def pose(self) -> list[float] | None:
        return self.inputs.fields().get("pose_mm_deg")

    def hold_from(self, pose: Any) -> None:
        """The tool's direction for the moves that follow: the taught one when it is set, else the one the arm has now.
        10 Dec 2026 (runs 20261210_140756, 140916): with the arm's own direction a turn made for one candy became the
        start of the next, the quarter turns added up, the wrist was wound to 246 deg and the controller refused."""
        self.orientation = list(self.tool_direction) if self.tool_direction else [float(value) for value in pose[3:6]]

    def move_to(self, x_mm: float, y_mm: float, z_mm: float, turn_deg: float = 0.0) -> None:
        """One straight move, and the wait until the robot itself reports the place with mode 5. turn_deg: the tool is
        turned about the vertical by this much from the direction it is held in, at most a quarter turn (v2_turn.py)."""
        target, rz = [float(x_mm), float(y_mm), float(z_mm)], self.orientation[2]
        if turn_deg:
            rz = (rz + max(-90.0, min(90.0, float(turn_deg))) + 180.0) % 360.0 - 180.0
        self._do("MovL(pose={" + ",".join(f"{value:.3f}" for value in [*target, *self.orientation[:2], rz]) + "})")
        deadline_s, near, mode, pose = self.clock() + self.move_timeout_s, 0, None, None
        while self.clock() < deadline_s:
            fields = self.inputs.fields()  # StepFault when the feedback is not fresh
            mode, pose = fields.get("robot_mode"), fields.get("pose_mm_deg") or []
            if mode in STOPPED:
                raise StepFault(f"the Nova 2 stopped with mode {mode} {MODES[mode]} on the move to ({x_mm:.0f}, {y_mm:.0f}, {z_mm:.0f}): {self.alarm_text()}")
            there = len(pose) >= 3 and None not in pose[:3] and math.dist(pose[:3], target) <= ARRIVED_MM
            near = near + 1 if there and mode == 5 else 0
            if near >= 3:
                return
            self.sleep(POLL_S)
        raise StepFault(f"the Nova 2 did not arrive at ({x_mm:.0f}, {y_mm:.0f}, {z_mm:.0f}) within {self.move_timeout_s:g} s: "
                        f"it reports {pose[:3]} and mode {mode} {MODES.get(mode, '')}")

    def _park_text(self) -> str:
        return "MovJ(joint={" + ",".join(f"{angle:.2f}" for angle in self.park_joints) + "})"

    def to_park_joints(self) -> None:
        """To the taught park place by its joint angles: the way back from anywhere, also from the far side of the base,
        where a straight line would pass through the robot itself. Done when the robot reports those angles with mode 5."""
        self.inputs.fields()  # StepFault before anything is sent: an arm that cannot be watched is not swung round its base (run 20261214_165738)
        self._do(f"SpeedFactor({min(self.speed_percent, PARK_SPEED_PERCENT)})")  # the whole arm swings round its base: slowly
        self._do(self._park_text())
        deadline_s, near, mode, joints = self.clock() + self.move_timeout_s, 0, None, []
        while self.clock() < deadline_s:
            fields = self.inputs.fields()
            mode, joints = fields.get("robot_mode"), fields.get("joints_deg") or []
            if mode in STOPPED:
                raise StepFault(f"the Nova 2 stopped with mode {mode} {MODES[mode]} on its way to the park place: {self.alarm_text()}")
            there = len(joints) >= 6 and None not in joints[:6] and max(abs(a - b) for a, b in zip(joints[:6], self.park_joints)) <= 1.0
            near = near + 1 if there and mode == 5 else 0
            if near >= 3:
                self._do(f"SpeedFactor({self.speed_percent})")
                return
            self.sleep(POLL_S)
        raise StepFault(f"the Nova 2 did not reach its park place within {self.move_timeout_s:g} s: it reports joints {joints[:6]} and mode {mode}")

    def grip(self) -> None:
        self._do(f"ToolDOInstant({self.vacuum_do},1)")

    def release(self) -> None:
        self._do(f"ToolDOInstant({self.vacuum_do},0)")
        self._do(f"ToolDOInstant({self.release_do},1)")
        self.sleep(RELEASE_S)
        self._do(f"ToolDOInstant({self.release_do},0)")

    # What the run controller asks of its session

    def outputs_off(self) -> list[str]:
        reports = []
        for channel in (self.vacuum_do, self.release_do):
            try:
                self._do(f"ToolDOInstant({channel},0)")
                reports.append(f"Nova 2 tool output {channel} = 0 (gripper off)")
            except Exception as error:
                reports.append(f"Nova 2 tool output {channel} NOT switched off: {error}")
        return reports

    def software_estop(self) -> list[str]:
        """Software e-stop (not the physical emergency stop): Stop() ends the move and empties the queue, gripper off."""
        self.estopped = True
        try:
            reports = [f"Stop() sent: {self.send('Stop()')}"]
        except Exception as error:
            reports = [f"Stop() FAILED ({error}): press the physical emergency stop"]
        return reports + self.outputs_off()

    def alarm_text(self) -> str:
        try:
            reply = self.send("GetErrorID()")
        except Exception as error:
            return f"alarm text not readable: {error}"
        inside = reply.split("{", 1)[-1].split("}", 1)[0]
        return "no error" if not any(character.isdigit() for character in inside) else f"alarm ids {inside}"

    def enable_again(self) -> None:
        """After its alarm was cleared: enabled, and at this run's speed again (v2_settle.py)."""
        self._do("EnableRobot()")
        self.sleep(ENABLE_WAIT_S)
        self._do(f"SpeedFactor({self.speed_percent})")

    def wrist_wound(self) -> bool:
        """The wrist stands more than a quarter turn from its taught direction (J6 against J1, as the gate checks it):
        no straight move turns it back, the joint move to the park place does."""
        joints = self.inputs.fields().get("joints_deg") or []
        if not self.park_joints or len(joints) < 6 or None in joints[:6]:
            return False
        return abs((joints[5] - self.park_joints[5]) - (joints[0] - self.park_joints[0])) > 100.0

    def clear_alarm(self) -> str:
        text = self.alarm_text()
        try:
            self._do("ClearError()")
            self._do("Stop()")  # and the move the alarm interrupted is dropped (run 20261210_152441: PAUSE, every move refused with -7)
        except Exception as error:
            return f"alarm was: {text}; clearing failed: {error}"
        return f"alarm was: {text}; ClearError sent"

    def describe(self) -> str:
        return ("software stop active" if self.estopped else "in use by the run") + (f"; last problem: {self.problem}" if self.problem else "")
