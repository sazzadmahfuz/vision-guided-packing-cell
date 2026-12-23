"""
realsense_lib.py - Intel RealSense D435: a colour picture AND a distance for every pixel.

Why (teacher, 19 Nov): wider field of view than the USB camera, and depth. With depth we
know how HIGH every object is, so the robot no longer needs a taught height per object
type, and the box/lid top (higher than the belt) is no longer a few mm off.

    src = RealSenseSource()          # like vision_lib.FrameSource
    frame = src.read()               # colour picture (BGR), 1280 x 720
    src.depth_mm(u, v)               # distance camera -> surface at pixel (u, v), mm
    src.point_mm(u, v)               # 3D point in CAMERA coordinates (x right, y down, z forward), mm

Camera -> robot: fit_rigid() finds the rotation R and shift t so that
robot_point = R @ camera_point + t  (from >= 4 marks seen by the camera AND touched by the robot).

Needs:  pip install pyrealsense2   (Windows wheels for Python 3.10-3.14)
"""

import json
import os

import numpy as np

try:
    import pyrealsense2 as rs
except ImportError:          # the maths below still works without the camera library
    rs = None


# ---------------------------------------------------------------------------
# Camera
# ---------------------------------------------------------------------------
def from_settings(settings, **kw):
    """Open the D435 with the sizes of the "realsense" camera block in settings.json
    (works even while "camera" is still "usb")."""
    cam = (settings.get("cameras") or {}).get("realsense") or {}
    return RealSenseSource(cam.get("frame_width", 1280), cam.get("frame_height", 720),
                           fps=cam.get("fps", 30), depth_width=cam.get("depth_width"),
                           depth_height=cam.get("depth_height"), **kw)


# Depth sizes the D435 has (Intel datasheet). The colour can be bigger (1920 x 1080) -
# then depth is taken at 1280 x 720 and stretched onto the colour picture by rs.align.
DEPTH_SIZES = [(1280, 720), (848, 480), (640, 480), (640, 360), (480, 270), (424, 240)]


def depth_size_for(width, height):
    """Same size as the colour picture if the D435 has it, otherwise its biggest (1280 x 720)."""
    return (width, height) if (width, height) in DEPTH_SIZES else DEPTH_SIZES[0]


class RealSenseSource:
    def __init__(self, width=1280, height=720, fps=30, warmup=30, depth_width=None, depth_height=None):
        if rs is None:
            raise RuntimeError("pyrealsense2 is not installed:  pip install pyrealsense2")
        ctx = rs.context()
        if len(ctx.query_devices()) == 0:
            raise RuntimeError("No RealSense camera found - is the USB cable in a USB 3 port?")
        dw, dh = (depth_width, depth_height) if depth_width else depth_size_for(width, height)
        self.size, self.depth_size = (width, height), (dw, dh)
        self.pipeline = rs.pipeline()
        cfg = rs.config()
        cfg.enable_stream(rs.stream.color, width, height, rs.format.bgr8, fps)
        cfg.enable_stream(rs.stream.depth, dw, dh, rs.format.z16, fps)
        try:
            profile = self.pipeline.start(cfg)
        except RuntimeError as e:
            raise RuntimeError(f"D435 did not start (colour {width}x{height}, depth {dw}x{dh}, {fps} fps): {e}. "
                               "Use a USB 3 port (blue) and the short cable.") from e
        dev = profile.get_device()
        self.name = dev.get_info(rs.camera_info.name)
        self.depth_scale_mm = dev.first_depth_sensor().get_depth_scale() * 1000.0   # 1 unit -> mm
        self.align = rs.align(rs.stream.color)        # depth pixel (u, v) = colour pixel (u, v)
        # filters work on the depth picture BEFORE it is aligned (Intel's advice)
        self.filters = [rs.spatial_filter(),           # smooths depth, keeps edges
                        rs.temporal_filter(),          # averages over frames (objects lie still)
                        rs.hole_filling_filter()]      # fills small holes
        cs = profile.get_stream(rs.stream.color).as_video_stream_profile()
        self.intr = cs.get_intrinsics()                # fx, fy, ppx, ppy of the colour camera
        self.depth = None
        for _ in range(warmup):                        # auto exposure settles
            self.read()

    def read(self):
        frames = self.pipeline.wait_for_frames()
        for f in self.filters:
            frames = f.process(frames).as_frameset()
        frames = self.align.process(frames)
        d = frames.get_depth_frame()
        self.depth = np.asanyarray(d.get_data()).astype(np.float32) * self.depth_scale_mm
        return np.asanyarray(frames.get_color_frame().get_data()).copy()

    def intrinsics(self):
        i = self.intr
        return {"width": i.width, "height": i.height, "fx": i.fx, "fy": i.fy, "cx": i.ppx, "cy": i.ppy}

    def depth_mm(self, u, v, r=4):
        return depth_at(self.depth, u, v, r)

    def point_mm(self, u, v, r=4):
        z = self.depth_mm(u, v, r)
        return None if z is None else deproject(self.intrinsics(), u, v, z)

    def release(self):
        try:
            self.pipeline.stop()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Maths (also usable without a camera: saved depth pictures, tests)
