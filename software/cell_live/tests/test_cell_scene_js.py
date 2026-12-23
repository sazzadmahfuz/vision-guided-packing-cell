"""sceneAt, travelAt, glide and the geometry of web/js/cell_scene.js, run in node (skipped when node is not on PATH).

The file is copied into a temporary folder as an ES module and given a small timeline written here: no browser, no
network, no backend. The scene of a timeline must be the same in the browser and in the backend, so the answers of
sceneAt are also compared with cellview.timeline.scene_at: on the small timeline, and at 6 times of each fixture in
tests/data (numbers within 1e-6). That part is skipped while the Python side or a fixture is not there.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
CELL_SCENE = TESTS.parent / "web" / "js" / "cell_scene.js"
FIXTURES = {"replay": TESTS / "data" / "cell_timeline_fixture.json", "preview": TESTS / "data" / "cell_preview_fixture.json"}
SHARES = (0.0, 0.13, 0.31, 0.5, 0.77, 1.0)  # of duration_s: the 6 sample times of a fixture
TOLERANCE = 1e-6
SMALL_TIMES = (0.5, 1.0, 2.0, 3.0, 3.9, 4.0, 4.5, 5.0, 9.0)


def run_at(state, box=1):
    return {"state": state, "step": state, "words": state.title(), "box": box, "boxes": 2, "pause_reason": "", "fault": ""}


def thing(y_mm):
    return {"id": "candy_1", "type": "candy", "color": None, "x_mm": 200.0, "y_mm": y_mm, "angle_deg": 90, "usable": True, "note": ""}


BELT_RECT = {"x": [150, 255], "y": [-260, 300]}
SMALL = {  # TEST TIMELINE written for this test: not a run, not the cell
    "name": "small", "label": "TEST TIMELINE, not a run", "kind": "replay", "duration_s": 10.0, "notes": ["written for the test"],
    "layout": {"robots": [{"id": "m1pro"}, {"id": "nova2"}], "sensors": [{"id": "s1_box"}],
               "conveyors": [{"id": "object_belt", "rect_mm": BELT_RECT}, {"id": "box_belt", "rect_mm": {"x": [290, 430], "y": [-260, 300]}}]},
    "tracks": {
        "run": [[2.0, run_at("WAIT_BOX")], [6.0, run_at("PICK_PLACE")]],
        "robots.m1pro.pose": [[1.0, [100, 0, 50, 10]], [3.0, [200, 100, 50, 30]], [3.0, [200, 100, 20, 30]], [5.0, [300, 100, 20, 30]]],
        "robots.m1pro.joints": [[1.0, [10, -20]], [3.0, [30, -60]]],
        "robots.m1pro.target": [[2.0, [1, 2, 3]], [4.0, [3, 4, 5]], [4.5, None]],  # numbers, but not named in "linear": it holds
        "robots.m1pro.holding": [[0.0, None], [4.0, "candy"]],  # named in "linear", but no numbers: it holds
        "robots.m1pro.vacuum": [[4.0, "on"]],
        "robots.m1pro.unknown_part": [[0.0, "left out"]],
        "conveyors.object_belt": [[0.0, {"running": False, "words": "stopped", "state": "OK"}], [2.0, {"running": True, "words": "running", "state": "OK"}],
                                  [4.5, {"running": False, "words": "stopped", "state": "OK"}]],
        "objects": [[2.0, [thing(100.0)]], [4.0, [thing(0.0)]], [9.0, [thing(-50.0)]]],
        "empty": [],
    },
    "linear": ["robots.m1pro.pose", "robots.m1pro.joints", "robots.m1pro.holding"],
}

PROBE = r"""
import { readFileSync } from "node:fs";
import { corners, glide, heading, moved, scaraPoints, sceneAt, textDeg, toScreen, travelAt } from "./cell_scene.mjs";
const given = JSON.parse(readFileSync("given.json", "utf-8"));
const a = sceneAt(given.small, 1.0);
const b = sceneAt(given.small, 5.0);
const fixtures = {};
for (const [name, path] of Object.entries(given.fixtures)) {
  const timeline = JSON.parse(readFileSync(path, "utf-8"));
  fixtures[name] = given.shares.map((share) => sceneAt(timeline, timeline.duration_s * share));
}
console.log(JSON.stringify({
  small: given.times.map((t) => sceneAt(given.small, t)), nothing: sceneAt({}, 1.5), fixtures,
  travel: [3.0, 4.2, 6.0].map((t) => travelAt(given.small, t).objects[0].y_mm),
  travel_rest: travelAt(given.small, 3.0).robots.m1pro, same_rest: sceneAt(given.small, 3.0).robots.m1pro,
  half: glide(a, b, 0.5), start: glide(a, b, -1).robots.m1pro.tool_mm, end_is_to: glide(a, b, 1) === b && glide(a, b, 7) === b,
  no_from: glide(null, b, 0.5) === b, moved: [moved(a, b), moved(a, a), moved(null, b), moved(a, { ...a, run: b.run })],
  arm: scaraPoints([0, 0], 0, [200, 200], [82.27, -50.87]), turned_arm: scaraPoints([10, 20], 90, [100, 50], [0, 0]),
  screen: toScreen([120, -30]), headings: [0, 90, -90, 180].map(heading), text: [89, -88, 0, -90, 180, 45, 91].map(textDeg),
  corners: corners([100, 50], [40, 20], 0), corners_90: corners([100, 50], [40, 20], 90),
}));
"""


@pytest.fixture(scope="module")
def answers(tmp_path_factory):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    folder = tmp_path_factory.mktemp("cell_scene_js")
    shutil.copyfile(CELL_SCENE, folder / "cell_scene.mjs")
    given = {"small": SMALL, "times": SMALL_TIMES, "shares": SHARES,
             "fixtures": {name: str(path) for name, path in FIXTURES.items() if path.is_file()}}
    (folder / "given.json").write_text(json.dumps(given), encoding="utf-8")
    (folder / "probe.mjs").write_text(PROBE, encoding="utf-8")
    done = subprocess.run([node, "probe.mjs"], cwd=folder, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def scene(answers, t_s):
    return answers["small"][SMALL_TIMES.index(t_s)]


def test_before_its_first_key_a_track_has_its_first_value(answers):
    early = scene(answers, 0.5)
    assert early["robots"]["m1pro"]["tool_mm"] == [100, 0, 50] and early["robots"]["m1pro"]["r_deg"] == 10
    assert early["robots"]["m1pro"]["joints_deg"] == [10, -20] and early["robots"]["m1pro"]["target_mm"] == [1, 2, 3]
    assert early["run"]["state"] == "WAIT_BOX" and early["objects"][0]["y_mm"] == 100.0
    assert early["robots"]["m1pro"]["vacuum"] == "on"  # the first value, also before its time


def test_a_linear_track_goes_in_a_straight_line_between_two_keys(answers):
    middle = scene(answers, 2.0)["robots"]["m1pro"]
    assert middle["tool_mm"] == pytest.approx([150, 50, 50]) and middle["r_deg"] == pytest.approx(20)
    assert middle["joints_deg"] == pytest.approx([20, -40])
    assert scene(answers, 1.0)["robots"]["m1pro"]["tool_mm"] == [100, 0, 50]  # exactly at a key: the key
    assert scene(answers, 4.0)["robots"]["m1pro"]["tool_mm"] == pytest.approx([250, 100, 20])
    assert scene(answers, 9.0)["robots"]["m1pro"]["tool_mm"] == [300, 100, 20]  # after the last key it holds
    assert scene(answers, 9.0)["robots"]["m1pro"]["joints_deg"] == [30, -60]


def test_two_keys_at_one_time_give_the_later_one(answers):
    assert scene(answers, 3.0)["robots"]["m1pro"]["tool_mm"] == [200, 100, 20]


def test_every_other_track_holds_its_last_value(answers):
    assert scene(answers, 3.0)["robots"]["m1pro"]["target_mm"] == [1, 2, 3]  # numbers, but not in "linear"
    assert scene(answers, 4.0)["robots"]["m1pro"]["target_mm"] == [3, 4, 5] and scene(answers, 4.5)["robots"]["m1pro"]["target_mm"] is None
    assert scene(answers, 3.9)["robots"]["m1pro"]["holding"] is None and scene(answers, 4.0)["robots"]["m1pro"]["holding"] == "candy"
    assert scene(answers, 3.9)["objects"][0]["y_mm"] == 100.0 and scene(answers, 4.0)["objects"][0]["y_mm"] == 0.0
    assert scene(answers, 5.0)["run"]["state"] == "WAIT_BOX" and scene(answers, 9.0)["run"]["state"] == "PICK_PLACE"
    assert scene(answers, 4.5)["conveyors"]["object_belt"]["running"] is False


def test_a_missing_track_gives_the_defaults_of_the_scene_example(answers):
    now = scene(answers, 2.0)
    assert now["robots"]["nova2"] == {"tool_mm": None, "r_deg": None, "joints_deg": None, "target_mm": None, "holding": None,
                                      "vacuum": "off", "action": "", "state": "OK", "old": False}
    assert now["robots"]["m1pro"]["action"] == "" and now["robots"]["m1pro"]["state"] == "OK" and now["robots"]["m1pro"]["old"] is False
    assert "unknown_part" not in now["robots"]["m1pro"]
    assert now["conveyors"]["box_belt"] == {"running": None, "words": "", "state": "UNKNOWN"}
    assert now["sensors"] == {"s1_box": {"active": None, "words": ""}}
    assert now["box"] == {"at_mm": None, "state": "none", "contents": [], "lid": "none", "lid_at_mm": None, "angle_deg": 0}
    assert now["source"] == {"kind": "replay", "label": "TEST TIMELINE, not a run", "notes": ["written for the test"]} and now["t_s"] == 2.0


def test_a_timeline_with_nothing_still_gives_a_whole_scene(answers):
    nothing = answers["nothing"]
    assert nothing["run"] == {"state": "IDLE", "step": "", "words": "", "box": 0, "boxes": 0, "pause_reason": "", "fault": ""}
    assert nothing["robots"] == {} and nothing["conveyors"] == {} and nothing["sensors"] == {} and nothing["objects"] == []
    assert nothing["source"] == {"kind": None, "label": None, "notes": []} and nothing["box"]["state"] == "none"


def test_a_thing_on_a_running_belt_travels_to_its_next_place(answers):
    running, stopped, held = answers["travel"]
    assert running == pytest.approx(50.0)  # halfway from y 100 (2 s) to y 0 (4 s) while the belt runs
    assert held == 0.0 and stopped == pytest.approx(-2.0)  # 4 % of the way to -50, while the belt still ran at 4.2 s
    assert answers["travel_rest"] == answers["same_rest"]  # the arm is as sceneAt gives it


def test_glide_blends_the_places_and_keeps_the_words_of_the_new_scene(answers):
    half = answers["half"]
    assert half["robots"]["m1pro"]["tool_mm"] == pytest.approx([200, 50, 35]) and half["robots"]["m1pro"]["r_deg"] == pytest.approx(20)
    assert half["robots"]["m1pro"]["joints_deg"] == pytest.approx([20, -40])
    assert half["robots"]["m1pro"]["holding"] == "candy" and half["objects"][0]["y_mm"] == pytest.approx(50.0)
    assert half["run"] == scene(answers, 5.0)["run"] and half["t_s"] == 5.0
    assert answers["start"] == [100, 0, 50] and answers["end_is_to"] and answers["no_from"]
    assert answers["moved"] == [True, False, False, False]  # other words alone start no motion


def test_the_geometry_of_the_view(answers):
    assert answers["arm"]["tool"] == pytest.approx([197.6, 302.4], abs=0.05)  # the park joints of the README example
    assert answers["arm"]["elbow"] == pytest.approx([26.9, 198.2], abs=0.05)
    assert answers["turned_arm"]["elbow"] == pytest.approx([10, 120]) and answers["turned_arm"]["tool"] == pytest.approx([10, 170])
    assert answers["screen"] == [-30, 120]  # screen right = +y, screen down = +x
    for found, wanted in zip(answers["headings"], ([0, 1], [1, 0], [-1, 0], [0, -1])):
        assert found == pytest.approx(wanted, abs=1e-9)
    assert answers["text"] == pytest.approx([1, -2, 90, 0, 90, 45, -1])  # along the long side, never upside down
    flat = lambda points: [value for point in points for value in point]  # noqa: E731
    assert flat(answers["corners"]) == pytest.approx(flat([[80, 40], [120, 40], [120, 60], [80, 60]]))  # [along, across], along +x
    assert flat(answers["corners_90"]) == pytest.approx(flat([[110, 30], [110, 70], [90, 70], [90, 30]]))  # along +y


def scene_at_of_the_backend():
    try:
        from cell_live.cellview.timeline import scene_at
    except Exception as error:  # not written yet, or being edited: this part waits for it
        pytest.skip(f"cell_live.cellview.timeline.scene_at cannot be imported: {error}")
    return scene_at


def same(found, wanted, where="scene"):
    """The first difference between the browser's scene and the backend's, '' when there is none."""
    if isinstance(wanted, bool) or isinstance(found, bool) or wanted is None or found is None or isinstance(wanted, str):
        return "" if found == wanted and type(found) is type(wanted) else f"{where}: {found!r} is not {wanted!r}"
    if isinstance(wanted, (int, float)):
        return "" if isinstance(found, (int, float)) and abs(found - wanted) <= TOLERANCE else f"{where}: {found!r} is not {wanted!r}"
    if isinstance(wanted, dict):
        if not isinstance(found, dict) or set(found) != set(wanted):
            return f"{where}: keys {sorted(found) if isinstance(found, dict) else found!r} are not {sorted(wanted)}"
        return next((text for text in (same(found[key], wanted[key], f"{where}.{key}") for key in wanted) if text), "")
    if not isinstance(found, list) or len(found) != len(wanted):
        return f"{where}: {found!r} is not {wanted!r}"
    return next((text for text in (same(a, b, f"{where}[{index}]") for index, (a, b) in enumerate(zip(found, wanted))) if text), "")


def test_the_browser_and_the_backend_give_the_same_scene_of_the_small_timeline(answers):
    scene_at = scene_at_of_the_backend()
    for t_s, found in zip(SMALL_TIMES, answers["small"]):
        assert same(found, json.loads(json.dumps(scene_at(SMALL, t_s))), f"t={t_s}") == ""
    assert same(answers["nothing"], json.loads(json.dumps(scene_at({}, 1.5)))) == ""
    assert same({"a": [1, 2.0000001]}, {"a": [1.0, 2]}) == "" and same({"a": [1, 2.1]}, {"a": [1, 2]}) and same({"a": None}, {"a": 0})


@pytest.mark.parametrize("name", FIXTURES)
def test_the_browser_and_the_backend_give_the_same_scene_of_a_fixture(answers, name):
    if not FIXTURES[name].is_file():
        pytest.skip(f"{FIXTURES[name].name} is not there")
    scene_at = scene_at_of_the_backend()
    timeline = json.loads(FIXTURES[name].read_text(encoding="utf-8"))
    assert len(answers["fixtures"][name]) == 6
    for share, found in zip(SHARES, answers["fixtures"][name]):
        t_s = timeline["duration_s"] * share
        wanted = json.loads(json.dumps(scene_at(timeline, t_s)))
        assert same(found, wanted, f"{name} t={t_s:.3f}") == ""
        assert found["robots"]["m1pro"]["tool_mm"] is not None  # the fixture really has an arm to compare
