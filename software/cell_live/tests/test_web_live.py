"""The Live screen (js/show.js, js/cell_state.js, js/run_view.js, css/show.css) and what it uses from
js/cycle.js and js/vision.js, read as text: no browser, no network.

Every check the backend builds from live_config.json has a place on the screen (a device lamp, a device
sub-line, or a reason to be left off), every pause reason has a next action, and the screen only asks
(GET) through api.js, with theme colours only. What run_view.js answers is in test_run_view_js.py.
"""

import copy
import re
from pathlib import Path

from cell_live.checks import build_checks
from cell_live.live_config import LiveConfig
from cell_live.tests.baseline import v1_cell_config

LIVE = Path(__file__).resolve().parents[1]
WEB = LIVE / "web"
CELL_STATE = (WEB / "js" / "cell_state.js").read_text(encoding="utf-8")
SHOW_JS = (WEB / "js" / "show.js").read_text(encoding="utf-8")
SHOW_CSS = (WEB / "css" / "show.css").read_text(encoding="utf-8")
RUN_VIEW = (WEB / "js" / "run_view.js").read_text(encoding="utf-8")
CYCLE_JS = (WEB / "js" / "cycle.js").read_text(encoding="utf-8")
VISION_JS = (WEB / "js" / "vision.js").read_text(encoding="utf-8")
THEME = (WEB / "css" / "theme.css").read_text(encoding="utf-8")
PATCHBAY = (WEB / "js" / "patchbay.js").read_text(encoding="utf-8")
STATES_PY = (LIVE / "control" / "states.py").read_text(encoding="utf-8")
CELL_V2 = (WEB / "js" / "cell_v2.js").read_text(encoding="utf-8")
SCREEN_FILES = {"js/show.js": SHOW_JS, "js/cell_state.js": CELL_STATE, "js/cell_v2.js": CELL_V2, "js/run_view.js": RUN_VIEW,
                "css/show.css": SHOW_CSS}
KNOWN_GETS = {"/api/run", "/api/vision", "/api/config", "/api/camera.mjpg", "/api/depth.mjpg"}


def built_check_ids():
    """The check ids of the real live_config.json, and of the same file with the box belt on a Dobot output
    (the only way box_belt_do is built). The checks are built, never run: no socket is opened."""
    config = v1_cell_config()  # cell_state.js is the strip of the V1 cell; test_web_v2.py has the V2 one
    raw = copy.deepcopy(config.raw)
    raw["belts"]["box_restart"]["value"] = "dobot_output"
    return {check.id for check in build_checks(config)}, {check.id for check in build_checks(LiveConfig(raw, config.path))}


def quoted(text):
    return re.findall(r"\"([a-z0-9_]+)\"", text)


def device_lists():
    """(lamp check ids, sub-line check ids) of DEVICES in cell_state.js."""
    block = re.search(r"export const DEVICES = \[(.*?)\n\];", CELL_STATE, flags=re.DOTALL).group(1)
    lamps = [name for found in re.findall(r"checks: \[([^\]]*)\]", block) for name in quoted(found)]
    subs = [name for found in re.findall(r"sub: \[([^\]]*)\]", block) for name in quoted(found)]
    return lamps, subs


def left_off():
    block = re.search(r"export const LEFT_OFF = \{(.*?)\n\};", CELL_STATE, flags=re.DOTALL).group(1)
    return dict(re.findall(r"^\s*([a-z0-9_]+): \"([^\"]+)\"", block, flags=re.MULTILINE))


def test_every_built_check_is_on_the_strip_or_left_off_with_a_reason():
    plain, with_box_output = built_check_ids()
    lamps, subs = device_lists()
    off = left_off()
    assert "nova_feedback" in plain and "box_belt_do" in with_box_output  # both builds really ran
    for check_id in plain | with_box_output:
        assert check_id in lamps or check_id in subs or check_id in off, f"{check_id} is not on the Live screen"
    assert all(len(reason) > 20 for reason in off.values()), off
    assert not set(off) & set(lamps + subs), "a check cannot be on the strip and left off"


def test_every_device_check_is_one_the_backend_builds():
    plain, with_box_output = built_check_ids()
    lamps, subs = device_lists()
    unknown = set(lamps + subs + list(left_off())) - plain - with_box_output
    assert not unknown, f"cell_state.js names checks the backend never builds: {unknown}"


