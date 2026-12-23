"""A run log as a timeline (cellview/replay.py, log_rows.py). The log of these tests is tests/data/run_log_fixture.csv,
written by hand in the format of a real run log: TEST DATA, not a run of the cell. No hardware."""

import json
import math

import pytest

from cell_live.analysis.run_times import read_rows
from cell_live.cellview.arm import arm_from_layout
from cell_live.cellview.replay import DRAWN, replay_label, timeline_from_log
from cell_live.cellview.timeline import scene_at
from cell_live.tests.cellview_fakes import FIXTURE_LOG, LIVE_RUNS, TIMELINE_FIXTURE, fixture_timeline, layout

REAL_BANNER = "# HARDWARE RUN; speed 80 %; boxes requested 2; teacher approval: Test Teacher, 2026-11-17.; sha256 live_config=0"
TIMELINE = fixture_timeline()
TIMES = [step / 8 for step in range(int(TIMELINE["duration_s"] * 8) + 2)]  # every 0.125 s, to just past the end
SCENES = [scene_at(TIMELINE, t_s) for t_s in TIMES]
HOME = [197.6, 302.4, 189.7]


def row(time_s, event, command="", reply="", detections="", fault="", box="1"):
    return {"time_s": f"{time_s:.3f}", "box": box, "state": "", "event": event, "command": command, "reply": reply,
            "detections": detections, "fault": fault}


def replay(rows, banner=REAL_BANNER):
    cell = layout()
    return timeline_from_log(cell, "20261117_120000", banner, rows, arm_from_layout(cell))


def test_the_fixture_log_becomes_a_timeline_of_the_readme_shape():
    banner, rows = read_rows(FIXTURE_LOG)
    assert TIMELINE["kind"] == "replay" and TIMELINE["name"] == "run_log_fixture" and TIMELINE["banner"] == banner
    assert TIMELINE["label"] == "REPLAY of run_log_fixture (not a HARDWARE RUN log)"  # its first line says TEST DATA
    assert replay_label("20261118_100236", REAL_BANNER) == "REPLAY of HARDWARE RUN 20261118_100236"
    assert TIMELINE["duration_s"] == 44.68 and TIMELINE["rows_read"] == len(rows) == 63 and 40 < TIMELINE["rows_used"] < 63
    assert DRAWN in TIMELINE["notes"] and any(f"{TIMELINE['rows_used']} of 63 log rows are used" in note for note in TIMELINE["notes"])
    assert TIMELINE["layout"]["name"] == "v1" and TIMELINE["linear"] == ["robots.m1pro.joints", "robots.m1pro.pose"]
    assert set(TIMELINE["tracks"]) == {
        "run", "robots.m1pro.pose", "robots.m1pro.joints", "robots.m1pro.target", "robots.m1pro.holding", "robots.m1pro.vacuum",
        "robots.m1pro.action", "conveyors.object_belt", "conveyors.box_belt", "sensors.s1_box", "box", "objects"}
    for name, keys in TIMELINE["tracks"].items():
        times = [key[0] for key in keys]
        assert times == sorted(times) and times[0] >= 0 and times[-1] <= TIMELINE["duration_s"], name
    assert json.loads(json.dumps(TIMELINE)) == TIMELINE


def test_the_tool_stays_inside_the_reach_ring_and_the_joint_angles_give_the_same_point():
    robot = TIMELINE["layout"]["robots"][0]
    (link1, link2), (reach_min, reach_max) = robot["links_mm"], robot["reach_mm"]
    for scene in SCENES:
        arm = scene["robots"]["m1pro"]
        x_mm, y_mm, _z_mm = arm["tool_mm"]
        assert reach_min - 0.5 <= math.hypot(x_mm, y_mm) <= reach_max + 0.5, scene["t_s"]
        j1, j2 = (math.radians(angle) for angle in arm["joints_deg"])
        tool = (link1 * math.cos(j1) + link2 * math.cos(j1 + j2), link1 * math.sin(j1) + link2 * math.sin(j1 + j2))
        assert math.dist(tool, (x_mm, y_mm)) < 1.0 and j2 < 0, scene["t_s"]  # the left arm side, as on the robot


