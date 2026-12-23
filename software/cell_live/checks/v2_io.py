"""The outputs and inputs of the V2 conveyors and box sensors, as each robot reports them. Read-only.

A check here never opens a socket and never writes: it reads the bits of the packet that the robot's own
feedback check fetched (M1 Pro: checks/dobot.py, Nova 2: checks/nova.py). An output bit is the commanded
state only, not proof that a conveyor runs. While the lab has not confirmed which level means what, the
row shows the raw bit and no meaning.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from ..dobot_link import DobotLink
from ..status import NOT_OBSERVABLE, OK, UNKNOWN, CheckResult
from ..v2_cell import ROBOTS, Signal

NOT_PROOF = "commanded state only, not proof that the conveyor runs"


@dataclass
class Bits:
    """The newest bits of one robot. problem says why they cannot be read (then outputs and inputs are None)."""
    outputs: int | None = None
    inputs: int | None = None
    age_s: float | None = None
    problem: str = ""


BitsReader = Callable[[], Bits]


def m1_bits(link: DobotLink) -> BitsReader:
    """The M1 Pro's bits from the last packet of its link (bit 0 = channel 1)."""
    def read() -> Bits:
        failure = link.feedback_failed_since_last_packet()
        if failure is not None:
            return Bits(problem=f"M1 Pro feedback not readable ({failure})")
        packet, age_s = link.last_packet, link.packet_age_s()
        if packet is None or age_s is None:
            return Bits()
        return Bits(packet.fields["digital_outputs"], packet.fields["digital_inputs"], age_s)
    return read


def nova_bits(feedback_check: Any, clock: Callable[[], float] = time.monotonic) -> BitsReader:
    """The Nova 2's bits from the last packet its feedback check decoded (checks/nova.py keeps it)."""
    def read() -> Bits:
        last = getattr(feedback_check, "last", None)  # (read at, fields) of the last valid packet, or (read at, why not)
        if last is None:
            return Bits()
        read_at_s, fields = last
        if not isinstance(fields, dict):
            return Bits(problem=f"Nova 2 feedback not readable ({fields})")
        return Bits(fields["digital_outputs"], fields["digital_inputs"], clock() - read_at_s)
    return read


class V2SignalCheck:
    kind = "signal"

    def __init__(self, signal: Signal, readers: dict[str, BitsReader], interval_s: float, max_age_s: dict[str, float]) -> None:
        self.signal = signal
        self.id = signal.id
        channel = f"{signal.kind}{signal.channel}" if signal.channel is not None else "channel not set"
        owner = ROBOTS.get(signal.robot or "", "robot not set")
        self.name = f"{signal.name} ({owner}, {channel})"
        self.readers = readers
        self.interval_s = interval_s
        self.max_age_s = max_age_s  # per robot: three of its feedback intervals

    def run(self) -> CheckResult:
        signal = self.signal
        known = {"robot": signal.robot, "kind": signal.kind, "channel": signal.channel, "device": signal.device}  # for the cell map
        missing = signal.unset()
        if missing:
            return CheckResult(NOT_OBSERVABLE, f"{' and '.join(missing)} not set: enter the final I/O list on the Settings screen", data=known)
        if signal.robot not in ROBOTS:
            return CheckResult(NOT_OBSERVABLE, f"{signal.keys[0]} = {signal.robot!r} is not m1pro or nova2", data=known)
        reader = self.readers.get(signal.robot)
        where = f"{ROBOTS[signal.robot]} {signal.kind}{signal.channel}"
        if reader is None:
            return CheckResult(NOT_OBSERVABLE, f"{where} cannot be observed: the {ROBOTS[signal.robot]} has no address in the settings", data=known)
        bits = reader()
        if bits.problem:
            return CheckResult(NOT_OBSERVABLE, f"{where} cannot be observed: {bits.problem}", data=known)
        raw = bits.outputs if signal.kind == "DO" else bits.inputs
        if raw is None or bits.age_s is None:
            return CheckResult(UNKNOWN, f"{where}: no feedback packet read yet", data=known)
        if bits.age_s > self.max_age_s.get(signal.robot, 0.0):
            return CheckResult(UNKNOWN, f"{where}: last feedback packet is {bits.age_s:.1f} s old", data={**known, "packet_age_s": round(bits.age_s, 1)})
        level = raw >> (signal.channel - 1) & 1
        meaning = None if signal.level is None else level == signal.level
        words = "" if meaning is None else f" ({signal.level_words[0] if meaning else signal.level_words[1]})"
        if signal.kind == "DO":
            detail = f"{where} commanded {'ON' if level else 'OFF'}{words}; {NOT_PROOF}"
        else:
            detail = f"{where} is {'ON' if level else 'OFF'}{words}"
        if meaning is None:
            detail += f"; {signal.keys[2]} not confirmed, so the level has no meaning yet"
        data = {**known, "commanded_level": level, "level": level, "means": meaning, "packet_age_s": round(bits.age_s, 2),
                "bit_order": "bit 0 = channel 1 (CONFIRM)"}
        return CheckResult(OK, detail, data=data)