def test_the_devices_are_the_six_of_the_cell_and_the_nova_never_blocks_ready():
    names = re.findall(r"name: \"([^\"]+)\"", CELL_STATE)
    assert names == ["M1 Pro", "Nova 2", "Camera", "Object belt", "Box belt", "Vacuum"]
    nova = re.search(r"\{ id: \"nova2\"[^}]*\}", CELL_STATE).group(0)
    assert "needed: false" in nova and 'checks: ["nova_feedback"]' in nova and 'sub: ["nova_readiness"]' in nova
    assert 'unseen: ["the UNO is not connected to this laptop", "the camera confirms the box"]' in CELL_STATE
    assert "bit order CONFIRM; not proof of suction" in CELL_STATE
    assert 'result("OK"' not in CELL_STATE.split("function vacuumState", 1)[1].split("export function", 1)[0]


def pause_reasons():
    """The values of the "# Pause reasons" block of control/states.py (it ends at the first blank line)."""
    block = STATES_PY.split("# Pause reasons", 1)[1].split("\n\n", 1)[0]
    return re.findall(r"^[A-Z_]+ = \"([^\"]+)\"", block, flags=re.MULTILINE)


def test_every_pause_reason_has_a_next_action():
    reasons = pause_reasons()
    assert len(reasons) >= 8 and "paused by the operator" in reasons
    block = re.search(r"export const PAUSE_NEXT = \{(.*?)\n\};", CELL_STATE, flags=re.DOTALL).group(1)
    keys = dict(re.findall(r"^\s*\"([^\"]+)\": \"([^\"]+)\"", block, flags=re.MULTILINE))
    for reason in reasons:
        assert reason in keys and keys[reason], f"no next action for the pause reason {reason!r}"
    assert set(keys) <= set(reasons), "a PAUSE_NEXT key that control/states.py does not have"
    assert "b.length - a.length" in CELL_STATE  # the longest matching reason wins


def test_the_worst_first_order_is_the_one_of_the_cell_map():
    def worst(text):
        return re.findall(r"\"([A-Z_]+)\"", re.search(r"const WORST = \[([^\]]*)\]", text).group(1))

    assert worst(CELL_STATE) == worst(PATCHBAY) == ["FAIL", "WARN", "UNKNOWN", "NOT_OBSERVABLE", "OK"]
    assert "patchbay.js" in CELL_STATE  # says where the order comes from
    assert not re.search(r"^import ", CELL_STATE, flags=re.MULTILINE)  # pure: no page code imported


def test_the_cell_word_order_and_its_lines():
    body = CELL_STATE.split("export function cellState", 1)[1]
    order = [body.index(word) for word in ('"NO CONNECTION"', '"FAULT"', '"PAUSED"', '"RUNNING"', '"NOT READY"', '"READY"')]
    assert order == sorted(order)
    assert "Clear alarm, then Abort" in body and "Resume on the Run screen" in body
    assert "the safety gate on the Run screen decides before Arm" in CELL_STATE
    assert '"IDLE"' in body and "run.finished" in body  # running = not IDLE, PAUSED or FAULT, and not finished


def test_the_screen_only_asks_through_api_js():
    for name in ("js/show.js", "js/cell_state.js", "js/run_view.js"):
        text = SCREEN_FILES[name]
        assert not re.search(r"\bfetch\(|EventSource\(|WebSocket|XMLHttpRequest", text), name
        assert not re.search(r"\bPOST\b|postJSON|method\s*:", text), name
        assert not re.search(r"/api/run/gate|\bgate\(", text), name
    assert re.search(r"^import \{[^}]*\bgetJSON\b[^}]*\} from \"\./api\.js\";", SHOW_JS, flags=re.MULTILINE)


def loaded_by(name):
    """The modules that a page module imports, and the modules that those import."""
    found, to_read = set(), [name]
    while to_read:
        text = (WEB / "js" / to_read.pop()).read_text(encoding="utf-8")
        new = set(re.findall(r"\b(?:from|import)\b\s*\(?\s*[\"'`]\./([\w-]+\.js)[\"'`]", text)) - found
        found |= new
        to_read += new
    return found


def test_no_module_of_the_screen_sends_a_post_except_api_js_and_vision_js():
    modules = loaded_by("show.js")
    assert {"api.js", "cell_state.js", "cycle.js", "depth.js", "fx.js", "run_view.js", "ui.js", "vision.js"} <= modules
    for name in modules - {"api.js", "vision.js"}:
        text = (WEB / "js" / name).read_text(encoding="utf-8")
        assert not re.search(r"\bPOST\b|postJSON|method\s*:", text), name


