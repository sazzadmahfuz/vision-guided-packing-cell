"""Second robot (Dobot Nova 2): its state, read from the real-time feedback port, and what is still
missing before any Nova 2 motion code could be written. Standard library only.

Nothing is sent to the robot: the controller streams a 1440-byte packet on port 30004 every 8 ms
(Dobot TCP/IP Remote Control Interface Guide V4.6.6 of 2026-05-27, pages 5, 36-37 and 155-160), and
this check reads one packet through its own DobotLink (the only file that opens robot sockets). The
guide's V4 layout is used: little-endian, DigitalInputs at byte 8, DigitalOutputs at 16, RobotMode
at 24, TestValue at 48 (always 0x0123456789ABCDEF), SpeedScaling at 64, QActual at 432 and
ToolVectorActual at 624. One byte each: BrakeStatus at 1025, EnableStatus at 1026, ErrorStatus at
1029, CRRobotType at 1031, CollisionState at 1038 and SafetyState at 1420.
Which controller version our Nova 2 runs is still to confirm (nova.controller): a packet whose
test value does not fit is reported as FAIL, never guessed.

The guide marks every bit of SafetyState "low active", also "In motion" (page 158), so what a 0
means on our controller is not proven (CONFIRM). The check shows only the raw byte, and the lamp
ignores it, until a person sets nova.safety_low_active_confirmed to true from the values written
down in lab test I20.

nova.ip is FROM PHOTO (notebooks/week-05/Rashmika/Images/1.jpg). Before it connects, the check
reads this PC's own IPv4 addresses (a name lookup, no socket): when none lies inside
nova.laptop_subnet the robot cannot answer, so the check says NOT_OBSERVABLE and does not try.

NovaReadinessCheck lists four items of the nova section of live_config.json that are not set. It is a reminder
row and never OK: it reads only the config and is not the safety gate. Since 7 Dec 2026 the Nova 2 has motion
code (control/v2_nova.py); it moves only through a run's gate (control/v2_nova_gate.py), which checks its own values.
"""

from __future__ import annotations

import ipaddress
import math
import struct
import time
from typing import Any, Callable

from ..control.gate import NOT_FOR_A_RUN, looks_like_approval
from ..dobot_link import DobotLink, RobotHeld, RobotUnreachable, local_ipv4_addresses
from ..status import FAIL, NOT_OBSERVABLE, OK, WARN, CheckResult

PACKET_BYTES = 1440
TEST_VALUE = 0x0123456789ABCDEF
DASHBOARD_PORT = 29999  # the link needs it; this check never opens it
ROBOT_MODES = {  # guide pages 36-37
    1: "INIT", 2: "BRAKE_OPEN", 3: "POWEROFF", 4: "DISABLED", 5: "ENABLE (enabled and idle)", 6: "BACKDRIVE (drag mode)",
    7: "RUNNING", 8: "SINGLE_MOVE", 9: "ERROR (uncleared alarm)", 10: "PAUSE", 11: "COLLISION",
}
NEEDS_ATTENTION = (9, 11)
ROBOT_TYPES = {  # guide pages 159-160
    3: "CR3", 5: "CR5", 7: "CR7", 10: "CR10", 12: "CR12", 16: "CR16", 101: "Nova 2", 103: "Nova 5", 113: "CR3A",
    115: "CR5A", 116: "CR5AF", 117: "CR7A", 120: "CR10A", 121: "CR10AF", 122: "CR12A", 126: "CR16A", 127: "CR20AF",
    130: "CR20A", 150: "Magician E6", 160: "New Nova 2", 161: "New Nova 5", 162: "New Nova 2S", 203: "CR3V",
    205: "CR5V", 207: "CR7V", 210: "CR10V", 212: "CR12V", 216: "CR16V", 220: "CR20V",
}
NOVA_2_TYPES = (101, 160, 162)
SAFETY_BITS = (  # bits 0 to 7 of byte 1420, guide page 158; it does not say that bit 0 is the lowest bit (CONFIRM, I20)
    "Emergency stop", "Protective stop", "Reduced mode", "Non-stop status", "In motion", "System emergency stop",
    "User emergency stop", "Safety home output",
)
STOP_BITS = (0, 1, 5, 6)
NOVA_UNREACHABLE_HINT = ("check the Nova 2's network cable and power, that this PC is on the Nova 2's network, and that "
                         "nova.ip in live_config.json is the IP address DobotStudio Pro shows for the robot")
READINESS_ITEMS = ("speed_cap_percent", "workspace_limits_mm", "gripper_do", "teacher_approval")  # nova.* in live_config.json


