"""The two routes of the Cell view through api_routes.handle_get, with small fake contexts. No socket, no robot:
the checks are fixed results and the log is the hand-written fixture (TEST DATA, not a run of the cell)."""

import ast
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from cell_live import api_routes
from cell_live.cellview.layout import LAYOUT_NAMES
from cell_live.poller import Poller
from cell_live.status import OK, CheckResult
from cell_live.tests.cellview_fakes import FIXTURE_LOG, cell_config
from cell_live.tests.web_fakes import FakeVisionService, FixedCheck, context

CELLVIEW = Path(api_routes.__file__).resolve().parent / "cellview"
SOFTWARE = CELLVIEW.parents[1]
FEEDBACK = {"pose_xyzr": [197.6, 302.4, 189.7, -117.6], "digital_outputs_on": [3], "digital_inputs_on": []}
DETECTION = {"type": "candy", "conf": 0.9, "color": "red", "x_robot": 198.4, "y_robot": -46.9, "angle": 89.0, "edge": False,
             "reachable": True}
LOG_NAME = "20261117_120000.csv"


def checked_poller():
    poller = Poller([FixedCheck("dobot_feedback", CheckResult(OK, "fixed test result", data=FEEDBACK)),
                     FixedCheck("object_belt_do3", CheckResult(OK, "fixed test result", data={"channel": 3, "commanded_level": 1}))])
    for check_id in poller.checks:
        poller.check_now(check_id)
    return poller


class FixedRun:
    def __init__(self, run_log, state="PICK_PLACE"):
        self.run_log, self.state = run_log, state

    def status(self):
        return {"state": self.state, "step": self.state, "box": 1, "boxes": 1, "pause_reason": "", "fault": "", "finished": False,
                "run_log": str(self.run_log), "events": [], "last_arm": None}


@pytest.fixture
def logs(tmp_path):
    shutil.copy2(FIXTURE_LOG, tmp_path / LOG_NAME)
    return tmp_path


def test_get_cell_gives_the_layout_in_use_and_the_live_scene(logs):
    vision = FakeVisionService(summary={"state": "OK", "detections": [DETECTION]})
    ctx = context(poller=checked_poller(), config=cell_config(), vision=vision, run=FixedRun(logs / LOG_NAME), logs_dir=logs)
    code, body = api_routes.handle_get(ctx, "/api/cell")
    assert code == 200 and set(body) == {"layout", "scene"} and body["layout"]["name"] == "v1"
    scene = body["scene"]
    assert scene["source"]["kind"] == "live" and scene["robots"]["m1pro"]["tool_mm"] == [197.6, 302.4, 189.7]
    assert scene["robots"]["m1pro"]["joints_deg"] == [82.27, -50.87] and scene["robots"]["m1pro"]["old"] is False
    assert scene["conveyors"]["object_belt"]["running"] is None and "DO3 commanded ON" in scene["conveyors"]["object_belt"]["words"]
    assert scene["objects"][0]["x_mm"] == 198.4 and scene["run"]["state"] == "PICK_PLACE"
    assert scene["box"]["contents"] == ["candy", "card"]  # every row of the active run's log is read, not only the newest
    json.dumps(body)
    draft = context(poller=checked_poller(), config=cell_config(cell__layout="v2_draft"))
    code, body = api_routes.handle_get(draft, "/api/cell")
    assert code == 200 and body["layout"]["name"] == "v2_draft" and set(body["scene"]["robots"]) == {"m1pro", "nova2"}
    assert body["scene"]["robots"]["nova2"]["state"] == "UNKNOWN" and body["scene"]["robots"]["nova2"]["tool_mm"] is None


