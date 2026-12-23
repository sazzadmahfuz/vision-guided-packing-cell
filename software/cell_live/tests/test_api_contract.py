"""The reply shapes of GET /api/vision and GET /api/run that the Live screen reads (the API contract of 29 Nov).

The server writes JSON with default=str, which would turn a numpy number into a string without an error, so every
reply here must also dump without a default and without NaN.
"""

import json
from types import SimpleNamespace

from cell_live.analysis.run_progress import PROGRESS_KEYS
from cell_live.api_routes import handle_get
from cell_live.control.depth_stream import QUALITY_KEYS
from cell_live.tests.baseline import CONFIG
from cell_live.tests.web_fakes import FakeVisionService, context

NEW_VISION_KEYS = {"depth", "depth_quality", "frame_max_age_s"}
LOG = """# HARDWARE RUN; speed 80 %; boxes requested 2; test log written by test_api_contract
time_s,box,state,event,command,reply,detections,fault
0.100,0,IDLE,run started,,,,
2.000,1,WAIT_BOX,enter WAIT_BOX,,,,
40.000,1,BOX_DONE,"box 1: done; placed ['red candy', 'white card', 'red candy']; lid on",,,,
45.000,2,WAIT_BOX,enter WAIT_BOX,,,,
"""


def card_row():
    return {"type": "card", "conf": 0.91, "color": "white", "x_robot": 300.0, "y_robot": -120.0, "angle": 12.0,
            "edge": False, "top_edge": False, "reachable": True, "bottom_edge": False, "hidden_mm": None,
            "out_of_reach_mm": None, "out_of_reach_j1_deg": None}


def strict_json(body):
    return json.loads(json.dumps(body, allow_nan=False))


def get(ctx, path):
    code, body = handle_get(ctx, path)
    assert code == 200
    return strict_json(body)


def assert_detection_rows(rows, before):
    assert len(rows) == len(before)
    for row, old in zip(rows, before):
        assert {key: row[key] for key in old} == old  # the summary row is kept as it was
        assert row["height_mm"] is None or isinstance(row["height_mm"], float)
        assert isinstance(row["height_note"], str)


def assert_quality(quality):
    assert quality is None or set(quality) == set(QUALITY_KEYS)


def test_the_vision_reply_keeps_the_summary_and_adds_the_depth_keys():
    vision = FakeVisionService()
    vision._summary = {**vision._summary, "detections": [card_row()]}
    body = get(context(vision=vision), "/api/vision")
    assert set(vision.summary()) | NEW_VISION_KEYS <= set(body)
    assert body["counts"] == vision.summary()["counts"] and body["ready"] is True
    assert_detection_rows(body["detections"], [card_row()])
    assert_quality(body["depth_quality"])
    assert body["frame_max_age_s"] is None  # this fake has no config


def test_with_the_live_config_the_reply_gives_the_gates_frame_limit():
    vision = FakeVisionService()
    vision.config = CONFIG
    body = get(context(vision=vision), "/api/vision")
    assert body["frame_max_age_s"] == float(CONFIG.value("control", "camera_frame_max_age_s"))
    assert body["depth"]["available"] is False and "no depth picture" in body["depth"]["reason"]
    assert_quality(body["depth_quality"])


def test_a_summary_without_detections_still_gives_a_detections_list():
    vision = FakeVisionService(summary={"state": "NOT_OBSERVABLE", "reason": "camera.index is not set (CONFIRM)"})
    body = get(context(vision=vision), "/api/vision")
    assert body["state"] == "NOT_OBSERVABLE" and body["detections"] == [] and NEW_VISION_KEYS <= set(body)


def test_a_backend_without_vision_has_the_same_new_keys_except_the_depth_picture():
    body = get(context(), "/api/vision")
    assert set(body) == {"state", "reason", "counts", "detections", "depth_quality", "frame_max_age_s"}
    assert body["state"] == "NOT_OBSERVABLE" and body["depth_quality"] is None and body["frame_max_age_s"] is None


def run_with(status):
    return SimpleNamespace(status=lambda: dict(status), active=False)


def test_the_run_reply_keeps_the_status_and_adds_progress(tmp_path):
    log = tmp_path / "20261129_120000.csv"
    log.write_text(LOG, encoding="utf-8")
    status = {"state": "WAIT_BOX", "step": "WAIT_BOX", "step_elapsed_s": 3.0, "box": 2, "boxes": 2, "pause_reason": "",
              "fault": "", "outputs": [], "box_results": ["box 1: done"], "finished": False, "run_log": str(log),
              "events": [], "last_arm": None}
    body = get(context(run=run_with(status)), "/api/run")
    assert {key: body[key] for key in status} == status
    progress = body["progress"]
    assert progress is None or set(progress) == set(PROGRESS_KEYS)


def test_no_readable_log_gives_no_progress_and_no_error(tmp_path):
    idle = {"state": "IDLE", "last_arm": None}  # no run since the backend started
    assert get(context(run=run_with(idle)), "/api/run")["progress"] is None
    missing = {"state": "IDLE", "run_log": str(tmp_path / "gone.csv"), "box": 0, "boxes": 1}
    assert get(context(run=run_with(missing)), "/api/run")["progress"] is None
    no_log = {**missing, "run_log": ""}  # what cycle.py's snapshot() gives when the run has no log file
    assert get(context(run=run_with(no_log)), "/api/run")["progress"] is None
    empty = tmp_path / "empty.csv"
    empty.write_text("", encoding="utf-8")
    assert get(context(run=run_with({**missing, "run_log": str(empty)})), "/api/run")["progress"] is None
