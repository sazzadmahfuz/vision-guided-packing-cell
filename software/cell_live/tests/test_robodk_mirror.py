"""The RoboDK mirror (adapters/robodk_mirror.py) against a stand-in for RoboDK: what it sends, and what it never does."""

import math
from pathlib import Path

import pytest

from cell_live.adapters import robodk_mirror, robodk_station
from cell_live.adapters.robodk_mirror import CUT_WORDS, SIGNAL
from cell_live.adapters.robodk_station import NO_SCENE_LABEL, NOT_KNOWN, STATION_NAME
from cell_live.cellview.timeline import scene_at
from cell_live.tests.cellview_fakes import fixture_timeline, layout, preview_timeline
from cell_live.tests.robodk_fakes import RUNMODE_SIMULATE, Clock, FakeRoboDK, LicenseError, fake_mirror, robot_library

M1, NOVA = "Dobot M1 Pro (RoboDK's Dobot M1 model stands in)", "Dobot Nova 2 (DRAFT)"
HOME = {"tool_mm": [197.6, 302.4, 189.7], "r_deg": -36.9, "joints_deg": [82.27, -50.87]}  # Choton's home of 17 Nov
PICK = {"tool_mm": [195.9, -49.3, 62.3], "r_deg": -117.6, "joints_deg": [45.54, -119.33]}  # a card pick of 18 Nov


def scene(kind="replay", label="REPLAY of HARDWARE RUN 20261118_100236", robots=None, conveyors=None, sensors=None, box=None, objects=()):
    return {"source": {"kind": kind, "label": label, "notes": []}, "t_s": 0.0, "robots": robots or {}, "conveyors": conveyors or {},
            "sensors": sensors or {}, "objects": list(objects),
            "box": box or {"at_mm": None, "angle_deg": 0, "state": "none", "contents": [], "lid": "none", "lid_at_mm": None}}


def shown(tmp_path, name="v1", rdk=None, **settings):
    """A mirror that is linked and shows the layout: (the stand-in RoboDK, the mirror)."""
    rdk = rdk or FakeRoboDK()
    mirror = fake_mirror(rdk, robot_library(tmp_path / "library"), **settings)
    assert mirror.connect() and mirror.show_layout(layout(name)), mirror.status()
    return rdk, mirror


def place(item):
    return [round(value, 1) for value in (*item.pose.Pos(), item.pose.turn_deg())]


def test_no_link_is_made_while_the_port_does_not_answer(tmp_path):
    rdk = FakeRoboDK()
    mirror = fake_mirror(rdk, tmp_path, answers=False)
    assert mirror.connect() is False and rdk.links == [] and rdk.calls == []
    status = mirror.status()
    assert status["state"] == "NOT_OBSERVABLE" and "open RoboDK first" in status["words"] and "never started from here" in status["words"]
    assert mirror.show_layout(layout()) is False and mirror.snapshot(tmp_path / "no.png") is False
    assert mirror.push(scene())["sent"] == 0 and rdk.links == [] and status["cut"] is False and status["pushes"] == 0
    named = FakeRoboDK()  # the word localhost would let robolink start RoboDK: the link is made to 127.0.0.1
    assert fake_mirror(named, tmp_path, host="localhost", port=20560).connect() and named.links == [("127.0.0.1", 20560)]


def test_simulate_mode_is_set_before_anything_else(tmp_path):
    rdk, mirror = shown(tmp_path)
    assert rdk.calls[0] == ("setRunMode", None, (RUNMODE_SIMULATE,)) and rdk.run_mode == RUNMODE_SIMULATE and rdk.count("setRunMode") == 1
    assert rdk.calls[1] == ("ShowMessage", None, (NO_SCENE_LABEL, False))  # the status bar, never a window that waits
    assert mirror.status()["state"] == "OK" and mirror.status()["words"] == "connected to RoboDK, no scene yet"
    assert rdk.view is not None and rdk.active.name == STATION_NAME and mirror.connect() and len(rdk.links) == 1  # never linked twice
    mirror.push(scene(robots={"m1pro": HOME}))
    assert [call[0] for call in rdk.calls].index("setJoints") > [call[0] for call in rdk.calls].index("AddFile") > 0


