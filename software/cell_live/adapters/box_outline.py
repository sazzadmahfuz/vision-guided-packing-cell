"""Things that stand on the long conveyor, found by their height in the depth picture, not by the camera's labels.

10 Dec 2026, run 20261210_155415: with both candies lying stacked along the box, the model gave the filled box no
label at all at the M1 Pro stop, and the run paused with "box not seen". The box still stands 30 mm above the belt.
The method is Choton's (notebooks/week-06/Choton/code/yolo_lib.py, box_geometry): what stands 10 mm or more above the
belt is a thing; a turned rectangle is fitted around it (cv2.minAreaRect). Here the belt's depth is taken row by row
in the band of the picture the long conveyor fills (the camera looks at it at a slant: about 20 mm of depth from
one edge of the belt to the other), and every thing in the band is returned, the leading one first.

numpy and OpenCV come in through the caller (the camera source has numpy; cv2 is imported here, lazily).
"""

from __future__ import annotations

from typing import Any

ABOVE_MM = 12.0  # lower than this is belt, tape or noise (Choton uses 10; the black belt's depth scatters by about that much)
LEAST_PX = 6000  # a thing smaller than this in the picture is not a box or a lid (a box is about 128 x 170 px)
BELOW_PX = 45  # a tall box's far wall shows below the band: the blue box's rim reached v = 679, the pink one's 665 and the red one's 696 with the band ending at 655 (snapshot 20261210_181941)