def test_the_arm_waits_until_a_move_is_sent_and_is_at_its_target_when_the_robot_reports_the_arrival():
    assert scene_at(TIMELINE, 0.0)["robots"]["m1pro"]["tool_mm"] == HOME  # before the first arrival: where it first arrived
    assert scene_at(TIMELINE, 9.9)["robots"]["m1pro"]["tool_mm"] == HOME  # the pick moves are sent at 9.913 s
    assert scene_at(TIMELINE, 9.93)["robots"]["m1pro"]["target_mm"] == [198.0, -80.0, 71.8]
    on_the_way = scene_at(TIMELINE, 11.0)["robots"]["m1pro"]["tool_mm"]
    assert on_the_way != HOME and on_the_way[2] <= 189.7
    arrived = scene_at(TIMELINE, 14.411)["robots"]["m1pro"]
    assert arrived["tool_mm"] == [198.0, -80.0, 71.8] and arrived["r_deg"] == -117.6 and arrived["target_mm"] == [198.0, -80.0, 71.8]
    assert scene_at(TIMELINE, 15.0)["robots"]["m1pro"]["tool_mm"] == [198.0, -80.0, 71.8]  # the vacuum builds up: no move yet
    assert scene_at(TIMELINE, 17.771)["robots"]["m1pro"]["r_deg"] == -203.1  # turned on the way to the box
    assert SCENES[-1]["robots"]["m1pro"]["tool_mm"] == HOME


def test_the_cup_holds_something_only_between_vacuum_on_and_vacuum_off():
    held = TIMELINE["tracks"]["robots.m1pro.holding"]
    assert held == [[0.0, None], [14.416, "candy"], [17.777, None], [22.306, "card"], [25.706, None], [28.506, "lid"], [31.656, None]]
    assert TIMELINE["tracks"]["robots.m1pro.vacuum"] == [[0.0, "unknown"]] + [[t_s, "on" if what else "off"] for t_s, what in held[1:]]
    for scene in SCENES:
        arm = scene["robots"]["m1pro"]
        assert arm["holding"] is None or arm["vacuum"] == "on", scene["t_s"]
    assert scene_at(TIMELINE, 16.0)["robots"]["m1pro"]["action"] == "pick candy 1/1: red candy"
    assert scene_at(TIMELINE, 30.0)["robots"]["m1pro"]["action"] == "put the lid on: lid at (333.0, 134.0)"


def test_the_box_fills_closes_leaves_and_its_contents_at_the_end_equal_the_result_row():
    result = next(r["event"] for r in read_rows(FIXTURE_LOG)[1] if r["event"].startswith("box 1:"))
    assert result == "box 1: done; placed ['red candy', 'white card']; lid on"
    assert SCENES[-1]["box"] == {"at_mm": None, "angle_deg": 0, "state": "none", "contents": ["candy", "card"], "lid": "none",
                                 "lid_at_mm": None}  # the box has left the cell; what it held stays known
    states = [(key[0], key[1]["state"], key[1]["contents"], key[1]["lid"]) for key in TIMELINE["tracks"]["box"]]
    assert states == [(0.0, "none", [], "none"), (6.165, "open", [], "none"), (9.904, "open", [], "beside"),
                      (17.777, "open", ["candy"], "beside"), (25.706, "open", ["candy", "card"], "beside"),
                      (28.506, "open", ["candy", "card"], "none"), (31.656, "closed", ["candy", "card"], "on"),
                      (43.6, "none", ["candy", "card"], "none")]
    standing = scene_at(TIMELINE, 20.0)["box"]
    assert standing["at_mm"] == [349.6, 38.7] and standing["angle_deg"] == 2 and standing["lid_at_mm"] == [333.0, 134.0]
    assert all((scene["box"]["at_mm"] is None) == (scene["box"]["state"] == "none") for scene in SCENES)


