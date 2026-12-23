"""The M1 Pro on the V2 cell: enable, one speed, straight moves, the gripper, disable. In the hover test (grip=False)
it keeps one height and can only switch the gripper off; in the box cycle (grip=True) it picks and places.

Dobot's own command strings (the vendor dobot_api classes) go over the run's controlled connections of
robot_client.py: its allowlist (MovL and Sync only on the move port; never MovJ, which flipped the arm on 12 Nov),
its reach ring, and a floor: a move below the hover height cannot be sent at all. Every command and its reply goes
to the run log. Choton's robot_lib is not used here: its start switches DO3, DO4 and DO16, which are conveyors on
the V2 wiring. The only outputs this arm may set are the gripper's two, and only to off.

M1Arm is what the run controller calls its session: outputs_off, software_estop, close, clear_alarm.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from cell_sim.drivers.dobot_tcp_robot import parse_reply

from .robot_client import ControlConnectionLost, ControlPolicy, ControlRefused, RobotRefused, client_classes
from .states import StepFault

ENABLE_WAIT_S = 1.5  # the wait after EnableRobot that Choton's robot_lib uses
BLOW_S = 0.2  # blow-off time (notebooks/week-06/Choton/code/config/settings.json robot.blow_s)
# SetArmOrientation: 0 is the left arm (found on the robot by Choton's robot_arm_left.py: robot.arm_left_code = 0), so 1 is the right.
# On 3 and 8 Dec 2026 the controller still held 0 from the V1 cell while the arm stood in its right-arm posture: every
# straight move ended at once in alarm 22 and the arm never left its place.
ARM_CODES = {"left": 0, "right": 1}
ALARMS = {17: "no arm position reaches that point", 18: "the target is beyond a joint limit", 22: "wrong arm orientation switch",
          23: "a point of the straight move is outside the working area", 32: "singularity during the move"}  # alarm_controller.json
PROBLEMS = (ControlRefused, ControlConnectionLost, RobotRefused, OSError)


class HoverPolicy(ControlPolicy):
    """The run policy, and: an output may only be set to its off level (this test never switches the gripper on)."""

    def _check_output(self, command: str, numbers: list[float]) -> None:
        super()._check_output(command, numbers)
        if int(numbers[1]) != self.off_levels.get(int(numbers[0])):
            raise ControlRefused(f"{command} refused: this arm test only switches the gripper outputs off")


# 10 Dec 2026, 15:11 and 17:02: every start was refused with "the robot closed port 29999 during EnableRobot()". At 15:11 two
# consoles ran at once; at 17:02 one did, six starts in a row failed and the first start of a new console went through
# (the speed setting had nothing to do with it: 80 % ran seven times that day). The cause at 17:02 is not known.
CLOSED_HINT = (": the M1 Pro lets one program use this port. Close any other program that is connected to it (a second "
               "console, tools/teach_heights.py, the calibration script, DobotStudio Pro); if none is open, stop this console and start it again")


class M1Arm:
    def __init__(self, link: Any, speed_percent: int, reach_mm: tuple[float, float], floor_z_mm: float,
                 gripper_off: dict[int, int], move_port: int, reply_timeout_s: float,
                 log: Callable[[int, str, str], None], load_api: Callable[[], Any],
                 sleep: Callable[[float], None] = time.sleep, grip: bool = False, arm_code: int | None = None,
                 conveyor_stop: dict[int, int] | None = None, conveyor_forward: dict[int, int] | None = None) -> None:
        """gripper_off: {vacuum output: 0, blow-off output: 0}, in that order. conveyor_stop / conveyor_forward: the
        M1 Pro's outputs of the small conveyors (stop level; forward level), which a box cycle sends through this
        arm's own dashboard connection (channel)."""
        self.link, self.move_port, self.reply_timeout_s = link, move_port, reply_timeout_s
        self.log, self.load_api, self.sleep = log, load_api, sleep
        self.gripper_off = dict(gripper_off)
        self.vacuum_do, self.blow_do = list(gripper_off)[:2]
        self.r_deg = 0.0  # the tool angle every move keeps: set by hold_from() at the start of a step
        self.arm_code = arm_code  # the controller's code for the side the arm stands in (ARM_CODES)
        self.policy = (ControlPolicy if grip else HoverPolicy)(
            speed_percent=int(speed_percent), off_levels={**gripper_off, **(conveyor_stop or {})}, reach_min_mm=reach_mm[0],
            reach_max_mm=reach_mm[1], z_min_mm=floor_z_mm, fixed_levels=dict(conveyor_forward or {}),
            arm_codes=frozenset({arm_code} if arm_code is not None else {0}))
        self.dash: Any = None
        self.move: Any = None
        self.problem = ""  # read by the dashboard check while this session holds the robot (checks/dobot.py)
        self._opened: list[Any] = []

    # Opening and closing

    def open(self) -> None:
        """ClearError, EnableRobot, the speed. StepFault with the reason when the robot does not start."""
        try:
            api = self.load_api()
        except Exception as error:
            raise StepFault(f"dobot_api not available: {error}") from error
        dashboard_class, move_class, self._opened = client_classes(api, self.link, self.policy, self.log, self.move_port,
                                                                   self.reply_timeout_s)
        self.link.control_session = self  # before the first command: the robot keeps one dashboard client
        try:
            self.dash = dashboard_class(self.link.ip, self.link.dashboard_port)
            self.move = move_class(self.link.ip, self.move_port)
            self.dash.ClearError()
            enabled = self.dash.EnableRobot()
            if parse_reply(enabled)[0] != 0:
                raise RobotRefused(f"EnableRobot refused: {str(enabled).strip()} (emergency stop? alarm? another program?)")
            self.sleep(ENABLE_WAIT_S)
            self.dash.SpeedFactor(self.policy.speed_percent)
            if self.arm_code is not None:  # no move: it only says which side a straight move has to keep
                self.dash.SetArmOrientation(int(self.arm_code))
        except PROBLEMS as error:
            self.problem = str(error)
            self.close()
            raise StepFault(f"the M1 Pro did not start: {error}{CLOSED_HINT if 'closed port' in str(error) else ''}") from error

    def close(self, keep_grip: bool = False) -> list[str]:
        """Gripper outputs off (not when it still holds an item), DisableRobot, connections closed. Never raises."""
        reports = self.outputs_off() if self.dash is not None and not keep_grip else []
        if self.dash is not None:
            try:
                self.dash.DisableRobot()
                reports.append("M1 Pro disabled")
            except Exception as error:
                reports.append(f"M1 Pro NOT disabled: {error}")
        for client in self._opened:
            try:
                client.close()
            except Exception:
                pass
        if self.link.control_session is self:
            self.link.control_session = None
        self.dash = self.move = None
        return reports

    # Motion

    tool_r_deg: float | None = None  # v2.m1_tool_r_deg: the tool angle every move keeps; a turn is counted from it

    def move_to(self, x_mm: float, y_mm: float, z_mm: float, r_deg: float | None = None, turn_deg: float = 0.0) -> None:
        """One straight move and the wait for its end. The policy refuses a target outside the ring or below the floor.
        turn_deg: the tool turned by this much from the angle it is held at, at most a quarter turn (the lid, v2_turn.py)."""
        angle = float(self.r_deg if r_deg is None else r_deg) + max(-90.0, min(90.0, float(turn_deg)))
        self.move.MovL(float(x_mm), float(y_mm), float(z_mm), angle)
        self.move.Sync()

    def hold_from(self, pose: Any) -> None:
        """The tool angle for the moves that follow: the taught one when it is set, so a turn made for one lid is never
        carried into the next box (the Nova 2's wrist was wound that way on 10 Dec 2026); else the angle the arm has now."""
        self.r_deg = float(self.tool_r_deg if self.tool_r_deg is not None else pose[3])

    def pose(self) -> list[float] | None:
        """x, y, z, r from one fresh feedback packet (read only), or the last one the checks read."""
        try:
            return self.link.read_feedback().fields.get("pose_xyzr")
        except Exception:
            packet = getattr(self.link, "last_packet", None)
            return (getattr(packet, "fields", None) or {}).get("pose_xyzr")

    def grip(self) -> None:
        self.dash.DOExecute(int(self.vacuum_do), 1)

    def release(self) -> None:
        """Suction off, a short blow-off, blow-off off (the times of Choton's settings.json)."""
        self.dash.DOExecute(int(self.vacuum_do), 0)
        self.dash.DOExecute(int(self.blow_do), 1)
        self.sleep(BLOW_S)
        self.dash.DOExecute(int(self.blow_do), 0)

    def channel(self, command: str) -> str:
        """A conveyor output of this robot, sent on this arm's dashboard connection (checked by the policy, logged)."""
        return self.dash.sendRecvMsg(command)

    # What the run controller asks of its session

    def outputs_off(self) -> list[str]:
        reports = []
        for channel, level in self.gripper_off.items():
            try:
                self.dash.DOExecute(int(channel), int(level))
                reports.append(f"M1 Pro DO{channel} = {level} (gripper off)")
            except Exception as error:
                reports.append(f"M1 Pro DO{channel} NOT switched off: {error}")
        return reports

    def software_estop(self) -> list[str]:
        """Software e-stop (not the physical emergency stop): gripper off, EmergencyStop(), the move port unblocked."""
        self.policy.estopped = True  # from now on every move is refused
        reports = self.outputs_off() if self.dash is not None else []
        try:
            reply = self.dash.EmergencyStop() if self.dash is not None else ""
            reports.append(f"EmergencyStop() sent: {str(reply).strip()}")
        except Exception as error:
            reports.append(f"EmergencyStop() FAILED ({error}): press the physical emergency stop")
        if self.move is not None:
            try:
                self.move.close()  # a Sync() still waiting on the move port ends at once
            except Exception:
                pass
        return reports

    def alarm_text(self) -> str:
        try:
            reply = str(self.dash.GetErrorID()).strip()
        except Exception as error:
            return f"alarm text not readable: {error}"
        inside = "".join(reply.split("{", 1)[-1].split("}", 1)[0].split())
        if not any(character.isdigit() for character in inside):
            return "no error"
        known = "; ".join(words for number, words in ALARMS.items() if f"[{number}]" in inside or f",{number}]" in inside or f"[{number}," in inside)
        return f"alarm ids {inside}" + (f" ({known})" if known else "")

    def alarm_that_stopped_a_move(self) -> str:
        """After a move reply that never came: the robot's alarm, or '' if none is known. Asked only when a fresh
        feedback packet says the robot is there and reports an error (as robot_session.py does): on 3 Dec the hover
        test ended with \"no reply to Sync()\" and the log could not say whether an alarm had stopped the arm."""
        packet, age_s = getattr(self.link, "last_packet", None), getattr(self.link, "packet_age_s", lambda: None)()
        if packet is None or age_s is None or age_s > 5.0 or not packet.fields.get("error_status"):
            return ""
        text = self.alarm_text()
        return "" if text == "no error" or text.startswith("alarm text not readable") else text

    def enable_again(self) -> None:
        """After its alarm was cleared: enabled, at this run's speed and on its arm side again (v2_settle.py)."""
        enabled = self.dash.EnableRobot()
        if parse_reply(enabled)[0] != 0:
            raise RobotRefused(f"EnableRobot refused: {str(enabled).strip()}")
        self.sleep(ENABLE_WAIT_S)
        self.dash.SpeedFactor(self.policy.speed_percent)
        if self.arm_code is not None:
            self.dash.SetArmOrientation(int(self.arm_code))

    def clear_alarm(self) -> str:
        text = self.alarm_text()
        try:
            self.dash.ClearError()
            self.dash.Continue()
        except PROBLEMS as error:
            return f"alarm was: {text}; clearing failed: {error}"
        return f"alarm was: {text}; ClearError sent"

    def describe(self) -> str:
        state = "software e-stop active" if self.policy.estopped else "in use by the arm test"
        return state + (f"; last problem: {self.problem}" if self.problem else "")
