"""The picture of a place where the calibration drive got no reading (control/mark_picture.py). The first drive on
the cell, run 20261214_133557, read nothing at 10 places and kept no picture. Stand-in camera and robots only."""

from types import SimpleNamespace

import pytest

from cell_live.control import mark_picture, v2_mark_run
from cell_live.tests.mark_drive_fakes import cell
from cell_live.tests.test_mark_drive_review import ARM, press, wait_for_end


class Encoder:
    """The camera code's OpenCV, as far as a picture is written: it names what it was given."""

    def __init__(self, ok=True):
        self.ok, self.given = ok, []

    def imencode(self, ending, frame):
        self.given.append((ending, frame))
        return self.ok, SimpleNamespace(tobytes=lambda: f"picture of {frame}".encode())


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(v2_mark_run, "STILL_S", 0.0)
    monkeypatch.setattr(v2_mark_run, "STILL_GAP_S", 0.0)


def test_the_picture_lies_beside_the_runs_log_and_is_named_by_run_and_place(tmp_path):
    log = tmp_path / "testing" / "live_runs" / "20261214_133557.csv"
    encoder = Encoder()
    words = mark_picture.keep("frame 4", encoder, log, 4)
    kept = tmp_path / "testing" / "mark_pictures" / "20261214_133557_place_04.jpg"
    assert words == f"the camera's picture of this place is kept: {kept.as_posix()}" and kept.read_bytes() == b"picture of frame 4"
    assert encoder.given == [(".jpg", "frame 4")]  # the reader's own picture, unchanged
    elsewhere = tmp_path / "other" / "run_7.csv"  # a log that is not in a live_runs folder: beside that log
    assert mark_picture.keep("frame", encoder, elsewhere, 12).endswith("other/mark_pictures/run_7_place_12.jpg")
    inside = mark_picture.REPO_ROOT / "testing" / "live_runs" / "a_run.csv"
    assert mark_picture._shown(mark_picture.folder_for(inside) / "a_run_place_01.jpg") == "testing/mark_pictures/a_run_place_01.jpg"  # short on the screen


def test_no_picture_no_writer_or_no_place_keeps_nothing_and_a_failure_is_said_not_raised(tmp_path, monkeypatch):
    log = tmp_path / "live_runs" / "run.csv"
    assert mark_picture.keep(None, Encoder(), log, 1) == ""  # the reading failed before the camera gave a picture
    assert mark_picture.keep("frame", SimpleNamespace(), log, 1) == "" and mark_picture.keep("frame", None, log, 1) == ""
    assert mark_picture.keep("frame", Encoder(), "fake.csv", 1) == "" and mark_picture.keep("frame", Encoder(), "", 1) == ""
    assert not (tmp_path / "mark_pictures").exists()
    assert mark_picture.keep("frame", Encoder(ok=False), log, 1) == "the picture of this place was not kept (ValueError: the picture could not be encoded)"
    monkeypatch.setattr(mark_picture, "MAX_PICTURES", 2)
    assert mark_picture.keep("a", Encoder(), log, 1) and mark_picture.keep("b", Encoder(), log, 2)
    full = mark_picture.keep("c", Encoder(), log, 3)
    assert full.startswith("no picture of this place was kept: 2 are in ") and full.endswith("mark_pictures, move them away")
    assert sorted(path.name for path in (tmp_path / "mark_pictures").iterdir()) == ["run_place_01.jpg", "run_place_02.jpg"]
    assert mark_picture.cv2_of(None) is None and mark_picture.cv2_of(SimpleNamespace(choton=SimpleNamespace(vision_lib=SimpleNamespace(cv2="cv2")))) == "cv2"


def test_a_drive_without_one_reading_keeps_every_places_picture_and_says_where_to_look(tmp_path):
    backend = cell(tmp_path, "m1", hidden=range(1, 40))  # the camera never finds the code, as on 14 Dec
    assert press(backend, "arm", **ARM)["ok"] and press(backend, "drive")["ok"]
    status, report = wait_for_end(backend), backend.calibration.drive["report"]
    assert status["finished"] and status["fault"] == "" and report["ended"] and report["taken"] == 0 and report["places"] >= 6
    pictures = sorted(path.name for path in (tmp_path / "mark_pictures").iterdir())
    assert len(pictures) == report["places"] and pictures[0].endswith("_place_01.jpg")
    assert all("is not in the camera picture (the camera's picture of this place is kept: " in words for words in report["missed"])
    rows = [line for line in next(tmp_path.glob("*.csv")).read_text(encoding="utf-8").splitlines() if "no reading" in line or "was read at" in line]
    assert len(rows) == report["places"] + 1 and all(f"mark_pictures/{name}" in row for name, row in zip(pictures, rows))
    assert f"the mark was read at 0 of {report['places']} places" in rows[-1] and "no place gave a reading: the kept pictures show what the camera saw" in rows[-1]
