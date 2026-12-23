"""Stand-ins for the Calibration tab's tests: both robots' ports, a depth camera with a fixed scene, and the backend
that the session reads. No hardware: nothing here opens a real socket or a camera, and nothing is written outside
the folder a test hands in. FIXED TEST DATA: no number in this file is a measurement of the cell."""

from __future__ import annotations

import math
import socket
import struct
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")

from cell_live.adapters import calib3d  # noqa: E402
from cell_live.control.calibration_session import CalibrationSession  # noqa: E402
from cell_live.dobot_link import DobotLink  # noqa: E402
from cell_live.tests.control_fakes import FakeClock  # noqa: E402
from cell_live.tests.fakes import DOBOT_API  # noqa: E402
from cell_live.tests.test_realsense_depth import FakeFrames, open_source  # noqa: E402
from cell_live.tests.v2_fakes import DASHBOARD, FEEDBACK, FeedbackConnection, Poller, RobotNet, packet, ready_config  # noqa: E402

WIDTH_PX, HEIGHT_PX = 160, 120
BELT_MM, BOX_TOP_MM = 700, 640  # distance from the camera to the belt and to the top of a box (made up)
CROSSES_PX = [(20, 20), (60, 25), (30, 70), (70, 80), (110, 30), (130, 40), (90, 100), (140, 95)]  # the 5th and 6th lie on the box
NO_DEPTH_PX = (10, 105)
TURN = math.radians(30.0)  # the camera looks down (a half turn about x), then 30 deg about the vertical
ROTATION = [[math.cos(TURN), math.sin(TURN), 0.0], [math.sin(TURN), -math.cos(TURN), 0.0], [0.0, 0.0, -1.0]]
SHIFT = [300.0, 50.0, 800.0]
JOINTS = [-216.33, -34.51, -80.92, 29.65, 86.91, 9.63]


def scene_depth():
    """A flat belt, a box on it, and a corner without depth, in the camera's raw units (1 unit = 1 mm here)."""
    depth = np.full((HEIGHT_PX, WIDTH_PX), BELT_MM, dtype=np.uint16)
    depth[20:50, 100:145] = BOX_TOP_MM
    depth[90:, :30] = 0
    return depth


def m1_packet(pose, mode=5):
    """One feedback packet of the M1 Pro with this tool pose and mode (the vendor's MyType layout)."""
    data = np.zeros(1, dtype=DOBOT_API.MyType)
    data["test_value"], data["robot_mode"] = 0x123456789ABCDEF, mode
    data["tool_vector_actual"][0][:4] = pose[:4]
    data["q_actual"][0][:4] = (-20.0, 88.0, 205.0, 0.0)
    return data.tobytes()


class _Feedback(FeedbackConnection):
    def recv(self, size):
        if self.closed:
            raise OSError("connection closed")
        if self.net.feedback_silent:
            raise socket.timeout("timed out")
        if isinstance(self.net, M1Net):
            return m1_packet(self.net.pose, self.net.mode)
        data = bytearray(packet(self.net.inputs, self.net.valid, self.net.mode, self.net.pose))
        struct.pack_into("<6d", data, 432, *self.net.joints)
        return bytes(data)


class NovaNet(RobotNet):
    """A robot whose dashboard port answers every command and whose feedback port reports `pose`, `mode`, `joints`."""

    def __init__(self):
        super().__init__()
        self.joints = list(JOINTS)

    def connect(self, address, timeout=None):
        if self.unreachable or address[1] != FEEDBACK:
            return super().connect(address, timeout)
        self.connections.append(_Feedback(self))
        return self.connections[-1]


class M1Net(NovaNet):
    pass


def links():
    """(M1 Pro link, its net, Nova 2 link, its net): stand-in connects only."""
    m1_net, nova_net = M1Net(), NovaNet()
    m1_net.pose, nova_net.pose = [254.0, -156.8, 179.0, -70.4, 0.0, 0.0], [-321.0, 387.4, 222.2, -175.4, -2.4, 43.9]
    m1 = DobotLink("192.168.1.6", DASHBOARD, FEEDBACK, 0.5, load_api=lambda: DOBOT_API, connect=m1_net.connect)
    return m1, m1_net, DobotLink("192.168.1.5", DASHBOARD, FEEDBACK, 0.5, connect=nova_net.connect), nova_net


