"""The live scene (cellview/live_scene.py) from fixed check results, a fixed run and fixed detections. No hardware:
every number here is test data in the shape the checks, the run and the vision service give."""

import json

from cell_live.cellview.live_scene import LABEL, live_scene
from cell_live.cellview.timeline import BOX_NONE
from cell_live.tests.cellview_fakes import layout

NOW_S = 1000.0
HOME = {"pose_xyzr": [197.6, 302.4, 189.7, -117.6], "digital_outputs_on": [1, 3, 16], "digital_inputs_on": [2]}


def status(check_id, state="OK", data=None, detail="fixed test result", checked_at=NOW_S - 1.0, interval_s=2.0):
    """One status as poller.snapshot() gives it."""
    return {"id": check_id, "name": check_id, "state": state, "detail": detail, "checked_at": checked_at, "last_ok_at": None,
            "latency_ms": None, "data": data or {}, "interval_s": interval_s, "kind": "hardware"}


def belt_checks(run_level=1, enable_level=1):
    return [status("object_belt_do3", data={"channel": 3, "commanded_level": run_level}),
            status("object_belt_dir", data={"channel": 4, "commanded_level": 1}),
            status("object_belt_power", data={"channel": 16, "commanded_level": enable_level})]


def detection(kind, x_mm, y_mm, angle=0.0, **more):
    return {"type": kind, "conf": 0.9, "color": "red", "x_robot": x_mm, "y_robot": y_mm, "angle": angle, "edge": False,
            "reachable": True, "out_of_reach_mm": None, "out_of_reach_j1_deg": None, **more}


def log_row(time_s, event, command="", detections=""):
    return {"time_s": f"{time_s:.3f}", "box": "2", "state": "PICK_PLACE", "event": event, "command": command, "reply": "0,{},x;",
            "detections": detections, "fault": ""}


RUN = {"state": "PICK_PLACE", "step": "PICK_PLACE", "step_elapsed_s": 3.0, "box": 2, "boxes": 3, "pause_reason": "", "fault": "",
       "finished": False, "run_log": "", "events": [
           log_row(70.0, "enter PICK_PLACE"), log_row(70.1, "pick candy 1/2: red candy, turn +0 deg", detections="candy 0.9 (198.4, -46.9) +89deg"),
           log_row(70.2, "port 30003", "MovL(198.4,-46.9,71.8,-117.6)"), log_row(74.0, "port 30003", "Sync()"),
           log_row(74.1, "port 29999", "DO(1,1)")]}


def test_the_m1_pro_comes_from_its_feedback_and_the_joints_from_the_two_link_model():
    scene = live_scene(layout(), None, [status("dobot_feedback", data=HOME), *belt_checks()], None, NOW_S)
    assert scene["source"]["kind"] == "live" and scene["source"]["label"] == LABEL == "LIVE: the real cell" and scene["t_s"] == NOW_S
    arm = scene["robots"]["m1pro"]
    assert arm == {"tool_mm": [197.6, 302.4, 189.7], "r_deg": -117.6, "joints_deg": [82.27, -50.87], "target_mm": None,
                   "holding": None, "vacuum": "on", "action": "", "state": "OK", "old": False}  # J1, J2 as the robot read on 17 Nov
    assert scene["run"]["state"] == "IDLE" and scene["run"]["words"] == "No run" and scene["box"] == BOX_NONE and scene["objects"] == []
    old = live_scene(layout(), None, [status("dobot_feedback", data=HOME, checked_at=NOW_S - 6.5)], None, NOW_S)["robots"]["m1pro"]
    assert old["old"] is True and old["tool_mm"] == [197.6, 302.4, 189.7]  # older than three check intervals of 2 s
    off = dict(HOME, digital_outputs_on=[3])
    assert live_scene(layout(), None, {"dobot_feedback": status("dobot_feedback", data=off)}, None, NOW_S)["robots"]["m1pro"]["vacuum"] == "off"
    lost = live_scene(layout(), None, [status("dobot_feedback", "FAIL", {"reason": "unreachable"})], None, NOW_S)["robots"]["m1pro"]
    assert lost == {**lost, "tool_mm": None, "joints_deg": None, "vacuum": "unknown", "state": "FAIL", "old": False}


