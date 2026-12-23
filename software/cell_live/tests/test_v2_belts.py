"""The switches of the V2 cell's two small conveyors (control/v2_belts.py, control/idle_stop.py): M1 Pro outputs only,
with no run active, and never anything to the Nova 2. Against a stand-in for the robot's dashboard port: no hardware."""

from types import SimpleNamespace

import pytest

from cell_live import api_routes
from cell_live.control.idle_stop import belt_switch, off_levels, outputs_off
from cell_live.control.v2_belts import LONG_NOTE, belt_outputs, stop_outputs
from cell_live.dobot_link import DobotLink
from cell_live.live_config import load_live_config
from cell_live.tests.cellview_fakes import cell_config
from cell_live.tests.control_fakes import FakeNet
from cell_live.tests.web_fakes import context

DASHBOARD = 29999
LAB = {  # the settings as the cell was read and seen on 3 Dec 2026 (fixed here, so the test does not follow the file)
    "v2__belt_a_robot": "m1pro", "v2__belt_a_run_do": 3, "v2__belt_a_run_on_value": 0, "v2__belt_a_dir_do": 5,
    "v2__belt_a_dir_forward_value": None,
    "v2__belt_b_robot": "m1pro", "v2__belt_b_run_do": 4, "v2__belt_b_run_on_value": 0, "v2__belt_b_dir_do": 6,
    "v2__belt_b_dir_forward_value": 1,
}


def v2(**changes):
    return cell_config(**{"cell__layout": "v2_draft", **LAB, **changes})


def service(config, net=None, active=False):
    net = net or FakeNet()
    link = DobotLink("192.168.1.6", DASHBOARD, 30004, 0.5, connect=net.connect)
    return SimpleNamespace(config=config, link=link, active=active), net


def test_the_file_has_the_levels_seen_at_the_cell_on_3_dec():
    config = load_live_config()
    for belt in ("belt_a", "belt_b"):  # they run with the stop output off
        assert (config.value("v2", f"{belt}_run_on_value"), config.status("v2", f"{belt}_run_on_value")) == (0, "VERIFIED")
    for belt in ("belt_a", "belt_b"):  # a direction is not set, or it was entered at the cell with its source
        entry = config.entry("v2", f"{belt}_dir_forward_value")
        assert (entry["value"], entry["status"]) == (None, "CONFIRM") or (
            entry["value"] in (0, 1) and entry["status"] not in ("CONFIRM", "ASSUMED") and entry["source"].strip()), belt
    assert config.status("v2", "belt_a_run_do") == "VERIFIED" and "the candy belt beside the Nova 2 stands still" in config.entry(
        "v2", "belt_a_run_do")["source"]


def test_stop_sets_only_the_stop_output_and_run_sets_the_direction_first():
    config = v2()
    assert belt_outputs(config, "belt_a", "stop") == ([(3, 1, "Belt A (candy) stopped")], [])
    assert belt_outputs(config, "belt_b", "stop") == ([(4, 1, "Belt B (cards) stopped")], [])
    assert belt_outputs(config, "belt_a", "run") == ([(3, 0, "Belt A (candy) runs")], [])  # its forward level is not set: direction left alone
    assert belt_outputs(config, "belt_b", "run") == ([(6, 1, "Belt B (cards) direction forward"), (4, 0, "Belt B (cards) runs")], [])
    assert stop_outputs(config) == ([(3, 1, "Belt A (candy) stopped"), (4, 1, "Belt B (cards) stopped")], [])


@pytest.mark.parametrize("changes, belt, action, words", [
    ({"cell__layout": "v1"}, "belt_a", "stop", "the V2 cell is not selected"),
    ({"v2__belt_a_robot": "nova2"}, "belt_a", "stop", "nothing is sent to the Nova 2"),
    ({"v2__belt_a_robot": None}, "belt_a", "run", "v2.belt_a_robot is not m1pro"),
    ({"v2__belt_b_run_do": None}, "belt_b", "stop", "v2.belt_b_run_do is not set"),
    ({"v2__belt_b_run_on_value": None}, "belt_b", "run", "which level runs Belt B (cards) is not known"),
    ({"v2__belt_a_run_do": 1}, "belt_a", "stop", "is an output of the gripper"),
    ({"v2__belt_b_dir_do": 2}, "belt_b", "run", "is an output of the gripper"),
    ({"v2__belt_b_dir_do": 4}, "belt_b", "run", "are the same output"),
    ({}, "long", "stop", "unknown conveyor or action"),
    ({}, "belt_a", "reverse", "unknown conveyor or action"),
])
def test_what_is_not_sure_is_refused_and_nothing_is_set(changes, belt, action, words):
    outputs, problems = belt_outputs(v2(**changes), belt, action)
    assert outputs == [] and words in problems[0]
    run, net = service(v2(**changes))
    reply = belt_switch(run, belt, action)
    assert not reply["ok"] and reply["sent"] == [] and net.connections == [] and words in reply["message"]


