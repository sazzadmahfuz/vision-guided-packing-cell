"""Timelines and the scene at one instant (cellview/timeline.py): tracks hold, linear tracks go in a straight line."""

import json

from cell_live.cellview.timeline import BOX_NONE, RUN_NONE, RUN_WORDS, Timeline, new_robot, run_value, scene_at, value_at
from cell_live.control.states import CycleState


def small_timeline():
    timeline = Timeline()
    timeline.set("run", 0.0, run_value("IDLE"))
    timeline.set("run", 2.0, run_value("PICK_PLACE", "PICK_PLACE", 1, 2))
    timeline.ramp("robots.m1pro.pose", [[1.0, [200.0, 0.0, 100.0, -90.0]], [3.0, [300.0, 100.0, 50.0, -180.0]]])
    timeline.ramp("robots.m1pro.joints", [[1.0, [10.0, -100.0]], [3.0, [30.0, -60.0]]])
    timeline.set("robots.m1pro.holding", 0.0, None)
    timeline.set("robots.m1pro.holding", 2.5, "candy")
    timeline.set("conveyors.object_belt", 0.0, {"running": False, "words": "stopped", "state": "OK"})
    timeline.set("sensors.s1_box", 0.0, {"active": None, "words": "not connected"})
    timeline.set("box", 1.5, dict(BOX_NONE, at_mm=[349.6, 38.7], state="open"))
    timeline.set("objects", 0.5, [{"id": "candy_1", "type": "candy", "x_mm": 198.4, "y_mm": -46.9}])
    return timeline.to_dict(name="small", label="REPLAY of small (not a HARDWARE RUN log)", kind="replay", notes=["drawn"])


def test_a_timeline_keeps_a_key_only_when_the_value_changes_and_times_never_go_back():
    timeline = Timeline()
    timeline.set("a", 1.0, {"n": 1})
    timeline.set("a", 2.0, {"n": 1})  # the same value: no key
    timeline.set("a", 3.0, {"n": 2})
    timeline.set("a", 2.5, {"n": 3})  # earlier than the last key: placed at the last key's time
    value = {"n": 4}
    timeline.set("a", 4.0, value)
    value["n"] = 99  # a later change of the caller's dict does not reach the track
    assert timeline.tracks["a"] == [[1.0, {"n": 1}], [3.0, {"n": 2}], [3.0, {"n": 3}], [4.0, {"n": 4}]]
    timeline.ramp("b", [[0.0, [1, 2]], [1.0, [3, 4]], [1.0, [3, 4]], [2.0, [3, 4]]])
    assert timeline.tracks["b"] == [[0.0, [1, 2]], [1.0, [3, 4]], [2.0, [3, 4]]]
    made = timeline.to_dict(name="x", kind="replay", duration_s=1.0, notes=["n"])
    assert made["linear"] == ["b"] and made["duration_s"] == 4.0 and made["notes"] == ["n"] and made["name"] == "x"
    assert json.loads(json.dumps(made)) == made
    assert Timeline().to_dict(duration_s=7.5)["duration_s"] == 7.5


def test_a_track_holds_its_last_value_and_before_its_first_key_the_first_value_applies():
    keys = [[1.0, "a"], [2.0, "b"], [2.0, "c"], [5.0, "d"]]
    assert [value_at(keys, t) for t in (0.0, 1.0, 1.99, 2.0, 4.9, 5.0, 99.0)] == ["a", "a", "a", "c", "c", "d", "d"]
    assert value_at([], 1.0, default="none") == "none" and value_at(None, 1.0) is None
    numbers = [[0.0, [0.0, 10.0]], [2.0, [4.0, 30.0]]]
    assert value_at(numbers, 1.0) == [0.0, 10.0]  # not a linear track: it holds