def test_a_belt_level_that_is_not_confirmed_gives_running_null_with_the_raw_bit_in_words():
    locked = live_scene(layout(), None, [status("dobot_feedback", data=HOME), *belt_checks(run_level=1)], None, NOW_S)["conveyors"]
    assert locked["object_belt"] == {"running": None, "state": "UNKNOWN",
                                     "words": "DO3 commanded ON; what that level does is not confirmed on the rewired cell"}
    assert locked["box_belt"]["running"] is None and locked["box_belt"]["state"] == "NOT_OBSERVABLE"
    assert locked["box_belt"]["words"].startswith("no link to this PC")
    off = live_scene(layout(), None, belt_checks(run_level=0), None, NOW_S)["conveyors"]["object_belt"]
    assert off["running"] is None and off["words"].startswith("DO3 commanded OFF;")


def test_with_confirmed_levels_the_object_belt_follows_the_commanded_outputs():
    cell = layout(levels=(0, 1, 1))  # as on 17 Nov: DO3 = 0 runs the belt, DO16 = 1 enables it

    def belt(*checks):
        return live_scene(cell, None, list(checks), None, NOW_S)["conveyors"]["object_belt"]

    assert belt(*belt_checks(run_level=1)) == {"running": False, "state": "OK",
                                              "words": "commanded off (DO3 = 1); commanded state only, not proof that the belt runs"}
    running = belt(*belt_checks(run_level=0))
    assert running["running"] is True and running["state"] == "OK" and "not proof that the belt runs" in running["words"]
    assert belt(*belt_checks(run_level=0, enable_level=0))["running"] is False  # told to run, but not enabled
    unread = belt(status("object_belt_do3", "UNKNOWN", detail="DO3: no feedback packet read yet"), *belt_checks()[1:])
    assert unread == {"running": None, "words": "DO3: no feedback packet read yet", "state": "UNKNOWN"}
    assert belt()["running"] is None  # the checks are not there at all
    half = layout(levels=(0, 1, None))  # the enable level is not confirmed
    assert live_scene(half, None, belt_checks(run_level=0), None, NOW_S)["conveyors"]["object_belt"]["running"] is None
    assert live_scene(half, None, belt_checks(run_level=1), None, NOW_S)["conveyors"]["object_belt"]["running"] is False


def test_an_active_run_gives_the_target_the_action_what_the_cup_holds_and_the_box_at_its_slot():
    vision = {"state": "OK", "detections": [detection("card", 190.8, 82.5, -88.0), detection("box", 350.0, 39.0), detection("lid", 333.3, 133.9)]}
    scene = live_scene(layout(), RUN, [status("dobot_feedback", data={**HOME, "pose_xyzr": [198.4, -46.9, 71.8, -117.6]})], vision, NOW_S)
    arm = scene["robots"]["m1pro"]
    assert arm["target_mm"] == [198.4, -46.9, 71.8] and arm["action"] == "pick candy 1/2: red candy" and arm["holding"] == "candy"
    assert arm["tool_mm"] == [198.4, -46.9, 71.8] and arm["vacuum"] == "on"
    assert scene["run"] == {"state": "PICK_PLACE", "step": "PICK_PLACE", "words": "Pick and place", "box": 2, "boxes": 3,
                            "pause_reason": "", "fault": ""}
    assert scene["box"]["at_mm"] == [349.6, 38.7] and scene["box"]["state"] == "open"  # the run says a box is there
    assert [one["type"] for one in scene["objects"]] == ["card"]  # the box and its lid are the scene's box, not objects
    paused = {**RUN, "state": "PAUSED", "pause_reason": "object missing", "events": []}
    waiting = live_scene(layout(), paused, [], None, NOW_S)
    assert waiting["run"]["pause_reason"] == "object missing" and waiting["run"]["words"].startswith("Paused")
    assert waiting["box"]["at_mm"] == [349.6, 38.7]  # no rows any more, but the step still says so
    for no_run in (None, {"state": "IDLE", "last_arm": None}, {**RUN, "state": "IDLE", "finished": True}):
        idle = live_scene(layout(), no_run, [], vision, NOW_S)
        assert idle["box"] == BOX_NONE and idle["robots"]["m1pro"]["action"] == "" and idle["robots"]["m1pro"]["holding"] is None
        assert [one["type"] for one in idle["objects"]] == ["card", "box", "lid"]  # what the camera sees, where it sees it


