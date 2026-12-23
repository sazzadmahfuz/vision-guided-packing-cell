"""One box of the V2 cycle model as a timeline (cellview/preview.py). SIMULATION, assumed parameters: the model of
cell_sim and the draft layout; nothing here is a hardware result."""

import json
import math

from cell_live.cellview.preview import LABEL, STATE_WORDS, timeline_from_v2
from cell_live.cellview.timeline import scene_at
from cell_live.tests.cellview_fakes import PREVIEW_FIXTURE, layout, preview_timeline
from cell_sim.v2_cycle import load_v2_config, run_box
from cell_sim.v2_faults import V2State

TIMELINE = preview_timeline()
END_S = TIMELINE["duration_s"]
SCENES = [scene_at(TIMELINE, step / 4) for step in range(int(END_S * 4) + 2)]  # every 0.25 s, to just past the end


def keys(track, timeline=TIMELINE):
    return timeline["tracks"][track]


def test_the_normal_box_is_a_timeline_that_says_it_is_a_simulation():
    assert TIMELINE["kind"] == "preview" and TIMELINE["label"] == LABEL == "SIMULATION, assumed parameters: V2 cycle preview"
    assert TIMELINE["banner"].startswith("SIMULATION, assumed parameters") and "result: done" in TIMELINE["banner"]
    assert any("not a hardware result" in note for note in TIMELINE["notes"]) and TIMELINE["layout"]["name"] == "v2_draft"
    assert END_S == run_box(load_v2_config()).total_s > 0 and TIMELINE["rows_read"] == TIMELINE["rows_used"] == 0
    assert SCENES[0]["source"]["label"] == LABEL and SCENES[0]["source"]["kind"] == "preview"
    assert set(SCENES[0]["robots"]) == {"nova2", "m1pro"} and set(SCENES[0]["sensors"]) == {"s1_nova", "s2_m1"}
    assert set(SCENES[0]["conveyors"]) == {"long_conveyor", "candy_belt", "card_belt"}
    assert TIMELINE["linear"] == ["robots.m1pro.joints", "robots.m1pro.pose", "robots.nova2.pose"]
    for name, track in TIMELINE["tracks"].items():
        times = [key[0] for key in track]
        assert times == sorted(times) and times[0] == 0.0 and times[-1] <= END_S, name
    assert json.loads(json.dumps(TIMELINE)) == TIMELINE and len(json.dumps(TIMELINE)) < 400_000


def test_every_state_of_the_model_has_plain_words_and_the_run_track_follows_its_transitions():
    assert set(STATE_WORDS) == {state.name for state in V2State}
    states = [key[1]["state"] for key in keys("run")]
    assert states == ["BOX_TO_NOVA", "FEED_CANDY", "NOVA_PLACE_CANDY", "BOX_TO_M1", "FEED_CARD", "M1_PLACE_CARD", "M1_CLOSE_LID",
                      "BOX_OUT", "BOX_DONE"]
    assert keys("run")[2][1] == {"state": "NOVA_PLACE_CANDY", "step": "NOVA_PLACE_CANDY", "words": "Nova 2 places the candies",
                                 "box": 1, "boxes": 1, "pause_reason": "", "fault": ""}


def test_both_arms_start_at_park_move_between_their_stations_and_only_the_m1_pro_has_joint_angles():
    stations, robots = TIMELINE["layout"]["stations"], {robot["id"]: robot for robot in TIMELINE["layout"]["robots"]}
    for robot in ("nova2", "m1pro"):
        assert SCENES[0]["robots"][robot]["tool_mm"] == stations[robot]["park"] == SCENES[-1]["robots"][robot]["tool_mm"]
        visited = {tuple(key[1][:3]) for key in keys(f"robots.{robot}.pose")}
        assert visited == {tuple(float(value) for value in point) for point in stations[robot].values()}
    assert keys("robots.nova2.joints") == [[0.0, None]] and all(scene["robots"]["nova2"]["joints_deg"] is None for scene in SCENES)
    link1, link2 = robots["m1pro"]["links_mm"]
    for scene in SCENES:
        x_mm, y_mm, _z_mm = scene["robots"]["m1pro"]["tool_mm"]
        j1, j2 = (math.radians(angle) for angle in scene["robots"]["m1pro"]["joints_deg"])
        tool = (link1 * math.cos(j1) + link2 * math.cos(j1 + j2), link1 * math.sin(j1) + link2 * math.sin(j1 + j2))
        assert math.dist(tool, (x_mm, y_mm)) < 1.0, scene["t_s"]
        reach = math.dist(scene["robots"]["nova2"]["tool_mm"][:2], robots["nova2"]["base_mm"])
        assert reach <= robots["nova2"]["reach_mm"][1], scene["t_s"]
    assert [key[1] for key in keys("robots.nova2.holding")] == [None, "candy", None, "candy", None]
    assert [key[1] for key in keys("robots.m1pro.holding")] == [None, "card", None, "lid", None]
    for scene in SCENES:
        assert all(arm["holding"] is None or arm["vacuum"] == "on" for arm in scene["robots"].values()), scene["t_s"]
    assert "carry the candy to the box" in [key[1] for key in keys("robots.nova2.action")]


def test_the_conveyors_and_sensors_follow_the_signals_of_the_model():
    run = run_box(load_v2_config())
    for name, track in (("long", "long_conveyor"), ("candy", "candy_belt"), ("card", "card_belt")):
        changes = [(time_s, value) for time_s, signal, value in run.signals if signal == f"conveyor.{name}"]
        assert [(key[0], key[1]["running"]) for key in keys(f"conveyors.{track}")] == changes
    assert keys("conveyors.long_conveyor")[1][1] == {"running": True, "words": "running: box to the Nova 2", "state": "OK"}
    for sensor in ("s1_nova", "s2_m1"):
        changes = [(time_s, value) for time_s, signal, value in run.signals if signal == f"sensor.{sensor}"]
        assert [(key[0], key[1]["active"]) for key in keys(f"sensors.{sensor}")] == changes
    at_nova = scene_at(TIMELINE, 5.5)
    assert at_nova["sensors"]["s1_nova"] == {"active": True, "words": "sees the box"} and at_nova["box"]["at_mm"] == [800, -330]