def finite(value: float) -> float | None:
    """None for NaN and infinity: JSON has no word for them, and the browser could not read the whole reply."""
    return value if math.isfinite(value) else None


def decode(data: bytes) -> dict[str, Any]:
    """The fields the console shows, from one feedback packet (V4 layout)."""
    if len(data) < PACKET_BYTES:
        raise ValueError(f"feedback packet has {len(data)} bytes, expected {PACKET_BYTES}")
    inputs, outputs, mode = struct.unpack_from("<3Q", data, 8)
    (test_value,) = struct.unpack_from("<Q", data, 48)
    (speed_ratio,) = struct.unpack_from("<d", data, 64)
    robot_type, safety_state = data[1031], data[1420]
    return {
        "valid": test_value == TEST_VALUE,
        "test_value_hex": hex(test_value),
        "robot_mode": int(mode),
        "digital_inputs": inputs,
        "digital_outputs": outputs,
        "joints_deg": [finite(round(value, 2)) for value in struct.unpack_from("<6d", data, 432)],
        "pose_mm_deg": [finite(round(value, 2)) for value in struct.unpack_from("<6d", data, 624)],
        "speed_ratio": finite(speed_ratio),  # the guide gives no unit or range (CONFIRM)
        "brake_bits": data[1025],  # one bit per joint, bit 5 = J1 to bit 0 = J6; 1 = "brake is switched on" (page 159)
        "enable_status": data[1026],
        "error_status": data[1029],
        "robot_type": robot_type,
        "robot_type_name": ROBOT_TYPES.get(robot_type),
        "collision_state": data[1038],
        "safety_state": safety_state,
        "safety_state_hex": f"0x{safety_state:02x}",
        "safety_bits": [{"bit": bit, "name": name, "value": safety_state >> bit & 1} for bit, name in enumerate(SAFETY_BITS)],
    }


def on_bits(bits: int, count: int = 24) -> list[int]:
    """Channel numbers (1 = lowest bit) that are on."""
    return [channel for channel in range(1, count + 1) if bits >> (channel - 1) & 1]


def nova_link(ip: str | None, feedback_port: int, timeout_s: float, **link_options: Any) -> DobotLink | None:
    """The link to the Nova 2, or None while its address is not known."""
    link_options.setdefault("unreachable_hint", NOVA_UNREACHABLE_HINT)
    return DobotLink(ip, DASHBOARD_PORT, feedback_port, timeout_s, **link_options) if ip else None


def ipv4_network(text: Any) -> ipaddress.IPv4Network | None:
    """nova.laptop_subnet as a network, or None when it is not set or is not an IPv4 network."""
    try:
        return ipaddress.IPv4Network(text, strict=False) if isinstance(text, str) else None
    except ValueError:  # AddressValueError and NetmaskValueError are ValueErrors
        return None


def inside(network: ipaddress.IPv4Network, address: Any) -> bool:
    try:
        return ipaddress.IPv4Address(address) in network
    except ValueError:
        return False


def network_words(network: ipaddress.IPv4Network) -> str:
    """192.168.5.0/24 -> '192.168.5.x'; a network of another size in its CIDR form."""
    return str(network.network_address).rsplit(".", 1)[0] + ".x" if network.prefixlen == 24 else str(network)


def low_active_confirmed(entry: dict[str, Any] | None) -> bool:
    """nova.safety_low_active_confirmed counts only when it is exactly true and not CONFIRM or ASSUMED."""
    return entry is not None and entry.get("value") is True and entry.get("status") not in NOT_FOR_A_RUN


