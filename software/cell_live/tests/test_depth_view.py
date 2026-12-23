"""Depth quality of the object belt and heights above it (control/depth_stream.py depth_view).

Pure Python stand-ins: a tilted belt plane seen through the pinhole model, no numpy, no camera. Display only."""

import json
import math
import weakref
from types import SimpleNamespace

import pytest

from cell_live.control import depth_stream
from cell_live.control.depth_stream import (AT_EDGE, CHANGED, NO_CALIBRATION, NOT_ON_BELT, OUTSIDE, QUALITY_KEYS,
                                            depth_view)
from cell_live.depth_plane import deproject

INTRINSICS = {"width_px": 640, "height_px": 480, "fx_px": 600.0, "fy_px": 610.0, "ppx_px": 322.0, "ppy_px": 238.0,
              "model": "distortion.inverse_brown_conrady", "coeffs": [0.0] * 5}
TILT = (0.08, -0.05)  # the belt plane leans a little in x and y
LENGTH = math.sqrt(1.0 + TILT[0] ** 2 + TILT[1] ** 2)
NORMAL = (TILT[0] / LENGTH, TILT[1] / LENGTH, 1.0 / LENGTH)
CAMERA_ABOVE_BELT_MM = 600.0
PICK_AREA_MM = [200.0, 400.0, -200.0, 0.0]
CARD_BOX_PX, CANDY_BOX_PX = (100.0, 100.0, 200.0, 180.0), (400.0, 260.0, 470.0, 330.0)
BOX_BOX_PX, LID_BOX_PX = (250.0, 300.0, 350.0, 400.0), (480.0, 80.0, 580.0, 160.0)
HEIGHTS_MM = ((CARD_BOX_PX, 20.0), (CANDY_BOX_PX, 15.0), (BOX_BOX_PX, 45.0), (LID_BOX_PX, 8.0))
LIMITS = {"depth_quality_min_valid_pct": {"value": 50}, "depth_quality_max_rms_mm": {"value": 3.0}}


class Frame:
    """A colour picture as the session keeps it (only its identity matters here)."""


def depth_at_mm(u_px, v_px):
    """Distance along the optical axis to the scene at a pixel: the belt plane, or an item's flat top on it."""
    above_mm = next((h for box, h in HEIGHTS_MM if box[0] <= u_px <= box[2] and box[1] <= v_px <= box[3]), 0.0)
    ray = ((u_px - INTRINSICS["ppx_px"]) / INTRINSICS["fx_px"], (v_px - INTRINSICS["ppy_px"]) / INTRINSICS["fy_px"], 1.0)
    return (CAMERA_ABOVE_BELT_MM - above_mm) / sum(n * r for n, r in zip(NORMAL, ray))


class Source:
    def __init__(self, frame, missing=lambda u, v: False, fail=None, intrinsics=True, offset_mm=lambda u, v: 0.0):
        self.frame, self.missing, self.fail, self.calls, self.offset_mm = frame, missing, fail, 0, offset_mm
        if intrinsics:
            self.color_intrinsics = lambda: dict(INTRINSICS)

    def depth_picture(self, near_mm, far_mm):
        return None

    def depth_for(self, frame):
        return "depth" if frame is self.frame else None

    def depth_samples(self, frame, pixels):
        self.calls += 1
        if self.fail:
            raise RuntimeError(self.fail)
        if frame is not self.frame:
            return [None for _ in pixels]
        return [None if self.missing(u, v) else depth_at_mm(u, v) + self.offset_mm(u, v) for u, v in pixels]


def robot_pixel(x_mm, y_mm):
    return 40.0 + (x_mm - 200.0) / 200.0 * 560.0, 40.0 + (y_mm + 200.0) / 200.0 * 400.0


def found(kind, x_mm, y_mm, box, edge=False):
    return {"type": kind, "x_robot": x_mm, "y_robot": y_mm, "box": box, "edge": edge, "conf": 0.9}


def scene(frame):
    return [found("card", 250.0, -150.0, CARD_BOX_PX), found("candy", 330.0, -80.0, CANDY_BOX_PX),
            found("box", 300.0, -50.0, BOX_BOX_PX), found("lid", 380.0, -160.0, LID_BOX_PX),
            found("card", 395.0, -10.0, (585.0, 400.0, 640.0, 470.0), edge=True)]


def summary_of(objects):
    keys = ("type", "conf", "x_robot", "y_robot", "edge")
    return {"state": "OK", "detections": [{key: o.get(key) for key in keys} for o in objects]}


def vision_with(source, objects=None, frame=None, pick_area=PICK_AREA_MM, limits=LIMITS):
    latest = None if objects is None else (frame, objects, 1.0)
    session = SimpleNamespace(source=lambda: source, latest=latest, pick_area_mm=pick_area, robot_pixel=robot_pixel)
    return SimpleNamespace(session=session, config=SimpleNamespace(raw={"camera": dict(limits)}))


