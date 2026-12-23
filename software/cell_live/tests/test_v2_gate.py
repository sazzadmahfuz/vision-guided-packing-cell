"""The safety gate of the V2 run (control/v2_gate.py): every value the run sets or reads must be entered and
confirmed, both approvals must be recorded, both robots and the camera must answer. No hardware."""

import ast
import sys
from pathlib import Path

import pytest

from cell_live.control import v2_gate
from cell_live.control.v2_gate import NO_ARM_NOTE, NO_SPEED_NOTE, V2Facts, check
from cell_live.tests.v2_fakes import Camera, ready_config

OK_ROW = {"state": "OK", "detail": "answers", "data": {}}
LAB_VALUES = (  # (setting, the gate item that must refuse without it)
    ("v2__long_run_on_value", 3), ("v2__long_dir_forward_value", 3), ("v2__long_run_do", 3), ("v2__long_dir_do", 3),
    ("v2__long_speed_ao_v", 3), ("v2__belt_a_run_on_value", 4), ("v2__belt_a_dir_forward_value", 4),
    ("v2__belt_b_run_do", 5), ("v2__belt_b_run_on_value", 5), ("v2__belt_b_dir_forward_value", 5),
    ("v2__sensor_nova_di", 7), ("v2__sensor_nova_active_value", 7), ("v2__sensor_m1_di", 7), ("v2__sensor_m1_active_value", 7),
    ("v2__candy_zone_u_min_px", 10), ("v2__card_zone_v_max_px", 10), ("v2__box_travel_timeout_s", 11), ("v2__feed_frames", 11),
)


def facts(config=None, **changes):
    given = {"config": config or ready_config(), "vision": Camera().status(), "robots": {"m1pro": OK_ROW, "nova2": OK_ROW},
             "operator": {"hand_on_estop": True, "boxes": 2}}
    return V2Facts(**{**given, **changes})


def failed(report):
    return [item["number"] for item in report.items if not item["ok"]]


def test_everything_entered_and_answering_passes_and_says_that_no_arm_moves():
    report = check(facts())
    assert report.ok and report.problems == [] and len(report.items) == 12 and failed(report) == []
    assert [item["number"] for item in report.items] == list(range(1, 13))
    assert report.notes == [NO_ARM_NOTE] and "no arm moves" in NO_ARM_NOTE and "by hand" in NO_ARM_NOTE


@pytest.mark.parametrize("name, item", LAB_VALUES)
def test_a_value_that_is_not_set_refuses_and_its_item_names_it(name, item):
    report = check(facts(ready_config(**{name: None})))
    assert not report.ok and failed(report) == [item]
    assert any(name.replace("__", ".") in problem for problem in report.items[item - 1]["problems"])


@pytest.mark.parametrize("status", ["ASSUMED", "CONFIRM"])
def test_a_value_that_was_not_tested_on_the_cell_refuses(status):
    report = check(facts(ready_config(v2__belt_b_run_do=(4, status), v2__sensor_m1_di=(8, status))))
    assert failed(report) == [5, 7]
    assert f"v2.belt_b_run_do = 4 is still {status}: confirm it in the lab" in report.problems
    assert "Output test" in report.items[4]["problems"][-1] and "Live screen" in report.items[6]["problems"][-1]  # how to find it


@pytest.mark.parametrize("section", ["dobot", "nova"])
def test_both_robots_need_the_teachers_approval(section):
    assert failed(check(facts(ready_config(**{f"{section}__teacher_approval": None})))) == [1]
    report = check(facts(ready_config(**{f"{section}__teacher_approval": "yes"})))
    assert failed(report) == [1] and "must hold the teacher's name and the date" in report.problems[0]


def test_only_the_conveyor_run_exists():
    report = check(facts(ready_config(v2__run_stage="both arms")))
    assert failed(report) == [2] and "this console can run conveyors" in report.problems[0]


def test_a_small_belt_may_have_no_direction_output_but_the_long_conveyor_needs_its_direction():
    report = check(facts(ready_config(v2__belt_b_dir_do=None, v2__belt_b_dir_forward_value=None)))
    assert report.ok and "Belt B (cards): no direction output is named (v2.belt_b_dir_do is empty)" in report.notes[1]
    assert failed(check(facts(ready_config(v2__long_dir_do=None, v2__long_dir_forward_value=None)))) == [3]


