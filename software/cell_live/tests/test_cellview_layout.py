"""The cell layouts (cellview/layout.py): both load, every element says how sure it is and where it comes from."""

import copy
import json
import shutil
from pathlib import Path

import pytest

from cell_live.cellview.layout import ELEMENT_LISTS, LAYOUT_NAMES, STATUSES, LayoutError, layout_name, load_layout
from cell_live.config_store import LAB_FIELDS, ConfigStore
from cell_live.live_config import DEFAULT_LIVE_CONFIG_PATH, load_live_config
from cell_live.tests.cellview_fakes import CALIBRATION, CHOTON_ROBOT, cell_config, layout


def elements(cell):
    return [part for kind in ELEMENT_LISTS for part in cell[kind]] + [cell["camera"], *cell["items"].values()]


@pytest.mark.parametrize("name", LAYOUT_NAMES)
def test_both_layouts_load_from_the_repo_files_and_every_element_has_status_and_source(name):
    cell = load_layout(name, load_live_config())  # live_config.json, Choton's settings.json and calibration as they are
    assert cell["name"] == name and cell["frame"] == "M1 Pro base, mm" and set(cell["view_mm"]) == {"x", "y"}
    for part in elements(cell):
        assert part["status"] in STATUSES and part["source"].strip(), part
    for robot, sure in cell["stations_status"].items():
        assert sure["status"] in STATUSES and sure["source"] and all(len(point) == 3 for point in cell["stations"][robot].values())
    assert list(cell["status_counts"]) == list(STATUSES) and sum(cell["status_counts"].values()) == len(elements(cell))
    assert all(part["id"] for kind in ELEMENT_LISTS for part in cell[kind]) and cell["notes"]
    json.dumps(cell)  # the whole layout goes out as JSON


def test_v1_reads_its_numbers_from_the_config_and_from_chotons_settings():
    config, cell = cell_config(), layout()
    robot = cell["robots"][0]
    assert robot["id"] == "m1pro" and robot["kind"] == "scara" and robot["base_mm"] == [0, 0] and robot["status"] == "VERIFIED"
    assert robot["links_mm"] == [config.value("dobot", "link1_mm"), config.value("dobot", "link2_mm")]
    assert robot["reach_mm"] == [175, 375] and robot["arm_side"] == "left" and "dobot.link1_mm" in robot["source"]
    zones = {zone["id"]: zone for zone in cell["zones"]}
    x_min, x_max, y_min, y_max = config.value("control", "pick_area_mm")
    assert zones["pick_area"]["rect_mm"] == {"x": [x_min, x_max], "y": [y_min, y_max]}
    assert zones["feed_stop_line"]["line_mm"] == [[x_min, -15], [x_max, -15]]
    assert zones["box_slot"]["at_mm"] == CHOTON_ROBOT["box_slots"][0] and zones["box_slot"]["size_mm"] == cell["items"]["lid"]["size_mm"][:2]
    assert "settings.json robot.box_slots.0" in zones["box_slot"]["source"]
    assert cell["stations"] == {"m1pro": {"park": CHOTON_ROBOT["home"][:3], "box": [349.6, 38.7, CHOTON_ROBOT["place_z"]]}}
    assert cell["stations_status"]["m1pro"]["status"] == "VERIFIED"
    assert [belt["id"] for belt in cell["conveyors"]] == ["object_belt", "box_belt"]
    assert all(belt["status"] == "ASSUMED" and "not measured" in belt["source"] for belt in cell["conveyors"])
    assert cell["sensors"][0]["status"] == "ASSUMED" and cell["conveyors"][1]["not_observable"].startswith("no link to this PC")


def test_a_setting_of_ours_is_exact_and_counts_as_verified_with_its_source_carried_over():
    zones = {zone["id"]: zone for zone in layout()["zones"]}
    assert zones["pick_area"]["status"] == "VERIFIED" and "live_config.json control.pick_area_mm (SETTING)" in zones["pick_area"]["source"]
    assert zones["feed_stop_line"]["status"] == "VERIFIED" and "control.feed_stop_y_mm" in zones["feed_stop_line"]["source"]


