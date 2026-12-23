"""The cell as a RoboDK station built from the layout (adapters/robodk_station.py), against a stand-in for RoboDK."""

import math
from dataclasses import replace

import pytest

from cell_live.adapters.robodk_mirror import Pace
from cell_live.adapters.robodk_station import (CELL_FRAME, GREY, NO_SCENE_LABEL, NOT_KNOWN, POOL, ROBOT_COLOURS, STATION_NAME, ZONE,
                                               StationError, build_station, flow_band, plan_shapes, prism, rect, view_pose)
from cell_live.tests.cellview_fakes import layout
from cell_live.tests.robodk_fakes import ROBOMATH, Clock, FakeRoboDK, fake_modules, robot_library

M1_NAME = "Dobot M1 Pro (RoboDK's Dobot M1 model stands in)"


def build(tmp_path, name="v1", rdk=None, clock=None, call_gap_s=0.12):
    rdk, clock = rdk or FakeRoboDK(), clock or Clock()
    pace = Pace(call_gap_s, clock.sleep, clock)
    return rdk, build_station(rdk, fake_modules(rdk), layout(name), robot_library(tmp_path / "library"), pace), pace


def extent(points, axis):
    return min(point[axis] for point in points), max(point[axis] for point in points)


def test_the_v1_cell_is_built_from_its_layout_in_a_station_of_its_own(tmp_path):
    rdk, station, pace = build(tmp_path, rdk=FakeRoboDK(stations=("the user's own station",)))
    assert [one.name for one in rdk.stations] == ["the user's own station", STATION_NAME] and rdk.active.name == STATION_NAME
    assert rdk.stations[0].items == []  # nothing is put into another station
    assert station.calls == pace.calls == len(rdk.calls) and station.layout == "v1"
    names = [item.name for item in rdk.active.items]
    assert sorted(names) == sorted([*station.names, NO_SCENE_LABEL, "Dobot M1 Base"]) and len(set(names)) == len(names)
    for name in (CELL_FRAME, M1_NAME, "Object belt (not measured)", "Object belt: flow, and whether it runs", "Box belt (not measured)",
                 "Box sensor (E18-D80NK) (not measured)", "Pick area", "Stop line", "Box slot", "Calibration marks (5)",
                 "USB camera: its view on the belt plane", "Box (not measured)", "Lid", "candy 1", "candy 6", "card 3"):
        assert name in station.names, name
    assert set(station.robots) == {"m1pro"} and "Dobot Nova 2" not in " ".join(names)
    assert all(item.parent is rdk.named(CELL_FRAME) for item in rdk.active.items if item.name not in (CELL_FRAME, M1_NAME))
    assert rdk.calls[rdk.calls.index(("Render", None, (False,))) + 1][0] in ("AddFrame", "Item") and rdk.calls[-1] == ("Render", None, (True,))
    files = [call[2][0] for call in rdk.calls if call[0] == "AddFile"]
    assert [name.replace("\\", "/").split("/")[-1] for name in files] == ["Dobot-M1.robot"]  # a robot file, never a station file
    assert not rdk.count("MoveJ", "MoveL", "setJoints", "Save") and "ASSUMED" in station.notes[0] and station.surface_mm == 60.0