# ---------------------------------------------------------------------------
def depth_at(depth, u, v, r=4):
    """Median distance (mm) in a small square around (u, v); 0 = no depth -> ignored."""
    if depth is None:
        return None
    h, w = depth.shape
    u, v = int(round(u)), int(round(v))
    win = depth[max(0, v - r):min(h, v + r + 1), max(0, u - r):min(w, u + r + 1)]
    win = win[win > 0]
    return float(np.median(win)) if win.size else None


def deproject(intr, u, v, z):
    """Pinhole camera model: pixel (u, v) at distance z (mm) -> camera point (x, y, z) mm.
    (Same as rs2_deproject_pixel_to_point for the D435 colour camera, which has no distortion.)"""
    return np.array([(u - intr["cx"]) / intr["fx"] * z, (v - intr["cy"]) / intr["fy"] * z, z])


def project(intr, p):
    """Camera point (x, y, z) mm -> pixel (u, v)."""
    return np.array([p[0] / p[2] * intr["fx"] + intr["cx"], p[1] / p[2] * intr["fy"] + intr["cy"]])


def fov_deg(intr):
    """Horizontal and vertical field of view from the intrinsics."""
    return (float(np.degrees(2 * np.arctan(intr["width"] / (2 * intr["fx"])))),
            float(np.degrees(2 * np.arctan(intr["height"] / (2 * intr["fy"])))))


def fit_rigid(cam_pts, robot_pts):
    """Kabsch method: rotation R (3x3) and shift t so that robot = R @ cam + t.
    Needs >= 3 points not on one line (use >= 4, at two heights if possible).
    Returns R, t, errors (mm per point)."""
    A, B = np.asarray(cam_pts, float), np.asarray(robot_pts, float)
    if len(A) < 3 or A.shape != B.shape:
        raise ValueError("need >= 3 matching points")
    ca, cb = A.mean(0), B.mean(0)
    U, _, Vt = np.linalg.svd((A - ca).T @ (B - cb))
    d = np.sign(np.linalg.det(Vt.T @ U.T))                 # no mirror image
    R = Vt.T @ np.diag([1, 1, d]) @ U.T
    t = cb - R @ ca
    err = np.linalg.norm((A @ R.T + t) - B, axis=1)
    return R, t, err


def cam_to_robot(calib, p_cam):
    return np.asarray(calib["R"]) @ np.asarray(p_cam, float) + np.asarray(calib["t"])


def save_calib(path, R, t, err, intr, cam_pts, robot_pts, pixels, robot=None):
    import time
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"robot": robot, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "R": np.asarray(R).tolist(), "t": np.asarray(t).tolist(),
                   "mean_error_mm": float(np.mean(err)), "max_error_mm": float(np.max(err)),
                   "intrinsics": intr, "camera_points_mm": np.asarray(cam_pts).tolist(),
                   "robot_points_mm": np.asarray(robot_pts).tolist(), "pixels": pixels}, f, indent=2)


def load_calib(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)
