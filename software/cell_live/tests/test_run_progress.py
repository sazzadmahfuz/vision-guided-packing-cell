"""Box progress for the Live screen (analysis/run_progress.py). The logs are written by the run's own RunLog with
a test clock, so they look like a real run log; no hardware."""

import json
from pathlib import Path

import pytest

from cell_live.analysis import run_progress
from cell_live.analysis.run_progress import PROGRESS_KEYS, box_progress
from cell_live.control.runlog import RunLog

REAL_LOG = Path(__file__).resolve().parents[3] / "testing" / "live_runs" / "20261118_100236.csv"
ROWS = [  # (time_s, box, state, event)
    (0.1, 1, "IDLE", "run started"), (2.0, 1, "WAIT_BOX", "enter WAIT_BOX"),
    (20.0, 1, "PAUSED", "PAUSED (not enough objects) in FEED_OBJECTS; outputs: DO3 = 1"),
    (30.0, 1, "PAUSED", "operator: retry"),
    (40.2, 1, "BOX_DONE", "box 1: done; placed ['red candy', 'white card', 'red candy']; lid on"),
    (41.0, 2, "WAIT_BOX", "enter WAIT_BOX"), (60.0, 2, "PICK_PLACE", "enter PICK_PLACE"),
    (95.0, 2, "BOX_DONE", "box 2: skipped by the operator; placed ['red candy']; lid not on"),
    (96.5, 2, "IDLE", "run finished; outputs: DO3 = 1"),
]


@pytest.fixture(autouse=True)
def _empty_cache():
    run_progress._last.clear()


def write_log(folder: Path, rows) -> Path:
    clock = iter([0.0, *(time_s for time_s, *_ in rows)])
    log = RunLog(folder, 80, "test log, no robot", 2, {}, clock=lambda: next(clock))
    for _, box, state, event in rows:
        log.box = box
        log.event(event, state=state)
    log.close()
    return log.path


def status(path, **changes):
    return {"state": "PICK_PLACE", "step": "PICK_PLACE", "box": 2, "boxes": 2, "pause_reason": "", "fault": "",
            "finished": False, "run_log": str(path), **changes}


def test_box_2_counts_from_the_end_of_box_1(tmp_path):
    progress = box_progress(status(write_log(tmp_path, ROWS[:7])))
    assert set(progress) == set(PROGRESS_KEYS)
    assert progress["boxes"] == 2 and progress["boxes_done"] == 1 and progress["box_times_s"] == [40.2]
    assert progress["current_box"] == 2 and progress["current_box_s"] == 19.8  # 60.0 - 40.2, up to the newest row
    assert progress["last_box_s"] == 40.2 and progress["mean_box_s"] == 40.2
    assert "waits and pauses" in progress["definition"]


def test_box_1_counts_from_the_start_of_the_run(tmp_path):
    progress = box_progress(status(write_log(tmp_path, ROWS[:3]), box=1, state="PAUSED"))
    assert progress["boxes_done"] == 0 and progress["box_times_s"] == []
    assert progress["current_box"] == 1 and progress["current_box_s"] == 20.0
    assert progress["last_box_s"] is None and progress["mean_box_s"] is None


def test_a_finished_run_has_every_box_and_no_current_box(tmp_path):
    progress = box_progress(status(write_log(tmp_path, ROWS), state="IDLE", step=None, finished=True))
    assert progress["box_times_s"] == [40.2, 54.8] and progress["boxes_done"] == 2  # a skipped box also ends
    assert progress["last_box_s"] == 54.8 and progress["mean_box_s"] == 47.5
    assert progress["current_box"] is None and progress["current_box_s"] is None


def test_the_reply_holds_plain_numbers_only(tmp_path):
    progress = box_progress(status(write_log(tmp_path, ROWS[:7])))
    json.dumps(progress, allow_nan=False)
    for key in ("current_box_s", "last_box_s", "mean_box_s"):
        assert type(progress[key]) is float
    assert all(type(value) is float for value in progress["box_times_s"])


@pytest.mark.parametrize("torn", ["6", '61.500,2,PICK_PLACE,"pick ca', "61.500,2,PICK_PL", '"6'])
def test_a_torn_last_line_is_left_out(tmp_path, torn):
    path = write_log(tmp_path, ROWS[:7])
    with path.open("a", encoding="utf-8", newline="") as log:
        log.write(torn)  # the run is writing this row right now
    progress = box_progress(status(path))
    assert progress["boxes_done"] == 1 and progress["box_times_s"] == [40.2]
    assert progress["current_box_s"] in (19.8, 21.3)  # the torn time is used only when it is complete


def test_rows_with_a_broken_time_are_left_out(tmp_path):
    path = write_log(tmp_path, ROWS[:7])
    with path.open("a", encoding="utf-8", newline="") as log:
        log.write("nan,2,PICK_PLACE,box 2: done,,,,\ninf,2,PICK_PLACE,x,,,,\n,2,PICK_PLACE,x,,,,\n")
    progress = box_progress(status(path))
    assert progress["boxes_done"] == 1 and progress["current_box_s"] == 19.8
    json.dumps(progress, allow_nan=False)


def test_a_log_with_only_its_banner_has_no_boxes_yet(tmp_path):
    progress = box_progress(status(write_log(tmp_path, []), box=1, state="IDLE"))
    assert progress["boxes_done"] == 0 and progress["current_box"] == 1 and progress["current_box_s"] == 0.0


def test_no_readable_log_gives_none(tmp_path):
    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"")
    broken = tmp_path / "broken.csv"
    broken.write_bytes(b"\xff\xfe\x00 not text")
    assert box_progress(status(empty)) is None
    assert box_progress(status(broken)) is None
    assert box_progress(status(tmp_path / "gone.csv")) is None
    assert box_progress(status(tmp_path)) is None  # a folder
    assert box_progress(status("", state="IDLE")) is None  # Path("") is "."
    assert box_progress({**status(""), "run_log": None}) is None
    assert box_progress({"state": "IDLE", "last_arm": None}) is None  # no run since the backend started
    assert box_progress(None) is None


def test_an_unchanged_log_is_not_read_again(tmp_path, monkeypatch):
    reads = []
    real_read_rows = run_progress.read_rows
    monkeypatch.setattr(run_progress, "read_rows", lambda path: reads.append(path) or real_read_rows(path))
    path = write_log(tmp_path, ROWS[:6])
    first = box_progress(status(path))
    assert box_progress(status(path)) == first and len(reads) == 1
    with path.open("a", encoding="utf-8", newline="") as log:
        log.write("95.000,2,BOX_DONE,\"box 2: done; placed []; lid on\",,,,\n")
    assert box_progress(status(path))["box_times_s"] == [40.2, 54.8] and len(reads) == 2


def test_the_real_run_of_18_nov_took_64_4_s():
    if not REAL_LOG.is_file():
        pytest.skip(f"{REAL_LOG.name} is not in testing/live_runs on this PC (the run logs are not in git)")
    progress = box_progress({"state": "IDLE", "step": None, "box": 1, "boxes": 1, "finished": True,
                             "run_log": str(REAL_LOG)})
    assert progress["box_times_s"] == [64.4] and progress["boxes_done"] == 1 and progress["boxes"] == 1
    assert progress["last_box_s"] == 64.4 and progress["mean_box_s"] == 64.4 and progress["current_box"] is None
