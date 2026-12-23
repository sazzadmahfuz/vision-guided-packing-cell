"""python -m cell_sim.two_robots: SIMULATION, assumed parameters (timing only, no robot code)."""

import csv
import xml.etree.ElementTree as ET
from dataclasses import replace

import pytest

from cell_sim import two_robots as tr

FOUR_FULL_BOXES = ["20261117_220813", "20261117_221031", "20261117_221307", "20261118_100236"]
SPEC = tr.load_inputs()
BASE = tr.default_inputs(SPEC, "four_full_boxes")
BASES = {name: tr.default_inputs(SPEC, name) for name in SPEC["measured"]["sets"]}


def close(value_s, expected_s):
    return abs(value_s - expected_s) < 0.005


def test_measured_means_recomputed_from_the_run_times_csv():
    with open(tr.REPO_ROOT / "software" / "cell_sim" / "measured_step_times.csv", encoding="utf-8", newline="") as file:
        rows = [row for row in csv.DictReader(file) if row["run"] in FOUR_FULL_BOXES]
    picks_s = [float(value) for row in rows for value in row["picks_s"].split()]
    lids_s = [float(row["lid_s"]) for row in rows]
    assert len(rows) == 4 and len(picks_s) == 12
    assert round(sum(picks_s) / len(picks_s), 2) == 9.52
    assert round(sum(lids_s) / len(lids_s), 2) == 6.88
    assert SPEC["measured"]["sets"]["four_full_boxes"]["runs"] == FOUR_FULL_BOXES
    assert (BASE.m1_pick_s, BASE.lid_s) == (9.52, 6.88)
    rest_s = [round(float(row["working_s"]) - sum(map(float, row["picks_s"].split())) - float(row["lid_s"]), 1)
              for row in rows]
    assert tr.measured_means(tr.REPO_ROOT / SPEC["measured"]["csv"], FOUR_FULL_BOXES)[3] == sorted(rest_s)
    assert sorted(rest_s)[0] == 29.9 and sorted(rest_s)[-1] == 60.9  # looks, belt runs, box wait, release


def test_speed_100_set_is_the_one_full_box_at_100_percent():
    assert SPEC["measured"]["sets"]["speed_100"]["runs"] == ["20261118_100236"]
    assert tr.measured_means(tr.REPO_ROOT / SPEC["measured"]["csv"], ["20261118_100236"])[:3] == (8.43, 5.95, 3)
    assert "20261117_195652" in SPEC["measured"]["left_out"]


def test_every_assumed_input_has_a_reason_and_its_default_is_swept():
    for name in tr.SWEPT:
        entry = SPEC[name]
        assert entry["status"] == "ASSUMED" and entry["reason"]
        default = BASE.m1_pick_s if entry["value"] is None else entry["value"]
        assert min(entry["sweep"]) <= default <= max(entry["sweep"])
    assert SPEC["lid_step"]["status"] == SPEC["lock_exit"]["status"] == "ASSUMED"
    assert SPEC["parks"]["clear_of_box"]["pose_mm"] is None


def test_pinned_times_per_box():
    assert close(tr.m1_alone(BASE)[0], 35.44)
    assert close(tr.take_turns(BASE)[0], 38.44)
    assert close(tr.both_at_once(BASE)[0], 25.92)


def test_take_turns_breaks_even_with_m1_alone_at_about_8_s():
    break_even_s = tr.break_even_nova_pick_s(BASE)
    assert break_even_s == pytest.approx(8.0, abs=0.1)
    at_break_even = replace(BASE, nova_pick_s=break_even_s)
    assert tr.take_turns(at_break_even)[0] == pytest.approx(tr.m1_alone(at_break_even)[0])