def strict(result):
    return json.loads(json.dumps(result, allow_nan=False))


def measured(frame=None, **source_options):
    frame = frame or Frame()
    objects = scene(frame)
    source = Source(frame, **source_options)
    vision = vision_with(source, objects, frame)
    return source, vision, objects, depth_view(vision, summary_of(objects))


def test_without_a_depth_source_the_reply_is_as_before():
    objects = scene(Frame())
    for vision in (SimpleNamespace(config=None), SimpleNamespace(session=None),
                   SimpleNamespace(session=SimpleNamespace(source=lambda: None)),
                   SimpleNamespace(session=SimpleNamespace(source=lambda: object()))):  # a usb camera has no depth picture
        result = strict(depth_view(vision, summary_of(objects)))
        assert result["depth_quality"] is None
        assert [(row["height_mm"], row["height_note"]) for row in result["detections"]] == [(None, "")] * len(objects)
        assert [row["type"] for row in result["detections"]] == [o["type"] for o in objects]
    assert depth_view(SimpleNamespace(session=None), {"state": "NOT_OBSERVABLE"}) == {"depth_quality": None, "detections": []}


def test_no_detection_or_no_kept_depth_gives_unknown_with_the_reason():
    frame = Frame()
    no_latest = strict(depth_view(vision_with(Source(frame)), {"detections": []}))
    assert no_latest["depth_quality"]["state"] == "UNKNOWN" and "no detections yet" in no_latest["depth_quality"]["note"]
    objects = scene(frame)
    other = vision_with(Source(Frame()), objects, frame)  # the source kept no depth for this picture
    result = strict(depth_view(other, summary_of(objects)))
    assert set(result["depth_quality"]) == set(QUALITY_KEYS) and result["depth_quality"]["state"] == "UNKNOWN"
    assert "no depth picture was kept" in result["depth_quality"]["note"]
    assert all(row["height_mm"] is None and row["height_note"] for row in result["detections"])
    uncalibrated = vision_with(Source(frame), objects, frame)
    uncalibrated.session.H = None  # a VisionSession without Choton's homography file: robot_pixel would fail in numpy
    for vision, words in ((vision_with(Source(frame, intrinsics=False), objects, frame), "colour intrinsics"),
                          (vision_with(Source(frame), objects, frame, pick_area=None), "no pick area"),
                          (vision_with(Source(frame), objects, frame, limits={}), "camera.depth_quality_min_valid_pct"),
                          (uncalibrated, NO_CALIBRATION)):
        quality = depth_view(vision, summary_of(objects))["depth_quality"]
        assert quality["state"] == "UNKNOWN" and words in quality["note"]


def test_a_tilted_belt_gives_ok_and_the_heights_of_card_and_candy():
    _source, _vision, objects, result = measured()
    quality = strict(result)["depth_quality"]
    assert quality["state"] == "OK" and quality["note"] == ""
    assert quality["valid_pct"] == 100.0 and quality["plane_rms_mm"] <= 0.1
    assert quality["camera_height_mm"] == pytest.approx(CAMERA_ABOVE_BELT_MM, abs=0.5)
    card, candy, box, lid, edge_card = result["detections"]
    assert card["height_mm"] == pytest.approx(20.0, abs=0.5) and isinstance(card["height_mm"], float)
    assert candy["height_mm"] == pytest.approx(15.0, abs=0.5)
    assert "display only" in card["height_note"]
    assert (box["height_mm"], box["height_note"]) == (None, NOT_ON_BELT)
    assert (lid["height_mm"], lid["height_note"]) == (None, NOT_ON_BELT)
    assert (edge_card["height_mm"], edge_card["height_note"]) == (None, AT_EDGE)
    assert [{k: row[k] for k in ("type", "x_robot", "y_robot")} for row in result["detections"]] == [
        {k: o[k] for k in ("type", "x_robot", "y_robot")} for o in objects]


def test_the_synthetic_scene_agrees_with_the_pinhole_model():
    point = deproject(150.0, 140.0, depth_at_mm(150.0, 140.0), INTRINSICS)
    assert CAMERA_ABOVE_BELT_MM - sum(n * p for n, p in zip(NORMAL, point)) == pytest.approx(20.0)


def test_mostly_missing_depth_gives_warn_and_no_heights():
    _source, _vision, _objects, result = measured(missing=lambda u, v: u > 150.0)  # a shiny wrapper over most of the belt
    quality = strict(result)["depth_quality"]
    assert quality["state"] == "WARN" and quality["valid_pct"] < 50.0
    assert "camera.depth_quality_min_valid_pct" in quality["note"]
    rows = result["detections"]
    assert all(row["height_mm"] is None for row in rows)
    assert rows[0]["height_note"] == "no height while the depth quality is WARN" and rows[2]["height_note"] == NOT_ON_BELT