def belt_line(np: Any, band_mm: Any) -> tuple[float, float] | None:
    """The belt's depth as a straight line over the band's rows: (mm per row, mm at the band's first row), or None. Per
    row the median of the valid depths (the belt fills most of a row; a box and a lid do not), then one line through
    those medians: the camera looks at the belt at a slant, and the black belt gives depths that scatter by 10 mm and
    more (snapshot of 10 Dec 2026)."""
    rows = [row for row in range(band_mm.shape[0]) if int((band_mm[row] > 0).sum()) > band_mm.shape[1] // 4]
    if len(rows) < 20:
        return None
    medians = [float(np.median(band_mm[row][band_mm[row] > 0])) for row in rows]
    slope, level = np.polyfit(rows, medians, 1)
    return float(slope), float(level)


def belt_level(np: Any, band_mm: Any) -> Any:
    """The belt's depth for every picture row of the band, or None."""
    line = belt_line(np, band_mm)
    return None if line is None else line[0] * np.arange(band_mm.shape[0]) + line[1]


STEP_MM = 10.0  # a box stands at least this much above its own lid: 19 mm for the green box (36 and 17 mm, taught on 10 Dec 2026), 35 mm and more for the others
PART_PX = 60  # a part of a joined thing shorter than this along the conveyor is not a box and not a lid
SOLID_SHARE = 0.35  # a picture row or column that holds less of the thing than this share of its fullest one is a spur, not a side


def _solid_frame(np: Any, solid: Any) -> tuple[int, int, int, int]:
    """The frame of a filled shape without thin spurs: the rows and columns that hold a fair share of it. The frame
    round every pixel took in a strip beside the blue box and below it (20 px and 12 px, snapshot 20261210_181941)."""
    columns, rows = solid.sum(axis=0), solid.sum(axis=1)
    keep_u, keep_v = np.nonzero(columns >= SOLID_SHARE * columns.max())[0], np.nonzero(rows >= SOLID_SHARE * rows.max())[0]
    return int(keep_u[0]), int(keep_v[0]), int(keep_u[-1]) + 1, int(keep_v[-1]) + 1


def _parts(np: Any, solid: Any, high_mm: Any) -> list[tuple[int, int, float | None]]:
    """A box and its lid that touch show as one thing with a step in height where the lid begins (run 20261210_184446:
    a box the camera did not name, its lid against it, and nothing was taken as the box). Returns the column ranges
    of the parts as (first, end, the height at which this part meets the other, or None for a thing in one piece)."""
    tops = np.full(solid.shape[1], np.nan, np.float32)
    for column in range(solid.shape[1]):
        values = high_mm[:, column][(solid[:, column] > 0) & (high_mm[:, column] > ABOVE_MM)]
        if values.size >= 5:
            tops[column] = np.percentile(values, 90)
    known = tops[~np.isnan(tops)]
    if known.size < 2 * PART_PX:
        return [(0, solid.shape[1], None)]
    low, tall = float(np.percentile(known, 10)), float(np.percentile(known, 90))
    if tall - low < STEP_MM:
        return [(0, solid.shape[1], None)]
    is_tall = np.where(np.isnan(tops), False, tops > (low + tall) / 2.0)
    runs, begin = [], 0
    for column in range(1, solid.shape[1] + 1):
        if column == solid.shape[1] or is_tall[column] != is_tall[begin]:
            runs.append((begin, column, bool(is_tall[begin])))
            begin = column
    longest = {kind: max((run for run in runs if run[2] == kind), key=lambda run: run[1] - run[0], default=None) for kind in (True, False)}
    if any(run is None or run[1] - run[0] < PART_PX for run in longest.values()):
        return [(0, solid.shape[1], None)]
    box, lid = longest[True], longest[False]
    cut = (box[1] + lid[0]) // 2 if box[0] < lid[0] else (lid[1] + box[0]) // 2  # between the two runs
    first, second = (0, cut, low), (cut, solid.shape[1], low)
    return [first, second]


def _thing(np: Any, cv2: Any, solid: Any, high_mm: Any, valid: Any, x: int, y: int, meets: float | None) -> dict[str, Any] | None:
    """One thing from its filled shape (a part of the picture that begins at column x, row y)."""
    contours, _hierarchy = cv2.findContours(solid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    contour = max(contours, key=cv2.contourArea, default=None)
    if contour is None or cv2.contourArea(contour) < LEAST_PX:
        return None
    (cu, cv_), (width, height), angle = cv2.minAreaRect(contour)
    if width < height:  # the direction of the long side
        angle += 90.0
    angle = (angle + 90.0) % 180.0 - 90.0
    corners = [(float(u) + x, float(v) + y) for u, v in cv2.boxPoints(((cu, cv_), (width, height), angle if width >= height else angle - 90.0))]
    x1, y1, x2, y2 = _solid_frame(np, solid)
    inside = high_mm[y1:y2, x1:x2][valid[y1:y2, x1:x2] & (high_mm[y1:y2, x1:x2] > ABOVE_MM)]  # an open box: its walls, not its floor
    if inside.size == 0:
        return None
    thing = {"u": float(cu) + x, "v": float(cv_) + y, "box": (float(x1 + x), float(y1 + y), float(x2 + x), float(y2 + y)),
             "top_mm": float(np.percentile(inside, 98)),  # how far its top stands above the belt
             "outline": (90.0 if angle == -90.0 else float(angle), (float(cu) + x, float(cv_) + y), corners)}
    if meets is not None:
        thing["meets_mm"] = float(meets)  # it stands against another thing: below this height its side is hidden
    return thing


def things(np: Any, depth: Any, unit_mm: float, v_min: int, v_max: int, skip: list[tuple[float, float, float, float]] = ()) -> list[dict[str, Any]]:
    """What stands on the belt between the picture rows v_min and v_max (and up to BELOW_PX below), the smallest u first.
    skip: frames of things the camera has labelled already (a lid lying against the box must not be joined to it). A
    box and a lid that touch are given as two things. Each: u, v of the middle, box (its frame), top_mm (its top above
    the belt), meets_mm (only for a part of a joined thing), outline (the long side's direction in the picture, the
    middle, the four corners)."""
    import cv2

    line = belt_line(np, depth[v_min:v_max].astype(np.float32) * float(unit_mm))
    if line is None:
        return []
    band_mm = depth[v_min:v_max + BELOW_PX].astype(np.float32) * float(unit_mm)  # the belt is measured in the band; a thing may reach below it
    high_mm = (line[0] * np.arange(band_mm.shape[0]) + line[1])[:, None] - band_mm  # above the belt
    valid = band_mm > 0
    mask = (valid & (high_mm > ABOVE_MM)).astype(np.uint8)
    for x1, y1, x2, y2 in skip:
        mask[max(0, int(y1) - v_min - 3):max(0, int(y2) - v_min + 3), max(0, int(x1) - 3):max(0, int(x2) + 3)] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    contours, _hierarchy = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    found = []
    for contour in contours:
        if cv2.contourArea(contour) < LEAST_PX:
            continue
        x, y, w, h = cv2.boundingRect(contour)
        solid = np.zeros((h, w), np.uint8)
        cv2.drawContours(solid, [contour], -1, 1, cv2.FILLED, offset=(-x, -y))
        here_mm, here_valid = high_mm[y:y + h, x:x + w], valid[y:y + h, x:x + w]
        for first, end, meets in _parts(np, solid, np.where(here_valid, here_mm, 0.0)):
            thing = _thing(np, cv2, np.ascontiguousarray(solid[:, first:end]), here_mm[:, first:end], here_valid[:, first:end], x + first, y + v_min, meets)
            if thing is not None:
                found.append(thing)
    return sorted(found, key=lambda thing: thing["u"])
