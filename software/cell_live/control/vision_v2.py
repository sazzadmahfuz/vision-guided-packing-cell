"""What the Vision screen says on the V2 cell.

The positions in robot mm, the reach marks, the pick area, the stop line and the box and lid rules of the vision
service belong to the V1 cell: one robot, and the 2D calibration of the USB camera that is gone. On the V2 cell
they would be wrong numbers that look right, so the reply keeps only what the camera and the model themselves
give (the picture, what is seen, with which score) and adds, for each robot whose 3D calibration is usable, where
the top of each object is in that robot's mm (adapters/calib3d.py: Choton's files and his maths).

A calibration the check calls FAIL (checks/calibration3d.py: no file, not a calibration, mean error above the
limit of his guide) gives no position: a number from it would look as good as any other.
"""

from __future__ import annotations

from typing import Any

from ..adapters import box_middle, box_opening, box_outline, box_wall, calib3d, flat_face
from ..checks.v2_build import calibration3d_checks
from ..status import FAIL
from ..v2_cell import pick_zones
from .v2_steps import in_zone

V2_NOTE = ("V2 cell: this screen shows what the model sees. Positions in robot mm, reach, the pick area and the belt "
           "and box rules belong to the V1 cell and are left out; positions for each robot need the 3D calibrations")
V2_POSITIONS_NOTE = ("V2 cell: what the model sees, with the top of each object in each robot's own mm from its 3D calibration. "
                     "Reach, the pick area and the belt and box rules of the V1 cell are left out")
KEPT = ("state", "reason", "source", "counts", "camera", "detections_age_s")
ROW_KEPT = ("type", "conf", "color", "edge", "top_edge", "bottom_edge")
ROBOTS = {"m1": "m1pro", "nova": "nova2"}  # the robot in the calibration's file name -> its id in this software


def v2_summary(summary: dict[str, Any]) -> dict[str, Any]:
    """The vision summary without the V1 values. Never claims a set is ready or a belt would stop."""
    reply = {key: summary[key] for key in KEPT if key in summary}
    reply["detections"] = [{**{key: row.get(key) for key in ROW_KEPT}, "v2": True} for row in summary.get("detections", [])]
    reply.update(usable={}, ready=False, v2=V2_NOTE, depth_quality=None)
    return reply


def calibrations(config: Any) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """(usable calibrations by robot id, what the page says about each robot's calibration)."""
    usable, said = {}, {}
    for check in calibration3d_checks(config):
        robot = ROBOTS[check.robot_key]
        result = check.run()  # reads the file: no camera, no robot
        said[robot] = {"state": result.state, "words": result.detail, "mean_error_mm": result.data.get("mean_error_mm")}
        found = calib3d.load(check.path) if result.state != FAIL else None
        if found is not None:
            usable[robot] = found
    return usable, said


def robot_points(session: Any, config: Any, frame: Any, objects: list[dict[str, Any]], robot: str = "m1pro") -> tuple[list[Any], str]:
    """(for each object the top's x, y, z in that robot's mm, or None without depth; '' or why there is none at all)."""
    nothing = [None] * len(objects)
    usable, _said = calibrations(config)
    source = session.source() if session is not None and callable(getattr(session, "source", None)) else None
    if robot not in usable:
        return nothing, "that robot's 3D calibration is missing or above the limit"
    if not callable(getattr(source, "depth_for", None)):
        return nothing, "the camera gives no depth picture"
    depth, intrinsics = source.depth_for(frame), source.color_intrinsics()
    if depth is None:
        return nothing, "no depth picture for this frame"
    differs = calib3d.other_camera(usable[robot], intrinsics)
    if differs:
        return nothing, differs
    unit_mm = float(getattr(source, "depth_unit_m", 0.001)) * 1000.0
    found = calib3d.positions(source.np, depth, unit_mm, intrinsics, objects, {robot: usable[robot]})
    points, (v_min, v_max) = [(one.get("xyz") or {}).get(robot) for one in found], long_band(config)
    if v_min is not None and v_max is not None:  # a box or a lid: its middle by its sides, not by its frame (adapters/box_middle.py)
        points = box_middle.places(source.np, depth, unit_mm, intrinsics, usable[robot], objects, points, int(v_min), int(v_max))
        cv2 = getattr(source, "cv2", None) or getattr(getattr(getattr(session, "choton", None), "vision_lib", None), "cv2", None)
        if cv2 is not None:  # an open box whose opening shows in the colour picture keeps it on its label (adapters/box_opening.py)
            box_opening.mark(source.np, cv2, frame, depth, unit_mm, intrinsics, usable[robot], objects, int(v_min))
            flat_face.mark(source.np, cv2, frame, objects)  # a card's and a lid's own face (adapters/flat_face.py)
        box_wall.mark(source.np, depth, unit_mm, intrinsics, usable[robot], objects, int(v_min))  # the box's wall before each lid (adapters/box_wall.py)
    return points, ""