def test_the_object_belt_runs_only_between_its_running_rows_and_its_stop():
    for scene in SCENES:
        belt = scene["conveyors"]["object_belt"]
        assert (belt["running"] is True) == (6.464 <= scene["t_s"] < 7.672), scene["t_s"]  # 7.672: the stop command's row
    assert scene_at(TIMELINE, 1.0)["conveyors"]["object_belt"]["running"] is None  # nothing in the log yet
    assert scene_at(TIMELINE, 7.0)["conveyors"]["object_belt"]["words"] == "running: card 0/1, candy 1/1 in the pick area"
    stopped = scene_at(TIMELINE, 8.0)["conveyors"]["object_belt"]  # before the "commanded off" row of 8.184 s
    assert stopped == {"running": False, "state": "OK",
                       "words": "stopped: candy at y = -30 mm reached the stop line (-15 mm), so it stays in the pick area"}
    assert SCENES[0]["conveyors"]["box_belt"]["running"] is None and "no link to this PC" in SCENES[0]["conveyors"]["box_belt"]["words"]
    assert SCENES[0]["sensors"]["s1_box"]["active"] is None


def test_the_objects_keep_their_id_from_picture_to_picture_and_leave_when_they_are_picked():
    def at(t_s):
        return {one["id"]: one for one in scene_at(TIMELINE, t_s)["objects"]}

    assert [at(t_s)["candy_1"]["y_mm"] for t_s in (6.5, 7.0, 7.5, 9.95)] == [90.0, 30.0, -30.0, -80.0]
    assert [at(t_s)["card_1"]["y_mm"] for t_s in (6.5, 7.0, 7.5, 9.95)] == [232.0, 172.0, 112.0, 62.0]
    assert at(6.5)["candy_1"]["usable"] is False and "ARM CANNOT REACH" in at(6.5)["candy_1"]["note"] and at(7.0)["candy_1"]["usable"]
    assert at(7.0)["candy_1"]["angle_deg"] is None and at(9.95)["candy_1"]["angle_deg"] == 89  # belt rows have no angle
    assert at(9.95)["candy_1"]["color"] == "red" and at(9.95)["candy_2"]["usable"] is False  # the far detection
    assert set(at(14.0)) == {"candy_1", "card_1", "candy_2"} and set(at(14.5)) == {"card_1", "candy_2"}
    assert at(20.0)["card_1"]["color"] == "white" and set(at(23.0)) == {"candy_2"}
    assert [key[1]["state"] for key in TIMELINE["tracks"]["run"]] == [
        "IDLE", "WAIT_BOX", "FEED_OBJECTS", "LOOK", "PICK_PLACE", "CLOSE_LID", "RELEASE_BOX", "RELEASE_BOX", "BOX_DONE",
        "BOX_DONE", "IDLE"]
    assert SCENES[-1]["run"]["words"] == "Run finished" and scene_at(TIMELINE, 10.0)["run"]["boxes"] == 1


