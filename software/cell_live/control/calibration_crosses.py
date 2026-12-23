"""The work of one calibration: the frozen picture, the tape crosses clicked in it, the robot's position at each
cross, and the fit from the crosses that have one. Standard library only (the fit itself is adapters/rigid_fit.py).

For each cross the camera point is the clicked pixel with its depth, deprojected (adapters/calib3d.camera_point),
and the robot point is the x, y, z the robot reported while its tool tip touched that cross. A method here returns
the sentence that says what happened, or raises Refused with the sentence that says why not. No robot, no camera.
"""

from __future__ import annotations

import math
from typing import Any

from ..adapters import calib3d, mark_fit, rigid_fit
from .calibration_picture import FrozenPicture, freeze

MAX_CROSSES = 12  # the guide asks for 6 to 8
SAME_CROSS_PX = 6  # SETTING: a second click this near a cross is the same cross (a double click)
SAME_PLACE_MM = 5.0  # SETTING: a robot position this near another cross's is the arm that was not moved on


class Refused(RuntimeError):
    """Not done. The text is the sentence for the page."""


class CrossWork:
    def __init__(self) -> None:
        self.picture: FrozenPicture | None = None
        self.picture_number = 0  # counts the freezes: the page asks for the JPEG again when it changes
        self.crosses: list[dict[str, Any]] = []  # u, v (picture px), depth_mm, camera_mm, robot_mm (None until recorded)
        self.fit: dict[str, Any] | None = None  # from the crosses that have a robot position, in their order
        self.fit_problem = ""
        self.saved: dict[str, Any] | None = None  # what Save and use did, until a cross changes
        self.known_mark: dict[str, Any] | None = None  # where the tool's mark sat in the calibration in use, if it had one

    def clear(self, picture: bool = False) -> None:
        self.crosses, self.fit, self.fit_problem, self.saved = [], None, "", None
        if picture:
            self.picture = None

    def changed(self) -> None:
        """A cross or a position changed: fit again."""
        pairs = [cross for cross in self.crosses if cross["robot_mm"] is not None]
        self.fit, self.fit_problem, self.saved = None, "", None
        if len(pairs) >= rigid_fit.MIN_PAIRS:
            try:
                self.fit = mark_fit.best([cross["camera_mm"] for cross in pairs], [cross["robot_mm"] for cross in pairs],
                                         [cross.get("turns") for cross in pairs], self.known_mark)
            except rigid_fit.FitError as error:
                self.fit_problem = str(error)

    def complete(self) -> bool:
        """Every cross has its robot position and they gave a fit."""
        return self.fit is not None and all(cross["robot_mm"] is not None for cross in self.crosses)

    def errors_mm(self) -> list[float | None]:
        """The fit's error at each cross, None where a cross has no robot position or there is no fit."""
        errors = iter(self.fit["errors_mm"]) if self.fit is not None else iter(())
        return [next(errors, None) if cross["robot_mm"] is not None else None for cross in self.crosses]

    # The picture and its crosses

    def freeze(self, vision: Any, max_age_s: float | None) -> str:
        """A new picture: the crosses are clicked again. The readings of the tool's mark stay: each has the camera's
        point of its own picture. NoPicture (calibration_picture.py) says why there is none."""
        self.picture = freeze(vision, max_age_s)
        self.picture_number += 1
        marks = self.drop(lambda cross: not cross.get("mark"))
        kept = f"; the {marks} reading(s) of the mark stay" if marks else ""
        return f"picture frozen at {self.picture.taken}, {self.picture.width_px} x {self.picture.height_px}: click the tape crosses in order{kept}"

    def drop(self, gone: Any) -> int:
        """Take out every row for which gone(row) holds, and fit again. How many rows are left."""
        self.crosses = [cross for cross in self.crosses if not gone(cross)]
        self.changed()
        return len(self.crosses)

    def add(self, u: Any, v: Any) -> str:
        picture = self.picture
        if picture is None:
            raise Refused("freeze a picture first")
        if not all(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) for value in (u, v)):
            raise Refused("a click needs u and v in picture pixels")
        u, v = int(round(u)), int(round(v))
        if not (0 <= u < picture.width_px and 0 <= v < picture.height_px):
            raise Refused(f"({u}, {v}) lies outside the picture")
        if sum(1 for cross in self.crosses if not cross.get("mark")) >= MAX_CROSSES:
            raise Refused(f"{MAX_CROSSES} crosses are the most this tab takes (the guide asks for 6 to 8)")
        near = next((number for number, cross in enumerate(self.crosses, 1)
                     if math.hypot(cross["u"] - u, cross["v"] - v) <= SAME_CROSS_PX), None)
        if near is not None:
            raise Refused(f"cross {near} is already at this place")
        depth_mm = picture.depth_mm_at(u, v)
        if depth_mm is None:
            raise Refused(f"no depth at ({u}, {v}): the camera measured no distance there (shiny tape, a shadow, an edge). "
                          "Click the same cross a little beside its middle, or move the cross and freeze again")
        self.crosses.append({"u": u, "v": v, "depth_mm": depth_mm, "robot_mm": None,
                             "camera_mm": calib3d.camera_point(picture.intrinsics, u, v, depth_mm)})
        self.changed()
        return f"cross {len(self.crosses)} at ({u}, {v}), {depth_mm:.0f} mm from the camera"

    def add_mark(self, picture: FrozenPicture, found: dict[str, Any], depth_mm: float, tool_mm: list[float],
                 turns: dict[str, Any], robot_name: str) -> str:
        """One reading of the mark on the tool: the camera's point of the mark with the robot's own tool position,
        complete at once. The picture it was found in is shown when none is frozen."""
        if sum(1 for cross in self.crosses if cross.get("mark")) >= MAX_CROSSES:
            raise Refused(f"{MAX_CROSSES} readings of the mark are the most this tab takes")
        u, v = round(float(found["u"]), 2), round(float(found["v"]), 2)
        for number, cross in enumerate(self.crosses, 1):
            if cross.get("mark") and math.hypot(cross["u"] - u, cross["v"] - v) <= SAME_CROSS_PX and cross["turns"] == turns:
                raise Refused(f"the mark stands where it stood for reading {number}: move or turn the tool first")
        if self.picture is None:
            self.picture, self.picture_number = picture, self.picture_number + 1
        self.crosses.append({"u": u, "v": v, "depth_mm": depth_mm, "robot_mm": [float(value) for value in tool_mm], "mark": True,
                             "turns": turns, "camera_mm": calib3d.camera_point(picture.intrinsics, u, v, depth_mm)})
        self.changed()
        return (f"reading {len(self.crosses)}: the mark at ({u:.1f}, {v:.1f}), {depth_mm:.0f} mm from the camera; the {robot_name} "
                f"reports x {tool_mm[0]:.1f}, y {tool_mm[1]:.1f}, z {tool_mm[2]:.1f} mm")

    def _index(self, number: Any) -> int | None:
        whole = isinstance(number, int) and not isinstance(number, bool)
        return number - 1 if whole and 1 <= number <= len(self.crosses) else None

    def remove(self, number: Any = None) -> str:
        """Undo last (no number) or take one cross out; the crosses after it move up."""
        index = len(self.crosses) - 1 if number is None else self._index(number)
        if index is None or index < 0:
            raise Refused("there is no such cross to take out")
        gone = self.crosses.pop(index)
        self.changed()
        return f"cross {index + 1} taken out" + (" with its robot position" if gone["robot_mm"] is not None else "")

    def reset(self) -> str:
        self.clear()
        return "all crosses taken out: click them again on the picture, or freeze a new one"

    # The robot's position at a cross

    def next_number(self) -> int | None:
        """The cross to touch next: the first without a robot position."""
        return next((number for number, cross in enumerate(self.crosses, 1) if cross["robot_mm"] is None), None)

    def index_to_record(self, number: Any = None) -> int:
        index = self._index(number) if number is not None else (self.next_number() or 0) - 1
        if index is None or index < 0:
            raise Refused("no such cross" if number is not None or not self.crosses
                          else "every cross has its position: use Record again on a row to replace one")
        return index

    def record(self, index: int, point_mm: list[float], robot_name: str) -> str:
        if self.crosses[index].get("mark"):
            raise Refused(f"{index + 1} is a reading of the mark: take it out and read the mark again")
        for other, cross in enumerate(self.crosses, 1):
            if other != index + 1 and not cross.get("mark") and cross["robot_mm"] is not None and math.dist(cross["robot_mm"], point_mm) <= SAME_PLACE_MM:
                raise Refused(f"the {robot_name} stands where it stood for cross {other}: guide the tip onto cross {index + 1} first")
        self.crosses[index]["robot_mm"] = [float(value) for value in point_mm]
        self.changed()
        return f"cross {index + 1}: the {robot_name} reports x {point_mm[0]:.1f}, y {point_mm[1]:.1f}, z {point_mm[2]:.1f} mm"
