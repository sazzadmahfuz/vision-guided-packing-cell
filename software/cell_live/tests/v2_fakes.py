"""Stand-ins for the V2 run tests: settings with every value entered, both robots' ports, the conveyors and the
camera. No hardware: nothing here opens a real socket or a camera."""

from __future__ import annotations

import copy
import socket
import struct
import time
from types import SimpleNamespace

from cell_live.checks.nova import PACKET_BYTES, TEST_VALUE
from cell_live.dobot_link import DobotLink
from cell_live.live_config import LiveConfig, load_live_config
from cell_live.tests.control_fakes import FakeConnection, FakeNet

DASHBOARD, FEEDBACK = 29999, 30004
READY = {  # fixed for the tests: Rashmika's channels, with levels, areas and approvals that are NOT the cell's own values
    "cell.layout": "v2_draft", "dobot.teacher_approval": "Test Teacher, 2026-12-03", "nova.teacher_approval": "Test Teacher, 2026-12-03",
    "v2.run_stage": "conveyors", "v2.heights_from": "taught", "v2.candy_by": "hand", "v2.card_by": "hand", "v2.lid_by": "hand",
    "v2.m1_hover_z_mm": 200.0, "v2.m1_speed_percent": 10, "v2.m1_hover_wait_s": 3.0, "v2.m1_arm_side": "right",  # taught at the cell later
    "v2.long_robot": "nova2", "v2.long_run_do": 3, "v2.long_run_on_value": 1, "v2.long_dir_do": 4, "v2.long_dir_forward_value": 0,
    "v2.long_speed_ao": 1, "v2.long_speed_ao_max_v": 5.0, "v2.long_speed_ao_v": 2.0,
    "v2.belt_a_robot": "m1pro", "v2.belt_a_run_do": 3, "v2.belt_a_run_on_value": 0, "v2.belt_a_dir_do": 5, "v2.belt_a_dir_forward_value": 1,
    "v2.belt_b_robot": "m1pro", "v2.belt_b_run_do": 4, "v2.belt_b_run_on_value": 0, "v2.belt_b_dir_do": 6, "v2.belt_b_dir_forward_value": 0,
    "v2.sensor_nova_robot": "nova2", "v2.sensor_nova_di": 7, "v2.sensor_nova_active_value": 1,
    "v2.sensor_m1_robot": "nova2", "v2.sensor_m1_di": 8, "v2.sensor_m1_active_value": 1,
    "v2.candies_per_box": 2, "v2.box_travel_timeout_s": 0.4, "v2.feed_timeout_s": 0.4, "v2.settle_s": 0.0, "v2.feed_frames": 2,
    "v2.box_out_extra_s": 0.0, "v2.feed_cycles": 1, "v2.pick_check": "off", "v2.nova_speed_percent": 10,  # the stand-in camera keeps showing a picked item
    "v2.candy_long_side": "as_it_lies", "v2.nova_turn_sign": 1, "v2.nova_tool_dx_mm": 0, "v2.nova_tool_dy_mm": 0, "v2.candy_gap_x_mm": 0, "v2.candy_gap_y_mm": 40,
    "v2.candy_zone_u_min_px": 700, "v2.candy_zone_v_min_px": 100, "v2.candy_zone_u_max_px": 900, "v2.candy_zone_v_max_px": 300,
    "v2.card_zone_u_min_px": 300, "v2.card_zone_v_min_px": 100, "v2.card_zone_u_max_px": 500, "v2.card_zone_v_max_px": 300,
}
AT_NOVA, AT_M1 = 1 << 6, 1 << 7  # inputs 7 and 8 of the Nova 2


def ready_config(**changes) -> LiveConfig:
    """live_config.json in memory, the V2 cell with every value of its run entered and confirmed.
    changes: "section__key" = value (None: not set, status CONFIRM), or = (value, status)."""
    live = load_live_config()
    raw = copy.deepcopy(live.raw)
    values = {**READY, **{name.replace("__", "."): value for name, value in changes.items()}}
    for name, value in values.items():
        section, key = name.split(".")
        value, status = value if isinstance(value, tuple) else (value, "CONFIRM" if value is None else "VERIFIED")
        raw[section][key].update(value=value, status=status, source="fixed test value")
    return LiveConfig(raw, live.path)


def packet(inputs: int = 0, valid: bool = True, mode: int = 5, pose=None) -> bytes:
    """One feedback packet of the Nova 2 with these digital inputs, mode and tool pose (checks/nova.py: the V4 layout)."""
    data = bytearray(PACKET_BYTES)
    struct.pack_into("<Q", data, 8, inputs)
    struct.pack_into("<Q", data, 24, mode)
    struct.pack_into("<6d", data, 624, *(pose or [0.0] * 6))
    struct.pack_into("<Q", data, 48, TEST_VALUE if valid else 1)
    return bytes(data)


