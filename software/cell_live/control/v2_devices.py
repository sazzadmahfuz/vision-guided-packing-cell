"""The three conveyors and the two box sensors of the V2 cell while a run has them. No arm moves here.

Outputs go to the robot that owns them on short connections to its dashboard port: the M1 Pro gets
DOExecute(channel, level), the Nova 2 (V4 controller) DOInstant(channel, level) and AOInstant(channel, volts).
Every command and its reply goes to the run log. The box sensors are inputs of the Nova 2: its feedback port sends
a packet every 8 ms, and one thread reads them for the whole run, so a box is stopped within a few packets.

V2Cell is what the run controller calls its session: outputs_off, software_estop, close, clear_alarm.
"""

from __future__ import annotations

import struct
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from cell_sim.drivers.dobot_tcp_robot import parse_reply

from ..checks.nova import PACKET_BYTES, TEST_VALUE, decode
from ..v2_cell import CONVEYORS, ROBOTS
from .idle_stop import _reply
from .states import StepFault

Commands = list[tuple[str, str]]  # (command text, words for the log)
STALE_S = 0.5  # the Nova 2's inputs older than this are not used: the conveyor stops with a FAULT


def output_text(robot: str, channel: int, level: int) -> str:
    return f"DOInstant({channel},{level})" if robot == "nova2" else f"DOExecute({channel},{level})"


@dataclass(frozen=True)
class Conveyor:
    key: str  # long, belt_a or belt_b: the prefix of its v2 settings
    name: str
    robot: str
    run_do: int
    run_level: int
    dir_do: int | None = None
    dir_level: int | None = None
    speed_ao: int | None = None
    speed_v: float | None = None

    def start(self) -> Commands:
        """Direction first, then the speed, then the run level."""
        commands: Commands = []
        if self.dir_do is not None and self.dir_level is not None:
            commands.append((output_text(self.robot, self.dir_do, self.dir_level), f"{self.name} direction forward"))
        if self.speed_ao is not None and self.speed_v is not None:
            commands.append((f"AOInstant({self.speed_ao},{self.speed_v:.2f})", f"{self.name} speed {self.speed_v:.2f} V"))
        return commands + [(output_text(self.robot, self.run_do, self.run_level), f"{self.name} runs")]

    def stop(self) -> Commands:
        return [(output_text(self.robot, self.run_do, 1 - self.run_level), f"{self.name} stopped")]


def conveyors_from(config: Any) -> dict[str, Conveyor]:
    """The three conveyors as the v2 settings name them (the gate has checked them). A small belt without a
    direction output, or the long conveyor without a speed output or with 0 V as its speed, gets no such command."""
    value = lambda key: config.value("v2", key)  # noqa: E731 (short local helper)
    found = {}
    for _device, name, key in CONVEYORS:
        direction = value(f"{key}_dir_do")
        volts = value("long_speed_ao_v") if key == "long" and value("long_speed_ao") is not None else None
        speed = value("long_speed_ao") if volts else None  # 0 V: the run leaves the speed input as it is (v2_gate.NO_SPEED_NOTE)
        found[key] = Conveyor(key, name, value(f"{key}_robot"), value(f"{key}_run_do"), value(f"{key}_run_on_value"),
                              direction, None if direction is None else value(f"{key}_dir_forward_value"),
                              speed, float(volts) if volts else None)
    return found


def sensors_from(config: Any) -> dict[str, tuple[int, int]]:
    return {name: (config.value("v2", f"sensor_{name}_di"), config.value("v2", f"sensor_{name}_active_value")) for name in ("nova", "m1")}