def test_an_element_takes_the_weakest_status_of_what_it_uses():
    locked = {row["id"]: row for row in layout()["io"]}
    assert locked["object_belt.run"]["channel"] == 3 and locked["object_belt.run"]["on_level"] is None
    assert locked["object_belt.run"]["status"] == "CONFIRM" and "dobot.belt_on_value (CONFIRM)" in locked["object_belt.run"]["source"]
    assert locked["m1pro.vacuum"] == {**locked["m1pro.vacuum"], "channel": 1, "on_level": 1, "status": "VERIFIED"}
    tested = {row["id"]: row for row in layout(levels=(0, 1, 1))["io"]}
    assert tested["object_belt.run"]["on_level"] == 0 and tested["object_belt.run"]["status"] == "VERIFIED"
    assert tested["object_belt.enable"]["channel"] == 16 and tested["object_belt.enable"]["on_level"] == 1
    practice = load_layout("v1", cell_config(), {**CHOTON_ROBOT, "_practice": True})
    assert {zone["id"]: zone for zone in practice["zones"]}["box_slot"]["status"] == "ASSUMED"
    assert practice["stations_status"]["m1pro"]["status"] == "ASSUMED"


def test_the_calibration_gives_the_marks_and_the_view_of_the_camera():
    cell, file = layout(), json.loads(CALIBRATION.read_text(encoding="utf-8"))
    marks = [zone for zone in cell["zones"] if zone["id"].startswith("calibration_mark_")]
    assert [mark["at_mm"] for mark in marks] == file["robot_points"] and len(marks) == 5
    assert all(mark["status"] == "VERIFIED" and file["created"] in mark["source"] for mark in marks)
    camera = cell["camera"]
    assert len(camera["view_mm"]) == 4 and camera["status"] == "VERIFIED" and "mean error 0.27 mm" in camera["source"]
    assert camera["height_mm"] is None and camera["height_status"] == "CONFIRM"
    h = file["H"]
    assert camera["view_mm"][0] == [round(h[0][2] / h[2][2], 1), round(h[1][2] / h[2][2], 1)]  # pixel (0, 0)
    turned = {"for_calibration": file["created"], "pixel_to_calibration_pixel": [[1, 0, 10], [0, 1, 0], [0, 0, 1]]}
    config = cell_config(calibration__view_correction=turned)
    config.raw["calibration"]["view_correction"]["status"] = "FROM PHOTO"
    corrected = load_layout("v1", config, copy.deepcopy(CHOTON_ROBOT))["camera"]
    assert corrected["view_mm"] != camera["view_mm"] and corrected["status"] == "FROM PHOTO" and "view correction" in corrected["source"]


