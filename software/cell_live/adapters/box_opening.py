"""The opening of an open box in the colour picture: its middle and its direction, to the pixel.

Asked for on 14 Dec 2026 (the user, after three boxes of that day: the card "should be in the middle of each boxes",
the lid "should close perfectly in the middle"). The frame the camera's model draws round a box lies some px beside
its real sides (the same green box measured 106 to 115 mm long in four runs of that day), a box cut by the picture's
border is placed by one side and that length, and a box that stands turned (8 deg in pause picture 20261214_165808)
does not fill its upright frame.

The rim of an open box is one flat ring at one height, so the opening it encloses is a true rectangle in the picture,
whatever the walls below it look like. Where the inside of the box differs clearly from its rim (the green box: white
inside), that rectangle is found by colour alone: the rim's colour is read just inside the frame, everything unlike it
that the rim encloses is the opening. A box whose inside has the colour of its outside (blue, pink and red, snapshot
testing/depth_snapshots/20261210_181941) has no such part, and its place stays the one by its frame's sides
(box_middle.py). But two candies lying in such a box, or the shaded half of its floor, can look like one (the pink box
of that snapshot gave a part of 181 by 128 px), and nothing in the picture tells them apart for certain. So what is
found here counts only for a box that is known to have a contrasting inside: the caller asks by the colour read on its
lid (control/v2_find.OPENING_COLOURS).

The place is the opening's middle at the rim's height. The depth picture does not give that height well enough (the
nearest 2 % of the depths in the frame read 715 to 721 mm for the same rim in four pictures of 14 Dec, and each mm moves
the place 0.6 mm at the M1 Pro's stop), so this file gives the line of sight through the opening's middle and the
caller takes its point at the rim's height as taught by touch. The depth picture only says whether the thing is an open
box at all: what lies inside the opening must be clearly lower than the thing's top (a lid's face is not).

opencv and numpy come in through the caller (the camera session has both).
"""

from __future__ import annotations

from typing import Any

from . import calib3d

MARGIN_PX = 12  # looked at this far outside the frame, so the rim lies inside the part that is looked at
BAND_PX = 10  # the strip inside each side of the frame in which the rim's colour is read
# Lab distance (8-bit) from the rim's colour, as a median along the opening's own edge, below which it is not believed: the
# white inside of the green box lies 100 and more from its rim. When the strips read the belt instead of the rim (a loose
# frame), the part found is the whole box and its edge is the rim, which lay 3 to 44 from the belt on the pictures of 14 Dec.
UNLIKE = 60.0
# When that gives no opening, what differs from the rim in colour alone (the a and b of Lab, whatever its brightness) by this
# much counts as inside too. The limit found on the picture itself (Otsu) lands near 80 with a white inside, between the white
# and everything else, and a red candy (about 76 from the dark green rim, 30 to 45 of it in colour) then counted as rim: where it
# lay against the rim the white part alone was an L and was dropped (step pictures 20261214_193256 and 193615, two green boxes
# of two, placed by their frames, 15 and 8 mm from the middle their rim's edges give). The black belt lies under 10 from the rim
# in colour. A lower limit for all does not do: the rim's lit side lies up to 55 from its shaded side, in brightness alone.
COLOUR_UNLIKE = 22.0
EDGE_PX = 6  # how far in from its border the opening's edge is looked at
LEAST_PART, MOST_PART = 0.45, 0.8  # the opening's rectangle, of the frame's area: 0.52 to 0.72 on 26 pictures of the green box; a whole lid on the belt fills more
LEAST_SEEN = 0.2  # of the frame's area, the part of the opening that is seen unlike the rim (a candy of the rim's colour may lie in it)
LEAST_FILL = 0.88  # of its own upright rectangle: a rectangle, not a patch of light
OFF_PX = 25.0  # its middle lies no further than this from the frame's
TOP_PERCENT = 2.0  # the nearest 2 % of the depths in the frame are the rim (box_middle.TOP_PERCENT)
INSIDE_PX = 8  # what lies this far inside the opening's sides is looked at for the height of the inside
LEAST_DEPTHS = 200  # depth values in the frame and inside the opening
HOLE_MM = 8.0  # the inside lies at least this much lower than the rim (the green box: its floor 35 mm, two candies about 10)