def test_the_v2_draft_has_both_robots_three_conveyors_and_says_draft(tmp_path):
    rdk, station, _pace = build(tmp_path, "v2_draft")
    for name in (M1_NAME, "Dobot Nova 2 (DRAFT)", "Long conveyor (DRAFT)", "Belt A (candy) (DRAFT)", "Belt B (cards) (DRAFT)",
                 "Box sensor at the Nova 2 (DRAFT)", "Box sensor at the M1 Pro (DRAFT)", "Candy pick area (DRAFT)",
                 "Box stop at the M1 Pro (DRAFT)", "RealSense D435: its view on the belt plane (DRAFT)", "Box (DRAFT)", "Lid"):
        assert name in station.names, name
    assert set(station.robots) == {"m1pro", "nova2"} and station.robots["nova2"].kind == "six_axis"
    assert station.surface_mm == pytest.approx(62.3 - 1) and "card pick height" in station.notes[0]  # the card pick height less the card
    assert any("Dobot Nova 2: its base is drawn at z = 0 (ASSUMED" in note for note in station.notes)
    nova_base, m1_base = rdk.named("Dobot Nova 2 Base"), rdk.named("Dobot M1 Base")
    assert nova_base.pose.Pos() == [900, 0, 0.0] and nova_base.pose.turn_deg() == pytest.approx(0)
    assert m1_base.pose.Pos() == [0, 0, 53.0] and m1_base.pose.turn_deg() == 0  # so that the model's lift is the tool z
    assert station.robots["m1pro"].lower == [0.0, -90.0, -135.0, -180.0] and len(station.robots["nova2"].upper) == 6
    assert station.robots["nova2"].in_base([900, 0, 100]) == pytest.approx([0, 0, 100])
    assert station.robots["nova2"].in_base([1000, 0, 100]) == pytest.approx([100, 0, 100])  # drawn with its x like the M1 Pro's
    assert station.robots["nova2"].in_cell([100, 20, 5]) == pytest.approx([1000, 20, 5])
    turned = replace(station.robots["nova2"], base_mm=(640.0, -450.0, 0.0), base_deg=180.0)  # a base that is turned
    assert turned.in_base([540, -450, 100]) == pytest.approx([100, 0, 100]) and turned.in_cell([100, 20, 5]) == pytest.approx([540, -470, 5])


def test_building_twice_makes_nothing_twice(tmp_path):
    rdk, first, pace = build(tmp_path, "v2_draft")
    items, made = list(rdk.active.items), {name: rdk.count(name) for name in ("AddShape", "AddFile", "AddFrame", "AddStation", "setName")}
    rdk.named("Long conveyor: flow, and whether it runs").colour = [0.0, 1.0, 0.0, 1.0]  # as a scene had left it
    rdk.named("candy 1").visible = True
    again = build_station(rdk, fake_modules(rdk), layout("v2_draft"), tmp_path / "library", pace)
    assert rdk.active.items == items and [one.name for one in rdk.stations] == [STATION_NAME]
    assert {name: rdk.count(name) for name in made} == made  # nothing was added or named again
    assert 0 < again.calls < first.calls / 2 and again.names == first.names
    assert again.items["conveyor:long_conveyor"] is first.items["conveyor:long_conveyor"] and again.robots["nova2"].item is first.robots["nova2"].item
    assert rdk.named("Long conveyor: flow, and whether it runs").colour == NOT_KNOWN and not rdk.named("candy 1").visible


def test_another_layout_gets_a_new_station_and_the_old_one_is_closed_unsaved(tmp_path):
    rdk, _first, pace = build(tmp_path, "v2_draft", rdk=FakeRoboDK(stations=("the user's own station",)))
    station = build_station(rdk, fake_modules(rdk), layout("v1"), tmp_path / "library", pace)
    assert [one.name for one in rdk.stations] == ["the user's own station", STATION_NAME]
    closed = [call for call in rdk.calls if call[0] == "CloseStation"]
    assert closed == [("CloseStation", STATION_NAME, ())] and not rdk.count("Save")  # only the mirror's own station
    assert sorted(item.name for item in rdk.active.items) == sorted([*station.names, NO_SCENE_LABEL, "Dobot M1 Base"])