class NovaFeedbackCheck:
    id = "nova_feedback"
    name = "Dobot Nova 2 state (feedback port)"

    def __init__(self, link: DobotLink | None, interval_s: float, laptop_subnet: str | None = None,
                 local_addresses: Callable[[], list[str] | None] = local_ipv4_addresses,
                 safety_low_active_confirmed: dict[str, Any] | None = None) -> None:
        self.link = link
        self.interval_s = interval_s
        self.laptop_subnet = ipv4_network(laptop_subnet)  # None: this PC's addresses are not looked at
        self.local_addresses = local_addresses
        self.low_active_confirmed = low_active_confirmed(safety_low_active_confirmed)  # the whole entry: value and status
        self.last: tuple[float, Any] | None = None  # (read at, fields of the last packet, or why none came): for checks/v2_io.py

    def run(self) -> CheckResult:
        if self.link is None:
            return CheckResult(NOT_OBSERVABLE, "the Nova 2's address is not set (nova.ip): read it in DobotStudio Pro "
                                               "and enter it on the Settings screen or in live_config.json")
        off_network = self.off_network()
        if off_network is not None:
            return off_network
        where = f"{self.link.ip}:{self.link.feedback_port}"
        try:
            data, latency_ms = self.link.read_feedback_bytes()
        except (RobotHeld, RobotUnreachable) as error:
            self.last = (time.monotonic(), str(error))
            return CheckResult(FAIL, f"Nova 2 at {where} gave no state packet: {error}", data={"reason": "no packet"})
        fields = decode(data)
        self.last = (time.monotonic(), fields if fields["valid"] else "the packet does not have the V4 layout")
        if not fields["valid"]:
            return CheckResult(FAIL, f"the packet from {where} does not have the V4 layout (test value "
                                     f"{fields['test_value_hex']}): confirm the controller version (nova.controller)", data=fields)
        mode = fields["robot_mode"]
        fields["robot_mode_name"] = ROBOT_MODES.get(mode, "unknown mode")
        fields["outputs_on"] = on_bits(fields["digital_outputs"])
        first = []  # stop words, then robot type words; the mode text after them always stays
        stops = [bit for bit in STOP_BITS if not fields["safety_state"] >> bit & 1] if self.low_active_confirmed else []
        if stops:
            first.append(f"{' and '.join(SAFETY_BITS[bit].lower() for bit in stops)} active (byte 1420 = "
                         f"{fields['safety_state_hex']}, bit{'s' if len(stops) > 1 else ''} {', '.join(map(str, stops))})")
        if fields["robot_type_name"] and fields["robot_type"] not in NOVA_2_TYPES:
            first.append(f"the controller at {self.link.ip} reports a {fields['robot_type_name']} "
                         f"(type {fields['robot_type']}), not a Nova 2: check nova.ip")
        pose = ", ".join("unknown" if value is None else f"{value:g}" for value in fields["pose_mm_deg"][:3])
        detail = "; ".join([*first, f"mode {mode} {fields['robot_mode_name']}", f"tool at ({pose}) mm",
                            f"outputs on: {fields['outputs_on'] or 'none'}"])
        if not self.low_active_confirmed:
            detail += f"; safety byte {fields['safety_state_hex']} (guide p.158; polarity CONFIRM, I20)"
        return CheckResult(WARN if first or mode in NEEDS_ATTENTION else OK, detail, latency_ms=latency_ms, data=fields)

    def off_network(self) -> CheckResult | None:
        """NOT_OBSERVABLE, without connecting, when no address of this PC lies inside nova.laptop_subnet.
        None (read the port) when the addresses cannot be read, when one fits, or when nova.ip itself lies
        outside nova.laptop_subnet: nova.ip can be changed on the Settings screen, the subnet cannot."""
        network = self.laptop_subnet
        if network is None or not inside(network, self.link.ip):
            return None
        found = self.local_addresses()
        if found is None or any(inside(network, address) for address in found):
            return None
        return CheckResult(NOT_OBSERVABLE,
                           f"this laptop has no {network_words(network)} address (found: {', '.join(found) or 'none'}), "
                           f"so no connection to the Nova 2 at {self.link.ip} was tried: connect this PC to the Nova 2's "
                           f"network (nova.laptop_subnet: {network})",
                           data={"reason": "not on the Nova 2 network", "laptop_ipv4": list(found), "laptop_subnet": str(network)})


def readiness_gap(key: str, entry: dict[str, Any] | None) -> str | None:
    """Why one readiness item is not set, or None when it is."""
    name = f"nova.{key}"
    if not entry:
        return f"{name} (missing from live_config.json)"
    if entry.get("value") is None:
        return name
    if entry.get("status") in NOT_FOR_A_RUN:
        return f"{name} (still {entry['status']})"
    if key == "teacher_approval" and not looks_like_approval(entry["value"]):
        return f"{name} (needs the teacher's name and the date)"
    return None


class NovaReadinessCheck:
    """What live_config.json still lacks before any Nova 2 motion code is written. Never OK: there is none."""

    id = "nova_readiness"
    name = "Nova 2 readiness for motion"
    kind = "file"  # it reads live_config.json on this PC, not the robot

    def __init__(self, nova_section: dict[str, Any], interval_s: float) -> None:
        self.nova_section = nova_section
        self.interval_s = interval_s

    def run(self) -> CheckResult:
        gaps = [gap for gap in (readiness_gap(key, self.nova_section.get(key)) for key in READINESS_ITEMS) if gap]
        detail = f"reads the settings only (the Nova 2 moves only through a run's safety gate, which checks its own values); {len(gaps)} of {len(READINESS_ITEMS)} items not set"
        return CheckResult(WARN, detail + (f": {', '.join(gaps)}" if gaps else ""),
                           data={"motion_code": True, "not_set": gaps, "items": [f"nova.{key}" for key in READINESS_ITEMS]})
