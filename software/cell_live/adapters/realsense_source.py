"""Intel RealSense D435 as the console's camera (pyrealsense2 and numpy are imported only here).

The teacher's plan of 19 Nov asks for the D435 in place of the USB camera; on 29 Nov the team had
not decided the camera. Two ways to use a D435 are open, and camera.kind picks one:

- camera.kind = "usb": the D435's colour module is also an ordinary USB (UVC) camera in Windows
  ("Intel RealSense 435 with RGB Module RGB" in Device Manager), so camera.index can point at it
  and nothing else changes. No depth.
- camera.kind = "realsense": this file. The colour picture comes through pyrealsense2 together
  with the depth picture, aligned to the colour pixels, so depth_mm_at(u, v) gives the distance
  from the camera at a colour pixel. read() and release() are the same as Choton's FrameSource,
  so the vision session uses it unchanged. The depth of each colour frame is kept with that frame,
  so depth_samples(frame, pixels) measures the very picture the detections came from.

Not run on a camera yet: there is no D435 on this laptop. The tests drive this file with a stand-in
for pyrealsense2; on 29 Nov the names used here were checked against pyrealsense2 2.59.2 (no camera
connected: "No device connected").
"""

from __future__ import annotations

import threading
import weakref
from collections import OrderedDict
from typing import Any, Callable, Iterable

INSTALL = "python -m pip install pyrealsense2"
FRAME_WAIT_MS = 2000
DEPTH_WINDOW_PX = 5  # depth at a pixel = median of the valid depths in a window this wide
# Z16 depth sizes of the D435, Intel RealSense D400 Series datasheet 337029-017, Table 4-2 (USB 3.1 Gen 1),
# pages 73-74; 1280 x 720 runs at 6, 15 or 30 frames/s, the others up to 90.
DEPTH_SIZES_PX = ((1280, 720), (848, 480), (640, 480), (640, 360), (480, 270), (424, 240))
# SETTING: live colour frames whose depth is kept (a frame's entry goes as soon as the frame is freed). The camera
# reads 30 frames/s while the session's latest frame can stay the same for a whole pick, so the depth of an older
# frame must still be there; 64 leaves room for the frames the session and the screens still hold.
KEPT_DEPTHS = 64


class RealSenseUnavailable(RuntimeError):
    """pyrealsense2 is missing, or no D435 answered."""


def load_realsense() -> Any:
    try:
        import pyrealsense2
    except ImportError as error:
        raise RealSenseUnavailable(f"Python package 'pyrealsense2' is not installed. Install it with: {INSTALL}") from error
    return pyrealsense2


def load_numpy() -> Any:
    import numpy

    return numpy


def connected_cameras(rs: Any) -> int:
    """How many RealSense cameras this PC sees now (about 0.1 s). Asked before every start, because without a camera
    pipeline.start() waits 15 s for one and lets no other thread of this program run meanwhile. Measured on 14 Dec
    2026 with pyrealsense2 2.59.2 and no camera: 15.08 s. In that time the console's server and event stream stood
    still (the page said "connection lost") and the desktop window did not answer Windows ("not responding")."""
    try:
        return len(list(rs.context().query_devices()))
    except RuntimeError as error:
        raise RealSenseUnavailable(f"the RealSense cameras of this PC could not be listed: {error}") from error


def depth_size_px(color_width_px: int, color_height_px: int) -> tuple[int, int]:
    """The depth size asked with this colour size: the same size when the D435 has it, else the largest depth
    size with the same aspect ratio (the depth is aligned to the colour pixels afterwards, so it can be smaller)."""
    if (color_width_px, color_height_px) in DEPTH_SIZES_PX:
        return color_width_px, color_height_px
    same_shape = [size for size in DEPTH_SIZES_PX if size[0] * color_height_px == size[1] * color_width_px]
    if not same_shape:
        sizes = ", ".join(f"{w} x {h}" for w, h in DEPTH_SIZES_PX)
        raise RealSenseUnavailable(f"the D435 has no depth size with the shape of {color_width_px} x {color_height_px} "
                                   f"(depth sizes: {sizes})")
    return max(same_shape)


