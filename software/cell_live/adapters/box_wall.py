"""The wall of a box toward the lid that rides behind it, as the depth picture places it.

Asked for on 14 Dec 2026 (the user: "lid closing is not perfect yet"; then run 20261214_195510, a pink box, whose lid
was set down about 35 mm beside the box: testing/step_pictures/20261214_195547 and 195616).

At the M1 Pro's stop the picture's left border cuts a tall box, and its lid stands against its other side and hides
that wall's foot. The place by the sides of its frame (box_middle.py) then rests on three things that were all wrong in
that run: the frame's side toward the lid (the depth picture's frame ends where the lid's frame was cut out of it, not
at the wall, and was taken at the belt's height: 18 mm), the box's length measured at the Nova 2's stop (161 mm for a
box that measures 132 by its rim's colour edges in that picture: 14 mm on its middle), and that the two cancel.

What the camera does see there is the outer face of that wall, from its rim down to where the lid's face hides it.
Every depth value on that face is a point of the wall, wherever the frames were drawn. Its upper part is drawn too far
in (the thin rim is smeared into the floor behind it: the rim of that pink box reads 126 mm where it stands at 147) and
the part right above the lid's face too far out (mixed with the lid). The part 6 to 16 mm above the lid's own face, as
the depth picture reads both, lay at y = 136 to 138 mm in that picture, where the rim's colour edge puts the wall's
outer face at about 136.

Given for the lid, since the lid is the thing that is found whole: lid["wall_before"]. The box's middle follows from
it in control/v2_find.by_wall. numpy comes in through the caller.
"""

from __future__ import annotations

from typing import Any

LEAST_PX = 100.0  # both sides of a frame that may be a lid (control/v2_find.BIG_PX)
BEFORE_PX = 75  # looked at this far before the lid's frame, toward the picture's left border: two fingers of gap are about 45 px
INTO_PX = 12  # ...and this far into it: the frame of the camera's model lies some px beside the lid's side
ABOVE_MM = (6.0, 16.0)  # the part of the wall's face that is used, above the lid's own face
TALLER_MM = 12.0  # what stands before the lid is a wall only when its top is this much higher than the lid's face
LEAST_ROWS = 12  # picture rows with such points
LEAST_POINTS = 40


def find(np: Any, depth: Any, unit_mm: float, intrinsics: dict[str, Any], calibration: dict[str, Any], frame: Any) -> dict[str, Any] | None:
    """{'along': (x, y), the unit direction along the conveyor from the box toward this lid in the robot's mm, 'at_mm': how
    far along it the wall's outer face stands, 'points': how many depth values gave it}; None when no taller thing
    stands before this frame, or the depth picture shows too little of it."""
    height, width = depth.shape[:2]
    x1, y1, x2, y2 = (int(round(float(value))) for value in frame)
    quarter_w, quarter_h = (x2 - x1) // 4, (y2 - y1) // 4
    top, bottom, first, last = max(0, y1 + quarter_h), min(height, y2 - quarter_h), max(0, x1 - BEFORE_PX), min(width, x1 + INTO_PX)
    if bottom - top < LEAST_ROWS or last - first < 20:
        return None
    turn, shift = np.asarray(calibration["R"], np.float64), np.asarray(calibration["t"], np.float64)

    def placed(us: Any, vs: Any, mm: Any) -> Any:
        """Picture places with their depths, as the robot's points."""
        seen = np.stack(np.broadcast_arrays((us - intrinsics["ppx_px"]) / intrinsics["fx_px"] * mm, (vs - intrinsics["ppy_px"]) / intrinsics["fy_px"] * mm, mm), axis=-1)
        return seen @ turn.T + shift

    core = depth[top:bottom, max(0, x1 + quarter_w):max(0, x2 - quarter_w)].astype(np.float64) * float(unit_mm)
    core = core[core > 0]
    if core.size < LEAST_POINTS:
        return None
    face_mm, u_mid, v_mid = float(np.median(core)), (x1 + x2) / 2.0, (y1 + y2) / 2.0
    ends = placed(np.array([u_mid - 50.0, u_mid + 50.0]), v_mid, face_mm)  # the picture's u direction at one depth: along the conveyor
    span = float(np.hypot(ends[1][0] - ends[0][0], ends[1][1] - ends[0][1]))
    if span < 1.0:
        return None
    along, face_z = ((ends[1][0] - ends[0][0]) / span, (ends[1][1] - ends[0][1]) / span), float(placed(u_mid, v_mid, face_mm)[2])
    strip = depth[top:bottom, first:last].astype(np.float64) * float(unit_mm)
    valid = strip > 0
    points = placed(np.arange(first, last)[None, :], np.arange(top, bottom)[:, None], strip)
    ridge = np.where(valid, strip, np.inf).argmin(axis=1)  # in each row the place nearest the camera: the wall's top
    tall = points[np.arange(strip.shape[0]), ridge, 2] >= face_z + TALLER_MM
    after = np.arange(strip.shape[1])[None, :] > ridge[:, None]  # between that top and the lid: the wall's outer face
    use = valid & after & tall[:, None] & (points[:, :, 2] >= face_z + ABOVE_MM[0]) & (points[:, :, 2] <= face_z + ABOVE_MM[1])
    if int(use.sum()) < LEAST_POINTS or int(use.any(axis=1).sum()) < LEAST_ROWS:
        return None
    chosen = points[use]
    return {"along": (float(along[0]), float(along[1])), "at_mm": round(float(np.median(chosen[:, 0] * along[0] + chosen[:, 1] * along[1])), 1),
            "points": int(use.sum())}


def mark(np: Any, depth: Any, unit_mm: float, intrinsics: dict[str, Any], calibration: dict[str, Any], objects: list[dict[str, Any]], v_min: int) -> None:
    """Every lid-sized thing on the long conveyor that the camera's model found keeps the wall that stands before it in
    one["wall_before"] (None when there is none). No place is changed here."""
    for one in objects:
        frame = one.get("box")
        if (frame is None or one.get("as_point") or one.get("from_depth") or "wall_before" in one or one.get("type") == "candy"
                or min(frame[2] - frame[0], frame[3] - frame[1]) < LEAST_PX or (frame[1] + frame[3]) / 2.0 <= v_min):
            continue
        one["wall_before"] = find(np, depth, unit_mm, intrinsics, calibration, frame)
