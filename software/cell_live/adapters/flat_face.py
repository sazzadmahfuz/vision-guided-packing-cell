"""The flat face of a card or a lid in the colour picture: its own outline, to the pixel.

Asked for on 14 Dec 2026 (the user, after runs 20261214_182711 and 182854: "still both card and lid error few mm").
The frame the camera's model draws round a thing lies some px beside its sides: round the card of step picture
testing/step_pictures/20261214_182926 it reaches 17 px past the card's end (the middle of the frame lay 5 mm from the
card's own), round the blue lid of 20261214_182744 it is 6 to 11 px loose on every side. The arm takes a thing at the
middle it is given and sets it down as far beside the box's middle.

A card and the face of a lid are one flat sheet of one colour, with or without a print on it. The colour that fills
most of the frame is that sheet's own; the largest part of that colour is the face, and the smallest convex shape round
it leaves out nothing but its print. A lid's rim wall (seen on the two sides toward the camera) is darker than its face
and stays outside. Where the face's colour is too near what lies round it the part runs out of the frame or is no
clean rectangle, and nothing is given: its place then comes from the outline Choton's code measures, or from its
frame (control/v2_flat.py).

A pixel is the face's when its colour (a and b of Lab) and its lightness are each near the face's own. One distance
over all three (20, until the evening of 14 Dec) gave the blue and the pink lid no face: the blue face (L 56) lies
nearer to the black belt than its limit, and the pink one's print bites into its sides. Their place then came from
the outline, which reads 5 to 6 mm apart on one and the same picture (step pictures 20261214_193408 and 193814).

Checked on the nine pictures of 14 Dec with a card and a lid at the M1 Pro, on the level of each taught height: the
green lid's face measures 142 to 145 by 104 to 106 mm in five pictures, the blue one's 145 to 147 by 141 to 142 in
two, the pink one's 137 to 139 by 137 in two, the card's 131 to 134 by 91 to 94 in seven; every middle stays within
1 mm with the lightness part at 0.2 to 0.35 and the colour limit at 6 to 7. Outside that the pink lid's side wall
comes in (lightness 0.4) or a strip of it is lost (colour 5).

opencv and numpy come in through the caller (the camera session has both).
"""

from __future__ import annotations

from typing import Any

MARGIN_PX = 14  # looked at this far outside the frame
BIN = 10.0  # Lab steps (8-bit) in which the most common colour is counted
COLOUR = 6.5  # distance in a and b of Lab from that colour within which a pixel is the face: the black belt lies 8 to 13 from the blue lid
LIGHT_PART = 0.25  # and its lightness within this part of the face's own: a lid's rim wall is darker by half
LEAST_LIGHT = 12.0  # or within this, for a dark face
LEAST_PX = 90.0  # both sides of the frame: a card is about 143 by 191 px, a lid 165 by 192 and more; a candy is 70 wide
LEAST_PART = 0.45  # of the frame's area
LEAST_SOLID = 0.8  # the part against its own convex shape: a print at the face's side bites a little out of it, a hand takes more
LEAST_FILL = 0.92  # that shape against the smallest rectangle round it
MOST_CORNERS = 24


def find(np: Any, cv2: Any, picture: Any, frame: Any) -> dict[str, Any] | None:
    """{'hull': the corners (u, v) of the face's convex shape, 'centre': (u, v) of the rectangle round it}; None when no
    clean face is found whole inside the part that is looked at."""
    height, width = picture.shape[:2]
    x1, y1, x2, y2 = (int(round(float(value))) for value in frame)
    left, top = max(0, x1 - MARGIN_PX), max(0, y1 - MARGIN_PX)
    right, bottom = min(width, x2 + MARGIN_PX), min(height, y2 + MARGIN_PX)
    wide, high = x2 - x1, y2 - y1
    if min(wide, high) < LEAST_PX or right - left < wide or bottom - top < high:
        return None
    lab = cv2.cvtColor(cv2.medianBlur(picture[top:bottom, left:right], 5), cv2.COLOR_BGR2LAB).astype(np.float32)
    core = lab[y1 - top + high // 8:y2 - top - high // 8, x1 - left + wide // 8:x2 - left - wide // 8].reshape(-1, 3)
    if core.shape[0] < 100:
        return None
    bins = (core // BIN).astype(np.int32)
    keys, counts = np.unique(bins, axis=0, return_counts=True)
    own = core[(np.abs(bins - keys[int(np.argmax(counts))]) <= 1).all(axis=1)].mean(axis=0)  # the most common colour and its neighbours
    light = np.abs(lab[:, :, 0] - own[0]) <= max(LEAST_LIGHT, LIGHT_PART * float(own[0]))
    like = (light & (np.sqrt(((lab[:, :, 1:] - own[1:]) ** 2).sum(axis=2)) <= COLOUR)).astype(np.uint8)
    like = cv2.morphologyEx(like, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    count, labels, stats, _centres = cv2.connectedComponentsWithStats(like, connectivity=8)
    if count < 2:
        return None
    best = 1 + int(np.argmax(stats[1:, 4]))
    x, y, w, h, _count = (int(value) for value in stats[best])
    if x <= 0 or y <= 0 or x + w >= like.shape[1] or y + h >= like.shape[0]:
        return None  # runs out of the part that is looked at (its colour is the belt's too, or the picture's border cuts it)
    contours, _tree = cv2.findContours((labels == best).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    outline = max(contours, key=cv2.contourArea)  # the part with its print filled in: a print is a hole, not a bite
    hull = cv2.convexHull(outline)
    area, hull_area = float(cv2.contourArea(outline)), float(cv2.contourArea(hull))
    (cx, cy), (rw, rh), _angle = cv2.minAreaRect(hull)
    if area < LEAST_PART * wide * high or area < LEAST_SOLID * hull_area or hull_area < LEAST_FILL * rw * rh:
        return None
    corners = cv2.approxPolyDP(hull, 1.0, True)
    if len(corners) > MOST_CORNERS:
        corners = cv2.approxPolyDP(hull, 2.5, True)
    return {"hull": [(float(point[0][0]) + left, float(point[0][1]) + top) for point in corners], "centre": (float(cx) + left, float(cy) + top)}


def mark(np: Any, cv2: Any, picture: Any, objects: list[dict[str, Any]]) -> None:
    """Every card and lid, and every thing as large as one, keeps its face in one["face"] (None when none is found). No
    place is changed here: control/v2_flat.py takes the face's middle on the level of the thing's taught height."""
    for one in objects:
        frame = one.get("box")
        if frame is None or one.get("as_point") or one.get("from_depth") or "face" in one or one.get("type") == "candy":
            continue
        one["face"] = find(np, cv2, picture, frame) if min(frame[2] - frame[0], frame[3] - frame[1]) >= LEAST_PX else None