class RealSenseSource:
    def __init__(self, width_px: int, height_px: int, fps: int, loader: Callable[[], Any] = load_realsense,
                 numpy_loader: Callable[[], Any] = load_numpy) -> None:
        self.rs = loader()
        self.np = numpy_loader()
        self.width_px, self.height_px = width_px, height_px
        if connected_cameras(self.rs) == 0:  # asked first: see connected_cameras for what the start does without one
            raise RealSenseUnavailable(f"the RealSense did not start ({width_px} x {height_px} at {fps} frames/s): no RealSense "
                                       "camera is connected to this PC. Plug the D435 into a USB 3 port with a USB 3 cable, "
                                       "then press Start camera")
        self.pipeline = self.rs.pipeline()
        config = self.rs.config()
        config.enable_stream(self.rs.stream.color, width_px, height_px, self.rs.format.bgr8, fps)
        self.depth_width_px, self.depth_height_px = depth_size_px(width_px, height_px)
        config.enable_stream(self.rs.stream.depth, self.depth_width_px, self.depth_height_px, self.rs.format.z16, fps)
        try:
            profile = self.pipeline.start(config)
        except RuntimeError as error:  # pyrealsense2 raises RuntimeError when no device or mode is available
            raise RealSenseUnavailable(f"the RealSense did not start ({width_px} x {height_px} at {fps} frames/s): {error}. "
                                       "It needs a USB 3 port and cable") from error
        self.depth_unit_m = float(profile.get_device().first_depth_sensor().get_depth_scale())
        self.align = self.rs.align(self.rs.stream.color)
        self.profile = profile
        self._intrinsics: dict[str, Any] | None = None
        self._depth: Any = None  # the depth picture that belongs to the last colour frame, in sensor units
        # id(colour frame) -> (weak reference to that frame, its depth picture). A finalizer can run on the thread
        # that holds the lock (the garbage collector runs anywhere), so the lock is re-entrant.
        self._kept: OrderedDict[int, tuple[Any, Any]] = OrderedDict()
        self._kept_lock = threading.RLock()

    def read(self) -> Any:
        """The next colour frame (BGR, like OpenCV). The depth picture taken with it is kept for depth_mm_at() and,
        for this very frame, for depth_for() and depth_samples()."""
        frames = self.align.process(self.pipeline.wait_for_frames(FRAME_WAIT_MS))
        color, depth = frames.get_color_frame(), frames.get_depth_frame()
        if not color:
            raise RuntimeError("the RealSense returned no colour frame (cable unplugged?)")
        # Copies: the camera reuses its frame memory, and the vision session keeps a frame after the next one arrives.
        depth_copy = self.np.asanyarray(depth.get_data()).copy() if depth else None
        frame = self.np.asanyarray(color.get_data()).copy()
        self._depth = depth_copy
        if depth_copy is not None:
            self._keep(frame, depth_copy)
        return frame

    def _keep(self, frame: Any, depth: Any) -> None:
        key = id(frame)
        with self._kept_lock:
            self._kept[key] = (weakref.ref(frame), depth)
            while len(self._kept) > KEPT_DEPTHS:  # the oldest goes first
                self._kept.pop(next(iter(self._kept)), None)
        weakref.finalize(frame, self._forget, key).atexit = False

    def _forget(self, key: int) -> None:
        with self._kept_lock:
            entry = self._kept.get(key)
            if entry is not None and entry[0]() is None:  # only the entry of the frame that was freed
                self._kept.pop(key, None)

    def depth_for(self, frame: Any) -> Any:
        """The depth picture taken with this very colour frame (as read() returned it), or None."""
        with self._kept_lock:
            entry = self._kept.get(id(frame))
        return entry[1] if entry is not None and entry[0]() is frame else None

    def _median_mm(self, depth: Any, u: float, v: float, window_px: int) -> float | None:
        half = window_px // 2
        row, column = int(round(v)), int(round(u))
        if not (0 <= row < depth.shape[0] and 0 <= column < depth.shape[1]):
            return None
        window = depth[max(0, row - half):row + half + 1, max(0, column - half):column + half + 1]
        valid = window[window > 0]
        if valid.size == 0:
            return None
        return float(self.np.median(valid)) * self.depth_unit_m * 1000.0

    def depth_mm_at(self, u: float, v: float, window_px: int = DEPTH_WINDOW_PX) -> float | None:
        """Distance from the camera at a colour pixel in mm: the median of the valid depths around it, or None when
        the depth picture has no value there (shiny wrapper, shadow of the dot pattern, or closer than about 28 cm)."""
        if self._depth is None:
            return None
        return self._median_mm(self._depth, u, v, window_px)

    def depth_samples(self, frame: Any, pixels: Iterable[tuple[float, float]],
                      window_px: int = DEPTH_WINDOW_PX) -> list[float | None]:
        """Distance from the camera in mm at each (u, v) colour pixel of this frame, worked out as depth_mm_at()
        does, from the depth taken with this very frame. None where there is no value, and for every pixel when
        no depth is kept for the frame."""
        depth = self.depth_for(frame)
        pixels = list(pixels)
        if depth is None:
            return [None] * len(pixels)
        return [self._median_mm(depth, float(u), float(v), window_px) for u, v in pixels]

    def depth_raw(self, frame: Any) -> dict[str, Any] | None:
        """The depth taken with this very colour frame as bytes (uint16, little-endian, row by row, 0 = no value), or
        None when no depth is kept for the frame. A kept depth never changes, so this is safe while the capture
        thread reads new frames."""
        depth = self.depth_for(frame)
        if depth is None:
            return None
        height_px, width_px = depth.shape
        return {"width_px": int(width_px), "height_px": int(height_px), "depth_unit_m": self.depth_unit_m,
                "data": depth.astype("<u2").tobytes()}

    def color_intrinsics(self) -> dict[str, Any]:
        """Pinhole model of the colour stream, read once from the started profile. The depth is aligned to the
        colour pixels, so the colour intrinsics deproject it. The keys fit depth_plane.deproject."""
        if self._intrinsics is None:
            found = self.profile.get_stream(self.rs.stream.color).as_video_stream_profile().get_intrinsics()
            self._intrinsics = {"width_px": int(found.width), "height_px": int(found.height),
                                "fx_px": float(found.fx), "fy_px": float(found.fy),
                                "ppx_px": float(found.ppx), "ppy_px": float(found.ppy),
                                "model": str(found.model), "coeffs": [float(value) for value in found.coeffs]}
        return {**self._intrinsics, "coeffs": list(self._intrinsics["coeffs"])}

    def depth_picture(self, near_mm: float, far_mm: float) -> Any:
        """The depth picture that belongs to the last colour frame as a grey picture (3 channels, like a camera
        frame): white at near_mm or nearer, black at far_mm or farther and where there is no depth value."""
        if self._depth is None:
            return None
        depth_mm = self._depth.astype(self.np.float32) * (self.depth_unit_m * 1000.0)
        grey = self.np.clip((far_mm - depth_mm) / max(1.0, far_mm - near_mm), 0.0, 1.0) * 255.0
        grey[self._depth == 0] = 0.0
        return self.np.dstack([grey.astype(self.np.uint8)] * 3)

    def release(self) -> None:
        try:
            self.pipeline.stop()
        except RuntimeError:
            pass