def test_only_the_vision_screen_has_the_start_camera_button():
    assert re.findall(r"cameraPanel\([^)]*\)", SHOW_JS) == ["cameraPanel({ startButton: false })"]
    assert "const camera = cameraPanel();" in VISION_JS.split("export function render(root)", 1)[1]
    assert "export function cameraPanel({ startButton = true } = {})" in VISION_JS
    start = re.search(r"const start = startButton \? (h\(\"button\".*?) : h\(\"p\", \{\}, \"([^\"]*)\"\);", VISION_JS, flags=re.DOTALL)
    button, hint = start.groups()
    assert hint == "Start the camera on the Vision screen" and '"data-operator": true' in button
    for words in ('"Start camera"', "/api/vision/start"):
        assert VISION_JS.count(words) == button.count(words) == 1, words
    assert ".no-camera button" not in SHOW_CSS  # the button is not made and hidden: it does not exist on Live
    no_camera = VISION_JS.split("function noCamera(", 1)[1]
    assert no_camera.index("if (key === shown) return;") < no_camera.index("content.replaceChildren(")


def test_only_the_vision_screen_saves_a_depth_snapshot():
    route = "/api/depth/snapshot"
    places = [(path.name, path.read_text(encoding="utf-8").count(route)) for path in (WEB / "js").glob("*.js")]
    assert [place for place in places if place[1]] == [("vision.js", 1)]
    screen = VISION_JS.split("export function render(root)", 1)[1]  # cameraPanel, which Live uses too, stands before it
    assert f'postJSON("{route}")' in screen
    button = re.search(r"const save = h\(\"button\", \{([^}]*)\}, \"Save depth snapshot\"\);", screen).group(1)
    assert 'class: "hidden"' in button and '"data-operator": true' in button  # a viewer window never shows it
    answered, failed = screen.split("async function refresh()", 1)[1].split("} catch (error) {", 1)
    assert 'save.classList.toggle("hidden", summary.depth?.available !== true);' in answered
    assert 'save.classList.add("hidden");' in failed.split("\n    }\n", 1)[0]


def test_a_depth_snapshot_is_asked_once_and_its_reply_stays():
    screen = VISION_JS.split("export function render(root)", 1)[1]
    send = screen.split("async function saveSnapshot()", 1)[1].split("async function refresh()", 1)[0]
    steps = ("if (snapshot.running) return;", "running: true, reply: null", "postJSON(", "snapshot.running = false;")
    assert [send.index(step) for step in steps] == sorted(send.index(step) for step in steps)
    assert "save.disabled = snapshot.running;" in screen
    assert "const snapshot = { running: false, reply: null };" in VISION_JS.split("export function", 1)[0]  # kept when the screen is left
    assert "say(" not in send  # say() hides its text after 6 s, and a person copies the folder from this one
    assert "words: reply.message" in send
    assert 'state: "FAIL", words: error.message' in send and "badge(drawn.state)" in screen  # a shape and a word


def test_the_screen_uses_only_known_backend_paths():
    for name, text in SCREEN_FILES.items():
        for path in (found.rstrip(".") for found in re.findall(r"(/api/[A-Za-z0-9_./-]*)", text)):
            assert path in KNOWN_GETS, f"{name}: {path}"


def test_no_banned_words_on_the_screen():
    # "Belt A (candy)" and "Belt B (cards)" are the team's names on the V2 cell (3 Dec 2026); the letter alone stays banned
    banned = re.compile(r"simulat\w*|demo mode|\bmock\w*|\bfake\w*|\bbelt [ab]\b(?! \((?:candy|cards)\))|\bparts? ?[1-5]\b|guide" + r"line"
                        r"|\bstages? [a-d]\b", re.IGNORECASE)
    for name, text in SCREEN_FILES.items():
        assert not banned.findall(text), f"{name}: {banned.findall(text)}"


def test_the_strip_gets_its_marks_from_run_view_js():
    assert re.search(r"^import \{ stationMarks \} from \"\./run_view\.js\";", CYCLE_JS, flags=re.MULTILINE)
    assert "const marks = stationMarks(run, steps);" in CYCLE_JS  # steps: the list of the cell in use (stepsFor)
    assert "STEPS.indexOf(" not in CYCLE_JS  # it is -1 at BOX_DONE, and then the strip had no marks
    assert re.search(r"textContent = marks\[index\] === \"now\" &&", CYCLE_JS)  # the time, only at the current station
    assert not re.search(r"^import\b|\bimport\(|\bdocument\.|\bwindow\.", RUN_VIEW, flags=re.MULTILINE)