def test_a_missing_robot_file_is_said_before_any_call_to_robodk(tmp_path):
    rdk, library = FakeRoboDK(), robot_library(tmp_path / "library", ("Dobot-M1.robot",))
    with pytest.raises(StationError) as stop:
        build_station(rdk, fake_modules(rdk), layout("v2_draft"), library, Pace(0.0))
    words = str(stop.value)
    assert str(library / "Dobot-Nova-2.robot") in words and "is missing (Dobot Nova 2)" in words and "online robot library" in words
    assert rdk.calls == []
    with pytest.raises(StationError, match="no RoboDK robot file is known for the kind 'delta'"):
        build_station(rdk, fake_modules(rdk), {**layout("v1"), "robots": [{"id": "x", "name": "X", "kind": "delta"}]}, library, Pace(0.0))


def test_unmeasured_parts_are_lighter_and_half_clear_measured_parts_are_solid(tmp_path):
    rdk, station, _pace = build(tmp_path, "v2_draft")
    lighter_grey = [round(part + (1 - part) * 0.45, 3) for part in GREY] + [0.55]
    assert rdk.named("Long conveyor (DRAFT)").colour == lighter_grey and lighter_grey[0] > GREY[0]
    assert rdk.named(M1_NAME).colour == [0.145, 0.490, 0.878, 1.0]  # the M1 Pro itself is measured: solid blue
    nova = rdk.named("Dobot Nova 2 (DRAFT)").colour
    assert nova[3] == 0.55 and all(light > full for light, full in zip(nova, ROBOT_COLOURS["six_axis"]))
    assert ROBOT_COLOURS["six_axis"] == [0.957, 0.447, 0.188]
    assert rdk.named("Box (DRAFT)").colour[3] == 0.55 and rdk.named("Lid").colour[3] == 1.0 and rdk.named("card 1").colour[3] == 1.0
    v1, _station, _pace = build(tmp_path, "v1")
    assert v1.named("Pick area").colour == ZONE and v1.named("Object belt (not measured)").colour == lighter_grey
    assert v1.named("Object belt: flow, and whether it runs").colour == NOT_KNOWN == v1.named("Box sensor (E18-D80NK) (not measured)").colour


def test_every_shape_stands_where_the_layout_puts_it(tmp_path):
    rdk, station, _pace = build(tmp_path, "v2_draft")
    top, cell = station.surface_mm, layout("v2_draft")
    for belt in cell["conveyors"]:
        points = rdk.named(f"{belt['name']} (DRAFT)").points
        assert len(points) == 36  # 12 triangles: a box
        assert extent(points, 0) == tuple(belt["rect_mm"]["x"]) and extent(points, 1) == tuple(belt["rect_mm"]["y"])
        assert extent(points, 2) == (top - 20, top)
    band = rdk.named("Long conveyor: flow, and whether it runs").points  # flow 180: along x, its point at the downstream end (low x)
    assert extent(band, 1) == pytest.approx((-482, -470)) and extent(band, 0) == pytest.approx((-300, 1200)) and extent(band, 2)[1] == top + 8
    assert [point[1] for point in band if point[0] == pytest.approx(-300)][0] == pytest.approx(-476)  # the tip, in the middle of the rail
    card_band = rdk.named("Belt B (cards): flow, and whether it runs").points  # flow -90: along y, the tip at low y
    assert extent(card_band, 0) == pytest.approx((370, 382))
    assert [point[0] for point in card_band if point[1] == pytest.approx(-160)][0] == pytest.approx(376)
    sensor = rdk.named("Box sensor at the Nova 2 (DRAFT)").points
    assert extent(sensor, 0) == (794, 806) and extent(sensor, 1) == (-496, -484) and extent(sensor, 2)[1] == top + 45
    zone = rdk.named("Candy pick area (DRAFT)").points
    assert extent(zone, 0) == (545, 655) and extent(zone, 1) == (-150, -40) and top < extent(zone, 2)[0] < extent(zone, 2)[1] < top + 2
    camera = rdk.named("RealSense D435: its view on the belt plane (DRAFT)").points
    assert extent(camera, 0) == pytest.approx((-129.5, 919.5)) and extent(camera, 2) == pytest.approx((top + 0.5, top + 760 + 25))
    box, lid, candy = rdk.named("Box (DRAFT)"), rdk.named("Lid"), rdk.named("candy 1")
    assert extent(box.points, 0) == (-77.5, 77.5) and extent(box.points, 1) == (-60, 60) and extent(box.points, 2) == (0, 43)
    assert len(box.points) == 5 * 36 and extent(lid.points, 0) == (-79.5, 79.5) and extent(lid.points, 2) == (0, 24)
    assert extent(candy.points, 0) == (-75, 75) and extent(candy.points, 1) == (-14, 14) and extent(candy.points, 2) == (0, 10)
    assert not any(item.visible for item in (box, lid, candy))
    assert station.hidden == ["box", "lid", *(f"{kind}:{n}" for kind in POOL for n in range(POOL[kind]))]
    v1, _station, _pace = build(tmp_path, "v1")
    line, marks = v1.named("Stop line").points, v1.named("Calibration marks (5)").points
    assert extent(line, 0) == pytest.approx((156.08, 274.43)) and extent(line, 1) == pytest.approx((-16.5, -13.5)) and len(marks) == 5 * 36