def test_a_context_without_some_parts_still_answers():
    bare = context()  # tests/web_fakes.py: no run, no vision, no settings store, no logs folder; one FAIL check
    code, body = api_routes.handle_get(bare, "/api/cell")
    assert code == 200 and body["layout"]["name"] in LAYOUT_NAMES  # live_config.json as it is on disk
    assert all(arm["tool_mm"] is None for arm in body["scene"]["robots"].values()) and body["scene"]["objects"] == []
    assert body["scene"]["run"]["state"] == "IDLE" and body["scene"]["box"]["state"] == "none"
    assert api_routes.handle_get(bare, f"/api/cell/replay/{LOG_NAME}") is None  # no logs folder: the route is not there
    store = SimpleNamespace(config_source=lambda: cell_config(cell__layout="v2_draft"))
    code, body = api_routes.handle_get(context(config_store=store), "/api/cell")  # settings only through the store
    assert code == 200 and body["layout"]["name"] == "v2_draft"
    idle = context(run=FixedRun("no_such_log.csv", state="IDLE"), vision=FakeVisionService(summary={"state": "NOT_OBSERVABLE"}))
    assert api_routes.handle_get(idle, "/api/cell")[0] == 200
    lost_log = context(run=FixedRun("no_such_log.csv"), config=cell_config())  # an active run whose log file is gone
    code, body = api_routes.handle_get(lost_log, "/api/cell")
    assert code == 200 and body["scene"]["box"]["at_mm"] == [349.6, 38.7] and body["scene"]["box"]["contents"] == []
    assert api_routes.handle_get(bare, "/api/cell/more") is None and api_routes.handle_get(bare, "/api/cell/replay") is None


def test_a_layout_that_cannot_be_loaded_is_an_error_in_words_not_a_crash():
    code, body = api_routes.handle_get(context(config=cell_config(cell__layout="v9")), "/api/cell")
    assert code == 500 and "unknown layout 'v9'" in body["error"]


def test_get_cell_replay_gives_the_timeline_of_one_log(logs):
    ctx = context(config=cell_config(cell__layout="v2_draft"), logs_dir=logs)
    code, timeline = api_routes.handle_get(ctx, f"/api/cell/replay/{LOG_NAME}")
    assert code == 200 and timeline["kind"] == "replay" and timeline["name"] == "20261117_120000"
    assert timeline["label"] == "REPLAY of 20261117_120000 (not a HARDWARE RUN log)"  # the fixture's first line says TEST DATA
    assert timeline["layout"]["name"] == "v1"  # the logs were recorded in the V1 cell, whatever layout is in use now
    assert timeline["duration_s"] == 44.68 and timeline["rows_read"] == 63 and "robots.m1pro.joints" in timeline["tracks"]
    assert timeline["tracks"]["box"][-1][1]["contents"] == ["candy", "card"]
    json.dumps(timeline)


@pytest.mark.parametrize("name", ["20261117_999999.csv", "notes.csv", "..%2F..%2Flive_config.json", "20261117_120000.csv.bak", "run.txt"])
def test_an_unknown_or_bad_log_name_is_404(logs, name):
    (logs / "notes.csv").write_text("time_s,event\n", encoding="utf-8")
    code, body = api_routes.handle_get(context(logs_dir=logs), f"/api/cell/replay/{name}")
    assert code == 404 and set(body) == {"error"} and body["error"]


def test_a_log_that_cannot_be_read_is_404(logs):
    (logs / "20261117_130000.csv").write_bytes(b"# HARDWARE RUN\ntime_s,event\n\xff\xfe\n")
    code, body = api_routes.handle_get(context(logs_dir=logs), "/api/cell/replay/20261117_130000.csv")
    assert code == 404 and "cannot be read" in body["error"]


def test_cellview_imports_neither_the_robot_link_nor_the_robot_session():
    sources = sorted(CELLVIEW.glob("*.py"))
    assert {path.name for path in sources} >= {"api.py", "layout.py", "live_scene.py", "replay.py", "preview.py", "timeline.py", "arm.py"}
    for path in sources:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imported = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
        imported += [f"{node.module or ''}.{alias.name}" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for alias in node.names]
        assert not [name for name in imported if "dobot_link" in name or "robot_session" in name or name.split(".")[0] == "socket"], path.name
    code = ("import sys, cell_live.cellview.api, cell_live.cellview.preview; "
            "print(sorted(name for name in sys.modules if 'dobot_link' in name or 'robot_session' in name))")
    loaded = subprocess.run([sys.executable, "-c", code], cwd=SOFTWARE, capture_output=True, text=True, timeout=60)
    assert loaded.returncode == 0 and loaded.stdout.strip() == "[]", loaded.stderr  # nothing that opens a robot socket is loaded


def test_the_routes_are_in_the_header_of_api_routes():
    assert "GET  /api/cell " in api_routes.__doc__ and "GET  /api/cell/replay/<file>" in api_routes.__doc__