def test_the_other_strips_keep_their_heading_and_their_run():
    assert "cycleStrip({ large = false, compact = false, heading = true } = {})" in CYCLE_JS
    assert re.search(r"^ +heading \? h\(\"div\", \{ class: \"cycle-head\" \}.* : null,$", CYCLE_JS, flags=re.MULTILINE)
    assert "function update(run = store.run) {" in CYCLE_JS
    for name, strip in (("overview.js", "cycleStrip({ compact: true })"), ("run.js", "cycleStrip()")):
        text = (WEB / "js" / name).read_text(encoding="utf-8")
        assert f"const strip = {strip};" in text and "strip.update();" in text, name


def test_the_cell_the_strip_and_the_changes_show_the_same_run():
    draw = re.search(r"function draw\(\) \{(.*?)\n  \}", SHOW_JS, flags=re.DOTALL).group(1)
    assert "const run = store.run || seen.run;" in draw and SHOW_JS.count("store.run") == 1
    for call in ("cell.update(cellStateFor(run, ", "strip.update(run);", "changes.update(run, "):
        assert call in draw, call
    assert "const strip = cycleStrip({ compact: true, heading: false });" in SHOW_JS
    assert "boxes.el, strip.el)" in SHOW_JS  # the strip comes after the box progress


def test_the_recent_changes_have_the_step_names_and_say_why_there_are_none():
    assert "const LABELS = { ...STATE_LABELS, ...STEP_LABELS };" in SHOW_JS  # only STATE_LABELS has BOX_DONE
    assert "const CHANGES_SHOWN = 3;" in SHOW_JS and "recentChanges(rows, CHANGES_SHOWN, LABELS)" in SHOW_JS
    assert SHOW_JS.count('"asking GET /api/run"') == 1 and SHOW_JS.count("noRunWords(runCode)") == 2  # shared with the progress panel
    assert '"no log rows yet"' in SHOW_JS and "`only robot commands in the last ${rows.length} log rows`" in SHOW_JS


def test_a_text_that_is_cut_has_its_whole_text_in_a_tooltip():
    assert re.search(r"\.show-change-rows li \{[^}]*white-space: nowrap;[^}]*text-overflow: ellipsis;", SHOW_CSS)
    assert 'h("li", { title: `${time} ${text}`.trim() }' in SHOW_JS
    cut = {found.strip() for found in re.findall(r"^ *(\.show[^{]*)\{[^}]*(?:ellipsis|line-clamp)", SHOW_CSS, flags=re.MULTILINE)}
    assert cut == {".show-lines li.cut", ".show-dev-name", ".show-dev-lines span", ".show-note", ".show-change-rows li"}
    for title in ("el.title = `${cell.word}", "tile.el.title = `${tile.device.name}: ", "note.title = words;"):
        assert title in SHOW_JS, title


def test_the_depth_lines_get_the_quality_and_the_heights():
    calls = re.findall(r"depth\.update\((.*)\);", SHOW_JS)
    assert calls == ["seen.vision.depth, seen.vision.depth_quality, seen.vision.detections", "null, null, []"]


def theme_variables():
    return set(re.findall(r"(--[a-z0-9-]+)\s*:", THEME))


def test_every_colour_in_show_css_is_a_theme_variable():
    rules = re.sub(r"/\*.*?\*/", "", SHOW_CSS, flags=re.DOTALL)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(", rules)
    named = r"\b(?:white|black|red|green|blue|yellow|orange|grey|gray|transparent|currentcolor)\b"
    for prop, value in re.findall(r"([a-z-]*(?:color|background|border[a-z-]*|outline|shadow|fill|stroke))\s*:\s*([^;}]+)", rules):
        assert not re.search(named, value, flags=re.IGNORECASE), f"{prop}: {value}"
    used = set(re.findall(r"var\((--[a-z0-9-]+)", rules))
    defined_here = set(re.findall(r"(--[a-z0-9-]+)\s*:", rules))  # sizes such as the lamp --size
    assert used - defined_here <= theme_variables(), used - defined_here - theme_variables()
    assert defined_here <= {"--size"}, defined_here  # no colour is defined in show.css


def test_no_idle_motion_on_the_screen():
    assert not re.search(r"animation|transition|@keyframes", SHOW_CSS)
    assert "replay(light, \"changed\")" in SHOW_JS  # the lamp rings once, when the cell word changes
    assert "requestAnimationFrame" not in SHOW_JS


def test_the_screen_files_stay_small():
    assert CELL_STATE.count("\n") < 160
    assert SHOW_JS.count("\n") < 220
    assert SHOW_CSS.count("\n") < 140
    assert RUN_VIEW.count("\n") < 80