def test_a_press_sends_only_those_outputs_to_the_m1_pro_dashboard():
    run, net = service(v2())
    reply = belt_switch(run, "belt_b", "run")
    assert net.commands(DASHBOARD) == ["DOExecute(6,1)", "DOExecute(4,0)"] and reply["ok"]
    assert reply["message"] == "Belt B (cards): run: DO6 = 1 (Belt B (cards) direction forward); DO4 = 0 (Belt B (cards) runs)."
    assert reply["note"] == LONG_NOTE and all(connection.closed for connection in net.connections)
    assert {connection.port for connection in net.connections} == {DASHBOARD}  # the dashboard port only, never the move port
    stop, net_stop = service(v2())
    assert belt_switch(stop, "belt_a", "stop")["ok"] and net_stop.commands(DASHBOARD) == ["DOExecute(3,1)"]


def test_no_switch_during_a_run_and_none_without_a_robot():
    running, net = service(v2(), active=True)
    reply = belt_switch(running, "belt_a", "stop")
    assert not reply["ok"] and net.connections == [] and "a run is active" in reply["message"]
    held, net_held = service(v2())
    held.link.control_session = object()
    assert "a run holds the robot" in belt_switch(held, "belt_a", "stop")["message"] and net_held.connections == []
    no_backend = belt_switch(SimpleNamespace(active=False), "belt_a", "stop")  # the screenshot tool's stand-in for the run
    assert not no_backend["ok"] and "no robot and no settings" in no_backend["message"]


def test_a_refused_output_is_said_and_the_rest_is_still_tried():
    net = FakeNet()
    net.replies["DOExecute"] = "-1,{},DOExecute();"
    run, _ = service(v2(), net)
    reply = belt_switch(run, "belt_b", "run")
    assert not reply["ok"] and reply["sent"] == [] and reply["message"].count("refused by the robot") == 2


def test_the_software_stop_stops_both_small_conveyors_on_the_v2_cell_and_says_what_it_cannot_stop():
    config = v2()
    assert off_levels(config, belt_only=True) == ([(3, 1, "Belt A (candy) stopped"), (4, 1, "Belt B (cards) stopped")], [])
    run, net = service(config)
    result = outputs_off(run.link, config)
    assert net.commands(DASHBOARD) == ["DOExecute(3,1)", "DOExecute(4,1)", "DOExecute(1,0)", "DOExecute(2,0)"] and result["ok"]
    assert result["note"] == LONG_NOTE and "The SOFTWARE STOP stops it once v2.long_run_on_value is entered" in LONG_NOTE and "physical emergency stop" in LONG_NOTE
    half = v2(v2__belt_b_run_on_value=None)
    pairs, left_out = off_levels(half, belt_only=True)
    assert pairs == [(3, 1, "Belt A (candy) stopped")] and left_out == ["Belt B (cards) not stopped: v2.belt_b_run_on_value is not set: "
                                                                        "which level runs Belt B (cards) is not known"]


def test_the_four_paths_reach_the_switch_and_no_other_path_does():
    assert api_routes.V2_BELT_ACTIONS == ("belt-a-stop", "belt-a-run", "belt-b-stop", "belt-b-run")
    run, net = service(v2())
    code, reply = api_routes.handle_post(context(run=run), "/api/run/belt-b-stop", {})
    assert code == 200 and reply["ok"] and net.commands(DASHBOARD) == ["DOExecute(4,1)"]
    assert api_routes.handle_post(context(run=run), "/api/run/belt-c-stop", {}) is None
    reply = api_routes.handle_post(context(run=run), "/api/run/long-run", {})[1]  # the long conveyor's Run (16 Dec 2026): on the Nova 2, not a small belt's switch
    assert reply["message"].startswith("Long conveyor: run") and net.commands(DASHBOARD) == ["DOExecute(4,1)"]


def test_only_the_control_folder_can_set_an_output():
    from pathlib import Path
    live = Path(api_routes.__file__).parent
    for path in (live / "control" / "v2_belts.py", live / "v2_cell.py", live / "api_routes.py", live / "checks" / "v2_io.py"):
        assert "DOExecute" not in path.read_text(encoding="utf-8").replace("only DOExecute", ""), path.name
    text = (live / "control" / "idle_stop.py").read_text(encoding="utf-8")
    assert text.count('f"DOExecute({channel},{level})"') == 1 and "MovJ" not in text and "MovL" not in text and "EnableRobot" not in text