def test_objects_are_the_detections_with_robot_coordinates():
    vision = {"state": "OK", "detections": [
        detection("candy", 198.4, -46.9, 89.0), detection("candy", 201.0, 20.5, 89.0, edge=True),
        detection("card", 192.6, 77.4, -90.0, reachable=False, out_of_reach_j1_deg=80.6), detection("candy", None, None),
        {"type": "candy", "conf": 0.5}]}
    objects = live_scene(layout(), None, [], vision, NOW_S)["objects"]
    assert objects[0] == {"id": "candy_1", "type": "candy", "color": "red", "x_mm": 198.4, "y_mm": -46.9, "angle_deg": 89.0,
                          "usable": True, "note": ""}
    assert [(one["id"], one["usable"], one["note"]) for one in objects[1:]] == [
        ("candy_2", False, "at the edge of the picture"), ("card_1", False, "the arm cannot reach it")]
    assert live_scene(layout(), None, [], {"state": "NOT_OBSERVABLE", "detections": []}, NOW_S)["objects"] == []


def test_the_v2_draft_shows_raw_bits_only_and_the_nova_2_in_the_cell_frame():
    cell = layout("v2_draft")
    cell["robots"][1].update(base_mm=[640, -450], base_deg=180)  # a base that is turned, to see the turn
    nova = {"pose_mm_deg": [100.0, 50.0, 300.0, 180.0, 0.0, 90.0], "joints_deg": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0], "outputs_on": [3],
            "digital_inputs": 0b10, "digital_outputs": 0b100}  # input 2: the sensor at the Nova 2, as found on the cell on 3 Dec
    scene = live_scene(cell, None, [status("dobot_feedback", data=HOME), status("nova_feedback", data=nova)], None, NOW_S)
    arm = scene["robots"]["nova2"]  # base (640, -450), turned 180 deg: its x points back at the M1 Pro
    assert arm["tool_mm"] == [540.0, -500.0, 300.0] and arm["r_deg"] == 270.0 and arm["joints_deg"] == [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    assert arm["state"] == "OK" and arm["vacuum"] == "unknown" and scene["robots"]["m1pro"]["vacuum"] == "unknown"
    assert scene["conveyors"]["long_conveyor"] == {
        "running": None, "state": "UNKNOWN", "words": "long_conveyor: AO1 not readable, DO4 OFF, DO3 ON (levels not confirmed on the cell)"}
    assert scene["conveyors"]["card_belt"]["running"] is None and scene["conveyors"]["card_belt"]["words"] == (
        "belt_1: DO5 OFF, DO3 ON; belt_2: DO6 OFF, DO4 OFF (levels not confirmed on the cell); "
        "which of belt_1 and belt_2 switches this conveyor is not known")
    assert scene["sensors"]["s1_nova"] == {"active": None, "words": "Dobot Nova 2 DI2 ON (level not confirmed on the cell)"}
    assert scene["sensors"]["s2_m1"]["words"] == "Dobot Nova 2 DI8 OFF (level not confirmed on the cell)"  # both are inputs of the Nova 2
    assert any("draft base pose" in note for note in scene["source"]["notes"])
    away = live_scene(cell, None, [status("nova_feedback", "NOT_OBSERVABLE", {"reason": "not on the Nova 2 network"})], None, NOW_S)
    assert away["robots"]["nova2"] == {**away["robots"]["nova2"], "tool_mm": None, "joints_deg": None, "state": "NOT_OBSERVABLE"}
    assert away["conveyors"]["long_conveyor"]["words"].startswith("long_conveyor: AO1 not readable, DO4 not readable")
    half = live_scene(cell, None, [status("nova_feedback", data={**nova, "pose_mm_deg": [None, 1.0, 2.0, 0.0, 0.0, 0.0]})], None, NOW_S)
    assert half["robots"]["nova2"]["tool_mm"] is None and half["robots"]["nova2"]["state"] == "OK"  # a value the robot did not give


def test_missing_parts_never_raise_and_never_make_up_a_position():
    for cell in (layout(), layout("v2_draft")):
        for components in (None, [], {}, [{"id": "dobot_feedback"}], [status("dobot_feedback", data={"pose_xyzr": [1.0, None]})],
                           [status("dobot_feedback", data={"pose_xyzr": "?"})], ["not a status"]):
            for run in (None, {}, {"state": "PICK_PLACE"}, {"state": "LOOK", "step": "LOOK", "events": [{"time_s": "x"}, {}, None]}):
                for vision in (None, {}, {"detections": None}, {"detections": [{}]}):
                    scene = live_scene(cell, run, components, vision, NOW_S)
                    assert all(arm["tool_mm"] is None and arm["joints_deg"] is None for arm in scene["robots"].values())
                    assert all(belt["running"] is None for belt in scene["conveyors"].values()) and scene["objects"] == []
                    assert all(sensor["active"] is None and sensor["words"] for sensor in scene["sensors"].values())
                    json.dumps(scene)
    assert live_scene({"name": "empty"}, None, None, None, NOW_S)["robots"] == {}
