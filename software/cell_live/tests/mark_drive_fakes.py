"""Stand-ins for the calibration drive's tests: a cell whose camera, robots and printed mark agree with one made-up
calibration, so the drive's readings must give that calibration back. No hardware: nothing here opens a real socket
or a camera. FIXED TEST DATA: no number in this file is a measurement of the cell."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")

from cell_live.adapters import mark_fit  # noqa: E402
from cell_live.adapters.tool_mark import MARK_IDS, MARK_SIDE_MM, NoMark  # noqa: E402
from cell_live.control.v2_service import V2RunService  # noqa: E402
from cell_live.tests.calibration_fakes import HEIGHT_PX, JOINTS, ROTATION, WIDTH_PX, Backend, DepthCamera  # noqa: E402
from cell_live.tests.v2_fakes import ready_config  # noqa: E402

FAR_MM = 2000  # the stand-in camera hangs this far above the mark (made up: its small picture then spans 440 x 330 mm)
FX, FY, CX, CY = 610.5, 611.25, 321.0, 239.5  # the stand-in camera's lens (test_realsense_depth.py)
TRAVEL = {"m1": 200.0, "nova": 300.0}
PARK = {"m1": [215.0, 100.0, 205.0, -30.0, 0.0, 0.0], "nova": [-400.0, 0.0, 300.0, 180.0, 0.0, 90.0]}
OFFSET = {"m1": [30.0, -12.0, 85.0], "nova": [30.0, -12.0, -85.0]}  # the Nova 2's tool points down: its own z points to the belt
SHIFT = {"m1": [1147.4, 106.1, 2285.0], "nova": [547.4, 46.1, 2385.0]}  # with ROTATION: the true calibration of each robot here
POINTS = {"m1": [(215.0, 203.0), (150.0, 250.0), (100.0, 260.0), (240.0, 160.0), (180.0, 200.0), (120.0, 300.0), (250.0, 250.0)],
          "nova": [(-450.0, 100.0), (-400.0, 200.0), (-500.0, 180.0), (-350.0, 150.0), (-420.0, 60.0), (-480.0, 250.0), (-380.0, 110.0)]}
M1_JOINTS = [-20.0, 88.0, 205.0, 0.0]
SETTINGS = {
    "v2__m1_travel_z_mm": 200.0, "v2__m1_park_x_mm": 215.0, "v2__m1_park_y_mm": 100.0, "v2__m1_tool_r_deg": -30.0,
    "v2__nova_travel_z_mm": 300.0, "v2__nova_park_x_mm": -400.0, "v2__nova_park_y_mm": 0.0, "v2__nova_tool_rxryrz_deg": "180, 0, 90",
    "v2__nova_vacuum_tool_do": 1, "v2__nova_release_tool_do": 2, "nova__workspace_limits_mm": "-700, -100, -500, 500, 0, 500",
    "nova__speed_cap_percent": 100,
}


def mark_place(key, pose):
    """Where the mark is, in the robot's mm, when the robot reports this pose (the mark turns with the tool)."""
    turn = mark_fit.turns(key, pose, JOINTS if key == "nova" else M1_JOINTS)["tool"]
    return [pose[row] + sum(turn[row][k] * OFFSET[key][k] for k in range(3)) for row in range(3)]


def pixel(key, robot_point):
    """(u, v, depth) at which the stand-in camera sees a point given in the robot's mm."""
    moved = [robot_point[row] - SHIFT[key][row] for row in range(3)]
    camera = [sum(ROTATION[row][column] * moved[row] for row in range(3)) for column in range(3)]
    return camera[0] / camera[2] * FX + CX, camera[1] / camera[2] * FY + CY, camera[2]