def test_the_speed_stays_under_its_limit_and_a_conveyor_without_a_speed_output_gets_none():
    report = check(facts(ready_config(v2__long_speed_ao_v=6.0)))
    assert failed(report) == [3] and "must be from 0 to v2.long_speed_ao_max_v = 5 V (0: the run sets no speed)" in report.problems[0]
    assert failed(check(facts(ready_config(v2__long_speed_ao_v=-1.0)))) == [3]
    assert failed(check(facts(ready_config(v2__long_speed_ao_max_v=None)))) == [3]
    zero = check(facts(ready_config(v2__long_speed_ao_v=0)))  # entered at the cell on 3 Dec: the conveyor ran with no speed set
    assert zero.ok and zero.notes[1] == NO_SPEED_NOTE and "does not set its speed" in NO_SPEED_NOTE and "Set speed" in NO_SPEED_NOTE
    report = check(facts(ready_config(v2__long_speed_ao=None, v2__long_speed_ao_v=None)))
    assert report.ok and "no speed output is named" in report.notes[1]


def test_no_output_twice_and_none_of_a_gripper():
    report = check(facts(ready_config(v2__belt_b_run_do=3)))
    assert failed(report) == [6] and "v2.belt_b_run_do and v2.belt_a_run_do are both output 3 of the M1 Pro" in report.problems[0]
    report = check(facts(ready_config(v2__belt_a_dir_do=1)))
    assert failed(report) == [6] and "is the M1 Pro's gripper output (dobot.vacuum_do): not a conveyor" in report.problems[0]
    assert check(facts(ready_config(v2__long_run_do=3))).ok  # the same number on the other robot is another output


def test_the_box_sensors_are_two_inputs_of_the_nova_2():
    report = check(facts(ready_config(v2__sensor_m1_di=7)))
    assert failed(report) == [7] and "both box sensors are input 7" in report.problems[0]
    report = check(facts(ready_config(v2__sensor_m1_robot="m1pro")))
    assert failed(report) == [7] and "reads the box sensors from the Nova 2's inputs only" in report.problems[0]


def test_both_robots_must_answer():
    assert failed(check(facts(robots={"m1pro": OK_ROW, "nova2": None}))) == [8]
    report = check(facts(robots={"m1pro": {"state": "FAIL", "detail": "no answer", "data": {}}, "nova2": OK_ROW}))
    assert failed(report) == [8] and report.problems == ["the M1 Pro does not answer: FAIL - no answer"]
    held = {"state": "FAIL", "detail": "refused", "data": {"reason": "held"}}
    assert "the Nova 2 is held by another program" in check(facts(robots={"m1pro": OK_ROW, "nova2": held})).problems[0]
    assert check(facts(robots={"m1pro": OK_ROW, "nova2": {"state": "WARN", "detail": "subnet assumed", "data": {}}})).ok


def test_the_camera_must_see_and_the_model_must_know_candy_and_card():
    seen = Camera().status()
    assert failed(check(facts(vision={**seen, "model_loaded": False, "model_error": "file missing"}))) == [9]
    report = check(facts(vision={**seen, "classes": ["candy", "box"]}))
    assert failed(report) == [9] and "the model does not know card" in report.problems[0]
    assert "last frame 5.0 s old" in check(facts(vision={**seen, "frame_age_s": 5.0})).problems[0]
    assert "no frame yet" in check(facts(vision={**seen, "frame_age_s": None})).problems[0]


def test_a_pick_area_is_a_real_part_of_the_picture():
    report = check(facts(ready_config(v2__candy_zone_u_max_px=700)))
    assert failed(report) == [10] and "the candy area at the end of Belt A (candy) is empty" in report.problems[0]
    report = check(facts(ready_config(v2__card_zone_v_max_px=900)))
    assert failed(report) == [10] and "outside the camera picture of 1280 x 720" in report.problems[0]
    assert "read its u and v on the Vision screen" in report.problems[-1]


def test_the_operator_ticks_the_emergency_stop_and_types_the_boxes():
    assert failed(check(facts(operator={"hand_on_estop": False, "boxes": 1}))) == [12]
    for boxes in (0, None, 1.5, True):
        assert failed(check(facts(operator={"hand_on_estop": True, "boxes": boxes}))) == [12]


def test_the_gate_decides_from_values_only():
    """Standard library and this package's own value modules: no socket, no camera, nothing sent."""
    tree = ast.parse(Path(v2_gate.__file__).read_text(encoding="utf-8"))
    absolute = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    absolute |= {(node.module or "").split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level == 0}
    relative = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level > 0}
    assert absolute <= set(sys.stdlib_module_names) and not absolute & {"socket", "http", "urllib", "ssl"}
    assert relative == {"v2_cell", "gate", "v2_states"}
