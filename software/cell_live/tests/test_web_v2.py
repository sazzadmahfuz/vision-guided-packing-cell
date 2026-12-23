"""The console's screens for the V2 cell: the device strip (js/cell_v2.js) and the cell map (TOPOLOGY_V2 in
js/patchbay.js) against the rows the backend builds for it. Read as text, and cell_v2.js also run in node
(skipped when node is not on PATH). No browser, no network, no hardware."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from cell_live.checks import build_checks
from cell_live.tests.cellview_fakes import cell_config

WEB = Path(__file__).resolve().parents[1] / "web"
CELL_V2 = (WEB / "js" / "cell_v2.js").read_text(encoding="utf-8")
PATCHBAY = (WEB / "js" / "patchbay.js").read_text(encoding="utf-8")
PATCHBAY_CSS = (WEB / "css" / "patchbay.css").read_text(encoding="utf-8")
SHOW_JS = (WEB / "js" / "show.js").read_text(encoding="utf-8")
BUILT = [check.id for check in build_checks(cell_config(cell__layout="v2_draft"))]  # built, never run: no socket is opened
V2_TABLE = PATCHBAY.split("export const TOPOLOGY_V2 = {", 1)[1].split("\n};", 1)[0]
LEFT_OFF = {"robodk"}  # a program on this laptop, not a device: off the strip on the V1 cell too (cell_state.js)

PROBE = r"""
import { DEVICES_V2, V2_RUN, cellStateFor, devicesFor, isV2 } from "./cell_v2.mjs";
import { HAND_STEPS_V2, PAUSE_NEXT_V2, STATE_LABELS_V2, STEPS_V2, STEP_LABELS_V2, STEP_WORDS_V2 } from "./cycle_v2.js";
import { DEVICES, deviceState } from "./cell_state.mjs";
const ok = (detail, data) => ({ state: "OK", detail, data });
const unset = (detail) => ({ state: "NOT_OBSERVABLE", detail });
const v1 = new Map(Object.entries({ dobot_dashboard: ok("mode ENABLE"), object_belt_do3: ok("DO3") }));
function v2(changes = {}) {
  const rows = { dobot_dashboard: ok("mode ENABLE"), dobot_feedback: ok("packet OK", { digital_outputs_on: [] }),
    nova_feedback: ok("mode 5"), nova_readiness: { state: "WARN", detail: "read only" }, camera: ok("camera opens"),
    vision_model: ok("model loads"), calib3d_m1: ok("mean error 1.20 mm"), calib3d_nova: ok("mean error 1.40 mm") };
  for (const id of ["long_run", "long_dir", "belt_a_run", "belt_a_dir", "belt_b_run", "belt_b_dir", "sensor_nova", "sensor_m1"]) rows[id] = ok(id);
  return new Map(Object.entries({ ...rows, ...changes }));
}
const vision = { state: "OK", camera: { frame_age_s: 0.2 }, frame_max_age_s: 2.0 };
const extras = { vision, config: { entries: [{ section: "dobot", key: "vacuum_do", value: 1 }] }, configCode: 200, runCode: 200 };
const idle = { state: "IDLE" };
const wired = v2({ long_run: unset("v2.long_robot and v2.long_run_do not set"), calib3d_nova: { state: "FAIL", detail: "not calibrated yet" } });
console.log(JSON.stringify({
  which: [isV2(v1), isV2(v2()), devicesFor(v1) === DEVICES, devicesFor(v2()) === DEVICES_V2],
  run_words: V2_RUN,
  steps: STEPS_V2, hand: HAND_STEPS_V2, pause_reasons: Object.keys(PAUSE_NEXT_V2),
  labelled: [STEP_LABELS_V2, STEP_WORDS_V2, STATE_LABELS_V2].map((labels) => Object.keys(labels)),
  by_hand: cellStateFor({ state: "PAUSED", step: "NOVA_PLACE_CANDY", pause_reason: "by hand: put the 2 candies into the box" }, v2(), true, extras),
  by_operator: cellStateFor({ state: "PAUSED", step: "BOX_TO_M1", pause_reason: "paused by the operator" }, v2(), true, extras).lines[1],
  running: cellStateFor({ state: "FEED_CARD", step: "FEED_CARD", box: 1, boxes: 2 }, v2(), true, { ...extras, labels: STATE_LABELS_V2 }),
  all_ok: cellStateFor(idle, v2(), true, extras),
  wired: cellStateFor(idle, wired, true, extras),
  v1_untouched: cellStateFor(idle, v1, true, extras).lines[0],
  no_connection: cellStateFor(idle, v2(), false, extras).word,
  fault: cellStateFor({ state: "FAULT", fault: "robot alarm" }, v2(), true, extras).word,
  long: deviceState(DEVICES_V2.find((device) => device.id === "long_conveyor"), wired, extras),
  camera: deviceState(DEVICES_V2.find((device) => device.id === "camera"), wired, extras),
}));
"""


def quoted(text):
    return re.findall(r"\"([a-z0-9_]+)\"", text)


def strip_lists():
    block = re.search(r"export const DEVICES_V2 = \[(.*?)\n\];", CELL_V2, flags=re.DOTALL).group(1)
    lamps = [name for found in re.findall(r"checks: \[([^\]]*)\]", block) for name in quoted(found)]
    subs = [name for found in re.findall(r"sub: \[([^\]]*)\]", block) for name in quoted(found)]
    return block, lamps, subs


def test_every_v2_row_has_one_place_on_the_strip():
    block, lamps, subs = strip_lists()
    assert sorted(lamps + subs + sorted(LEFT_OFF)) == sorted(BUILT), "strip and backend must name the same rows, each once"
    assert re.findall(r"name: \"([^\"]+)\"", block) == [
        "M1 Pro (Robot B)", "Nova 2 (Robot A)", "Camera D435", "Long conveyor", "Belt A (candy)", "Belt B (cards)", "Box sensors", "Vacuum"]
    nova = re.search(r"\{ id: \"nova2\"[^}]*\}", block).group(0)
    assert "needed: true" in nova  # the V2 cell cannot work without it; on the V1 cell it never blocked READY
    assert 'checks: ["camera", "vision_model", "calib3d_m1", "calib3d_nova"]' in block


def test_every_v2_row_has_one_port_on_the_cell_map():
    ports = re.findall(r"\[\"([a-z0-9_]+)\", \"[^\"]+\"\]", V2_TABLE.split("cables:", 1)[0])
    assert sorted(ports) == sorted([*BUILT, "backend"])
    from_pc = re.findall(r"\{ id: \"([a-z0-9_]+)\", from: \[\"pc\"\]", V2_TABLE)
    assert from_pc == ["dobot_dashboard", "dobot_feedback", "camera", "nova_feedback", "nova_readiness"]
    owned = re.findall(r"\[\"(?:beltb|long|belta)\", \"([a-z0-9_]+)\"\]", V2_TABLE.split("owned:", 1)[1])
    assert owned == ["belt_b_run", "belt_b_dir", "long_run", "long_dir", "sensor_nova", "sensor_m1", "belt_a_run", "belt_a_dir"]
    # the robot of such a cable comes from the row (data.robot), never from this file: it is a lab setting
    assert 'const ROBOT_NODE = { m1pro: "dobot", nova2: "nova" };' in PATCHBAY and ".data || {}).robot]" in PATCHBAY
    assert 'export const topologyFor = (components) => (components.has("long_run") ? TOPOLOGY_V2 : TOPOLOGY);' in PATCHBAY
    assert 'grid-template-areas: "pc . dobot . beltb" "pc . cam . long" "pc . nova . belta"' in PATCHBAY_CSS  # each robot beside its belt


def test_the_show_screen_asks_for_the_cell_in_use():
    assert 'import { cellStateFor, devicesFor } from "./cell_v2.js";' in SHOW_JS
    assert "if (devicesFor(components) !== devices) build(devicesFor(components));" in SHOW_JS
    assert "cell.update(cellStateFor(run, store.components, store.connected, extras));" in SHOW_JS


def test_the_v2_file_is_small_asks_nothing_and_names_the_belts_in_full():
    assert CELL_V2.count("\n") < 60 and "fetch(" not in CELL_V2 and "/api/" not in CELL_V2 and "document" not in CELL_V2
    for text in (CELL_V2, V2_TABLE):
        assert not re.findall(r"\bbelt [ab]\b(?! \((?:candy|cards)\))", text, flags=re.IGNORECASE)  # never the letter alone


@pytest.fixture(scope="module")
def states(tmp_path_factory):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    folder = tmp_path_factory.mktemp("cell_v2_js")
    shutil.copyfile(WEB / "js" / "cell_state.js", folder / "cell_state.mjs")
    (folder / "cell_v2.mjs").write_text(CELL_V2.replace('"./cell_state.js"', '"./cell_state.mjs"'), encoding="utf-8")
    shutil.copyfile(WEB / "js" / "cycle_v2.js", folder / "cycle_v2.js")
    (folder / "package.json").write_text('{"type": "module"}', encoding="utf-8")  # cycle_v2.js keeps its name: it is a module
    (folder / "probe.mjs").write_text(PROBE, encoding="utf-8")
    done = subprocess.run([node, "probe.mjs"], cwd=folder, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_rows_the_backend_sends_choose_the_cell(states):
    assert states["which"] == [False, True, True, True]
    assert states["v1_untouched"] == "every device a run needs is OK"  # the V1 cell keeps the words of cell_state.js


GATE_WORDS = "the safety gate on the Run screen decides before Arm"


def test_the_v2_cell_is_ready_when_its_own_devices_are_and_says_what_its_run_does(states):
    assert states["run_words"] == "the run drives the three conveyors: the arms stand still, their steps are done by hand"
    assert states["all_ok"] == {"state": "OK", "word": "READY", "lines": ["every device row is OK", states["run_words"], GATE_WORDS], "cut": []}
    wired = states["wired"]
    assert wired["state"] == "WARN" and wired["word"] == "NOT READY" and wired["lines"] == [
        "not OK: Camera D435 (FAIL), Long conveyor (NOT OBSERVABLE)", states["run_words"], GATE_WORDS]
    assert GATE_WORDS in (WEB / "js" / "cell_state.js").read_text(encoding="utf-8")  # the same words as on the V1 cell
    assert states["no_connection"] == "NO CONNECTION" and states["fault"] == "FAULT"  # those words stay as on the V1 cell


def test_a_device_lamp_is_the_worst_of_its_rows(states):
    assert states["long"]["state"] == "NOT_OBSERVABLE" and states["long"]["lines"] == ["v2.long_robot and v2.long_run_do not set"]
    assert states["camera"]["state"] == "FAIL" and states["camera"]["lines"][0] == "not calibrated yet"


def test_the_small_conveyor_switches_ask_the_backend_and_are_for_the_operator_only():
    from cell_live.api_routes import V2_BELT_ACTIONS

    switches = (WEB / "js" / "v2_belts.js").read_text(encoding="utf-8")
    run_js = (WEB / "js" / "run.js").read_text(encoding="utf-8")
    paths = re.findall(r"path: \"(belt-[ab])\"", switches)
    assert {f"{path}-{action}" for path in paths for action in ("stop", "run")} == set(V2_BELT_ACTIONS)
    for action in ("stop", "run"):
        assert f"send(`/api/run/${{belt.path}}-{action}`, {{}}, button)" in switches
    assert "fetch(" not in switches and 'store.components.has("long_run")' in switches
    # every button is made by key(): locked in viewer mode like every run control
    assert switches.count('"data-operator": true') == 1 and switches.count("key(") == 6 and switches.count('h("button"') == 1
    # the output test: one output and one level per press, to the one path that control/idle_stop.py answers
    from cell_live.api_routes import V2_OUTPUT_TEST
    from cell_live.control.v2_outputs import OUTPUTS
    rows = re.search(r"const OUTPUTS = \[([^\]]*)\]", switches).group(1)
    assert set(re.findall(r"\"([a-z_]+)\"", rows)) | {"long_speed"} == set(OUTPUTS)
    assert switches.count(f'"/api/run/{V2_OUTPUT_TEST}"') == 2 and "{ output: id, value }" in switches
    # the long conveyor: a Stop (14 Dec 2026) and a Run (16 Dec 2026), each to the one path idle_stop answers
    from cell_live.api_routes import V2_LONG_RUN, V2_LONG_STOP
    assert switches.count(f'key("Stop", "danger", (button) => send("/api/run/{V2_LONG_STOP}", {{}}, button))') == 1
    assert switches.count(f'key("Run", "", (button) => send("/api/run/{V2_LONG_RUN}", {{}}, button))') == 1 and '"Long conveyor"' in switches
    assert '{ output: "long_speed", value: Number(volts.value) }' in switches and "nova.teacher_approval" in switches
    assert "const v2 = belts.update();" in run_js and "belts.el" in run_js
    # on the V2 cell the V1 belt button, the speed percent and the lid choice give way: its run moves no arm
    assert "for (const part of [beltButton, speedField, openField]) part.classList.toggle(\"hidden\", v2);" in run_js
    for word in ("DOExecute", "MovJ", "MovL", "EnableRobot"):  # the page names no robot command
        assert word not in switches


def test_the_screens_know_the_steps_and_pause_reasons_of_the_v2_run(states):
    from cell_live.control import v2_states

    assert states["steps"] == [step.value for step in v2_states.V2_STEPS]
    assert states["hand"] == ["NOVA_PLACE_CANDY", "M1_PLACE_CARD", "M1_CLOSE_LID"]
    assert all(sorted(keys) == sorted(states["steps"]) for keys in states["labelled"])  # a label, words and a state word for each
    reasons = [v2_states.BY_HAND, v2_states.BOX_NOT_AT_NOVA, v2_states.BOX_NOT_AT_M1, v2_states.CANDY_MISSING, v2_states.CARD_MISSING,
               v2_states.BOX_DID_NOT_LEAVE]
    assert states["pause_reasons"] == reasons


def test_a_pause_of_the_v2_run_says_what_to_do_next(states):
    by_hand = states["by_hand"]
    assert by_hand["word"] == "PAUSED" and by_hand["lines"] == [
        "by hand: put the 2 candies into the box", "do this step by hand; Resume then goes on with the next step", "Resume on the Run screen"]
    assert states["by_operator"] == (WEB / "js" / "cell_state.js").read_text(encoding="utf-8").split('"paused by the operator": "')[1].split('"')[0]
    assert states["running"]["word"] == "RUNNING" and states["running"]["lines"] == ["Feeding a card", "box 1 of 2"]


def test_the_strip_and_the_run_screen_serve_the_v2_run():
    cycle = (WEB / "js" / "cycle.js").read_text(encoding="utf-8")
    run_js = (WEB / "js" / "run.js").read_text(encoding="utf-8")
    assert 'export const stepsFor = (components) => (components.has("long_run") ? STEPS_V2 : STEPS);' in cycle
    assert "if (stepsFor(store.components) !== steps) build(stepsFor(store.components));" in cycle
    assert "belt.replaceChildren(...stations);" in cycle  # the stations are rebuilt only when the cell changes
    for labels in ("STEP_LABELS_V2", "STEP_WORDS_V2", "STATE_LABELS_V2"):
        assert f"...{labels}," in cycle
    assert "strip.el.classList.toggle" not in run_js + (WEB / "js" / "overview.js").read_text(encoding="utf-8")  # shown on both cells
    assert "resumeButton.title = v2 ? RESUME_V2 : RESUME_V1;" in run_js and "goes on with the next step" in run_js
    assert "grid-auto-flow: column" in (WEB / "css" / "screens.css").read_text(encoding="utf-8")  # six stations or eight