def test_the_v2_draft_claims_nothing_that_is_not_measured():
    cell = layout("v2_draft")
    robots = {robot["id"]: robot for robot in cell["robots"]}
    assert robots["m1pro"]["status"] == "VERIFIED" and robots["nova2"]["status"] == "ASSUMED"
    assert robots["nova2"]["kind"] == "six_axis" and "links_mm" not in robots["nova2"] and robots["nova2"]["reach_mm"] == [0, 625]
    assert [belt["id"] for belt in cell["conveyors"]] == ["long_conveyor", "candy_belt", "card_belt"]
    assert [sensor["id"] for sensor in cell["sensors"]] == ["s1_nova", "s2_m1"]
    drawn = cell["conveyors"] + cell["sensors"] + cell["zones"] + [cell["camera"]]
    assert all(part["status"] in ("ASSUMED", "CONFIRM") for part in drawn)
    assert cell["io"] and all(row["status"] == "CONFIRM" and row["on_level"] is None for row in cell["io"])
    assert {row["device"] for row in cell["io"]} >= {"belt_1", "belt_2", "long_conveyor", "s1_nova", "s2_m1"}
    assert set(cell["stations"]["nova2"]) == {"park", "candy_pick", "box_at_nova"}
    assert set(cell["stations"]["m1pro"]) == {"park", "card_pick", "box_at_m1", "lid_pick"}
    assert all(sure["status"] == "ASSUMED" for sure in cell["stations_status"].values()) and cell["places_status"]["status"] == "ASSUMED"
    assert set(cell["box_places"]) == {"infeed", "at_nova", "at_m1", "out"} and cell["box_places"]["at_m1"] == [120, -330]
    assert set(cell["object_places"]) == {"candy_belt", "candy_pick", "card_belt", "card_pick"}
    assert cell["items"] == layout()["items"] and cell["camera"]["height_status"] == "CONFIRM"
    assert cell["status_counts"]["VERIFIED"] == 3  # the M1 Pro itself and the two measured test objects
    assert any("belt_1 and belt_2" in note for note in cell["notes"])
    # the arrangement of 3 Dec: the team's names, the small belts at right angles to the long conveyor, photos as the source
    assert {robot["team_name"]: robot["id"] for robot in cell["robots"]} == {"Robot A": "nova2", "Robot B": "m1pro"}
    belts = {belt["id"]: belt for belt in cell["conveyors"]}
    assert belts["candy_belt"]["name"] == "Belt A (candy)" and belts["card_belt"]["name"] == "Belt B (cards)"
    assert abs(belts["long_conveyor"]["flow_deg"]) == 180 and belts["candy_belt"]["flow_deg"] == belts["card_belt"]["flow_deg"] == -90
    assert all("planning/img/v2_cell_3dec/" in belt["source"] and "not measured" in belt["source"] for belt in cell["conveyors"])
    photos = Path(__file__).resolve().parents[3] / "planning" / "img" / "v2_cell_3dec"  # the team's course repository
    if photos.is_dir():
        assert all((photos / f"v2_cell_3dec_{name}.jpg").is_file() for name in ("top_a", "top_b", "front"))


def test_what_cannot_be_resolved_is_an_error_and_what_is_not_set_is_left_out_with_a_note():
    with pytest.raises(LayoutError, match="unknown layout 'v3'"):
        load_layout("v3", cell_config())
    broken = cell_config()
    del broken.raw["dobot"]["link1_mm"]
    with pytest.raises(LayoutError, match="link1_mm"):
        load_layout("v1", broken, copy.deepcopy(CHOTON_ROBOT))
    with pytest.raises(LayoutError):
        load_layout("v1", cell_config(), {"home": [1, 2, 3, 4]})  # Choton's block without a box slot
    without = layout(control__pick_area_mm=None)
    assert not {"pick_area", "feed_stop_line"} & {zone["id"] for zone in without["zones"]}
    assert sum("is not drawn" in note for note in without["notes"]) == 2


def test_the_layout_in_use_is_a_setting_that_the_settings_screen_can_change(tmp_path):
    assert layout_name(load_live_config()) in LAYOUT_NAMES and layout_name(cell_config(cell__layout="v2_draft")) == "v2_draft"
    older = cell_config()
    del older.raw["cell"]
    assert layout_name(older) == "v1"  # a settings file from before the Cell view
    assert LAB_FIELDS["cell.layout"] == ("choice", LAYOUT_NAMES)
    path = tmp_path / "live_config.json"
    shutil.copy2(DEFAULT_LIVE_CONFIG_PATH, path)
    store = ConfigStore(lambda: load_live_config(path))
    refused = store.save({"section": "cell", "key": "layout", "value": "v9", "status": "SETTING", "source": "test"})
    assert refused["saved"] is False and "must be one of" in refused["problems"][0]
    saved = store.save({"section": "cell", "key": "layout", "value": "v2_draft", "status": "SETTING", "source": "test: the new cell is in use"})
    assert saved["saved"] is True and layout_name(load_live_config(path)) == "v2_draft"