def test_the_m1_pro_is_drawn_from_its_own_joints_its_tool_height_and_its_turn(tmp_path):
    rdk, mirror = shown(tmp_path)
    robot, base = rdk.named(M1), rdk.named("Dobot M1 Base")
    for given, wrist in ((HOME, 82.27 - 50.87 + 36.9), (PICK, 45.54 - 119.33 + 117.6)):
        result = mirror.push(scene(robots={"m1pro": given}))
        assert robot.joints == pytest.approx([given["tool_mm"][2], *given["joints_deg"], wrist]) and result["clamped"] == []
        tool = base.pose * robot.SolveFK(robot.joints)  # the model's own kinematics, in the cell frame
        assert math.dist(tool.Pos(), given["tool_mm"]) < 0.05 and tool.turn_deg() == pytest.approx(given["r_deg"])
        assert mirror.joints["m1pro"] == robot.joints
    mirror.push(scene(robots={"m1pro": {**PICK, "joints_deg": None}}))  # no joints in the scene: from the tool point
    assert robot.joints[:3] == pytest.approx([62.3, 45.54, -119.33], abs=0.02)
    before = list(robot.joints)
    mirror.push(scene(robots={"m1pro": {"tool_mm": None, "joints_deg": None}}))  # nothing known: the arm stays
    assert robot.joints == before
    result = mirror.push(scene(robots={"m1pro": {"tool_mm": [100.0, 100.0, 300.0], "r_deg": 0.0, "joints_deg": [95.0, -140.0]}}))
    assert robot.joints == [250.0, 90.0, -135.0, -45.0] and result["state"] == "WARN" and len(result["clamped"]) == 3
    assert "joint 2: 95.0 is outside the RoboDK model's -90 to 90; drawn at 90" in result["clamped"][1]
    assert mirror.push(scene(robots={"m1pro": HOME}))["clamped"] == [] and mirror.status()["state"] == "OK"


def test_the_nova_2_asks_robodk_for_a_pose_only_when_the_scene_has_no_joints(tmp_path):
    rdk, mirror = shown(tmp_path, "v2_draft")
    robot = rdk.named(NOVA)
    tool_only = {"nova2": {"tool_mm": [1000.0, 0.0, 100.0], "joints_deg": None}}
    mirror.push(scene("preview", "SIMULATION, assumed parameters: V2 cycle preview", tool_only))
    asked = [call[2][0] for call in rdk.calls if call[0] == "SolveIK"]
    assert len(asked) == 1 and asked[0].Pos() == pytest.approx([100.0, 0.0, 100.0])  # in its own base frame: the base stands at (900, 0)
    assert asked[0].rows[2][2] == pytest.approx(-1.0)  # the tool points down
    assert robot.joints == pytest.approx([10.0, 0.0, 10.0, 0.0, 90.0, 0.0])  # what the stand-in answers for that point
    own = [10.0, -20.0, 30.0, 40.0, 50.0, 400.0]
    result = mirror.push(scene("live", "LIVE: the real cell", {"nova2": {"tool_mm": [1000.0, 0.0, 100.0], "joints_deg": own}}))
    assert robot.joints == [10.0, -20.0, 30.0, 40.0, 50.0, 360.0] and rdk.count("SolveIK") == 1 and len(result["clamped"]) == 1
    rdk.reachable = False
    result = mirror.push(scene("preview", "x", {"nova2": {"tool_mm": [5000.0, 0.0, 0.0], "joints_deg": None}}))
    assert robot.joints[5] == 360.0 and result["state"] == "WARN" and "no pose of the RoboDK model reaches" in result["problems"][0]
    assert rdk.count("MoveJ", "MoveL") == 0


