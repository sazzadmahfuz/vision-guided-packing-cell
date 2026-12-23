"""The top of an object is the 80th percentile of its heights (control/depth_stream.py HEIGHT_PERCENTILE).

Synthetic depth only, no camera: nothing here is measured. The camera height, the object heights and the spikes
are made-up test input. measure_frame() must give what depth_view() shows. Display only."""

from types import SimpleNamespace

import pytest

from cell_live.control import depth_stream
from cell_live.control.depth_stream import AT_EDGE, NOT_ON_BELT, OBJECT_GRID, OUTSIDE, depth_view, measure_frame

INTRINSICS = {"width_px": 640, "height_px": 480, "fx_px": 600.0, "fy_px": 600.0, "ppx_px": 320.0, "ppy_px": 240.0}
CAMERA_ABOVE_BELT_MM = 600.0  # the belt is flat and the camera looks straight down
CARD_MM, KITKAT_MM, SPIKE_MM = 1.0, 12.0, 30.0
CARD_BOX_PX, KITKAT_BOX_PX = (100.0, 100.0, 200.0, 180.0), (400.0, 260.0, 470.0, 330.0)
SPIKES, NO_DEPTH = range(0, 4), range(4, 7)  # of the 25 grid samples on an object, so 22 have a value
LIMITS = {"depth_quality_min_valid_pct": {"value": 50}, "depth_quality_max_rms_mm": {"value": 3.0}}


class Frame:
    """A colour picture as the session keeps it (only its identity matters here)."""


def sample_depths_mm():
    """{pixel: depth} of the grid samples on the card and the KitKat, numbered in the order of _object_pixels()."""
    depths_mm = {}
    for box, above_mm in ((CARD_BOX_PX, CARD_MM), (KITKAT_BOX_PX, KITKAT_MM)):
        pixels = depth_stream._object_pixels(box)
        assert len(pixels) == OBJECT_GRID * OBJECT_GRID == 25
        for index, pixel in enumerate(pixels):
            surface_mm = above_mm + (SPIKE_MM if index in SPIKES else 0.0)
            depths_mm[pixel] = None if index in NO_DEPTH else CAMERA_ABOVE_BELT_MM - surface_mm
    return depths_mm


class FileSource:
    """Only what _missing() and _compute() need, like a source that reads a saved picture."""

    def __init__(self, frame):
        self.frame, self.depths_mm = frame, sample_depths_mm()

    def depth_for(self, frame):
        return "depth" if frame is self.frame else None

    def depth_samples(self, frame, pixels):
        return [self.depths_mm.get(pixel, CAMERA_ABOVE_BELT_MM) for pixel in pixels]  # all other pixels are belt

    def color_intrinsics(self):
        return dict(INTRINSICS)


class LiveSource(FileSource):
    def depth_picture(self, near_mm, far_mm):  # depth_view() knows a depth camera by this method
        return None


def found(kind, x_mm, box, edge=False, **more):
    return {"type": kind, "x_robot": x_mm, "y_robot": -100.0, "box": box, "edge": edge, **more}


def picture(source_class=FileSource, limits=LIMITS):
    """(vision, source, frame, objects), the arguments of measure_frame()."""
    frame = Frame()
    source = source_class(frame)
    objects = [found("card", 250.0, CARD_BOX_PX), found("candy", 330.0, KITKAT_BOX_PX),
               found("box", 300.0, (250.0, 300.0, 350.0, 400.0)),
               found("card", 395.0, (585.0, 400.0, 640.0, 470.0), edge=True),
               found("card", 420.0, (480.0, 80.0, 580.0, 160.0), off_belt=True)]
    session = SimpleNamespace(source=lambda: source, latest=(frame, objects, 1.0), pick_area_mm=[200.0, 400.0, -200.0, 0.0],
                              robot_pixel=lambda x_mm, y_mm: (40.0 + 2.8 * (x_mm - 200.0), 40.0 + 2.0 * (y_mm + 200.0)))
    return SimpleNamespace(session=session, config=SimpleNamespace(raw={"camera": dict(limits)})), source, frame, objects


def test_spikes_and_missing_depth_do_not_move_the_tops(monkeypatch):
    arguments = picture()
    quality, heights = measure_frame(*arguments)
    assert quality["state"] == "OK" and quality["camera_height_mm"] == pytest.approx(CAMERA_ABOVE_BELT_MM, abs=0.5)
    (card_mm, card_note), (kitkat_mm, kitkat_note) = heights[:2]
    assert card_note == kitkat_note == "top of 22 depth values, display only"
    assert card_mm == pytest.approx(CARD_MM, abs=0.5) and kitkat_mm == pytest.approx(KITKAT_MM, abs=0.5)
    # ranks 0 to 17 are the object and 18 to 21 the spikes: 80 % is rank 16.8, 90 % (the old rule) is rank 18.9
    monkeypatch.setattr(depth_stream, "HEIGHT_PERCENTILE", 90.0)
    old_kitkat_mm = measure_frame(*arguments)[1][1][0]
    assert abs(old_kitkat_mm - KITKAT_MM) > 5.0


def test_measure_frame_gives_what_depth_view_shows_and_leaves_its_cache_alone(monkeypatch):
    monkeypatch.setattr(depth_stream, "_cache", {})
    vision, source, frame, objects = picture(LiveSource)
    quality, heights = measure_frame(vision, source, frame, objects)
    assert depth_stream._cache == {}
    rows = [{key: item[key] for key in ("type", "x_robot", "y_robot", "edge")} for item in objects]
    shown = depth_view(vision, {"detections": rows})
    assert quality["state"] == "OK" and shown["depth_quality"] == quality
    assert [(row["height_mm"], row["height_note"]) for row in shown["detections"]] == heights
    assert heights[0][0] is not None and heights[1][0] is not None
    assert heights[2:] == [(None, NOT_ON_BELT), (None, AT_EDGE), (None, OUTSIDE)]


def test_measure_frame_says_why_when_a_part_is_missing():
    vision, source, _frame, objects = picture()
    for arguments, words in (((vision, source, Frame(), objects), "no depth picture was kept"),
                             (picture(limits={}), "camera.depth_quality_min_valid_pct is not set")):
        quality, heights = measure_frame(*arguments)
        assert quality["state"] == "UNKNOWN" and words in quality["note"]
        assert heights[0] == heights[1] == (None, "no depth check (see the depth quality)")
        assert len(heights) == len(objects) and all(height is None and note for height, note in heights)
