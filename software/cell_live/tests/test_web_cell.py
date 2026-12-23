"""The Cell screen's browser files, read as text: js/cell.js, its three leaf modules (js/cell_scene.js,
js/cell_draw.js, js/cell_player.js) and css/cell.css. No browser, no network.

The leaf modules are also put into a stand-alone page as they are (the word "export " taken out), so they import
nothing and share no name. The screen only asks (GET) through api.js, shows the backend's own label of the source,
uses theme colours only, and keeps its one frame loop in the player. What sceneAt answers is in test_cell_scene_js.py.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
LEAVES = ("cell_scene.js", "cell_draw.js", "cell_player.js")
JS = {name: (WEB / "js" / name).read_text(encoding="utf-8") for name in (*LEAVES, "cell.js")}
CELL_JS, DRAW_JS, PLAYER_JS = JS["cell.js"], JS["cell_draw.js"], JS["cell_player.js"]
CELL_CSS = (WEB / "css" / "cell.css").read_text(encoding="utf-8")
THEME = (WEB / "css" / "theme.css").read_text(encoding="utf-8")
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
APP_JS = (WEB / "js" / "app.js").read_text(encoding="utf-8")
FILES = {**{f"js/{name}": text for name, text in JS.items()}, "css/cell.css": CELL_CSS}
LINE_CAPS = {"js/cell_scene.js": 150, "js/cell_draw.js": 280, "js/cell_player.js": 120, "js/cell.js": 220, "css/cell.css": 140}
MAY_IMPORT = {"api.js", "ui.js", "cycle.js", "fx.js", *LEAVES}
# The style sheets that had @keyframes or animation before the Cell screen (pinned 2 Dec 2026), and cell.css.
MOVING_CSS = {"layout.css", "patchbay.css", "status.css", "theme.css", "cell.css"}
SET_BY_DRAW = {"--u", "--k", "--run-x", "--run-y"}  # sizes and one step of the belt marks, set by cell_draw.js


def imports(text):
    return set(re.findall(r"^import\b[^;]*?from\s+\"\./([\w-]+\.js)\";", text, flags=re.MULTILINE))


def top_names(text):
    return re.findall(r"^(?:export )?(?:async )?(?:function|const|let|var|class) (\w+)", text, flags=re.MULTILINE)


def test_the_leaf_modules_import_nothing():
    for name in LEAVES:
        assert not re.search(r"^\s*import\b|\bimport\s*\(|\brequire\s*\(", JS[name], flags=re.MULTILINE), name
        assert "api.js" not in JS[name] and "/api/" not in JS[name], f"{name} knows the backend"


def test_the_leaf_modules_export_plainly_and_share_no_name():
    names = []
    for name in LEAVES:
        exports = re.findall(r"^.*\bexport\b.*$", JS[name], flags=re.MULTILINE)
        assert exports and all(re.match(r"export (function|const) \w+", line) for line in exports), (name, exports)
        names += top_names(JS[name])
    twice = sorted({name for name in names if names.count(name) > 1})
    assert not twice, f"declared in two leaf modules (they are put into one page): {twice}"
    for needed in ("sceneAt", "glide", "scaraPoints", "toScreen", "mountStage", "mountPlayer"):
        assert needed in names, needed


def test_the_three_leaf_modules_make_one_plain_script(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    script = "\n".join(re.sub(r"^export ", "", JS[name], flags=re.MULTILINE) for name in LEAVES)
    assert "export" not in re.sub(r"//.*", "", script)
    (tmp_path / "cell_one_page.js").write_text(script, encoding="utf-8")
    done = subprocess.run([node, "--check", "cell_one_page.js"], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr


def test_only_cell_js_imports_and_only_what_it_may():
    assert imports(CELL_JS) <= MAY_IMPORT and {"api.js", *LEAVES} <= imports(CELL_JS), imports(CELL_JS)
    assert re.search(r"^import \{ getJSON \} from \"\./api\.js\";", CELL_JS, flags=re.MULTILINE)  # it only asks
    assert "mountStage(stageHost, { geo, calm })" in CELL_JS  # the stage gets the geometry and the reduced-motion answer
    assert "export function render(root)" in CELL_JS and re.search(r"return \(\) => \{[^}]*player\.destroy\(\);[^}]*stage\.destroy\(\);", CELL_JS)


def test_the_screen_only_asks_and_only_three_paths():
    for name, text in FILES.items():
        assert not re.search(r"\bPOST\b|postJSON|method\s*:", text), name
        assert not re.search(r"\bfetch\(|EventSource|WebSocket|XMLHttpRequest", text), name
    paths = set(re.findall(r"[\"`](/api/[A-Za-z0-9_./-]*)", CELL_JS))
    assert paths == {"/api/cell", "/api/cell/replay/", "/api/logs"}, paths
    assert "getJSON(`/api/cell/replay/${encodeURIComponent(name)}`)" in CELL_JS


def test_only_the_player_has_a_frame_loop_and_it_stops_itself():
    with_loop = sorted(path.name for path in (WEB / "js").glob("*.js") if "requestAnimationFrame" in path.read_text(encoding="utf-8"))
    assert with_loop == ["cell_player.js"]
    asked = re.findall(r"^.*requestAnimationFrame\(.*$", PLAYER_JS, flags=re.MULTILINE)
    assert [line.strip() for line in asked] == ["if (playing || sweeping) frame = requestAnimationFrame(tick);", "frame = requestAnimationFrame(tick);"]
    assert "if (frame) cancelAnimationFrame(frame);" in PLAYER_JS
    assert "if (frame) return;" in PLAYER_JS.split("function wake()", 1)[1].split("}", 1)[0]  # never two loops
    for name in LEAVES:
        assert not re.search(r"\bsetInterval\(|\bsetTimeout\(", JS[name]), name
    assert "[0.5, 1, 2, 4]" in PLAYER_JS and "`${t.toFixed(1)} / ${duration.toFixed(1)} s`" in PLAYER_JS


def test_nothing_glides_for_a_person_who_asked_for_less_motion():
    assert re.search(r"^import \{ calm \} from \"\./fx\.js\";", CELL_JS, flags=re.MULTILINE)
    assert "if (!calm() && geo.moved(from, reply.scene)) player.sweep(" in CELL_JS  # live: a glide only when something moved
    assert "calm() ? geo.sceneAt({ ...timeline, linear: [] }, t) : geo.travelAt(timeline, t)" in CELL_JS  # replay: places jump
    assert 'part.marks.classList.toggle("run", now.running === true && !calm());' in DRAW_JS
    assert DRAW_JS.count('"run"') == 1  # the marks run for no other reason
    assert 'now.running === true ? "RUNNING" : now.running === false ? "STOPPED" : "NOT KNOWN"' in DRAW_JS  # the word is always there


def test_the_running_marks_are_the_only_new_motion_in_the_style_sheets():
    moving = {path.name for path in (WEB / "css").glob("*.css") if re.search(r"@keyframes|animation", path.read_text(encoding="utf-8"))}
    assert moving == MOVING_CSS, moving
    rules = re.sub(r"/\*.*?\*/", "", CELL_CSS, flags=re.DOTALL)
    assert re.findall(r"@keyframes ([\w-]+)", rules) == ["cell-belt-run"]
    assert re.findall(r"([^{}]+)\{[^{}]*animation:[^{}]*cell-belt-run[^{}]*\}", rules)[0].strip() == ".belt-marks.run"
    assert re.search(r"@media \(prefers-reduced-motion: reduce\) \{\s*\.belt-marks\.run \{ animation: none; \}\s*\}", rules)
    assert len(re.findall(r"animation\s*:", rules)) == 2 and "transition" not in rules


def test_every_colour_in_cell_css_is_a_theme_variable():
    rules = re.sub(r"/\*.*?\*/", "", CELL_CSS, flags=re.DOTALL)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(", rules)
    named = r"\b(?:white|black|red|green|blue|yellow|orange|grey|gray|transparent|currentcolor)\b"
    for prop, value in re.findall(r"([a-z-]*(?:color|background|border[a-z-]*|outline|shadow|fill|stroke))\s*:\s*([^;}]+)", rules):
        assert not re.search(named, value, flags=re.IGNORECASE), f"{prop}: {value}"
    theme = set(re.findall(r"(--[a-z0-9-]+)\s*:", THEME))
    used = set(re.findall(r"var\((--[a-z0-9-]+)", rules))
    defined_here = dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;}]+)", rules))
    assert set(defined_here) == {"--robot"} and all(re.fullmatch(r"var\(--[a-z0-9-]+\)", value.strip()) for value in defined_here.values())
    assert used - set(defined_here) - SET_BY_DRAW <= theme, used - set(defined_here) - SET_BY_DRAW - theme
    for name in SET_BY_DRAW:
        assert f"{name}: ${{" in DRAW_JS, f"{name} is not set by cell_draw.js"
    for token in ("--m1pro", "--nova2"):  # one colour per robot, in both themes, and a name beside each arm
        assert len(re.findall(rf"^\s*{token}: #[0-9a-f]{{6}};", THEME, flags=re.MULTILINE)) == 2, token
    assert ".cell-svg .robot text.name { fill: var(--robot); }" in CELL_CSS and 'words(row, robot.name, "name")' in DRAW_JS


def test_the_script_files_set_no_colour():
    for name, text in JS.items():
        assert not re.search(r"#[0-9a-fA-F]{6}\b|\b(?:rgba?|hsla?)\(", text), name
        assert not re.search(r"(?:fill|stroke|background|[cC]olor)[\"']?\s*[:=]\s*[\"'`]", text), f"{name} sets a colour itself"
    assert '["http:", "", "www.w3.org", "2000", "svg"].join("/")' in DRAW_JS  # the SVG namespace, in pieces


def test_a_status_is_a_lamp_shape_and_a_word():
    shapes = DRAW_JS.split("function lampShape(", 1)[1].split("\n}\n", 1)[0]
    for state in ("OK", "WARN", "FAIL", "UNKNOWN", "NOT_OBSERVABLE"):
        assert re.search(rf"^\s+{state}: \[", shapes, flags=re.MULTILINE), f"no lamp shape for {state}"
        assert re.search(rf"\b{state}: \"", DRAW_JS.split("const STATE_WORDS", 1)[1].split("\n", 1)[0]), f"no word for {state}"
    assert 'class: "open dashed"' in shapes and '"OLD DATA"' in DRAW_JS  # old data: the dashed ring and its words
    assert re.search(r"^import \{[^}]*\bbadge\b[^}]*\blamp\b[^}]*\} from \"\./ui\.js\";", CELL_JS, flags=re.MULTILINE)
    assert CELL_JS.count("badge(") >= 3 and "empty.replaceChildren(badge(lampState), h(\"p\", {}, words));" in CELL_JS
    for words in ('? "ON" : "OFF") : "NOT OBSERVABLE"', '["FAIL", "FAULT", run.fault]', '["WARN", "PAUSED", run.pause_reason]'):
        assert words in DRAW_JS, words
    assert "alert.replaceChildren(lampIcon(why[0]), `${why[1]}: ${why[2]}`);" in DRAW_JS  # the reason in words


def test_the_label_of_the_source_is_the_backends_text():
    for name, text in FILES.items():
        assert not re.search(r"LIVE: the real cell|REPLAY of|HARDWARE RUN|\bpreview\b", text), f"{name} words a source label itself"
    assert 'stage.setBanner((scene.source || {}).label || "");' in CELL_JS
    assert '(scene.source || {}).label || "");' in CELL_JS.split("head(RUN_LAMP", 1)[1].split("\n", 2)[1]  # the head row shows it too
    assert 'setBanner(text) { banner.textContent = text || ""; banner.classList.toggle("hidden", !text); }' in DRAW_JS
    assert "label" not in DRAW_JS.replace("aria-label", "").replace("const label", "").replace("label.style", "").replace("g.append(label)", "")


def test_the_draft_layout_is_dashed_and_counted():
    assert 'const DRAFT_STATUS = ["ASSUMED", "CONFIRM"];' in DRAW_JS and 'const DRAFT = ["ASSUMED", "CONFIRM"];' in CELL_JS
    assert '(part && DRAFT_STATUS.includes(part.status) ? " unmeasured" : "")' in DRAW_JS
    assert "`DRAFT LAYOUT: ${open} of ${total} parts not measured (drawn dashed)`" in DRAW_JS and "layout.status_counts" in DRAW_JS
    assert re.search(r"\.cell-svg \.unmeasured \{ stroke-dasharray: [^;]+; \}", CELL_CSS)
    assert re.search(r"\.cell-dev\.unmeasured \{ border-left-style: dashed; \}", CELL_CSS)
    for part in ("robot", "belt", "zone", "sensor", "camera", "item"):
        assert re.search(rf"draftClass\({part}\)", DRAW_JS), f"a {part} that is not measured is not dashed"


def test_no_picture_is_said_in_words_and_the_link_opens_a_replay():
    for words in ("`no answer from GET /api/cell: ${errorWords(error)}`", "`GET /api/cell answered without a ${lacks}: ",
                  "`no replay of ${name}: ${errorWords(error)}`", "`no answer from GET /api/logs: ${failed}`", '"asking GET /api/cell"'):
        assert words in CELL_JS, words
    assert 'query.get("log") ? "replay" : "live"' in CELL_JS  # Live unless the link names a log
    assert 'choose(mode, query.get("log") || "", Number(query.get("t")) || 0, query.get("play") === "1");' in CELL_JS
    assert "const LIVE_POLL_MS = 1000;" in CELL_JS and "setInterval(askLive, LIVE_POLL_MS)" in CELL_JS


def test_the_cell_screen_is_in_the_console_for_every_window():
    links = re.findall(r"<a href=\"#/(\w+)\" data-route=\"(\w+)\"([^>]*)>([^<]+)</a>", INDEX)
    names = [route for _hash, route, _rest, _text in links]
    assert names.index("cell") == names.index("show") + 1  # after Live
    cell = next(link for link in links if link[1] == "cell")
    assert cell[0] == "cell" and cell[3] == "Cell" and "data-operator" not in cell[2]
    assert '<link rel="stylesheet" href="/web/css/cell.css">' in INDEX
    screens = re.search(r"const SCREENS = \[([^\]]*)\]", APP_JS).group(1)
    assert '"cell"' in screens and '"cell"' not in re.search(r"const OPERATOR_SCREENS = \[([^\]]*)\]", APP_JS).group(1)


@pytest.mark.parametrize("name", sorted(LINE_CAPS))
def test_the_cell_files_stay_small(name):
    assert FILES[name].count("\n") <= LINE_CAPS[name], f"{name}: {FILES[name].count(chr(10))} lines"