class FeedbackConnection:
    """The feedback port: a packet whenever asked (a real controller sends one every 8 ms)."""

    def __init__(self, net):
        self.net, self.port, self.closed = net, FEEDBACK, False

    def settimeout(self, timeout_s):
        pass

    def recv(self, size):
        time.sleep(0.002)
        if self.closed:
            raise OSError("connection closed")
        if self.net.feedback_silent:
            raise socket.timeout("timed out")
        return packet(self.net.inputs, self.net.valid, self.net.mode, self.net.pose)

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class RobotNet(FakeNet):
    """One robot: commands on the dashboard port get '0,{},Cmd();', the feedback port sends packets with `inputs`.
    on_command(command) is called for each command, so a test can let a box arrive after the conveyor starts."""

    def __init__(self):
        super().__init__()
        self.inputs, self.valid, self.feedback_silent, self.unreachable = 0, True, False, False
        self.mode, self.pose, self.arrives = 5, [0.0] * 6, True  # a Nova 2: its feedback follows each straight move at once
        self.on_command = None

    def connect(self, address, timeout=None):
        if self.unreachable:
            raise OSError("no route to host")
        connection = FeedbackConnection(self) if address[1] == FEEDBACK else Dashboard(self, address[1])
        self.connections.append(connection)
        return connection


class Dashboard(FakeConnection):
    def sendall(self, data):
        super().sendall(data)
        command = data.decode("utf-8")
        if command.startswith("MovL(pose={") and self.net.arrives:
            self.net.pose = [float(number) for number in command[11:-2].split(",")]
        if self.net.on_command is not None:
            self.net.on_command(data.decode("utf-8"))


def robots():
    """(M1 Pro link, its net, Nova 2 link, its net)."""
    m1_net, nova_net = RobotNet(), RobotNet()
    m1 = DobotLink("192.168.1.6", DASHBOARD, FEEDBACK, 0.5, connect=m1_net.connect)
    nova = DobotLink("192.168.1.5", DASHBOARD, FEEDBACK, 0.5, connect=nova_net.connect)
    return m1, m1_net, nova, nova_net


def thing(kind: str, u: float, v: float = 200.0, edge: bool = False) -> dict:
    return {"type": kind, "conf": 0.9, "u": float(u), "v": float(v), "edge": edge, "box": (u - 20, v - 20, u + 20, v + 20)}


class Camera:
    """The vision session of a run: read() gives frame numbers, detect() what `seen(frame)` says is in the picture."""

    def __init__(self, seen=lambda frame: [], clock=None, frame_s: float = 0.1):
        self.seen, self.clock, self.frame_s = seen, clock, frame_s
        self.frames = 0

    def read(self):
        self.frames += 1
        if self.clock is not None:
            self.clock.advance(self.frame_s)
        else:
            time.sleep(0.002)
        return self.frames

    def detect(self, frame):
        return [dict(found) for found in self.seen(frame)]

    def status(self):
        return {"model_loaded": True, "classes": ["card", "candy", "box", "lid"], "frame_age_s": 0.05, "fps": 30.0,
                "width_px": 1280, "height_px": 720, "camera_error": "", "running": True}

    def stop(self):
        pass


class Cell:
    """Stand-in for v2_devices.V2Cell: what was switched, and box sensors a test sets or scripts.
    arrive: {sensor: polls of that sensor after which it sees a box while the long conveyor runs}."""

    def __init__(self, arrive=None, leave=None):
        self.calls, self.running, self.sensors = [], set(), {"nova": False, "m1": False}
        self.arrive, self.leave, self.polls = dict(arrive or {}), dict(leave or {}), {"nova": 0, "m1": 0}
        self.fault = None

    def run(self, key):
        self.calls.append(("run", key))
        self.running.add(key)

    def stop(self, key):
        self.calls.append(("stop", key))
        self.running.discard(key)

    def sees_box(self, sensor):
        if self.fault is not None:
            raise self.fault
        if "long" in self.running:
            self.polls[sensor] += 1
            if sensor in self.arrive and self.polls[sensor] > self.arrive[sensor]:
                self.sensors[sensor] = True
            if sensor in self.leave and self.polls[sensor] > self.leave[sensor]:
                self.sensors[sensor] = False
        return self.sensors[sensor]

    def outputs_off(self):
        self.calls.append(("outputs_off", ""))
        self.running.clear()
        return ["Long conveyor stopped", "Belt A (candy) stopped", "Belt B (cards) stopped"]

    def software_estop(self):
        return self.outputs_off()

    def close(self):
        self.calls.append(("close", ""))
        return self.outputs_off()

    def clear_alarm(self):
        return "no alarm here"


def ok_row(**data):
    return SimpleNamespace(to_dict=lambda: {"state": "OK", "detail": "answers", "data": data})


class Poller:
    """check_now() of the two robots' checks; the Nova 2's link sits on its feedback check, as in the program."""

    def __init__(self, nova_link, rows=None):
        self.checks = {"dobot_dashboard": SimpleNamespace(), "nova_feedback": SimpleNamespace(link=nova_link)}
        self.rows = rows or {}

    def check_now(self, check_id):
        return self.rows.get(check_id) or ok_row()


class VisionService:
    def __init__(self, camera):
        self.session = camera

    def ensure_started(self, *args):
        return self.status()

    def status(self):
        return self.session.status()

    def summary(self):
        return {}

    def view_note(self):
        return ""

    def stop(self):
        pass