class Sender:
    """Sends output commands to a robot's dashboard port and writes each one, with its reply, to the run log."""

    def __init__(self, links: dict[str, Any], log: Callable[[int, str, str], None], timeout_s: float = 2.0,
                 channels: dict[str, Callable[[str], str]] | None = None) -> None:
        """channels: robot -> send(command) of an arm that holds that robot's dashboard port for the run. Its
        conveyor outputs then go through that one connection (a robot keeps one dashboard client), checked and
        logged by the arm."""
        self.links, self.log, self.timeout_s, self.channels = links, log, timeout_s, dict(channels or {})

    def _through(self, robot: str, channel: Callable[[str], str], commands: Commands) -> list[str]:
        done = []
        for command, words in commands:
            try:
                reply = channel(command)
            except Exception as error:  # refused by the arm's own rules, refused by the robot, or the connection lost
                raise StepFault(f"the {ROBOTS[robot]} did not take {command}: {error}") from error
            if parse_reply(reply)[0] != 0:
                raise StepFault(f"the {ROBOTS[robot]} refused {command}: {str(reply).strip()}")
            done.append(words)
        return done

    def send(self, robot: str, commands: Commands) -> list[str]:
        if robot in self.channels:
            return self._through(robot, self.channels[robot], commands)
        link = self.links.get(robot)
        if link is None:
            raise StepFault(f"no link to the {ROBOTS.get(robot, robot)}: its address is not in the settings")
        done = []
        try:
            with link._lock, link.open_control_socket(link.dashboard_port, self.timeout_s) as connection:
                for command, words in commands:
                    connection.sendall(command.encode("utf-8"))
                    reply = _reply(connection)
                    self.log(link.dashboard_port, command, reply)
                    if parse_reply(reply)[0] != 0:
                        raise StepFault(f"the {ROBOTS[robot]} refused {command}: {reply}")
                    done.append(words)
        except (OSError, ConnectionError) as error:
            raise StepFault(f"the {ROBOTS[robot]} was not reached for {commands[len(done)][0]}: {error}") from error
        return done


MARK = struct.pack("<Q", TEST_VALUE)  # stands at byte 48 of every feedback packet


def newest_packet(pending: bytes) -> tuple[bytes | None, bytes, bool]:
    """(the newest whole packet or None, the bytes kept for the next read, whether the stream had to be lined up again).
    Measured on the Nova 2 on 14 Dec 2026 (port 30004, nothing sent): when a program does not read for 1 s, the
    controller cuts one packet short (400, 600 and 800 bytes were seen) and every later packet stands shifted. Until
    then one such packet ended the reading for the rest of the run (six runs of that day, each after a pause). A packet
    counts only with the test value at its byte 48 and nowhere else; else the stream is lined up on its last one."""
    whole = len(pending) // PACKET_BYTES
    if not whole:
        return None, pending, False
    packet = pending[(whole - 1) * PACKET_BYTES:whole * PACKET_BYTES]
    if packet[48:56] == MARK and packet.count(MARK) == 1:
        return packet, pending[whole * PACKET_BYTES:], False
    at = pending.rfind(MARK)
    if at < 0:
        return None, pending[-55:], True  # no test value at all: keep what can be the start of the next packet
    start = at - 48 if at >= 48 else at - 48 + PACKET_BYTES
    if at >= 48 and start + PACKET_BYTES <= len(pending):
        return pending[start:start + PACKET_BYTES], pending[start + PACKET_BYTES:], True
    return None, pending[start:], True


