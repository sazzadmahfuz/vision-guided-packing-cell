"""A V2 run that pauses keeps the camera's picture of that moment with its depth (control/pause_picture.py)."""

import json
from types import SimpleNamespace

import numpy as np
import pytest

from cell_live.control import pause_picture
from cell_live.control.v2_states import BY_HAND

cv2 = pytest.importorskip("cv2")


class Source:
    def __init__(self):
        self.asked = []

    def depth_raw(self, frame):
        self.asked.append(frame)
        return {"width_px": 4, "height_px": 2, "depth_unit_m": 0.001, "data": bytes(range(16))}

    def color_intrinsics(self):
        return {"fx_px": 900.0, "fy_px": 900.0, "ppx_px": 2.0, "ppy_px": 1.0}


class Vision:
    def __init__(self):
        self.kept, self.reads = Source(), 0
        self.choton = SimpleNamespace(vision_lib=SimpleNamespace(cv2=cv2))

    def source(self):
        return self.kept

    def read(self):
        self.reads += 1
        return np.full((2, 4, 3), 9, np.uint8)

    def detect(self, frame):
        return [{"type": "candy", "conf": 0.8, "box": (0.0, 0.0, 1.0, 1.0)}]


class Log:
    path = "testing/live_runs/20261212_101500.csv"

    def __init__(self):
        self.said = []

    def event(self, text, **more):
        self.said.append(text)


def test_the_picture_the_step_looked_at_is_kept_with_its_depth_and_named_in_the_run_log(tmp_path):
    vision, log, looked_at = Vision(), Log(), np.zeros((2, 4, 3), np.uint8)
    labels = [{"type": "card", "conf": 0.58, "box": (1.0, 0.0, 3.0, 2.0), "edge": False}, {"type": "box", "from_depth": True, "box": (0.0, 0.0, 2.0, 2.0)}]
    ctx = SimpleNamespace(vision=vision, seen=(looked_at, labels, 100.0), clock=lambda: 101.0)
    grabbed = pause_picture.grab(ctx)
    assert vision.reads == 0 and vision.kept.asked[0] is looked_at  # the step's own picture, no new one
    folder = pause_picture.save(grabbed, log, "NOVA_PLACE_CANDY", "box not seen: the camera gives no box", clock=lambda: 1797070000.0, parent=tmp_path)
    assert sorted(path.name for path in folder.iterdir()) == ["color.jpg", "depth_u16le.bin", "meta.json"]
    assert (folder / "depth_u16le.bin").read_bytes() == bytes(range(16))
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    assert meta["run"] == "20261212_101500" and meta["step"] == "NOVA_PLACE_CANDY" and meta["pause"].startswith("box not seen")
    assert meta["depth"]["unit_m"] == 0.001 and meta["intrinsics"]["fx_px"] == 900.0 and meta["picture"] == "the one the step looked at"
    assert [found["type"] for found in meta["detections"]] == ["card", "box"] and meta["detections"][1]["from_depth"] is True
    assert folder.as_posix() in log.said[-1]


def test_an_old_picture_is_replaced_by_a_new_one_and_nothing_is_kept_without_a_camera_or_past_the_limit(tmp_path, monkeypatch):
    vision, log = Vision(), Log()
    old = SimpleNamespace(vision=vision, seen=(np.zeros((2, 4, 3), np.uint8), [], 10.0), clock=lambda: 100.0)
    grabbed = pause_picture.grab(old)
    assert vision.reads == 1 and grabbed["taken"] == "taken when the run paused" and grabbed["objects"][0]["type"] == "candy"
    assert pause_picture.grab(SimpleNamespace(vision=object(), seen=None, clock=lambda: 0.0)) is None  # a stand-in without a camera
    assert pause_picture.save(None, log, "STEP", "words", parent=tmp_path) is None and not log.said
    monkeypatch.setattr(pause_picture, "MAX_PICTURES", 1)
    assert pause_picture.save(grabbed, log, "STEP", "words", parent=tmp_path) is not None
    assert pause_picture.save(grabbed, log, "STEP", "words", parent=tmp_path) is None and "move them away" in log.said[-1]
    broken = {**grabbed, "cv2": SimpleNamespace(imencode=lambda *args: (False, None))}
    monkeypatch.setattr(pause_picture, "MAX_PICTURES", 9)
    assert pause_picture.save(broken, log, "STEP", "words", parent=tmp_path) is None and "was not kept" in log.said[-1]


def test_a_hand_step_and_the_operators_own_pause_keep_no_picture():
    assert BY_HAND in pause_picture.NOT_FOR and "paused by the operator" in pause_picture.NOT_FOR


def test_an_arm_steps_own_picture_is_kept_in_every_run_and_no_stand_in_camera_stops_the_step(tmp_path):
    """14 Dec 2026: no picture of a box at the M1 Pro's stop existed from any run that finished."""
    vision, log, looked_at = Vision(), Log(), np.zeros((2, 4, 3), np.uint8)
    ctx = SimpleNamespace(vision=vision, seen=(looked_at, [{"type": "box", "conf": 0.9, "box": (0.0, 0.0, 2.0, 2.0)}], 100.0), clock=lambda: 101.0, log=log)
    pause_picture.keep_step(ctx, "M1_PLACE_CARD", parent=tmp_path)
    folder = next(tmp_path.iterdir())
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    assert meta["step"] == "M1_PLACE_CARD" and meta["pause"] == "the picture this step worked from" and meta["run"] == "20261212_101500"
    assert "the camera's picture of this step is kept" in log.said[-1] and vision.reads == 0
    pause_picture.keep_step(SimpleNamespace(vision=object(), log=log), "M1_CLOSE_LID", parent=tmp_path)  # a camera without depth: nothing, and no error
    assert len(list(tmp_path.iterdir())) == 1