def find(np: Any, cv2: Any, picture: Any, frame: Any) -> dict[str, Any] | None:
    """{'centre': (u, v), 'long_deg': direction of its long side in the picture (deg from the x axis, y down, in
    (-90, 90]), 'size_px': (long, short), 'corners': four (u, v)}; None when no such opening is found whole."""
    height, width = picture.shape[:2]
    x1, y1, x2, y2 = (int(round(float(value))) for value in frame)
    left, top = max(0, x1 - MARGIN_PX), max(0, y1 - MARGIN_PX)
    right, bottom = min(width, x2 + MARGIN_PX), min(height, y2 + MARGIN_PX)
    if right - left < 60 or bottom - top < 60:
        return None
    lab = cv2.cvtColor(cv2.medianBlur(picture[top:bottom, left:right], 5), cv2.COLOR_BGR2LAB).astype(np.float32)
    fx1, fy1, fx2, fy2 = x1 - left, y1 - top, x2 - left, y2 - top
    quarter_w, quarter_h = (fx2 - fx1) // 4, (fy2 - fy1) // 4
    bands = [lab[max(0, fy2 - BAND_PX - 2):fy2 - 2, fx1 + quarter_w:fx2 - quarter_w], lab[fy1 + 2:fy1 + 2 + BAND_PX, fx1 + quarter_w:fx2 - quarter_w],
             lab[fy1 + quarter_h:fy2 - quarter_h, fx1 + 2:fx1 + 2 + BAND_PX], lab[fy1 + quarter_h:fy2 - quarter_h, max(0, fx2 - BAND_PX - 2):fx2 - 2]]
    pixels = [band.reshape(-1, 3) for band in bands if band.size]
    if not pixels:
        return None
    rim = np.median(np.concatenate(pixels), axis=0)
    unlike = np.sqrt(((lab - rim) ** 2).sum(axis=2))
    scaled = np.clip(unlike, 0, 255).astype(np.uint8)
    limit, _mask = cv2.threshold(scaled, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    plain = scaled > max(float(limit), 25.0)
    for seen in (plain, plain | (np.sqrt(((lab[:, :, 1:] - rim[1:]) ** 2).sum(axis=2)) > COLOUR_UNLIKE)):
        found = _fit(np, cv2, seen.astype(np.uint8), unlike, (x1, y1, x2, y2), left, top)
        if found is not None:
            return found
    return None


def _fit(np: Any, cv2: Any, seen: Any, unlike: Any, frame: tuple[int, int, int, int], left: int, top: int) -> dict[str, Any] | None:
    """The opening in what is seen as unlike the rim (1 or 0 per pixel of the part that is looked at); None when it holds none."""
    x1, y1, x2, y2 = frame
    inside = cv2.morphologyEx(seen, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    count, labels, stats, _centres = cv2.connectedComponentsWithStats(inside, connectivity=8)
    frame_area, best = float((x2 - x1) * (y2 - y1)), None
    for index in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[index])
        if x <= 0 or y <= 0 or x + w >= inside.shape[1] or y + h >= inside.shape[0]:
            continue  # runs out of the part that is looked at: not enclosed by the rim (or cut by the picture's border)
        if area >= LEAST_SEEN * frame_area and (best is None or area > stats[best][4]):
            best = index
    if best is None:
        return None
    part = (labels == best).astype(np.uint8)
    edge = (part > 0) & (cv2.erode(part, np.ones((2 * EDGE_PX + 1, 2 * EDGE_PX + 1), np.uint8)) == 0)
    if float(np.median(unlike[edge])) < UNLIKE:
        return None
    contours, _tree = cv2.findContours(part, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    hull = cv2.convexHull(max(contours, key=cv2.contourArea))
    (cx, cy), (w, h), angle = cv2.minAreaRect(hull)
    if min(w, h) < 40 or float(cv2.contourArea(hull)) < LEAST_FILL * w * h or not LEAST_PART * frame_area <= w * h <= MOST_PART * frame_area:
        return None
    cx, cy = float(cx) + left, float(cy) + top
    if abs(cx - (x1 + x2) / 2.0) > OFF_PX or abs(cy - (y1 + y2) / 2.0) > OFF_PX:
        return None
    long_deg = ((float(angle) if w >= h else float(angle) + 90.0) + 90.0) % 180.0 - 90.0
    corners = [(float(u) + left, float(v) + top) for u, v in cv2.boxPoints(((cx - left, cy - top), (w, h), angle))]
    outline = cv2.approxPolyDP(hull, 1.0, True)  # the opening's own convex shape: on a level plane it is measured in mm (control/v2_find.by_opening)
    return {"centre": (cx, cy), "long_deg": 90.0 if long_deg == -90.0 else long_deg, "size_px": (float(max(w, h)), float(min(w, h))), "corners": corners,
            "hull": [(float(point[0][0]) + left, float(point[0][1]) + top) for point in outline]}


def rim_depth(np: Any, cv2: Any, depth: Any, unit_mm: float, frame: Any, opening: dict[str, Any]) -> float | None:
    """The thing's top in the depth picture, mm from the camera (as box_middle.py takes it for a side seen at its top);
    None when what lies inside the opening is not clearly lower than that: not an open box."""
    x1, y1, x2, y2 = (max(0, int(value)) for value in frame)
    whole = depth[y1:y2, x1:x2]
    mask = np.zeros(depth.shape[:2], np.uint8)
    long_px, short_px = opening["size_px"]
    corners = cv2.boxPoints((opening["centre"], (long_px - 2.0 * INSIDE_PX, short_px - 2.0 * INSIDE_PX), opening["long_deg"]))
    cv2.fillPoly(mask, [np.round(corners).astype(np.int32)], 1)
    whole, inside = whole[whole > 0], depth[(mask > 0) & (depth > 0)]
    if whole.size < LEAST_DEPTHS or inside.size < LEAST_DEPTHS:
        return None
    rim_mm = float(np.percentile(whole, TOP_PERCENT)) * float(unit_mm)
    return rim_mm if float(np.median(inside)) * float(unit_mm) - rim_mm >= HOLE_MM else None


def mark(np: Any, cv2: Any, picture: Any, depth: Any, unit_mm: float, intrinsics: dict[str, Any], calibration: dict[str, Any],
         objects: list[dict[str, Any]], v_min: int, least_px: float = 100.0) -> None:
    """Every box-sized thing on the long conveyor whose opening is found keeps it in one["opening"] (None when it has
    none): what find() gives, and "ray", a point and a direction in the robot's mm: the line of sight through the
    opening's middle. The box's place is the point of that line at the rim's height, and the caller knows that height
    best (control/v2_find.by_opening: the rim as taught by touch). No place is changed here."""
    for one in objects:
        frame = one.get("box")
        if (frame is None or one.get("as_point") or one.get("type") == "lid" or min(frame[2] - frame[0], frame[3] - frame[1]) < least_px
                or (frame[1] + frame[3]) / 2.0 <= v_min):
            continue
        if "opening" not in one:
            opening = find(np, cv2, picture, frame)
            one["opening"] = opening if opening is not None and rim_depth(np, cv2, depth, unit_mm, frame, opening) is not None else None
        if one["opening"] is not None:
            u, v = one["opening"]["centre"]
            near, far = (calib3d.robot_point(calibration, calib3d.camera_point(intrinsics, u, v, z_mm)) for z_mm in (500.0, 1000.0))
            one["opening"] = {**one["opening"], "ray": (near, [(far[axis] - near[axis]) / 500.0 for axis in range(3)])}
