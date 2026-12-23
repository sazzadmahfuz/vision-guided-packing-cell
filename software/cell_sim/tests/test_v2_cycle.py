"""python -m cell_sim.v2_cycle: SIMULATION, assumed parameters (a model of the planned V2 cycle; it sends nothing)."""

import json
import re
from pathlib import Path

import pytest

from cell_sim import v2_cycle as v2
from cell_sim import v2_events as ev
from cell_sim.v2_faults import ACTIONS, ACTOR_LANE, FAULTS, V2State, faults_in

PACKAGE_DIR = Path(__file__).resolve().parents[1]
CONFIG = v2.load_v2_config()
SECONDS = {name: entry["value"] for name, entry in CONFIG.items() if not name.startswith("_")}
WORKING = ["BOX_TO_NOVA", "FEED_CANDY", "NOVA_PLACE_CANDY", "BOX_TO_M1", "FEED_CARD", "M1_PLACE_CARD", "M1_CLOSE_LID", "BOX_OUT"]
FULL_BOX = ("candy", "candy", "card")
BELTS = ("conveyor.long", "conveyor.candy", "conveyor.card")
TEAM_PLAN = {  # DRAFT: state -> {failure: reason}
    "BOX_TO_NOVA": {"box_not_arriving_nova": "box did not reach the Nova 2", "sensor_s1_stuck_on": "sensor stuck on",
                    "box_not_seen_at_nova": "box not at the stop"},
    "FEED_CANDY": {"candy_missing": "candy missing", "camera_lost": "camera lost"},
    "NOVA_PLACE_CANDY": {"one_candy_only": "only one candy arrived", "candy_pick_failed": "candy pick failed",
                         "operator_pause": "paused by the operator", "robot_alarm_nova": "robot alarm (Nova 2)"},
    "BOX_TO_M1": {"box_not_arriving_m1": "box did not reach the M1 Pro", "sensor_s2_stuck_on": "sensor stuck on",
                  "box_not_seen_at_m1": "box not at the stop", "connection_lost": "robot connection lost"},
    "FEED_CARD": {"card_missing": "card missing"},
    "M1_PLACE_CARD": {"card_move_refused": "move refused", "robot_alarm_m1": "robot alarm (M1 Pro)"},
    "M1_CLOSE_LID": {"lid_not_found": "lid not found or out of reach", "emergency_stop": "emergency stop"},
    "BOX_OUT": {"box_did_not_leave": "box did not leave"},
}
WHOLE_CELL = ["camera_lost", "connection_lost", "emergency_stop", "robot_alarm_m1", "robot_alarm_nova"]
STOPPING = sorted(name for name, row in FAULTS.items() if row.kind != "repeat")
PAUSING = sorted(name for name, row in FAULTS.items() if row.kind == "pause")
TIMEOUTS = {"box_not_arriving_nova": "box_to_nova_timeout_s", "candy_missing": "feed_candy_timeout_s",
            "box_not_arriving_m1": "box_to_m1_timeout_s", "card_missing": "feed_card_timeout_s",
            "box_did_not_leave": "box_out_timeout_s"}


def entered(run):
    return [new for _, _, new in run.transitions]


def value_at(run, name, time_s):
    return [value for at_s, signal, value in run.signals if signal == name and at_s <= time_s][-1]


