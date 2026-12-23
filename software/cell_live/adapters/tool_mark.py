"""The printed mark a robot carries on its tool, found in a camera picture. OpenCV is imported only when asked for.

Each robot has one square code of OpenCV's ArUco set DICT_4X4_50 (tools/print_marks.py prints them, MARK_SIDE_MM
wide). The camera finds the code's four corners to a fraction of a pixel; the mark's place is where its diagonals
cross. A person clicks nothing and no cup has to touch anything: the mark's place in the picture and the robot's own
reading of its tool make one pair for the 3D calibration (adapters/mark_fit.py). Nothing here talks to a robot.
"""

from __future__ import annotations

import math
from typing import Any

# The code of each robot: number in DICT_4X4_50 and its cells, row by row, 1 = white (with the black edge cells).
MARK_IDS = {"m1": 11, "nova": 22}
MARK_CELLS = {11: ("000000", "000010", "000010", "010100", "001110", "000000"),
              22: ("000000", "011000", "011000", "011010", "001010", "000000")}
MARK_SIDE_MM = 40.0  # SETTING: the printed code's side, black edge to black edge (the sheet has a line to check the print)
SIZE_TOLERANCE = 0.2  # SETTING: a code that measures more than this share off MARK_SIDE_MM is not the tool's mark
MIN_SIDE_PX = 14.0  # SETTING: a smaller code is not read (its cells would be about 2 px)


NO_DETECTOR = "this OpenCV cannot read printed codes (cv2.aruco is missing): python -m pip install opencv-contrib-python"


class NoMark(RuntimeError):
    """The mark was not found. The text is the sentence for the page."""


def load_cv2() -> Any:
    import cv2

    return cv2


def detector_problem(cv2: Any = None) -> str:
    """'' when this PC's OpenCV can read the printed codes; else the sentence why not."""
    try:
        aruco = getattr(cv2 or load_cv2(), "aruco", None)
    except ImportError as error:
        return f"OpenCV is not installed on this PC ({error}): the printed codes cannot be read"
    return "" if aruco is not None and hasattr(aruco, "ArucoDetector") else NO_DETECTOR


def _crossing(corners: list[list[float]]) -> tuple[float, float]:
    """Where the diagonals of the four corners cross: the middle of a square also when it is seen at a slant."""
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = corners
    bottom = (x1 - x3) * (y2 - y4) - (y1 - y3) * (x2 - x4)
    if abs(bottom) < 1e-9:
        return (x1 + x2 + x3 + x4) / 4.0, (y1 + y2 + y3 + y4) / 4.0
    along = ((x1 - x2) * (y2 - y4) - (y1 - y2) * (x2 - x4)) / bottom
    return x1 + along * (x3 - x1), y1 + along * (y3 - y1)


def find(frame: Any, mark_id: int, cv2: Any = None) -> dict[str, Any]:
    """{"u", "v": the mark's middle in picture px, "side_px": its mean side, "corners": four [u, v]}.
    NoMark when the code with this number is not in the picture exactly once."""
    cv2 = cv2 or load_cv2()
    aruco = getattr(cv2, "aruco", None)
    if aruco is None or not hasattr(aruco, "ArucoDetector"):
        raise NoMark(NO_DETECTOR)
    grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if getattr(frame, "ndim", 2) == 3 else frame
    parameters = aruco.DetectorParameters()
    parameters.cornerRefinementMethod = aruco.CORNER_REFINE_SUBPIX
    found, numbers, _rejected = aruco.ArucoDetector(aruco.getPredefinedDictionary(aruco.DICT_4X4_50), parameters).detectMarkers(grey)
    numbers = [] if numbers is None else [int(number) for number in numbers.flatten()]
    mine = [[[float(u), float(v)] for u, v in shape.reshape(4, 2)] for shape, number in zip(found, numbers) if number == mark_id]
    if not mine:
        others = sorted({number for number in numbers if number in MARK_IDS.values()})  # only the two printed ones count
        raise NoMark(f"mark {mark_id} is not in the camera picture" + (f" (it shows code {others[0]}, another robot's)" if others else "")
                     + ": it must lie flat, face the camera and not be covered or in a glare")
    if len(mine) > 1:
        raise NoMark(f"mark {mark_id} is in the camera picture {len(mine)} times: only the one on the tool may be in view")
    corners = mine[0]
    side_px = sum(math.dist(corners[k], corners[(k + 1) % 4]) for k in range(4)) / 4.0
    if side_px < MIN_SIDE_PX:
        raise NoMark(f"mark {mark_id} is only {side_px:.0f} px wide in the picture: too small to read its middle")
    u, v = _crossing(corners)
    return {"u": u, "v": v, "side_px": side_px, "corners": corners}


def size_problem(side_px: float, depth_mm: float, fx_px: float) -> str:
    """'' when a code this wide in the picture, at this distance, is the printed one; else the sentence why not."""
    side_mm = side_px * depth_mm / fx_px
    if abs(side_mm - MARK_SIDE_MM) <= SIZE_TOLERANCE * MARK_SIDE_MM:
        return ""
    return (f"the code found measures {side_mm:.0f} mm, the tool's mark is printed {MARK_SIDE_MM:.0f} mm wide: it is not the "
            "tool's mark, or the sheet was not printed at 100 %")
