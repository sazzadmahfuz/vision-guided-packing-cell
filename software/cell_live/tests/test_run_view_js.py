"""stationMarks and recentChanges of web/js/run_view.js, run in node (skipped when node is not on PATH).

The file is copied into a temporary folder as an ES module. The rows come from the real run log class
(control/runlog.py), so they have its columns and every value is a text: no browser, no network, no backend.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from cell_live.control.runlog import COLUMNS, RunLog
from cell_live.control.states import BOX_STEPS

LIVE = Path(__file__).resolve().parents[1]
RUN_VIEW = LIVE / "web" / "js" / "run_view.js"
STEPS = [step.value for step in BOX_STEPS]
LABELS = {"PICK_PLACE": "Pick and place", "CLOSE_LID": "Close the lid", "BOX_DONE": "Box done"}
MARK = {"d": "done", "n": "now", ".": ""}
RUNS = {  # name: (the run, its marks from WAIT_BOX to RELEASE_BOX, one letter each, see MARK)
    "first step": ({"state": "WAIT_BOX", "step": "WAIT_BOX"}, "n....."),
    "middle step": ({"state": "PICK_PLACE", "step": "PICK_PLACE"}, "dddn.."),
    "last step": ({"state": "RELEASE_BOX", "step": "RELEASE_BOX"}, "dddddn"),
    "BOX_DONE": ({"state": "BOX_DONE", "step": "BOX_DONE"}, "dddddd"),
    "FAULT at BOX_DONE": ({"state": "FAULT", "step": "BOX_DONE", "fault": "robot alarm"}, "dddddd"),
    "PAUSED in a box": ({"state": "PAUSED", "step": "CLOSE_LID", "pause_reason": "move refused"}, "ddddn."),
    "FAULT in a box": ({"state": "FAULT", "step": "LOOK", "fault": "robot alarm"}, "ddn..."),
    "run over": ({"state": "IDLE", "step": None, "finished": True}, "......"),
    "before the first run, no step": ({"state": "IDLE", "last_arm": None}, "......"),
    "a state, but no step": ({"state": "PICK_PLACE"}, "......"),
    "unknown step": ({"state": "HOMING", "step": "HOMING"}, "......"),
    "no run": (None, "......"),
}
LID_PAUSE = "PAUSED (lid not found or out of reach: lid (0.91) in LOOK at 431 mm) in {}; outputs: DO3 = 1; DO1 = 0"
ESTOP = "software e-stop (not the physical emergency stop)"  # a reason with brackets of its own
TEXTS = {  # event, fault -> the text on the screen
    ("enter PICK_PLACE", ""): "Pick and place",
    ("enter BOX_DONE", ""): "Box done",
    ("enter HOMING", ""): "enter HOMING",  # no label for this code
    ("the arm will enter PICK_PLACE", ""): "the arm will enter PICK_PLACE",
    (LID_PAUSE.format("CLOSE_LID"), ""): LID_PAUSE.format("Close the lid"),  # LOOK in the reason stays
    (LID_PAUSE.format("HOMING"), ""): LID_PAUSE.format("HOMING"),
    ("PAUSED (paused by the operator) in PICK_PLACE", ""): "PAUSED (paused by the operator) in Pick and place",
    (f"FAULT: {ESTOP}; outputs: DO3 = 1", ESTOP): f"FAULT: {ESTOP}; outputs: DO3 = 1",  # its reason is in the text
    ("start refused", "robot alarm 22"): "start refused (robot alarm 22)",
    ("enter CLOSE_LID", "robot alarm 22"): "Close the lid (robot alarm 22)",
    ("  operator: retry ", "  "): "operator: retry",
    ("port 29999 is closed", ""): "port 29999 is closed",  # not a robot command row
}
TIMES = {"82.500": "82.5 s", "0.000": "0.0 s", "82.449": "82.4 s", "": "", "  ": "", "soon": "", "1e999": ""}

PROBE = r"""
import { readFileSync } from "node:fs";
import { recentChanges, stationMarks } from "./run_view.mjs";
const given = JSON.parse(readFileSync("given.json", "utf-8"));
const row = given.rows[0];
const text = (event, fault) => recentChanges([{ ...row, event, fault }], 3, given.labels).map((change) => change.text);
const time = (time_s) => recentChanges([{ ...row, time_s }])[0].time;
const before = JSON.stringify(given.rows);
const recent = recentChanges(given.rows, undefined, given.labels);
const { time_s, ...untimed } = row;
console.log(JSON.stringify({
  marks: Object.fromEntries(Object.entries(given.runs).map(([name, run]) => [name, stationMarks(run, given.steps)])),
  marks_undefined: stationMarks(undefined, given.steps),
  recent, unchanged: JSON.stringify(given.rows) === before,
  limits: [0, 1, 2, 20].map((limit) => recentChanges(given.rows, limit).length),
  no_labels: recentChanges([{ ...row, event: "enter PICK_PLACE" }])[0].text,
  texts: given.texts.map(([event, fault]) => text(event, fault)),
  dropped: ["", "  ", null, undefined, "port 29999", "port 30003"].map((event) => text(event, "").length),
  times: given.times.map(time), time_missing: recentChanges([untimed])[0].time,
  no_list: [undefined, null, "enter LOOK", { 0: row, length: 1 }].map((events) => recentChanges(events)),
  empty: recentChanges([]), hole: recentChanges([null, row]).length,
}));
"""


def real_rows(folder):
    """The rows of one box, made by the real run log: run.events of GET /api/run, the oldest first."""
    times_s = iter([0.0, 79.0, 80.0, 81.2, 82.5, 82.6, 84.04])
    log = RunLog(folder, 80, "test log, no robot", 3, {}, clock=lambda: next(times_s))
    log.box, log.state = 2, "PICK_PLACE"
    log.event("enter PICK_PLACE")
    log.event("pick 1: card, turn +3 deg")
    log.event("enter CLOSE_LID", state="CLOSE_LID")
    log.event(LID_PAUSE.format("CLOSE_LID"), state="PAUSED")
    log.command(29999, "RobotMode()", "0,{5},RobotMode();")
    log.event(f"FAULT: {ESTOP}; outputs: DO3 = 1", fault=ESTOP, state="FAULT")
    log.close()
    return log.events


@pytest.fixture(scope="module")
def view(tmp_path_factory):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    folder = tmp_path_factory.mktemp("run_view_js")
    rows = real_rows(folder / "log")
    assert all(tuple(row) == COLUMNS and all(isinstance(value, str) for value in row.values()) for row in rows)
    given = {"rows": rows, "steps": STEPS, "labels": LABELS, "times": list(TIMES), "texts": list(TEXTS),
             "runs": {name: run for name, (run, _marks) in RUNS.items()}}
    shutil.copyfile(RUN_VIEW, folder / "run_view.mjs")
    (folder / "given.json").write_text(json.dumps(given), encoding="utf-8")
    (folder / "probe.mjs").write_text(PROBE, encoding="utf-8")
    done = subprocess.run([node, "probe.mjs"], cwd=folder, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("name", RUNS)
def test_the_step_decides_the_marks_and_not_the_state(view, name):
    assert view["marks"][name] == [MARK[letter] for letter in RUNS[name][1]]
    assert view["marks_undefined"] == [""] * len(STEPS)


def test_the_last_three_changes_come_newest_first_without_robot_commands(view):
    assert view["recent"] == [
        {"time": "84.0 s", "text": f"FAULT: {ESTOP}; outputs: DO3 = 1"},
        {"time": "82.5 s", "text": LID_PAUSE.format("Close the lid")},
        {"time": "81.2 s", "text": "Close the lid"},
    ]
    assert view["unchanged"]  # run.events keeps its rows and their order
    assert view["limits"] == [0, 1, 2, 5]  # 6 rows, one of them a robot command
    assert view["dropped"] == [0] * 6 and view["hole"] == 1


@pytest.mark.parametrize("given", TEXTS, ids=lambda given: f"{given[0][:30]}|{given[1][:16]}")
def test_the_text_of_a_row(view, given):
    assert view["texts"][list(TEXTS).index(given)] == [TEXTS[given]]
    assert view["no_labels"] == "enter PICK_PLACE"


def test_a_time_is_seconds_with_one_decimal_or_nothing(view):
    assert dict(zip(TIMES, view["times"])) == TIMES
    assert view["time_missing"] == ""


def test_without_a_list_of_rows_there_are_no_changes(view):
    assert view["no_list"] == [[]] * 4 and view["empty"] == []


def test_the_rows_and_the_steps_are_the_ones_the_backend_writes():
    cycle_py = (LIVE / "control" / "cycle.py").read_text(encoding="utf-8")
    for row in ('f"enter {state.value}"', 'f"PAUSED ({self.pause_reason}) in {step.value}; outputs: ', 'f"FAULT: {reason}; outputs: '):
        assert row in cycle_py, row
    assert 'f"port {port}"' in (LIVE / "control" / "runlog.py").read_text(encoding="utf-8")
    assert f'ESTOP = "{ESTOP}"' in (LIVE / "control" / "states.py").read_text(encoding="utf-8")
    steps = re.search(r"export const STEPS = \[([^\]]*)\]", (LIVE / "web" / "js" / "cycle.js").read_text(encoding="utf-8"))
    assert re.findall(r'"([A-Z_]+)"', steps.group(1)) == STEPS