def running_spans(run, name):
    """(on_s, off_s) of a conveyor, from its signal alone (the first record is the 'off' at 0 s)."""
    changes = [(time_s, value) for time_s, signal, value in run.signals if signal == name][1:]
    assert [value for _, value in changes] == [True, False] * (len(changes) // 2), f"{name} is left running"
    return [(on_s, off_s) for (on_s, _), (off_s, _) in zip(changes[::2], changes[1::2])]


CHOICES = {name: [(), *((action,) for action in row.recovery)] for name, row in FAULTS.items()}  # no choice, then each one
EVERY_RUN = {"normal": v2.run_box(CONFIG), "one candy in the first feed": v2.run_box(CONFIG, candies_first_feed=1)} | {
    f"{name}, {''.join(choice) or 'no choice'}": v2.run_box(CONFIG, fault=name, operator=choice)
    for name, choices in CHOICES.items() for choice in choices}
every_run = pytest.mark.parametrize("run", list(EVERY_RUN.values()), ids=list(EVERY_RUN))


def test_normal_box_visits_the_eight_states_in_order_and_is_done():
    run = v2.run_box(CONFIG)
    assert run.transitions[0] == (0.0, "IDLE", "BOX_TO_NOVA") and entered(run) == WORKING + ["BOX_DONE"]
    assert (run.result, run.label, run.pauses, run.operator_actions) == ("done", "SIMULATION, assumed parameters", [], [])
    assert run.box[0] == (0.0, "infeed", (), "beside") and run.box[-1] == (run.total_s, "gone", FULL_BOX, "on")
    assert [ev.box_state(*box[2:]) for box in run.box][-5:-2] == ["has candies", "has candies + card", "closed"]
    assert [place for _, name, place in run.objects if name == "candy_2"] == ["candy_belt", "candy_pick", "nova2", "box"]
    assert [place for _, name, place in run.objects if name == "card_1"] == ["card_belt", "card_pick", "m1pro", "box"]
    assert [move[3:] for move in run.moves if move[0] == "m1pro"] == [
        ("park", "card_pick", None), ("card_pick", "box_at_m1", "card"), ("box_at_m1", "park", None),
        ("park", "lid_pick", None), ("lid_pick", "box_at_m1", "lid"), ("box_at_m1", "park", None)]
    work_s = 2 * SECONDS["nova_pick_place_s"] + SECONDS["m1_pick_place_s"] + SECONDS["m1_lid_s"]
    travel_s = sum(SECONDS[leg] for leg in v2.LEGS) + SECONDS["candy_feed_s"] + SECONDS["card_feed_s"]
    assert run.total_s == pytest.approx(work_s + travel_s + 9 * SECONDS["camera_confirm_s"]) and run.total_s == pytest.approx(61.44)
    with pytest.raises(ValueError, match="candies_first_feed"):
        v2.run_box(CONFIG, candies_first_feed=3)


@pytest.mark.parametrize("how", [{"candies_first_feed": 1}, {"fault": "one_candy_only"}])
def test_one_candy_in_the_first_feed_goes_back_for_the_second_without_a_pause(how):
    run = v2.run_box(CONFIG, **how)
    assert entered(run)[:5] == ["BOX_TO_NOVA", "FEED_CANDY", "NOVA_PLACE_CANDY", "FEED_CANDY", "NOVA_PLACE_CANDY"]
    assert entered(run)[5:] == WORKING[3:] + ["BOX_DONE"]
    assert run.pauses == [] and run.result == "done" and run.box[-1][2:] == (FULL_BOX, "on")
    assert [move[5] for move in run.moves if move[0] == "nova2" and move[5]] == ["candy", "candy"]


@pytest.mark.parametrize("name", STOPPING)
def test_every_failure_stops_in_its_state_with_its_reason_and_all_conveyors_off(name):
    row, run = FAULTS[name], v2.run_box(CONFIG, fault=name)
    held = "FAULT" if row.kind == "fault" else "PAUSED"
    stopped_s, old, new = run.transitions[-1]
    assert (old, new) == (row.state.name, held) and run.pauses == [(stopped_s, row.state.name, row.reason)]
    assert (run.result, run.total_s) == (f"{held.lower()}: {row.reason}", stopped_s) and run.box[-1][1] != "gone"
    assert [value_at(run, belt, stopped_s) for belt in BELTS] == [False, False, False]
    if held == "PAUSED":  # a pause never comes while an arm holds an object
        assert not value_at(run, "gripper.nova2", stopped_s) and not value_at(run, "gripper.m1pro", stopped_s)
    if name in TIMEOUTS:  # the belt of the state ran from its start to the timeout
        entered_s, belt = run.transitions[-2][0], [key for key, lane in ev.CONVEYORS.items() if lane == ACTOR_LANE[row.state]][0]
        assert stopped_s - entered_s == pytest.approx(SECONDS[TIMEOUTS[name]])
        assert running_spans(run, f"conveyor.{belt}")[-1] == (entered_s, stopped_s)


@pytest.mark.parametrize("name", PAUSING)
def test_retry_after_a_pause_finishes_the_box(name):
    row, run = FAULTS[name], v2.run_box(CONFIG, fault=name, operator=("retry",))
    resumed_s, old, new = run.transitions[entered(run).index("PAUSED") + 1]
    assert (old, new) == ("PAUSED", "BOX_TO_M1" if name == "operator_pause" else row.state.name)
    assert resumed_s == pytest.approx(run.pauses[0][0] + SECONDS["operator_response_s"])
    assert run.operator_actions[-1] == (resumed_s, "retry")
    assert (run.result, entered(run)[-1], run.box[-1][1:]) == ("done", "BOX_DONE", ("gone", FULL_BOX, "on"))
    assert [(s.lane, s.text) for s in run.segments if s.kind == "paused"] == [(ACTOR_LANE[row.state], row.reason)]


@pytest.mark.parametrize("name", [name for name in PAUSING if "skip_box" in FAULTS[name].recovery])
def test_skip_box_carries_the_box_out_unfinished(name):
    run = v2.run_box(CONFIG, fault=name, operator=("skip_box",))
    assert entered(run)[-3:] == ["PAUSED", "BOX_OUT", "BOX_DONE"] and run.result == "skipped by the operator"
    assert (run.box[-1][1], run.box[-1][3]) == ("gone", "beside") and "lid" not in [move[5] for move in run.moves]
    assert not any(value_at(run, signal, run.total_s) for signal in ev.SIGNALS if not signal.endswith("_ready"))


@pytest.mark.parametrize("name", STOPPING)
def test_abort_stops_the_run_and_a_fault_accepts_only_abort(name):
    row = FAULTS[name]
    held = "FAULT" if row.kind == "fault" else "PAUSED"
    assert (row.recovery == ("abort",)) == (held == "FAULT") == (name in WHOLE_CELL)
    for refused in sorted(set(ACTIONS) - set(row.recovery)):
        with pytest.raises(ValueError, match=f"{refused} is not possible after {name}"):
            v2.run_box(CONFIG, fault=name, operator=(refused,))
    run = v2.run_box(CONFIG, fault=name, operator=("abort",))
    assert run.result == "aborted" and run.transitions[-1][1:] == (held, "IDLE")
    assert [value_at(run, belt, run.total_s) for belt in BELTS] == [False, False, False]
    assert [s.kind for s in run.segments if s.kind in ("paused", "fault")] == [held.lower()]


def test_operator_pause_waits_for_the_next_safe_point():
    run = v2.run_box(CONFIG, fault="operator_pause", operator=("retry",))
    (asked_s, asked), (_, chosen) = run.operator_actions
    ((paused_s, state, reason),) = run.pauses
    assert (asked, chosen, state, reason) == ("pause", "retry", "NOVA_PLACE_CANDY", "paused by the operator")
    assert any(start_s <= asked_s < end_s for _, start_s, end_s, _, _, carrying in run.moves if carrying)
    assert value_at(run, "gripper.nova2", asked_s) is True and value_at(run, "gripper.nova2", paused_s) is False
    assert paused_s > asked_s and not any(start_s < paused_s < end_s for _, start_s, end_s, *_ in run.moves)
    assert [box for box in run.box if box[0] <= paused_s][-1][1:] == ("at_nova", ("candy", "candy"), "beside")


def test_what_the_record_shows_after_an_alarm_a_stuck_sensor_an_unseen_box_and_a_failed_pick():
    names = ("robot_alarm_nova", "sensor_s1_stuck_on", "box_not_seen_at_m1", "candy_pick_failed")
    alarm, stuck, unseen, slipped = (EVERY_RUN[f"{name}, no choice"] for name in names)
    assert alarm.moves[-1][3:] == ("park", "candy_pick", None) and value_at(alarm, "gripper.nova2", alarm.total_s) is True
    assert alarm.objects[-1][1:] == ("candy_1", "nova2") and alarm.box[-1][1:] == ("at_nova", (), "beside")  # the arm stays there
    assert value_at(stuck, "sensor.s1_nova", 0.0) is True and running_spans(stuck, "conveyor.long") == [] and stuck.total_s == 0.0
    assert value_at(unseen, "sensor.s2_m1", unseen.total_s) is True and value_at(unseen, "vision.box_at_m1", unseen.total_s) is False
    assert value_at(slipped, "vision.candy_ready", slipped.total_s) is True and slipped.box[-1][2] == ()
    assert slipped.moves[-1][4] == "park" and not any(carrying for *_, carrying in slipped.moves)


@every_run
def test_long_conveyor_runs_only_while_both_arms_are_at_park(run):
    for on_s, off_s in running_spans(run, "conveyor.long"):
        station = {"nova2": "park", "m1pro": "park"}
        for robot, start_s, end_s, _, to_station, _ in run.moves:
            assert end_s <= on_s or start_s >= off_s, f"{robot} moves {start_s} to {end_s} s, conveyor on {on_s} to {off_s} s"
            if end_s <= on_s:
                station[robot] = to_station
        assert station == {"nova2": "park", "m1pro": "park"}


@every_run
def test_every_list_is_in_time_order_and_uses_the_fixed_names(run):
    for rows in (run.transitions, run.signals, run.box, run.objects, run.pauses, run.operator_actions):
        times_s = [row[0] for row in rows]
        assert times_s == sorted(times_s) and all(0 <= time_s <= run.total_s for time_s in times_s)
    assert [move[1] for move in run.moves] == sorted(move[1] for move in run.moves) and run.label == ev.LABEL
    assert run.signals[:len(ev.SIGNALS)] == [(0.0, name, False) for name in ev.SIGNALS]  # every signal starts known
    assert all(name in ev.SIGNALS and value in (True, False) for _, name, value in run.signals)
    assert {state for _, old, new in run.transitions for state in (old, new)} <= {state.name for state in V2State}
    station = {"nova2": "park", "m1pro": "park"}
    for robot, start_s, end_s, from_station, to_station, carrying in run.moves:
        assert 0 <= start_s < end_s <= run.total_s and from_station == station[robot] and to_station in ev.STATIONS
        assert carrying in (None, "candy", "card", "lid")
        station[robot] = to_station
    for _, place, contents, lid in run.box:
        assert place in ev.BOX_PLACES and lid in ("beside", "on") and set(contents) <= {"candy", "card"}
    assert all(name in ("candy_1", "candy_2", "card_1") and place in ev.OBJECT_PLACES for _, name, place in run.objects)
    for time_s, _, _ in run.transitions if "FAULT" not in entered(run) else []:  # each state starts and ends at park
        assert not any(start_s < time_s < end_s for _, start_s, end_s, *_ in run.moves)
        for robot in station:
            assert [move[4] for move in run.moves if move[0] == robot and move[2] <= time_s][-1:] in ([], ["park"])


@every_run
def test_segments_do_not_overlap_within_a_lane(run):
    assert {s.lane for s in run.segments} <= set(ev.LANES) and {s.kind for s in run.segments} <= set(ev.SEGMENT_KINDS)
    for lane in ev.LANES:
        spans = sorted((s.start_s, s.end_s) for s in run.segments if s.lane == lane)
        assert all(0 <= start_s < end_s <= run.total_s for start_s, end_s in spans)
        assert all(end_s <= next_start_s for (_, end_s), (next_start_s, _) in zip(spans, spans[1:])), lane
        if lane in ("Nova 2", "M1 Pro", "box"):  # these lanes have no gap
            assert sum(end_s - start_s for start_s, end_s in spans) == pytest.approx(run.total_s)


def test_timing_summary_adds_up():
    run = v2.run_box(CONFIG)
    summary, look_s = v2.timing_summary(run), SECONDS["camera_confirm_s"]
    assert (summary["label"], summary["result"], summary["total_s"]) == (ev.LABEL, "done", run.total_s)
    assert list(summary["state_s"]) == WORKING + ["BOX_DONE"] and sum(summary["state_s"].values()) == pytest.approx(run.total_s)
    assert summary["state_s"]["NOVA_PLACE_CANDY"] == pytest.approx(2 * (SECONDS["nova_pick_place_s"] + look_s))
    assert summary["robot_work_s"] == {"nova2": pytest.approx(2 * 9.52), "m1pro": pytest.approx(9.52 + 6.88)}
    assert summary["conveyor_s"] == pytest.approx({"long": sum(SECONDS[leg] for leg in v2.LEGS),
                                                   "candy": SECONDS["candy_feed_s"] + look_s, "card": SECONDS["card_feed_s"] + look_s})
    assert v2.timing_summary(EVERY_RUN["candy_missing, retry"])["state_s"]["PAUSED"] == pytest.approx(SECONDS["operator_response_s"])


def test_cli_prints_the_simulation_line_and_the_exit_codes(capsys):
    first_line = "[SIMULATION] assumed parameters, not hardware results"
    assert v2.main([]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == first_line and "   9.0 s  FEED_CANDY -> NOVA_PLACE_CANDY" in lines and len(lines) == 13
    assert all(re.fullmatch(r" *\d+\.\d s  [A-Z_0-9]+ -> [A-Z_0-9]+", line) for line in lines[1:10])
    assert all(line.startswith("[SIMULATION] ") for line in lines[10:]) and lines[-1].endswith("assumed parameters")
    assert lines[-1].startswith("[SIMULATION] result: done, after 61.44 s")
    cases = {"--fault candy_missing": (2, "FEED_CANDY -> PAUSED: candy missing"),
             "--fault candy_missing --operator retry,skip_box": (0, "result: done"),
             "--fault candy_missing --operator skip_box": (0, "result: skipped by the operator"),
             "--fault candy_missing --operator abort": (2, "result: aborted"),
             "--fault robot_alarm_nova": (2, "result: fault: robot alarm (Nova 2)"),
             "--fault no_such_fault": (1, "unknown fault no_such_fault"),
             "--operator dance": (1, "operator actions are retry, skip_box, abort"),
             "--fault emergency_stop --operator retry": (1, "retry is not possible after emergency_stop")}
    for arguments, (exit_code, text) in cases.items():
        assert v2.main(arguments.split()) == exit_code, arguments
        printed = capsys.readouterr()
        assert printed.out.splitlines()[0] == first_line and text in printed.out + printed.err, arguments
    assert v2.main(["--no-such-option"]) == 1 and "unrecognized arguments" in capsys.readouterr().err
    assert v2.main(["--list-faults"]) == 0
    listed = capsys.readouterr().out.splitlines()
    assert listed[0] == first_line and sorted(line.split()[1] for line in listed[1:]) == sorted(FAULTS)


def test_every_config_entry_has_a_status_and_only_the_v1_means_are_verified():
    raw = json.loads(v2.DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    entries = {name: entry for name, entry in CONFIG.items() if not name.startswith("_")}
    assert raw["_comment"].startswith("SIMULATION, assumed parameters") and set(entries) == set(raw) - {"_comment"}
    for name, entry in entries.items():
        assert set(entry) == {"value", "unit", "source", "status"}, name
        assert entry["status"] in ("ASSUMED", "VERIFIED") and entry["unit"] and len(entry["source"]) > 20, name
    assert sorted(name for name, entry in entries.items() if entry["status"] == "VERIFIED") == ["m1_lid_s", "m1_pick_place_s"]
    assert raw["m1_pick_place_s"]["value"] is None and raw["m1_lid_s"]["value"] is None  # worked out from the CSV, not copied
    assert all("software/cell_sim/measured_step_times.csv" in entries[name]["source"] for name in ("m1_pick_place_s", "m1_lid_s"))
    assert (SECONDS["m1_pick_place_s"], SECONDS["m1_lid_s"], SECONDS["nova_pick_place_s"]) == (9.52, 6.88, 9.52)
    assert entries["nova_pick_place_s"]["status"] == "ASSUMED" and raw["nova_pick_place_s"]["value"] is None
    assert sorted(name for name in entries if name.endswith("_timeout_s")) == sorted(TIMEOUTS.values())


@pytest.mark.parametrize("name, change", [
    ("candy_feed_s", {"status": "MEASURED"}), ("candy_feed_s", {"source": ""}), ("candy_feed_s", {"value": -1}),
    ("box_out_timeout_s", {"value": "30"}), ("pick_place_leg_shares", {"value": [0.5, 0.5, 0.5]}), ("card_feed_s", None)])
def test_load_refuses_a_config_entry_that_is_missing_incomplete_or_not_usable(tmp_path, name, change):
    raw = json.loads(v2.DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    entry = raw.pop(name)  # change None: the entry is left out
    (tmp_path / "v2_cycle.json").write_text(json.dumps(raw | ({name: entry | change} if change else {})), encoding="utf-8")
    with pytest.raises(ValueError, match="leg shares" if "shares" in name else name):
        v2.load_v2_config(tmp_path / "v2_cycle.json")


def test_fault_table_is_the_team_plan():
    assert {state: {row.name: row.reason for row in faults_in(state)} for state in WORKING} == TEAM_PLAN
    assert [state.name for state in V2State] == ["IDLE", *WORKING, "BOX_DONE", "PAUSED", "FAULT"]
    assert [state.name for state in ACTOR_LANE] == WORKING and set(ACTOR_LANE.values()) <= set(ev.LANES)
    assert sorted(name for name, row in FAULTS.items() if row.kind == "fault") == WHOLE_CELL
    assert [name for name, row in FAULTS.items() if row.kind == "repeat"] == ["one_candy_only"] and len(FAULTS) == 19
    for name, row in FAULTS.items():
        assert row.name == name and re.fullmatch(r"[a-z0-9_]+", name) and row.kind in ("pause", "fault", "repeat")
        assert row.cell_does.endswith(".") and row.operator_does.endswith(".") and set(row.recovery) <= set(ACTIONS)
        assert (row.recovery == ()) == (row.kind == "repeat") and ("retry" in row.recovery) == (row.kind == "pause")
        assert row in faults_in(row.state) and faults_in(row.state) == faults_in(row.state.name)


def test_the_v2_files_carry_the_label_name_no_robot_command_and_stay_short():
    words = ("Mov" + "L", "Mov" + "J", "DO" + "(", "DO" + "Execute", "Enable" + "Robot", "belt " + "A", "belt " + "B")
    limits = {"v2_cycle.py": 290, "v2_events.py": 300, "v2_faults.py": 150, "tests/test_v2_cycle.py": 290, "v2_cycle.json": None}
    for name, limit in limits.items():
        text = (PACKAGE_DIR / name).read_text(encoding="utf-8")
        assert "SIMULATION, assumed parameters" in text and not [word for word in words if word in text], name
        assert limit is None or len(text.splitlines()) < limit, name