def test_the_box_rides_the_long_conveyor_and_ends_closed_with_two_candies_and_the_card():
    places = TIMELINE["layout"]["box_places"]
    assert SCENES[0]["box"]["at_mm"] == [float(value) for value in places["infeed"]] and SCENES[0]["box"]["lid"] == "beside"
    beside = TIMELINE["layout"]["lid_beside_box_mm"]  # the lid rides beside the box
    assert SCENES[0]["box"]["lid_at_mm"] == [places["infeed"][0] + beside[0], places["infeed"][1] + beside[1]]
    xs = [scene["box"]["at_mm"][0] for scene in SCENES if scene["box"]["at_mm"] is not None]
    assert xs == sorted(xs, reverse=True) and xs[0] == places["infeed"][0] and xs[-1] < places["at_m1"][0]  # always along the flow
    last_in_the_cell = [key[1] for key in keys("box") if key[1]["at_mm"] is not None][-1]
    assert last_in_the_cell["state"] == "closed" and last_in_the_cell["lid"] == "on"
    assert last_in_the_cell["contents"] == ["candy", "candy", "card"] and last_in_the_cell["at_mm"][0] < places["at_m1"][0] - 300
    gone = scene_at(TIMELINE, END_S)["box"]  # the model: the box has left the cell at the end of BOX_OUT
    assert gone == {"at_mm": None, "angle_deg": 0, "state": "none", "contents": ["candy", "candy", "card"], "lid": "none", "lid_at_mm": None}
    carried = [scene for scene in SCENES if scene["robots"]["m1pro"]["holding"] == "lid"]
    assert carried and all(scene["box"]["lid"] == "none" and scene["box"]["lid_at_mm"] is None for scene in carried)
    assert all((scene["box"]["at_mm"] is None) == (scene["box"]["state"] == "none") for scene in SCENES)


def test_the_candies_and_the_card_ride_their_belts_to_the_pick_areas_and_leave_when_they_are_picked():
    places = TIMELINE["layout"]["object_places"]
    start = {one["id"]: one for one in SCENES[0]["objects"]}
    assert set(start) == {"candy_1", "candy_2", "card_1"} and not any(one["usable"] for one in start.values())
    assert start["card_1"]["x_mm"] == places["card_belt"][0] and start["card_1"]["y_mm"] == places["card_belt"][1]
    assert start["candy_2"]["x_mm"] - start["candy_1"]["x_mm"] == TIMELINE["layout"]["object_gap_mm"]
    ready = {one["id"]: one for one in scene_at(TIMELINE, 8.5)["objects"]}
    assert ready["candy_1"]["y_mm"] == places["candy_pick"][1] and ready["candy_1"]["usable"] and ready["candy_1"]["angle_deg"] == 90
    riding = {one["id"]: one for one in scene_at(TIMELINE, 7.0)["objects"]}
    assert places["candy_pick"][1] < riding["candy_1"]["y_mm"] < places["candy_belt"][1]  # Belt A runs towards the long conveyor
    counts = [len(scene["objects"]) for scene in SCENES]
    assert counts == sorted(counts, reverse=True) and counts[0] == 3 and counts[-1] == 0


def test_a_stop_of_the_model_is_shown_with_its_reason_and_other_layouts_do_not_break_it():
    paused = timeline_from_v2(layout("v2_draft"), run_box(load_v2_config(), "candy_missing", ("retry",)))
    stop = next(key[1] for key in keys("run", paused) if key[1]["state"] == "PAUSED")
    assert stop["pause_reason"] == "candy missing" and stop["step"] == "FEED_CANDY" and stop["fault"] == ""
    fault = timeline_from_v2(layout("v2_draft"), run_box(load_v2_config(), "robot_alarm_m1", ("abort",)))
    stopped = [key[1] for key in keys("run", fault) if key[1]["state"] == "FAULT"][0]
    assert stopped["fault"] == "robot alarm (M1 Pro)" and stopped["step"] == "M1_PLACE_CARD" and keys("run", fault)[-1][1]["state"] == "IDLE"
    assert scene_at(fault, fault["duration_s"])["robots"]["m1pro"]["holding"] == "card"  # the model: the card stays in the gripper
    on_v1 = timeline_from_v2(layout("v1"), run_box(load_v2_config()))  # a layout without the V2 stations: no arm tracks
    assert "robots.nova2.pose" not in on_v1["tracks"] and scene_at(on_v1, 1.0)["box"]["state"] == "none"


def test_the_fixture_file_for_the_views_is_a_preview_of_the_normal_box():
    assert PREVIEW_FIXTURE.stat().st_size < 400_000
    saved = json.loads(PREVIEW_FIXTURE.read_text(encoding="utf-8"))
    assert saved["kind"] == "preview" and saved["label"] == LABEL and saved["layout"]["name"] == "v2_draft"
    assert set(saved["tracks"]) == set(TIMELINE["tracks"]) and saved["linear"] == TIMELINE["linear"] and saved["duration_s"] > 0
    end = [key[1] for key in saved["tracks"]["box"] if key[1]["at_mm"] is not None][-1]
    assert end["state"] == "closed" and sorted(end["contents"]) == ["candy", "candy", "card"]
    assert scene_at(saved, saved["duration_s"] / 2)["source"]["label"] == LABEL