def test_a_bumpy_belt_gives_warn_with_the_rms_limit_named():
    checkerboard_mm = lambda u, v: 8.0 if (u // 40 + v // 40) % 2 else -8.0  # noqa: E731 (40 px squares, +-8 mm)
    _source, _vision, _objects, result = measured(offset_mm=checkerboard_mm)
    quality = strict(result)["depth_quality"]
    assert quality["state"] == "WARN" and quality["valid_pct"] == 100.0 and quality["plane_rms_mm"] > 3.0
    assert "camera.depth_quality_max_rms_mm is 3 mm" in quality["note"]
    assert all(row["height_mm"] is None for row in result["detections"])


def test_a_card_outside_the_pick_area_or_without_a_usable_top_gets_no_height():
    frame = Frame()
    objects = scene(frame) + [found("candy", 220.0, -190.0, None)]  # an object without a pixel box, on plain belt
    objects[0]["off_belt"] = True  # set by keep_to_pick_area (control/detections.py), e.g. a card on a filled box
    result = strict(depth_view(vision_with(Source(frame), objects, frame), summary_of(objects)))
    assert result["depth_quality"]["state"] == "OK"
    rows = result["detections"]
    assert [(row["height_mm"], row["height_note"]) for row in (rows[0], rows[-1])] == [(None, OUTSIDE), (None, "no pixel box")]
    assert rows[1]["height_mm"] == pytest.approx(15.0, abs=0.5)  # the candy inside the pick area keeps its height
    inside_card = lambda u, v: CARD_BOX_PX[0] <= u <= CARD_BOX_PX[2] and CARD_BOX_PX[1] <= v <= CARD_BOX_PX[3]  # noqa: E731
    nearly_black = lambda u, v: inside_card(u, v) and not (u < 130.0 and v < 145.0)  # noqa: E731 (3 of 25 keep a value)
    _source, _vision, _objects, result = measured(missing=nearly_black)  # a black card: little depth on it
    assert result["depth_quality"]["state"] == "OK"
    card = result["detections"][0]
    assert (card["height_mm"], card["height_note"]) == (None, "too few depth values on it (3 of 25)")


def test_rows_that_no_longer_match_the_picture_give_unknown():
    frame = Frame()
    objects = scene(frame)
    vision = vision_with(Source(frame), objects, frame)
    changed = summary_of(objects)
    changed["detections"][1]["x_robot"] = 331.0  # the live view detected again between summary() and depth_view
    result = strict(depth_view(vision, changed))
    assert result["depth_quality"]["state"] == "UNKNOWN" and result["depth_quality"]["note"] == CHANGED
    assert all(row["height_mm"] is None for row in result["detections"])
    shorter = strict(depth_view(vision, summary_of(objects[:2])))
    assert shorter["depth_quality"]["note"] == CHANGED and len(shorter["detections"]) == 2


def test_the_same_picture_is_measured_once():
    source, vision, objects, first = measured()
    calls = source.calls
    assert calls >= 3  # the belt, the card and the candy
    second = depth_view(vision, summary_of(objects))
    assert source.calls == calls
    assert second == first and second["detections"] is not first["detections"]
    vision.session.latest = (Frame(), objects, 2.0)  # a new picture: measured again (its depth is not kept here)
    assert depth_view(vision, summary_of(objects))["depth_quality"]["state"] == "UNKNOWN"
    new_frame = Frame()
    source.frame, vision.session.latest = new_frame, (new_frame, objects, 3.0)
    assert depth_view(vision, summary_of(objects))["depth_quality"]["state"] == "OK" and source.calls > calls


def test_the_same_picture_detected_again_or_a_reused_id_is_measured_again():
    source, vision, objects, _first = measured()
    calls, frame = source.calls, vision.session.latest[0]
    again = [dict(found) for found in objects]  # the same picture, a new list of objects (with or without cut lids)
    vision.session.latest = (frame, again, 1.5)
    assert depth_view(vision, summary_of(again))["depth_quality"]["state"] == "OK" and source.calls > calls
    calls = source.calls
    depth_stream._cache["frame"] = weakref.ref(Frame())  # dead at once: as if this id had belonged to a freed picture
    assert depth_view(vision, summary_of(again))["depth_quality"]["state"] == "OK" and source.calls > calls


def test_an_error_in_the_source_gives_unknown_and_never_raises():
    _source, _vision, _objects, result = measured(fail="cable out")
    quality = strict(result)["depth_quality"]
    assert quality["state"] == "UNKNOWN" and quality["note"] == "depth view failed: cable out"
    assert all(row["height_mm"] is None for row in result["detections"])


def test_every_reply_is_strict_json():
    for options in ({}, {"missing": lambda u, v: True}, {"fail": "x"}, {"missing": lambda u, v: v > 120.0}):
        _source, _vision, _objects, result = measured(**options)
        text = json.dumps(result, allow_nan=False)
        assert json.loads(text) == result