def test_the_plan_needs_no_robodk_and_a_solid_has_its_faces_outwards():
    shapes, top, notes = plan_shapes(layout("v1"))
    assert [shape.key for shape in shapes][:5] == ["conveyor:object_belt", "band:object_belt", "conveyor:box_belt", "band:box_belt", "sensor:s1_box"]
    assert top == 60.0 and any("camera body is not drawn" in note for note in notes) and len({shape.name for shape in shapes}) == len(shapes)
    for outline in (rect(0, 2, 0, 1), flow_band({"x": [0, 100], "y": [0, 400]}, -90)):
        points = prism(outline, 0, 3)
        assert len(points) == 3 * (2 * (len(outline) - 2) + 2 * len(outline))
        centre = [sum(point[axis] for point in points) / len(points) for axis in range(3)]
        for a, b, c in zip(points[0::3], points[1::3], points[2::3]):  # the normal of every triangle points away from the middle
            u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
            normal = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
            assert sum(normal[i] * (a[i] - centre[i]) for i in range(3)) > 0


def test_the_pace_leaves_a_gap_between_two_calls_and_the_view_looks_at_the_cell(tmp_path):
    clock = Clock()
    rdk, station, pace = build(tmp_path, clock=clock, call_gap_s=0.12)
    assert len(clock.sleeps) == station.calls - 1 and all(gap == pytest.approx(0.12) for gap in clock.sleeps)
    view = view_pose(ROBOMATH, layout("v1"))  # the world in the frame of the screen: x right, y up, z towards the viewer
    middle, right, near, up = (view.at(point) for point in ([180, 0, 260], [180, 100, 260], [280, 0, 260], [180, 0, 360]))
    assert middle[0] == pytest.approx(0) and middle[1] == pytest.approx(0) and middle[2] < -1000  # in front of the camera
    assert right[0] - middle[0] == pytest.approx(100) and near[1] < middle[1] and near[2] > middle[2] and up[1] > middle[1]
    assert math.dist(view.at([0, 0, 0]), view.at([300, 400, 0])) == pytest.approx(500)  # a pose: nothing is stretched
    for name in ("v1", "v2_draft"):  # RoboDK's view is 30 deg high: the floor of the layout and the top of each robot are in a 16:10 picture
        cell, view = layout(name), view_pose(ROBOMATH, layout(name))
        points = [[x, y, 0] for x in cell["view_mm"]["x"] for y in cell["view_mm"]["y"]] + [[*robot["base_mm"], 650] for robot in cell["robots"]]
        for x, y, z in (view.at(point) for point in points):
            assert z < 0 and abs(y) < math.tan(math.radians(15)) * -z and abs(x) < 1.6 * math.tan(math.radians(15)) * -z, (name, x, y, z)