def finder(backend, key, hidden=(), wait_at=None):
    """The detector's stand-in: the mark is where the robot's own pose puts it. hidden: readings (1, 2, ...) that find
    nothing. wait_at: {reading: (reached, go)}, two events: it says that it got there and waits to be let on."""
    calls = []

    def find(frame, mark_id, cv2):
        assert mark_id == MARK_IDS[key]
        if len(calls) + 1 in (wait_at or {}):
            reached, go = wait_at[len(calls) + 1]
            reached.set()
            assert go.wait(10.0)
        u, v, depth_mm = pixel(key, mark_place(key, backend.net(key).pose))
        calls.append((round(u, 1), round(v, 1)))
        if len(calls) in hidden or not (4 <= u < WIDTH_PX - 4 and 4 <= v < HEIGHT_PX - 4):
            raise NoMark(f"mark {mark_id} is not in the camera picture")
        return {"u": u, "v": v, "side_px": MARK_SIDE_MM * FX / depth_mm, "corners": []}

    find.calls = calls
    return find


class DriveCamera(DepthCamera):
    """The depth camera's stand-in as the run service asks it too: started, a flat scene FAR_MM away, and it names nothing."""

    def __init__(self, config):
        super().__init__(config, depth=np.full((HEIGHT_PX, WIDTH_PX), FAR_MM, dtype=np.uint16))
        self.session.latest = None
        self.choton.vision_lib.cv2.aruco = SimpleNamespace(ArucoDetector=object)  # the gate asks whether printed codes can be read
        self.state.update(model_loaded=True, classes=["card", "candy", "box", "lid"], width_px=WIDTH_PX, height_px=HEIGHT_PX)

    def ensure_started(self, *args):
        return dict(self.state)

    def status(self):
        return dict(self.state)


def follow(net):
    """The M1 Pro's stand-in stands where its last straight move sent it (the Nova 2's does that by itself)."""
    def moved(command):
        if command.startswith("MovL(") and not command.startswith("MovL(pose"):
            net.pose = [*(float(number) for number in command[5:-1].split(",")), 0.0, 0.0]

    net.on_command = moved


def cell(folder, key, known=True, points=None, hidden=(), wait_at=None, **changes):
    """A backend with the V2 run service, the robot `key` chosen on the Calibration tab, and a calibration in use
    that names `points` as the places its tool stood at (and, with known, where the mark sits on the tool)."""
    file = folder / f"calib3d_{key}_in_use.json"
    content = {"robot": key, "R": ROTATION, "t": SHIFT[key], "mean_error_mm": 1.0, "max_error_mm": 2.0,
               "robot_points_mm": [[x_mm, y_mm, 90.0] for x_mm, y_mm in (POINTS[key] if points is None else points)]}
    if known:
        content["tool_mark"] = {"id": MARK_IDS[key], "side_mm": MARK_SIDE_MM, "mark_on": "tool", "offset_mm": OFFSET[key]}
    file.write_text(json.dumps(content), encoding="utf-8")
    config = ready_config(**{**SETTINGS, f"v2__calib3d_{key}_file": str(file), **changes})
    backend = Backend(folder, config=config)
    backend.vision = DriveCamera(config)
    backend.m1_net.pose, backend.nova_net.pose = list(PARK["m1"]), list(PARK["nova"])
    follow(backend.m1_net)
    backend.link.read_feedback()  # the gate reads the M1 Pro's last packet
    backend.poller.checks["nova_feedback"].last = (0.0, {"robot_mode": 5, "pose_mm_deg": list(PARK["nova"]), "joints_deg": list(JOINTS)})
    backend.run = V2RunService(config, backend.link, backend.poller, out_dir=folder, vision_service=backend.vision)
    assert backend.calibration.choose(key)["ok"]
    backend.calibration.find_mark = finder(backend, key, hidden, wait_at)
    return backend


def wait_for_end(backend, limit_s=20.0):
    deadline_s = time.monotonic() + limit_s
    while not backend.run.status().get("finished") and time.monotonic() < deadline_s:
        time.sleep(0.01)
    return backend.run.status()