def camera_place(config: Any, robot: str) -> list[float] | None:
    """The camera's own place in that robot's mm (the calibration's shift): every line of sight starts there
    (control/v2_level.py). None without a usable calibration."""
    found = calibrations(config)[0].get(robot)
    return None if found is None else [float(value) for value in found["t"]]


def long_band(config: Any) -> tuple[Any, Any]:
    """The picture rows the long conveyor's belt fills (v2.long_band_v_min_px, v_max_px); None for one that is not set."""
    raw = (getattr(config, "raw", None) or {}).get("v2") or {}
    return tuple((raw.get(key) or {}).get("value") for key in ("long_band_v_min_px", "long_band_v_max_px"))


def picture_direction(vision: Any) -> Any:
    """(frame, found) -> where the item's long side points in the picture (deg from the picture's x axis, y down, -90 to
    90), measured by Choton's yolo_lib.object_angle; None when it finds none or his library is not loaded. The outline
    is measured once per detection and kept in found["outline"]: (that direction, (u, v) of the outline's middle, its
    four corners)."""
    def direction(frame: Any, found: dict[str, Any]) -> float | None:
        if "outline" not in found:
            found["outline"] = None
            for holder in (vision, getattr(vision, "session", None)):
                measure = getattr(getattr(getattr(holder, "choton", None), "yolo_lib", None), "object_angle", None)
                if measure is not None and "box" in found:
                    result = measure(frame, found["box"])
                    if result is not None:
                        corners = [(float(corner[0]), float(corner[1])) for corner in result[1]]
                        found["outline"] = (float(result[0]), (sum(u for u, _v in corners) / len(corners), sum(v for _u, v in corners) / len(corners)),
                                            corners)
                    break
        return None if found["outline"] is None else found["outline"][0]

    return direction


# What a box may measure in the picture, across the long conveyor and along it. The green box is about 185 by 140 px. The taller
# boxes are larger and their walls lean in the picture: blue 194 x 214, pink 194 x 194, red 215 x 173 (snapshot 20261210_181941)
BOX_LONG_PX, BOX_SHORT_PX = (150.0, 215.0), (105.0, 170.0)
TALL_LONG_PX, TALL_SHORT_PX = (150.0, 250.0), (105.0, 265.0)
TALL_MM = 45.0  # above the belt: the green box stands 36 mm (taught) to 40 mm (depth picture), the blue one, the next, 51 to 52 mm


def box_shaped(frame: tuple[float, float, float, float], top_mm: float | None = None, part: bool = False) -> bool:
    """A thing in the depth picture is taken as a box only when it measures what a box measures and stands as a box
    stands, its long side across the long conveyor. Anything else (two things joined, half a box, a box plus a strip of
    the lid) is left out: run 20261210_160919 took such a shape as the box, laid the card 5 mm off and turned the lid."""
    across, along = frame[3] - frame[1], frame[2] - frame[0]
    large = part or (top_mm is not None and top_mm >= TALL_MM)  # a part: the step in height has parted box and lid already
    long_px, short_px = (TALL_LONG_PX, TALL_SHORT_PX) if large else (BOX_LONG_PX, BOX_SHORT_PX)
    return long_px[0] <= across <= long_px[1] and short_px[0] <= along <= short_px[1]


NESTED_SHARE = 0.8  # a box frame that lies this much (of its own area) inside a larger box frame is the same box seen twice