def test_what_a_robot_holds_hangs_under_its_tool(tmp_path):
    rdk, mirror = shown(tmp_path)
    candy = {"id": "candy_1", "type": "candy", "x_mm": 198.4, "y_mm": -46.9, "angle_deg": 89}
    mirror.push(scene(robots={"m1pro": {**PICK, "holding": None}}, objects=[candy]))
    shape = next(item for item in rdk.active.items if item.name.startswith("candy") and item.visible)
    assert place(shape) == [198.4, -46.9, 60.0, 89.0]  # on the belt, as the scene says
    mirror.push(scene(robots={"m1pro": {"tool_mm": [300.0, 50.0, 150.0], "r_deg": 0, "joints_deg": [40.0, -60.0], "holding": "candy"}}))
    held = [item for item in rdk.active.items if item.name.startswith("candy") and item.visible]
    assert len(held) == 1 and place(held[0]) == [300.0, 50.0, 140.0, 0.0]  # its top at the tool: the candy is 10 mm high
    calls = len(rdk.calls)
    result = mirror.push(scene(robots={"m1pro": {"tool_mm": [320.0, 40.0, 140.0], "r_deg": 0, "joints_deg": [35.0, -50.0], "holding": "candy"}}))
    assert place(held[0]) == [320.0, 40.0, 130.0, 0.0] and result["sent"] == 4  # Render, the joints, one pose, Render
    assert [call[0] for call in rdk.calls[calls:]] == ["Render", "setJoints", "setPose", "Render"]
    box = {"at_mm": [349.6, 38.7], "angle_deg": 3, "state": "open", "contents": ["candy"], "lid": "none", "lid_at_mm": None}
    mirror.push(scene(robots={"m1pro": {"tool_mm": [333.3, 133.9, 102.7], "r_deg": 0, "joints_deg": [48.0, -52.2], "holding": "lid"}}, box=box))
    assert place(rdk.named("Lid")) == [333.3, 133.9, 78.7, 3.0] and place(rdk.named("Box (not measured)")) == [349.6, 38.7, 60.0, 3.0]
    in_box = [item for item in rdk.active.items if item.name.startswith("candy") and item.visible]
    assert len(in_box) == 1 and math.dist(in_box[0].pose.Pos()[:2], [349.6, 38.7]) == pytest.approx(22.0) and in_box[0].pose.Pos()[2] == 63.5


def test_a_second_identical_push_sends_nothing_and_a_change_sends_only_itself(tmp_path):
    rdk, mirror = shown(tmp_path, "v2_draft")
    timeline = preview_timeline()
    first = mirror.push(scene_at(timeline, 14.0))
    calls, joints = len(rdk.calls), rdk.count("setJoints")
    assert first["sent"] > 10 and rdk.calls[calls - first["sent"]] == ("Render", None, (False,)) and rdk.calls[-1] == ("Render", None, (True,))
    again = mirror.push(scene_at(timeline, 14.0))
    assert again["sent"] == 0 and len(rdk.calls) == calls and rdk.count("setJoints") == joints and again["pushes"] == 2
    changed = scene_at(timeline, 14.0)
    changed["conveyors"]["candy_belt"]["running"] = True
    assert mirror.push(changed)["sent"] == 3 and [call[0] for call in rdk.calls[calls:]] == ["Render", "setColor", "Render"]
    assert rdk.named("Belt A (candy): flow, and whether it runs").colour == SIGNAL[True]


def test_when_robodk_cuts_the_link_the_mirror_stops_says_so_and_never_links_again(tmp_path):
    for error in (ConnectionResetError, LicenseError):
        rdk = FakeRoboDK(error=error)
        mirror = fake_mirror(rdk, robot_library(tmp_path / "library"))
        assert mirror.connect() and mirror.show_layout(layout("v2_draft"))
        timeline = preview_timeline()
        mirror.push(scene_at(timeline, 0.0))
        rdk.cut_after = len(rdk.calls) + 3  # the fourth call from now is refused, and every call after it
        result = mirror.push(scene_at(timeline, 14.0))  # does not raise
        assert result["cut"] is True and result["state"] == "WARN" and result["sent"] == 4
        assert result["words"].startswith(CUT_WORDS) and "licence limits API calls (Free licence)" in result["words"]
        assert error.__name__ in result["words"] and "No new connection is made" in result["words"]
        calls = len(rdk.calls)
        for t_s in (20.0, 30.0, 45.0):
            assert mirror.push(scene_at(timeline, t_s))["sent"] == 0
        assert mirror.snapshot(tmp_path / "cut.png") is False and mirror.show_layout(layout("v2_draft")) is False
        assert mirror.connect() is False and len(rdk.calls) == calls and len(rdk.links) == 1 and mirror.status()["calls"] == calls + 1
        mirror.close(keep_station=False)
        assert len(rdk.calls) == calls and mirror.status()["cut"] is True and mirror.status()["words"].startswith(CUT_WORDS)
    early = FakeRoboDK(cut_after=40)  # cut while the station is built
    mirror = fake_mirror(early, robot_library(tmp_path / "library"))
    assert mirror.connect() and mirror.show_layout(layout()) is False and mirror.status()["cut"] and mirror.push(scene())["sent"] == 0
    assert "at API call 41" in mirror.status()["words"] and len(early.calls) == 40


