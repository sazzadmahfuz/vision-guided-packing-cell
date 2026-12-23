"""cellState, deviceState and pauseNext of web/js/cell_state.js, run in node (skipped when node is not on PATH).

The file is copied into a temporary folder as an ES module and given fixed answers of the backend: no browser,
no network, no backend. test_web_live.py reads the same file as text; this test runs it.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

CELL_STATE = Path(__file__).resolve().parents[1] / "web" / "js" / "cell_state.js"
GATE = "the safety gate on the Run screen decides before Arm"
SETTINGS_REASON = "camera.index is not set (CONFIRM): set it in Settings"  # the form of vision_service.camera_reason

PROBE = r"""
import { DEVICES, cellState, deviceState, pauseNext } from "./cell_state.mjs";
const ok = (detail, data) => ({ state: "OK", detail, data });
function components(changes = {}) {
  return new Map(Object.entries({
    dobot_dashboard: ok("mode ENABLE"), dobot_feedback: ok("packet OK", { digital_outputs_on: [1, 3, 16] }),
    camera: ok("camera opens"), vision_model: ok("model loads"), calibration: ok("calibration read"),
    object_belt_do3: ok("DO3 at the run level"), object_belt_dir: ok("DO4 forward"), object_belt_power: ok("DO16 on"),
    box_belt_nano: { state: "NOT_OBSERVABLE", detail: "not connected to this PC" },
    nova_feedback: { state: "FAIL", detail: "no answer" }, nova_readiness: { state: "WARN", detail: "read only" },
    ...changes,
  }));
}
const vision = { state: "OK", camera: { frame_age_s: 0.2 }, frame_max_age_s: 2.0 };
const config = { entries: [{ section: "dobot", key: "vacuum_do", value: 1 }] };
const extras = (more = {}) => ({ vision, config, configCode: 200, runCode: 200, labels: { PICK_PLACE: "Pick and place" }, ...more });
const device = (id) => DEVICES.find((item) => item.id === id);
const idle = { state: "IDLE" };
console.log(JSON.stringify({
  ready: cellState(idle, components(), true, extras()),
  ready_after_fault: cellState({ state: "IDLE", finished: true, fault: "SOFTWARE STOP pressed" }, components(), true, extras()),
  m1_down: cellState(idle, components({ dobot_dashboard: { state: "FAIL", detail: "alarm 22" } }), true, extras()),
  no_connection: cellState({ state: "FAULT", fault: "robot alarm" }, components(), false, extras()),
  fault: cellState({ state: "FAULT", fault: "robot alarm" }, components(), true, extras()),
  paused: cellState({ state: "PAUSED", pause_reason: "object missing: card 1" }, components(), true, extras()),
  running: cellState({ state: "PICK_PLACE", step: "PICK_PLACE", step_elapsed_s: 3.6, box: 2, boxes: 3 }, components(), true, extras()),
  pause_next: pauseNext("object missing: card 1"),
  pause_unknown: pauseNext("something new"),
  box_belt: deviceState(device("box_belt"), components(), extras()),
  vacuum: deviceState(device("vacuum"), components(), extras()),
  vacuum_off: deviceState(device("vacuum"), components({ dobot_feedback: ok("packet OK", { digital_outputs_on: [3] }) }), extras()),
  camera_settings: deviceState(device("camera"), components(), extras({ vision: { state: "NOT_OBSERVABLE", reason: process.argv[2] } })),
  camera_idle: deviceState(device("camera"), components(), extras({ vision: { state: "NOT_OBSERVABLE", reason: "" } })),
}));
"""


@pytest.fixture(scope="module")
def states(tmp_path_factory):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    folder = tmp_path_factory.mktemp("cell_state_js")
    shutil.copyfile(CELL_STATE, folder / "cell_state.mjs")
    (folder / "probe.mjs").write_text(PROBE, encoding="utf-8")
    done = subprocess.run([node, "probe.mjs", SETTINGS_REASON], cwd=folder, capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_ready_while_the_nova_2_fails_and_the_box_belt_is_not_seen(states):
    ready = states["ready"]
    assert (ready["state"], ready["word"]) == ("OK", "READY")
    assert ready["lines"] == ["every device a run needs is OK", GATE] and ready["cut"] == []


def test_a_finished_run_with_a_fault_says_so_and_only_that_line_is_cut(states):
    ready = states["ready_after_fault"]
    assert ready["word"] == "READY"
    assert ready["lines"] == ["every device a run needs is OK", "the last run ended with a fault: SOFTWARE STOP pressed", GATE]
    assert ready["cut"] == [1]


def test_not_ready_names_only_the_m1_pro(states):
    blocked = states["m1_down"]
    assert (blocked["state"], blocked["word"]) == ("WARN", "NOT READY")
    assert blocked["lines"] == ["not OK: M1 Pro (FAIL)", GATE] and blocked["cut"] == [0]


def test_no_connection_ranks_over_a_fault(states):
    assert (states["no_connection"]["state"], states["no_connection"]["word"]) == ("FAIL", "NO CONNECTION")
    assert states["no_connection"]["cut"] == []
    fault = states["fault"]
    assert fault["word"] == "FAULT" and fault["lines"][0] == "robot alarm" and fault["cut"] == [0]
    assert "Clear alarm, then Abort" in fault["lines"][1]


def test_paused_gives_the_reason_the_next_action_and_resume(states):
    paused = states["paused"]
    assert (paused["state"], paused["word"]) == ("WARN", "PAUSED")
    assert paused["lines"] == ["object missing: card 1", states["pause_next"], "Resume on the Run screen"]
    assert paused["cut"] == [0]  # the reason may be cut; the next action and Resume never are
    assert states["pause_next"] == "put the item back in the pick area (Resume takes new pictures first), or Skip box"
    assert states["pause_unknown"] == "see Help: PAUSED, for this reason"


def test_running_shows_the_step_and_the_box(states):
    running = states["running"]
    assert (running["state"], running["word"]) == ("OK", "RUNNING")
    assert running["lines"] == ["Pick and place (4 s in this step)", "box 2 of 3"]


def test_the_box_belt_unseen_text_is_two_whole_lines(states):
    box_belt = states["box_belt"]
    assert box_belt["state"] == "NOT_OBSERVABLE"
    assert box_belt["lines"] == ["the UNO is not connected to this laptop", "the camera confirms the box"]


def test_the_vacuum_is_never_ok_and_says_the_commanded_level(states):
    for name, level in (("vacuum", "ON"), ("vacuum_off", "OFF")):
        vacuum = states[name]
        assert vacuum["state"] == "NOT_OBSERVABLE", vacuum
        assert vacuum["lines"] == [f"DO1 commanded {level}", "bit order CONFIRM; not proof of suction"]


def test_arm_starts_the_camera_only_when_it_is_simply_not_started(states):
    settings = states["camera_settings"]["lines"]
    assert f"no live picture: {SETTINGS_REASON}" in settings
    assert not any("Arm starts it" in line for line in settings)
    assert "no live picture: camera not started (Arm starts it)" in states["camera_idle"]["lines"]