def one_frame_per_box(objects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The model's detections with every box frame left out that lies mostly inside a larger box frame. Step picture
    testing/step_pictures/20261216_095157 (run 20261216_095122, blue box at the M1 Pro): box 0.69 over the whole box
    (u 2 to 209) and box 0.52 over its half with the candies (u 112 to 208). The small frame was cut out of the depth
    picture, which then gave the box's other half as the box, and card and lid went 103 mm beside its middle."""
    def area(frame: Any) -> float:
        return max(0.0, frame[2] - frame[0]) * max(0.0, frame[3] - frame[1])

    def inside(small: Any, large: Any) -> bool:
        across = max(0.0, min(small[2], large[2]) - max(small[0], large[0])) * max(0.0, min(small[3], large[3]) - max(small[1], large[1]))
        return area(small) > 0 and area(large) > area(small) and across >= NESTED_SHARE * area(small)

    frames = [one["box"] for one in objects if one.get("type") == "box" and one.get("box") is not None]
    return [one for one in objects if not (one.get("type") == "box" and one.get("box") is not None
                                           and any(inside(one["box"], other) for other in frames if other is not one["box"]))]


def depth_things(vision: Any, config: Any) -> Any:
    """(frame, objects) -> boxes the camera did not name: what stands on the long conveyor in the depth picture
    (adapters/box_outline.py), with the frames of the lids and boxes the model did name cut out first, so a lid lying
    against the box is not joined to it. [] without a depth picture or without the band of the long conveyor."""
    def found(frame: Any, objects: list[dict[str, Any]]) -> list[dict[str, Any]]:
        v_min, v_max = long_band(config)
        source = vision.source() if callable(getattr(vision, "source", None)) else None
        depth = source.depth_for(frame) if callable(getattr(source, "depth_for", None)) else None
        if depth is None or v_min is None or v_max is None:
            return []
        # a box cut by the picture's border is left in: the depth picture gives the part that is seen (the M1 Pro's stop)
        named = [one["box"] for one in objects if "box" in one and (one.get("type") == "lid" or (one.get("type") == "box" and not one.get("edge")))]
        seen = box_outline.things(source.np, depth, float(getattr(source, "depth_unit_m", 0.001)) * 1000.0, int(v_min), int(v_max), skip=named)
        fits = [box_shaped(thing["box"], thing.get("top_mm"), "meets_mm" in thing) for thing in seen]
        found.left_out = [thing for thing, fit in zip(seen, fits) if not fit]  # for the pause's words when no box is found
        return [{"type": "box", "conf": 0.0, "edge": False, "from_depth": True, **thing} for thing, fit in zip(seen, fits) if fit]

    found.left_out = []
    return found


RIM_PERCENT = 1.0  # the nearest 1 % of a thing's depths are its highest part: an open box's rim is a line a few px wide round a frame of 130 to 240 px.
# Snapshot testing/depth_snapshots/20261210_155615 (green box, rim about 118 mm for the M1 Pro by touch): 1 % gave 120.4 mm, 2 % 118.5, 5 % 114.6


def highest(vision: Any, config: Any) -> Any:
    """(robot, frame, found) -> the z of the highest part of this thing in that robot's mm (an open box: its rim), from
    the depth picture and the robot's 3D calibration; None without them. The height at a box's middle (robot_points)
    is its floor when the box is large and open, so an arm's travel height is checked against this one."""
    def top(robot: str, frame: Any, found: dict[str, Any]) -> float | None:
        source = vision.source() if callable(getattr(vision, "source", None)) else None
        calibration = calibrations(config)[0].get(robot)
        depth = source.depth_for(frame) if callable(getattr(source, "depth_for", None)) else None
        if calibration is None or depth is None or "box" not in found:
            return None
        intrinsics = source.color_intrinsics()
        if calib3d.other_camera(calibration, intrinsics):
            return None
        x1, y1, x2, y2 = (max(0, int(value)) for value in found["box"])
        part = depth[y1:y2, x1:x2]
        valid = part[part > 0]
        if valid.size < 200:
            return None
        near_mm = float(source.np.percentile(valid, RIM_PERCENT)) * float(getattr(source, "depth_unit_m", 0.001)) * 1000.0
        return float(calib3d.robot_point(calibration, calib3d.camera_point(intrinsics, float(found["u"]), float(found["v"]), near_mm))[2])

    return top


def v2_reply(vision: Any, summary: dict[str, Any]) -> dict[str, Any]:
    """v2_summary plus the position of each detection for each robot with a usable calibration."""
    reply = v2_summary(summary)
    config = getattr(vision, "config", None)
    if config is None or not (config.raw.get("v2") or {}):
        return reply
    usable, reply["calibrations"] = calibrations(config)
    session = getattr(vision, "session", None)
    latest = getattr(session, "latest", None) if session is not None else None
    source = session.source() if session is not None and callable(getattr(session, "source", None)) else None
    reply["v2"] = V2_POSITIONS_NOTE if usable else V2_NOTE
    zones = reply["zones"] = pick_zones(config)
    seen = latest[1] if latest is not None else []
    if len(seen) == len(reply["detections"]):  # where each one is in the picture, and whether the run would count it
        for row, found in zip(reply["detections"], seen):
            kind, zone = found.get("type"), zones.get(found.get("type"))
            area = "" if kind not in zones else "area not set" if zone is None else "inside" if in_zone(found, kind, zone) else "outside"
            row.update(u=found.get("u"), v=found.get("v"), area=area)
    if not usable or latest is None or not callable(getattr(source, "depth_for", None)):
        reply["positions_note"] = "" if usable else "no usable 3D calibration: no position in robot mm"
        return reply
    frame, objects, _when = latest
    rows = reply["detections"]
    if len(rows) != len(objects) or any(row["type"] != found.get("type") for row, found in zip(rows, objects)):
        reply["positions_note"] = "the detections changed while the positions were worked out: next reply"
        return reply
    depth, intrinsics = source.depth_for(frame), source.color_intrinsics()
    differs = [f"{robot}: {words}" for robot, one in usable.items() if (words := calib3d.other_camera(one, intrinsics))]
    if differs:
        reply["positions_note"] = "no positions: " + "; ".join(differs)
        return reply
    unit_mm = float(getattr(source, "depth_unit_m", 0.001)) * 1000.0
    for row, where in zip(rows, calib3d.positions(source.np, depth, unit_mm, intrinsics, objects, usable)):
        row.update(where)
    reply["positions_note"] = ("top of each object in each robot's own mm; an object without depth has none"
                               if depth is not None else "no depth picture for this frame: no positions")
    return reply