class NovaInputs:
    """The Nova 2's digital inputs, read from its feedback port for as long as the run lasts. Nothing is sent."""

    def __init__(self, link: Any, clock: Callable[[], float] = time.monotonic, timeout_s: float = 2.0) -> None:
        self.link, self.clock, self.timeout_s = link, clock, timeout_s
        self._latest: tuple[int, float] | None = None  # (input bits, when)
        self._packet = b""  # the newest whole packet, for fields()
        self._problem = ""
        self.lined_up, self.longest_gap_s, self.cut_at = 0, 0.0, []  # cuts of the stream, the longest time between two reads, when
        self._running = False
        self._connection: Any = None

    def start(self) -> None:
        if self.link is None:
            raise StepFault("no link to the Nova 2: its address is not in the settings")
        try:
            self._connection = self.link.open_control_socket(self.link.feedback_port, self.timeout_s)
        except (OSError, ConnectionError) as error:
            raise StepFault(f"the Nova 2's feedback port was not reached: {error}") from error
        self._running = True
        threading.Thread(target=self._read, name="nova-inputs", daemon=True).start()

    def _read(self) -> None:
        pending, before_s = b"", time.monotonic()
        try:
            while self._running:
                chunk = self._connection.recv(65536)
                if not chunk:
                    raise ConnectionError("the Nova 2 closed its feedback port")
                now_s = time.monotonic()
                self.longest_gap_s, before_s = max(self.longest_gap_s, now_s - before_s), now_s
                packet, pending, lined_up = newest_packet(pending + chunk)
                if lined_up and self._latest is None:  # the very first packet: another firmware, not a cut stream
                    raise ConnectionError("a feedback packet of the Nova 2 does not have the V4 layout")
                if lined_up:
                    self.lined_up, self.cut_at = self.lined_up + 1, (self.cut_at + [time.strftime("%H:%M:%S")])[-5:]
                if packet is not None:
                    self._packet, self._latest = packet, (struct.unpack_from("<Q", packet, 8)[0], self.clock())
        except (OSError, ConnectionError) as error:
            self._problem = str(error)
        finally:
            self._running = False

    def level(self, channel: int) -> int:
        """0 or 1 at input `channel` (1 = the lowest bit). StepFault when no fresh packet is there."""
        latest = self._latest
        if latest is None or self.clock() - latest[1] > STALE_S:
            raise StepFault(f"the Nova 2's inputs are not read any more ({self._problem or 'no packet in time'}"
                            f"{'; ' + self.note() if self.note() else ''}): a box sensor cannot be seen")
        return latest[0] >> (channel - 1) & 1

    def note(self) -> str:
        """For the run log: a stream that was cut tells that this program stood still for about a second."""
        if not self.lined_up:
            return ""
        return (f"the Nova 2's feedback stream was cut {self.lined_up} time(s) and lined up again "
                f"(longest time this program did not read it: {self.longest_gap_s:.1f} s; cut at {', '.join(self.cut_at) or 'a time not kept'})")

    def fields(self) -> dict[str, Any]:
        """The newest packet decoded (checks/nova.py): robot_mode, pose_mm_deg and the rest. StepFault when not fresh."""
        self.level(1)
        return decode(self._packet)

    def wait_first(self, sleep: Callable[[float], None] = time.sleep) -> None:
        deadline_s = self.clock() + self.timeout_s
        while self._latest is None and self.clock() < deadline_s and self._running:
            sleep(0.01)
        self.level(1)  # raises with the reason when nothing came

    def stop(self) -> None:
        self._running = False
        try:
            if self._connection is not None:
                self._connection.close()
        except OSError:
            pass


class V2Cell:
    """The conveyors and sensors of one run. sensors: name -> (input channel on the Nova 2, level while it sees a box)."""

    def __init__(self, conveyors: dict[str, Conveyor], sensors: dict[str, tuple[int, int]], sender: Sender, inputs: NovaInputs) -> None:
        self.conveyors, self.sensors, self.sender, self.inputs = conveyors, sensors, sender, inputs
        self.running: set[str] = set()

    def open(self) -> None:
        self.inputs.start()
        self.inputs.wait_first()

    def run(self, key: str) -> None:
        conveyor = self.conveyors[key]
        self.sender.send(conveyor.robot, conveyor.start())
        self.running.add(key)

    def stop(self, key: str) -> None:
        conveyor = self.conveyors[key]
        self.sender.send(conveyor.robot, conveyor.stop())
        self.running.discard(key)

    def sees_box(self, sensor: str) -> bool:
        channel, active_level = self.sensors[sensor]
        return self.inputs.level(channel) == active_level

    def outputs_off(self) -> list[str]:
        """Every conveyor to its stop level, also one that should be standing. Never raises: says what failed."""
        reports = []
        for key, conveyor in self.conveyors.items():
            try:
                reports += self.sender.send(conveyor.robot, conveyor.stop())
                self.running.discard(key)
            except StepFault as fault:
                reports.append(f"{conveyor.name} NOT stopped: {fault}")
        return reports

    def software_estop(self) -> list[str]:
        """Software e-stop (not the physical emergency stop): all three conveyors to their stop level."""
        return self.outputs_off()

    def close(self) -> list[str]:
        reports = self.outputs_off()
        self.inputs.stop()
        note = getattr(self.inputs, "note", lambda: "")()
        return reports + [note] if note else reports

    def clear_alarm(self) -> str:
        return "no arm moves in this run: there is no alarm of a robot to clear from here"