def test_pauses_faults_and_damaged_rows():
    ok = "0,{},x;"
    rows = [
        row(1.0, "enter WAIT_BOX"), row(1.5, "port 30003", "MovL(197.6,302.4,189.7,-117.6)", ok), row(2.0, "port 30003", "Sync()", ok),
        row(3.0, "box is here and standing still", detections="box 0.9 (350.0, 39.0)"), row(3.1, "enter PICK_PLACE"),
        row(3.2, "pick candy 1/2: red candy, turn +2 deg", detections="candy 0.9 (200.0, 0.0) +2deg"),
        row(3.3, "port 30003", "MovL(200.0,0.0,71.8,-117.6)", ok), row(5.0, "port 30003", "Sync()", ok),
        row(5.1, "port 29999", "DO(1,1)", ok),
        {"time_s": "not a time", "event": "enter LOOK"}, {"time_s": "5.2", "event": None, "command": None},
        row(5.3, "a row that no version of the run writes"), row(5.4, "port 29999", "DO(one,two)", ok), row(5.5, "port 30003", "MovL(1,2)", ok),
        row(6.0, "PAUSED (move refused: the robot refused the move (alarm 23)) in PICK_PLACE; outputs: DO3 = 1 (DOExecute)"),
        row(6.0, "port 29999", "DOExecute(1,0)", ok), row(9.0, "operator: retry"), row(9.0, "enter LOOK"),
        row(12.0, "FAULT: connection to the robot lost; outputs: DO3 = 1", fault="connection to the robot lost"),
        row(13.0, "box 1: fault: connection to the robot lost; placed []; lid not done"),
        row(14.0, "run finished; outputs: DO3 = 1 (DOExecute)"),
    ]
    timeline = replay(rows)
    assert timeline["label"] == "REPLAY of HARDWARE RUN 20261117_120000" and timeline["rows_read"] == 21 and timeline["rows_used"] == 16
    assert timeline["duration_s"] == 14.0
    paused = scene_at(timeline, 7.0)
    assert paused["run"]["state"] == "PAUSED" and paused["run"]["step"] == "PICK_PLACE" and paused["run"]["boxes"] == 2
    assert paused["run"]["pause_reason"] == "move refused: the robot refused the move (alarm 23)"
    arm = paused["robots"]["m1pro"]  # the outputs went off away from the box: the candy lies where the arm had arrived
    assert arm["holding"] is None and arm["vacuum"] == "off" and paused["box"]["contents"] == []
    dropped = [one for one in paused["objects"] if one["note"] == "let go here, outside the box"]
    assert [(one["type"], one["x_mm"], one["y_mm"], one["usable"]) for one in dropped] == [("candy", 200.0, 0.0, False)]
    assert scene_at(timeline, 5.15)["robots"]["m1pro"]["holding"] == "candy" and scene_at(timeline, 9.5)["run"]["state"] == "LOOK"
    fault = scene_at(timeline, 12.5)["run"]
    assert fault["state"] == "FAULT" and fault["fault"] == "connection to the robot lost" and fault["step"] == "LOOK"
    assert scene_at(timeline, 14.0)["run"] == {**fault, "state": "IDLE", "step": None, "words": "Run finished"}
    empty = replay([])
    assert empty["duration_s"] == 0.0 and empty["rows_used"] == 0 and scene_at(empty, 0.0)["robots"]["m1pro"]["tool_mm"] is None
    refused = replay([row(3.3, "start refused", fault="the robot did not start", box="0")])
    assert scene_at(refused, 3.3)["run"]["fault"] == "the robot did not start" and refused["duration_s"] == 3.3


def test_the_fixture_file_for_the_views_is_what_the_code_makes_from_the_fixture_log():
    assert TIMELINE_FIXTURE.stat().st_size < 400_000
    saved = json.loads(TIMELINE_FIXTURE.read_text(encoding="utf-8"))
    made = fixture_timeline(saved["layout"])  # with the layout saved in the file: python -m cell_live.tests.cellview_fakes
    assert saved == made and saved["layout"]["name"] == "v1" and saved["kind"] == "replay"
    assert saved["tracks"] == TIMELINE["tracks"]  # the fixed test layout gives the same tracks as the repo's files gave


@pytest.mark.skipif(not LIVE_RUNS.is_dir(), reason="testing/live_runs is not in the repo: the real logs are only on the lab laptop")
def test_every_real_run_log_plays_without_an_error():
    cell = layout()
    logs = sorted(LIVE_RUNS.glob("*.csv"))
    assert logs
    for path in logs:
        banner, rows = read_rows(path)
        timeline = timeline_from_log(cell, path.stem, banner, rows, arm_from_layout(cell))
        assert timeline["duration_s"] > 0 and timeline["rows_read"] == len(rows) and timeline["rows_used"] >= 1, path.name
        assert timeline["label"] == f"REPLAY of HARDWARE RUN {path.stem}", path.name
        assert len(json.dumps(timeline)) < 400_000, path.name
        for t_s in (0.0, timeline["duration_s"] / 2, timeline["duration_s"]):
            tool = scene_at(timeline, t_s)["robots"]["m1pro"]["tool_mm"]
            assert tool is None or 170 <= math.hypot(tool[0], tool[1]) <= 380, (path.name, t_s)