def test_a_linear_track_goes_in_a_straight_line_between_two_keys():
    keys = [[1.0, [200.0, 0.0]], [3.0, [300.0, 100.0]], [3.0, [0.0, 0.0]], [4.0, [8.0, 8.0]]]
    assert value_at(keys, 0.0, linear=True) == [200.0, 0.0] and value_at(keys, 1.0, linear=True) == [200.0, 0.0]
    assert value_at(keys, 1.5, linear=True) == [225.0, 25.0] and value_at(keys, 2.0, linear=True) == [250.0, 50.0]
    assert value_at(keys, 3.0, linear=True) == [0.0, 0.0]  # two keys at one time: the last one counts
    assert value_at(keys, 3.25, linear=True) == [2.0, 2.0] and value_at(keys, 9.0, linear=True) == [8.0, 8.0]
    assert value_at([[0.0, [1.0, 2.0]], [1.0, [1.0, 2.0, 3.0]]], 0.5, linear=True) == [1.0, 2.0]  # lengths differ: hold
    assert value_at([[0.0, [1.0, 2.0]], [1.0, None]], 0.5, linear=True) == [1.0, 2.0]
    assert value_at([[0.0, None], [1.0, [1.0]]], 0.5, linear=True) is None
    a, b, t = 0.1, 0.7, 1 / 3
    assert value_at([[0.0, [a]], [1.0, [b]]], t, linear=True) == [a + (b - a) * ((t - 0.0) / (1.0 - 0.0))]  # the stated formula


def test_the_scene_at_an_instant():
    timeline = small_timeline()
    early, middle = scene_at(timeline, 0.2), scene_at(timeline, 2.5)
    assert early["source"] == {"kind": "replay", "label": "REPLAY of small (not a HARDWARE RUN log)", "notes": ["drawn"]}
    assert early["t_s"] == 0.2 and early["run"]["state"] == "IDLE"
    assert early["box"]["state"] == "open" and early["objects"][0]["id"] == "candy_1"  # before a first key: its value
    assert early["robots"]["m1pro"]["tool_mm"] == [200.0, 0.0, 100.0] and early["robots"]["m1pro"]["r_deg"] == -90.0
    arm = middle["robots"]["m1pro"]
    assert arm["tool_mm"] == [275.0, 75.0, 62.5] and arm["r_deg"] == -157.5 and arm["joints_deg"] == [25.0, -70.0]
    assert arm["holding"] == "candy" and middle["run"] == run_value("PICK_PLACE", "PICK_PLACE", 1, 2)
    assert middle["run"]["words"] == "Pick and place" and middle["box"]["at_mm"] == [349.6, 38.7]
    assert middle["conveyors"] == {"object_belt": {"running": False, "words": "stopped", "state": "OK"}}
    assert middle["sensors"] == {"s1_box": {"active": None, "words": "not connected"}}
    assert middle["objects"][0]["id"] == "candy_1" and scene_at(timeline, 99.0)["robots"]["m1pro"]["tool_mm"] == [300.0, 100.0, 50.0]
    middle["objects"][0]["id"] = "changed"  # a scene is a copy: the timeline stays as it was
    assert timeline["tracks"]["objects"][0][1][0]["id"] == "candy_1"


def test_missing_tracks_give_the_defaults_of_the_scene_example():
    arm = scene_at(small_timeline(), 2.5)["robots"]["m1pro"]  # no target, vacuum, action or state track
    assert (arm["target_mm"], arm["vacuum"], arm["action"], arm["state"], arm["old"]) == (None, "off", "", "OK", False)
    layout = {"robots": [{"id": "m1pro"}, {"id": "nova2"}], "conveyors": [{"id": "long_conveyor"}], "sensors": [{"id": "s1_nova"}]}
    bare = scene_at({"kind": "preview", "label": "x", "layout": layout, "tracks": {"robots.m1pro.pose": [[0.0, [1.0, 2.0, 3.0]]]}}, 1.0)
    assert bare["robots"]["nova2"] == new_robot() and bare["robots"]["m1pro"] == {**new_robot(), "tool_mm": [1.0, 2.0, 3.0]}
    assert bare["conveyors"] == {"long_conveyor": {"running": None, "words": "", "state": "UNKNOWN"}}
    assert bare["sensors"] == {"s1_nova": {"active": None, "words": ""}} and bare["run"] == RUN_NONE
    assert bare["box"] == BOX_NONE and bare["objects"] == [] and bare["source"]["notes"] == []
    nothing = scene_at({}, 0.0)
    assert nothing["robots"] == {} and nothing["conveyors"] == {} and nothing["run"]["state"] == "IDLE"


def test_every_state_of_the_real_cycle_has_plain_words():
    assert set(RUN_WORDS) == {state.value for state in CycleState}
    assert run_value("PAUSED", "LOOK", 1, 1, "no box")["pause_reason"] == "no box" and run_value("X")["words"] == "X"