def test_over_box_slot_park_gives_no_two_robot_time():
    for strategy in tr.STRATEGIES:
        box_s, segments = tr.box_time(strategy, "over_box_slot", BASE)
        assert (box_s is None) == (strategy != "m1_alone")
        assert segments or strategy != "m1_alone"
    rows = [row for row in tr.csv_rows(SPEC, BASES) if row["park"] == "over_box_slot"]
    assert all(row["pick_lid_s"] == "" and row["allowed"] == "no" for row in rows if row["strategy"] != "m1_alone")
    assert all(row["note"] == tr.NOT_POSSIBLE for row in rows if row["strategy"] != "m1_alone")


@pytest.mark.parametrize("set_name", sorted(BASES))
def test_order_of_strategies_holds_for_every_swept_value(set_name):
    for inputs in tr.sweep_grid(SPEC, BASES[set_name]):
        both_s, lock_s, turns_s = (tr.MODELS[s](inputs)[0] for s in ("both_at_once_not_allowed", "lock_over_box", "take_turns"))
        assert both_s <= lock_s + 1e-9 and lock_s <= turns_s + 1e-9, inputs


@pytest.mark.parametrize("set_name", sorted(BASES))
def test_chosen_lock_order_is_never_slower_than_the_other_orders(set_name):
    assert tuple(SPEC["lock_order"]["value"]) == (*tr.LOCK_ORDER, "lid")
    for inputs in tr.sweep_grid(SPEC, BASES[set_name]):
        chosen_s = tr.lock_over_box(inputs)[0]
        for order in (("card", "candy", "candy"), ("candy", "candy", "card")):
            assert chosen_s <= tr.lock_over_box(inputs, order)[0] + 1e-9, (inputs, order)


def test_lock_lets_one_robot_at_a_time_into_the_box_zone():
    for inputs in tr.sweep_grid(SPEC, BASE):
        _, segments = tr.lock_over_box(inputs)
        holds = sorted((s.start_s, s.end_s, s.text[:6]) for s in segments if s.lane == tr.ZONE and s.kind != "handover")
        for (_, end_s, robot), (next_start_s, _, next_robot) in zip(holds, holds[1:]):
            gap_s = inputs.handover_s if robot != next_robot else 0.0
            assert next_start_s >= end_s + gap_s - 1e-9


def test_cli_output_is_labelled_and_deterministic(tmp_path, capsys):
    assert tr.main(["--out", str(tmp_path / "a")]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert printed and all(line.startswith("[SIMULATION]") for line in printed)
    assert any("38.44 s of picks and lid" in line for line in printed)
    assert any("29.9 to 60.9 s of each box's working time" in line for line in printed)
    assert tr.main(["--out", str(tmp_path / "b")]) == 0
    for suffix in (".csv", ".svg"):
        first = (tmp_path / "a" / f"{tr.OUT_NAME}{suffix}").read_bytes()
        assert first == (tmp_path / "b" / f"{tr.OUT_NAME}{suffix}").read_bytes()
    lines = (tmp_path / "a" / f"{tr.OUT_NAME}.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# SIMULATION, assumed parameters"
    assert lines[1].split(",") == list(tr.CSV_COLUMNS)
    svg = ET.parse(tmp_path / "a" / f"{tr.OUT_NAME}.svg").getroot()
    title = svg.find("{http://www.w3.org/2000/svg}title").text
    assert title.startswith("SIMULATION, assumed parameters") and svg.get("width") == "1200"


def test_cli_values_change_the_result(capsys):
    assert tr.main(["--nova-pick-s", "8", "--share", "0.5", "--handover-s", "1", "--park-move-s", "2"]) == 0
    out = capsys.readouterr().out
    assert "take_turns: 38.40 s of picks and lid" in out  # 9.52 + 16 + 6.88 + 2 x 2 + 2 x 1
    assert tr.main(["--share", "0"]) == 1
    assert tr.main(["--set", "no_such_set"]) == 1
    for bad in ("nan", "inf", "-1"):
        assert tr.main(["--nova-pick-s", bad]) == 1