def list_devices(loader: Callable[[], Any] = load_realsense) -> list[dict[str, Any]]:
    """Every RealSense camera this PC sees: name, serial number, firmware and its USB link.
    A D435 on a USB 2 port or cable gives only the low picture sizes: usb3 must be True for 1280 x 720 colour with depth."""
    rs = loader()
    found = []
    for device in rs.context().query_devices():
        def info(key: Any) -> str:
            return str(device.get_info(key)) if device.supports(key) else ""

        usb = info(rs.camera_info.usb_type_descriptor)
        found.append({"name": info(rs.camera_info.name), "serial": info(rs.camera_info.serial_number),
                      "firmware": info(rs.camera_info.firmware_version), "usb": usb, "usb3": usb.startswith("3")})
    return found


def source_factory(config: Any) -> Callable[[dict[str, Any]], Any] | None:
    """What opens the camera for the vision session: None = Choton's FrameSource on camera.index (camera.kind usb),
    or a function that opens the RealSense (camera.kind realsense)."""
    camera = config.raw.get("camera", {})
    kind = (camera.get("kind") or {}).get("value") or "usb"
    if kind != "realsense":
        return None
    width_px, height_px = int(camera["width_px"]["value"]), int(camera["height_px"]["value"])
    fps = int((camera.get("realsense_fps") or {}).get("value") or 30)
    return lambda _settings: RealSenseSource(width_px, height_px, fps)