def test_a_call_that_robodk_does_not_take_is_said_and_the_mirror_goes_on(tmp_path):
    rdk, mirror = shown(tmp_path)
    robot = rdk.named(M1)

    def refused(joints):
        raise RuntimeError("Invalid item provided")

    robot.setJoints = refused
    result = mirror.push(scene(robots={"m1pro": HOME}))  # does not raise
    assert result["state"] == "WARN" and result["words"] == "RuntimeError: Invalid item provided" and result["cut"] is False
    assert rdk.calls[-1] == ("Render", None, (True,))  # RoboDK draws again
    del robot.setJoints
    assert mirror.push(scene(robots={"m1pro": HOME}))["state"] == "OK" and robot.joints[0] == 189.7 and len(rdk.links) == 1
    assert mirror.push({"source": {"kind": "replay", "label": "x"}, "objects": [{"type": "candy"}]})["state"] == "WARN"  # a scene that lacks a part


def test_only_real_data_is_called_a_mirror(tmp_path):
    rdk, mirror = shown(tmp_path)
    for kind, label, words in (("replay", "REPLAY of HARDWARE RUN 20261118_100236", "ROBODK MIRROR: REPLAY of HARDWARE RUN 20261118_100236"),
                               ("live", "LIVE: the real cell", "ROBODK MIRROR: LIVE: the real cell"),
                               ("preview", "SIMULATION, assumed parameters: V2 cycle preview",
                                "ROBODK SIMULATION, assumed parameters: V2 cycle preview"),
                               ("something new", "a model", "ROBODK SIMULATION, assumed parameters: a model")):
        result = mirror.push(scene(kind, label))
        assert result["label"] == words == result["words"] and rdk.messages[-1] == words
        assert words in [item.name for item in rdk.active.items]  # the frame whose name RoboDK writes in the 3D view
        assert rdk.calls[-3][:2] == ("ShowMessage", None) and rdk.calls[-3][2][1] is False
    assert robodk_mirror.scene_label({"kind": "replay"}) == "ROBODK MIRROR: no label"


def test_no_move_command_is_ever_sent(tmp_path):
    for name, timeline in (("v1", fixture_timeline()), ("v2_draft", preview_timeline())):
        rdk, mirror = shown(tmp_path, name)
        for step in range(int(timeline["duration_s"] / 1.5) + 2):
            assert mirror.push(scene_at(timeline, step * 1.5))["state"] == "OK"
        assert rdk.count("MoveJ", "MoveL") == 0 and rdk.count("setJoints") > 5 and mirror.status()["problems"] == []
        assert set(call[0] for call in rdk.calls) <= {
            "setRunMode", "ShowMessage", "getOpenStations", "Name", "AddStation", "Render", "AddFrame", "AddFile", "AddShape", "Parent",
            "JointLimits", "SolveFK", "SolveIK", "setName", "setColor", "setParent", "setPose", "setVisible", "setJoints", "setViewPose"}
    for module in (robodk_mirror, robodk_station):
        source = Path(module.__file__).read_text(encoding="utf-8")
        for word in ("MoveJ", "MoveL", "MoveC", ".Move", "RunProgram", "RunInstruction", "setDO", "setAO", "ConnectSafe", "RUNMODE_RUN_ROBOT",
                     "Save", "cell_station.rdk\")", "import robodk", "from robodk", "socket"):
            assert word not in source, f"{module.__name__} mentions {word}"
        assert "localhost" not in source.replace('"127.0.0.1" if host == "localhost" else host', "").replace("the word localhost", "")