class DepthCamera:
    """The vision service with a started RealSense stand-in: one frame of the scene, and a newer one with another depth."""

    def __init__(self, config, depth=None, running=True, age_s=0.05):
        self.config, self.encoded = config, []
        self.source, module = open_source((WIDTH_PX, HEIGHT_PX))
        depth = scene_depth() if depth is None else depth
        picture = np.full((HEIGHT_PX, WIDTH_PX, 3), 90, dtype=np.uint8)
        module.frames = iter([FakeFrames(picture, depth), FakeFrames(picture, depth + 100)])
        self.frame = self.source.read()
        self.source.read()  # the camera has read on: its newest depth is another one
        self.state = {"running": running, "frame_age_s": age_s, "camera_error": ""}
        self.session = SimpleNamespace(source=lambda: self.source if self.state["running"] else None, peek=lambda: (1, self.frame),
                                       status=lambda: dict(self.state))
        self.choton = SimpleNamespace(vision_lib=SimpleNamespace(cv2=SimpleNamespace(imencode=self._imencode)))

    def _imencode(self, ending, frame):
        self.encoded.append((ending, frame))
        return True, SimpleNamespace(tobytes=lambda: b"\xff\xd8 a jpeg of the frozen frame")


class Store:
    """The Settings screen's store: remembers each save; `refuse` = {"section.key": why} refuses that one."""

    def __init__(self, refuse=None):
        self.saved, self.refuse = [], dict(refuse or {})

    def save(self, body):
        name = f"{body['section']}.{body['key']}"
        if name in self.refuse:
            return {"saved": False, "problems": [self.refuse[name]]}
        self.saved.append(dict(body))
        return {"saved": True, "entry": name, "backup": "live_config.json.bak", "problems": []}


class Backend:
    """What the session and the routes read from the program (app.LiveApp), with stand-ins for every device."""

    allow_remote_control = False

    def __init__(self, folder, config=None, run_active=False, store=None, **session_values):
        self.link, self.m1_net, self.nova_link, self.nova_net = links()
        self.poller = Poller(self.nova_link)
        self.run = SimpleNamespace(active=run_active)
        self.config = config or ready_config()
        self.vision = DepthCamera(self.config)
        self.config_store = store or Store()
        self.calibration_dir = folder / "calibration"
        self.traces, self.reloads, self.clock = [], 0, FakeClock()
        self.hub = SimpleNamespace(publish=lambda event, kind: self.traces.append((kind, event)))
        self.calibration = CalibrationSession(self, **{"clock": self.clock, "sleep": lambda seconds: None, **session_values})

    def reload(self):
        self.reloads += 1
        return "reloaded: the new settings are in use"

    def net(self, robot):
        return self.m1_net if robot == "m1" else self.nova_net

    def sent(self, robot):
        return self.net(robot).commands(DASHBOARD)


def camera_point(u, v):
    depth_mm = float(BOX_TOP_MM if 100 <= u < 145 and 20 <= v < 50 else BELT_MM)
    intrinsics = {"fx_px": 610.5, "fy_px": 611.25, "ppx_px": 321.0, "ppy_px": 239.5}  # the stand-in camera's (test_realsense_depth.py)
    return calib3d.camera_point(intrinsics, u, v, depth_mm)


def robot_point(u, v):
    """Where the fixed rotation and shift put the cross clicked at (u, v), in the robot's mm."""
    point = camera_point(u, v)
    return [sum(ROTATION[row][k] * point[k] for k in range(3)) + SHIFT[row] for row in range(3)]


def calibrate(backend, robot="m1", off_mm=0.0, crosses=CROSSES_PX):
    """Choose, connect, freeze, click every cross and record the robot at each. off_mm: how far the robot stands
    from each cross's true place, to one side and the other in turn (the error a careless touch makes)."""
    session, net = backend.calibration, backend.net(robot)
    for reply in (session.choose(robot), session.hold(True), session.freeze(), *(session.add_cross(u, v) for u, v in crosses)):
        assert reply["ok"], reply
    for number, (u, v) in enumerate(crosses):
        x_mm, y_mm, z_mm = robot_point(u, v)
        net.pose = [x_mm + (off_mm if number % 2 else -off_mm), y_mm, z_mm, *net.pose[3:]]
        reply = session.record()
        assert reply["ok"], reply
    return session
