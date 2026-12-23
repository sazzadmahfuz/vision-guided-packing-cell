"""The flat face of a card or a lid in the colour picture (adapters/flat_face.py; 14 Dec 2026)."""

import numpy as np
import pytest

from cell_live.adapters import flat_face

cv2 = pytest.importorskip("cv2")

BELT, CARD, PRINT, WALL = (92, 90, 88), (205, 214, 221), (40, 40, 190), (60, 96, 52)  # blue, green, red


def drawn(centre=(337.0, 291.0), size=(168.0, 118.0), turned_deg=86.0, face=CARD, wall=None, loose=(6, 5, 9, 17)):
    """A grey belt with one flat thing on it, a print on its face, and the frame the camera's model draws round it."""
    picture = np.full((720, 1280, 3), BELT, np.uint8)
    if wall is not None:  # a lid's rim wall, seen on the two sides toward the camera
        shifted = (centre[0] + 7.0, centre[1] - 6.0)
        cv2.fillPoly(picture, [np.round(cv2.boxPoints((shifted, size, turned_deg))).astype(np.int32)], wall)
    cv2.fillPoly(picture, [np.round(cv2.boxPoints((centre, size, turned_deg))).astype(np.int32)], face)
    cv2.circle(picture, (int(centre[0]) + 12, int(centre[1]) - 20), 30, PRINT, -1)
    corners = cv2.boxPoints((centre, size, turned_deg))
    frame = (corners[:, 0].min() - loose[0], corners[:, 1].min() - loose[1], corners[:, 0].max() + loose[2], corners[:, 1].max() + loose[3])
    return picture, tuple(float(value) for value in frame)


def measured(found):
    (cx, cy), (w, h), _angle = cv2.minAreaRect(np.array(found["hull"], np.float32))
    return (cx, cy), (max(w, h), min(w, h))


def test_the_face_of_a_card_is_found_to_the_pixel_inside_a_loose_frame():
    """Step picture 20261214_182926: the frame reached 17 px past the card's end, and its middle lay 5 mm from the card's."""
    picture, frame = drawn()
    found = flat_face.find(np, cv2, picture, frame)
    middle, size = measured(found)
    assert abs((frame[1] + frame[3]) / 2 - 291.0) > 5.0  # the frame's own middle is off
    assert middle == pytest.approx((337.0, 291.0), abs=1.0) and size == pytest.approx((168.0, 118.0), abs=2.5)
    assert found["centre"] == pytest.approx(middle, abs=0.5) and 4 <= len(found["hull"]) <= flat_face.MOST_CORNERS


def test_a_lids_face_leaves_its_rim_wall_outside():
    picture, frame = drawn(centre=(221.0, 582.0), size=(190.0, 138.0), face=(70, 150, 96), wall=WALL)
    middle, size = measured(flat_face.find(np, cv2, picture, frame))
    assert middle == pytest.approx((221.0, 582.0), abs=1.0) and size == pytest.approx((190.0, 138.0), abs=2.5)


def test_a_face_that_cannot_be_told_from_what_lies_round_it_or_is_cut_gives_none():
    """Its place then comes from its outline or its frame (control/v2_flat.py)."""
    picture, frame = drawn(face=(98, 94, 90))  # nearly the belt's colour
    assert flat_face.find(np, cv2, picture, frame) is None
    picture, frame = drawn(centre=(60.0, 291.0))  # the picture's left border cuts it
    assert flat_face.find(np, cv2, picture, frame) is None
    picture, frame = drawn()
    cv2.fillPoly(picture, [np.array([(300, 330), (420, 330), (420, 420), (300, 420)], np.int32)], BELT)  # a third of it is hidden
    assert flat_face.find(np, cv2, picture, frame) is None
    assert flat_face.find(np, cv2, picture, (300.0, 250.0, 360.0, 330.0)) is None  # a small frame: a candy


def lab(light, a, b):
    return tuple(int(value) for value in cv2.cvtColor(np.uint8([[[light, a, b]]]), cv2.COLOR_LAB2BGR)[0, 0])


def lid_on_black(face, wall, centre=(300.0, 580.0), size=(178.0, 174.0)):
    picture = np.full((720, 1280, 3), lab(9, 126, 128), np.uint8)
    cv2.rectangle(picture, (int(centre[0] + size[0] / 2), 440), (1279, 719), lab(43, 125, 128), -1)  # the belt in the lamp's light beside it
    for middle, colour in (((centre[0] + 9.0, centre[1] - 8.0), wall), (centre, face)):
        cv2.fillPoly(picture, [np.round(cv2.boxPoints((middle, size, 0.0))).astype(np.int32)], colour)
    frame = (centre[0] - size[0] / 2 - 8, centre[1] - size[1] / 2 - 14, centre[0] + size[0] / 2 + 15, centre[1] + size[1] / 2 + 6)
    return picture, frame


def test_a_dark_lid_beside_the_lit_belt_and_a_lid_whose_print_bites_into_its_sides_have_a_face():
    """Step pictures 20261214_194011 (blue lid) and 193408 (pink lid), colours as read there. One Lab distance of 20 let the
    blue face run out over the lit belt, 17 from it, and the pink face's print took more out of its sides than was allowed:
    both lids were placed by an outline that reads 5 to 6 mm apart on one picture."""
    picture, frame = lid_on_black(lab(56, 126, 117), lab(22, 126, 123))
    for u, v in ((250, 540), (330, 600), (280, 640)):
        cv2.circle(picture, (u, v), 14, lab(150, 126, 124), -1)  # white stars
    middle, size = measured(flat_face.find(np, cv2, picture, frame))
    assert middle == pytest.approx((300.0, 580.0), abs=1.0) and size == pytest.approx((178.0, 174.0), abs=2.5)
    picture, frame = lid_on_black(lab(172, 138, 118), lab(108, 138, 118))
    for (u, v), start in (((211, 580), -90), ((389, 580), 90), ((300, 493), 0), ((300, 667), 180)):
        cv2.ellipse(picture, (u, v), (25, 25), 0, start, start + 180, lab(150, 110, 150), -1)  # a print at the middle of each side
    middle, size = measured(flat_face.find(np, cv2, picture, frame))
    assert middle == pytest.approx((300.0, 580.0), abs=1.0) and size == pytest.approx((178.0, 174.0), abs=2.5)


def test_only_large_things_that_are_not_candies_keep_a_face():
    picture, frame = drawn()
    card, candy, end = {"type": "card", "box": frame}, {"type": "candy", "box": frame}, {"type": "card", "box": frame, "as_point": True}
    small, depth_thing = {"type": "card", "box": (300.0, 250.0, 360.0, 330.0)}, {"type": "box", "box": frame, "from_depth": True}
    flat_face.mark(np, cv2, picture, [card, candy, end, small, depth_thing])
    assert card["face"]["centre"] == pytest.approx((337.0, 291.0), abs=1.0) and small["face"] is None
    assert "face" not in candy and "face" not in end and "face" not in depth_thing