def test_conveyors_sensors_box_and_lid_look_as_the_scene_says(tmp_path):
    rdk, mirror = shown(tmp_path, "v2_draft")
    band, sensor = rdk.named("Long conveyor: flow, and whether it runs"), rdk.named("Box sensor at the Nova 2 (DRAFT)")
    box, lid = rdk.named("Box (DRAFT)"), rdk.named("Lid")
    open_box = {"at_mm": [360, -450], "angle_deg": 0, "state": "open", "contents": [], "lid": "beside", "lid_at_mm": [360, -320]}
    mirror.push(scene("preview", "x", conveyors={"long_conveyor": {"running": True}}, sensors={"s1_nova": {"active": False}}, box=open_box))
    assert band.colour == SIGNAL[True] and sensor.colour == SIGNAL[False] and rdk.named("Belt A (candy): flow, and whether it runs").colour == NOT_KNOWN
    assert box.visible and place(box) == [360.0, -450.0, 61.3, 0.0] and lid.visible and place(lid) == [360.0, -320.0, 61.3, 0.0]
    closed = {**open_box, "state": "closed", "lid": "on", "lid_at_mm": None, "contents": ["candy", "candy", "card"]}
    mirror.push(scene("preview", "x", conveyors={"long_conveyor": {"running": None}}, sensors={"s1_nova": {"active": True}}, box=closed))
    assert band.colour == NOT_KNOWN and sensor.colour == SIGNAL[True]
    assert place(lid) == [360.0, -450.0, round(61.3 + 43 + 2 - 24, 1), 0.0]  # over the box, its top 2 mm above the rim
    inside = sorted(place(item)[:3] for item in rdk.active.items if item.name.startswith(("candy", "card")) and item.visible)
    assert inside == [[360.0, -472.0, 64.8], [360.0, -450.0, 84.8], [360.0, -428.0, 74.8]]  # two candies side by side, the card on them
    mirror.push(scene("preview", "x"))  # the box has left the cell
    assert not box.visible and not lid.visible and not any(item.visible for item in rdk.active.items if item.name.startswith(("candy", "card")))
    many = [{"id": f"candy_{n}", "type": "candy", "x_mm": 500.0, "y_mm": -800.0 + 30 * n, "angle_deg": 90} for n in range(8)]
    result = mirror.push(scene("preview", "x", objects=many))
    assert result["state"] == "WARN" and result["problems"] == ["2 candy object(s) not drawn: only 6 shapes are kept ready"]


def test_a_picture_is_one_command_and_closing_touches_only_the_mirrors_own_station(tmp_path):
    rdk, mirror = shown(tmp_path, rdk=FakeRoboDK(stations=("the user's own station",)))
    picture = tmp_path / "pictures" / "one.png"
    assert mirror.snapshot(picture) and picture.is_file() and rdk.calls[-1] == ("Command", None, ("Snapshot", str(picture)))
    rdk.active = rdk.stations[0]  # the user has made another station the active one
    mirror.close(keep_station=False)
    assert [one.name for one in rdk.stations] == ["the user's own station", STATION_NAME] and rdk.count("CloseStation") == 0
    assert rdk.disconnected and mirror.status()["state"] == "NOT_OBSERVABLE" and mirror.push(scene())["sent"] == 0
    other, own = shown(tmp_path, rdk=FakeRoboDK(stations=("the user's own station",)))
    own.close()  # the default keeps the station
    assert other.count("CloseStation") == 0 and len(other.stations) == 2
    third, closing = shown(tmp_path, rdk=FakeRoboDK(stations=("the user's own station",)))
    closing.close(keep_station=False)
    assert [one.name for one in third.stations] == ["the user's own station"] and third.count("Save") == 0


def test_calls_are_spaced_and_pushes_are_at_most_about_two_per_second(tmp_path):
    clock = Clock()
    rdk, mirror = shown(tmp_path, clock=clock, call_gap_s=0.12)
    ends = []
    for joints in ([40.0, -60.0], [41.0, -61.0], [42.0, -62.0]):
        mirror.push(scene(robots={"m1pro": {"tool_mm": [300.0, 50.0, 150.0], "r_deg": 0, "joints_deg": joints}}))
        ends.append(clock())
    assert all(later - earlier >= 0.5 for earlier, later in zip(ends, ends[1:]))
    assert clock() - 100.0 >= (len(rdk.calls) - 1) * 0.12 and mirror.status()["calls"] == len(rdk.calls)
