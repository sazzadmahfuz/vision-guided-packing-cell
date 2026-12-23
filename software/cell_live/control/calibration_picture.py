"""One camera picture with its own depth, frozen for the Calibration tab. Standard library only.

The picture and the depth are the same frame: the depth is the one the camera source kept with this very colour
frame (RealSenseSource.depth_raw), copied here as bytes, so the camera can go on reading, be stopped or be started
again (a Settings save does that) while a person clicks the tape crosses. The depth at a pixel is worked out as
RealSenseSource.depth_mm_at does: the median of the valid depths in a small window. The JPEG is made with the OpenCV
that Choton's vision code already loaded, with nothing drawn on it. Nothing here opens a camera or talks to a robot.
"""

from __future__ import annotations

import statistics
import struct
import time
from dataclasses import dataclass
from typing import Any

from ..adapters.realsense_source import DEPTH_WINDOW_PX

NOT_STARTED = "the camera is not started: open Vision and press Start camera, then press Freeze picture again"
NO_DEPTH_CAMERA = "this camera gives no depth picture (camera.kind is usb): the 3D calibration needs the RealSense D435"


class NoPicture(RuntimeError):
    """No picture was frozen. The text is the sentence for the page."""


@dataclass(frozen=True)
class FrozenPicture:
    jpeg: bytes
    width_px: int
    height_px: int
    depth: bytes  # uint16 little-endian, row by row, 0 = no value: the depth taken with this very picture
    depth_unit_m: float
    intrinsics: dict[str, Any]  # of the colour camera, as RealSenseSource.color_intrinsics gives them
    taken: str  # wall-clock time, for the page

    def depth_mm_at(self, u: float, v: float, window_px: int = DEPTH_WINDOW_PX) -> float | None:
        """Distance from the camera at a picture pixel in mm, or None when the depth has no value there."""
        half, row, column = window_px // 2, int(round(v)), int(round(u))
        if not (0 <= row < self.height_px and 0 <= column < self.width_px):
            return None
        first, last = max(0, column - half), min(self.width_px, column + half + 1)
        valid: list[int] = []
        for line in range(max(0, row - half), min(self.height_px, row + half + 1)):
            values = struct.unpack_from(f"<{last - first}H", self.depth, (line * self.width_px + first) * 2)
            valid += [value for value in values if value > 0]
        if not valid:
            return None
        return float(statistics.median(valid)) * self.depth_unit_m * 1000.0


def freeze(vision: Any, max_age_s: float | None = None) -> FrozenPicture:
    """The newest camera picture and its depth. vision: the backend's vision service. NoPicture says why not.
    max_age_s: a picture older than this is not used (the camera stopped delivering)."""
    return freeze_with_frame(vision, max_age_s)[0]


def freeze_with_frame(vision: Any, max_age_s: float | None = None) -> tuple[FrozenPicture, Any]:
    """freeze(), and the camera's own frame of that picture (for a detector that needs the pixels)."""
    session = getattr(vision, "session", None)
    source = session.source() if session is not None and callable(getattr(session, "source", None)) else None
    if source is None:
        raise NoPicture(NOT_STARTED)
    if not callable(getattr(source, "depth_raw", None)) or not callable(getattr(source, "color_intrinsics", None)):
        raise NoPicture(NO_DEPTH_CAMERA)
    status = session.status()
    age_s = status.get("frame_age_s")
    if not status.get("running"):
        raise NoPicture(f"the camera stopped ({status.get('camera_error') or 'no reason given'}): start it on the Vision screen")
    _number, frame = session.peek()
    if frame is None or age_s is None:
        raise NoPicture("the camera has no picture yet: wait a moment and press Freeze picture again")
    if max_age_s is not None and age_s > max_age_s:
        raise NoPicture(f"the newest camera picture is {age_s:.1f} s old: the camera does not deliver pictures")
    raw = source.depth_raw(frame)  # of this very frame, never of a newer one
    if raw is None:
        raise NoPicture("no depth was kept with this picture: press Freeze picture again")
    height_px, width_px = (int(value) for value in frame.shape[:2])
    if (raw["width_px"], raw["height_px"]) != (width_px, height_px) or len(raw["data"]) != width_px * height_px * 2:
        raise NoPicture(f"the depth picture ({raw['width_px']} x {raw['height_px']}) does not have the size of the camera "
                        f"picture ({width_px} x {height_px}): a pixel cannot be given its depth")
    try:
        encoded_ok, encoded = vision.choton.vision_lib.cv2.imencode(".jpg", frame)
        if not encoded_ok:
            raise ValueError("the picture could not be encoded")
        jpeg = encoded.tobytes()
    except Exception as error:  # OpenCV has its own error class; every failure must give a sentence
        raise NoPicture(f"the camera picture could not be made into a JPEG: {error}") from error
    return FrozenPicture(jpeg, width_px, height_px, bytes(raw["data"]), float(raw["depth_unit_m"]),
                         dict(source.color_intrinsics()), time.strftime("%H:%M:%S")), frame
