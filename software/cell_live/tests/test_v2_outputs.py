"""The output test of the V2 cell (control/v2_outputs.py, control/idle_stop.py output_test): one conveyor output,
one level, for the operator. Against stand-ins for both robots' dashboard ports: no hardware.

It is the first code of this console that sends anything to the Nova 2: only DOInstant and AOInstant to the outputs
the v2 settings name for the long conveyor, and only after nova.teacher_approval is filled in."""

from types import SimpleNamespace

import pytest

from cell_live import api_routes
from cell_live.config_store import LAB_FIELDS
from cell_live.control.idle_stop import long_stop, output_test
from cell_live.control.v2_outputs import OUTPUTS, output_command
from cell_live.dobot_link import DobotLink
from cell_live.live_config import load_live_config
from cell_live.tests.cellview_fakes import cell_config
from cell_live.tests.control_fakes import FakeNet
from cell_live.tests.web_fakes import context

DASHBOARD = 29999
LAB = {  # fixed for the test: the channels of Rashmika's list, an approval and a speed limit (none is the cell's own value)
    "v2__belt_a_robot": "m1pro", "v2__belt_a_run_do": 3, "v2__belt_a_dir_do": 5,
    "v2__belt_b_robot": "m1pro", "v2__belt_b_run_do": 4, "v2__belt_b_dir_do": 6,
    "v2__long_robot": "nova2", "v2__long_run_do": 3, "v2__long_dir_do": 4, "v2__long_speed_ao": 1,
    "v2__long_speed_ao_max_v": 5.0, "nova__teacher_approval": "Test Teacher, 2026-12-03",
}


def v2(**changes):
    return cell_config(**{"cell__layout": "v2_draft", **LAB, **changes})


def service(config, active=False):
    """The run service as the output test sees it: the M1 Pro's link, and the Nova 2's link on its feedback check."""
    m1_net, nova_net = FakeNet(), FakeNet()
    m1 = DobotLink("192.168.1.6", DASHBOARD, 30004, 0.5, connect=m1_net.connect)
    nova = DobotLink("192.168.1.5", DASHBOARD, 30004, 0.5, connect=nova_net.connect)
    poller = SimpleNamespace(checks={"nova_feedback": SimpleNamespace(link=nova)})
    return SimpleNamespace(config=config, link=m1, poller=poller, active=active), m1_net, nova_net


def test_each_output_becomes_one_command_for_its_own_robot():
    config = v2()
    assert output_command(config, "belt_b_dir", 1) == ("m1pro", "DOExecute(6,1)", "Belt B (cards) direction: M1 Pro DO6 = 1", [])
    assert output_command(config, "belt_a_run", 0)[1] == "DOExecute(3,0)"
    assert output_command(config, "long_run", 1) == ("nova2", "DOInstant(3,1)", "Long conveyor start and stop: Nova 2 DO3 = 1", [])
    assert output_command(config, "long_dir", 0)[1] == "DOInstant(4,0)"  # the immediate command of the V4 controller
    assert output_command(config, "long_speed", 2.5) == ("nova2", "AOInstant(1,2.50)", "Long conveyor speed: AO1 = 2.50 V", [])
    assert set(OUTPUTS) == {"belt_a_run", "belt_a_dir", "belt_b_run", "belt_b_dir", "long_run", "long_dir", "long_speed"}


def test_a_press_goes_to_the_right_robot_and_nothing_else_is_sent():
    run, m1_net, nova_net = service(v2())
    reply = output_test(run, "long_run", 1)
    assert reply["ok"] and nova_net.commands(DASHBOARD) == ["DOInstant(3,1)"] and m1_net.connections == []
    assert reply["message"] == "output test: Long conveyor start and stop: Nova 2 DO3 = 1."
    assert output_test(run, "belt_b_dir", 1)["ok"] and m1_net.commands(DASHBOARD) == ["DOExecute(6,1)"]
    assert output_test(run, "long_speed", 1.2)["ok"] and nova_net.commands(DASHBOARD)[-1] == "AOInstant(1,1.20)"
    assert {connection.port for connection in m1_net.connections + nova_net.connections} == {DASHBOARD}
    assert all(connection.closed for connection in m1_net.connections + nova_net.connections)


@pytest.mark.parametrize("changes, name, value, words", [
    ({"nova__teacher_approval": None}, "long_run", 1, "nova.teacher_approval is not set"),
    ({"nova__teacher_approval": "yes"}, "long_dir", 1, "nova.teacher_approval is not set"),  # no name with a date
    ({"v2__long_speed_ao_max_v": None}, "long_speed", 1.0, "v2.long_speed_ao_max_v is not set"),
    ({}, "long_speed", 5.5, "the speed must be from 0 to 5 V"),
    ({}, "long_speed", -1, "the speed must be from 0 to 5 V"),
    ({}, "long_speed", "fast", "the speed must be a number of volts"),
    ({"v2__long_robot": "m1pro"}, "long_speed", 1.0, "a speed output on the M1 Pro is not supported"),
    ({"v2__long_run_do": None}, "long_run", 1, "v2.long_run_do is not set"),
    ({"v2__long_robot": None}, "long_run", 1, "v2.long_robot is not set"),
    ({}, "belt_a_run", 2, "the level must be 0 or 1"),
    ({}, "belt_a_run", True, "the level must be 0 or 1"),
    ({"v2__belt_b_dir_do": 1}, "belt_b_dir", 1, "is an output of the gripper"),
    ({"cell__layout": "v1"}, "belt_a_run", 1, "the V2 cell is not selected"),
    ({}, "nova_gripper", 1, "unknown output 'nova_gripper'"),
    ({}, None, 1, "unknown output None"),
])
def test_what_is_not_sure_is_refused_and_nothing_is_sent(changes, name, value, words):
    config = v2(**changes)
    robot, command, _words, problems = output_command(config, name, value)
    assert (robot, command) == ("", "") and any(words in problem for problem in problems), problems
    run, m1_net, nova_net = service(config)
    reply = output_test(run, name, value)
    assert not reply["ok"] and m1_net.connections == [] and nova_net.connections == [] and words in reply["message"]


def test_never_during_a_run_and_a_refusal_of_the_robot_is_said():
    run, m1_net, nova_net = service(v2(), active=True)
    assert "a run is active" in output_test(run, "long_run", 1)["message"] and nova_net.connections == []
    run, m1_net, nova_net = service(v2())
    nova_net.replies["DOInstant"] = "-1,{},DOInstant(3,1);"
    reply = output_test(run, "long_run", 1)
    assert not reply["ok"] and "DOInstant(3,1) refused by the robot: -1,{},DOInstant(3,1);" in reply["message"]
    run.poller.checks.clear()  # the Nova 2 has no address in the settings: no link
    assert "no robot link in this backend" in output_test(run, "long_run", 1)["message"]


def test_the_route_and_the_settings_the_operator_fills_in():
    run, m1_net, nova_net = service(v2())
    code, reply = api_routes.handle_post(context(run=run), "/api/run/output-test", {"output": "long_dir", "value": 1})
    assert code == 200 and reply["ok"] and nova_net.commands(DASHBOARD) == ["DOInstant(4,1)"]
    assert api_routes.handle_post(context(run=run), "/api/run/output-test", {})[1]["ok"] is False
    for name in ("nova.teacher_approval", "nova.speed_cap_percent", "v2.long_speed_ao_max_v", "v2.long_speed_ao_v"):
        assert name in LAB_FIELDS, name
    for section, key in (("nova", "teacher_approval"), ("v2", "long_speed_ao_max_v")):  # in the file: empty, or filled at the cell
        entry = load_live_config().entry(section, key)
        assert (entry["value"] is None) == (entry["status"] == "CONFIRM"), key


def test_the_files_that_work_out_the_command_send_nothing():
    from pathlib import Path
    control = Path(api_routes.__file__).parent / "control"
    pure = (control / "v2_outputs.py").read_text(encoding="utf-8")
    assert "socket" not in pure and "sendall" not in pure and "MovJ" not in pure and "MovL" not in pure and "EnableRobot" not in pure
    sender = (control / "idle_stop.py").read_text(encoding="utf-8")
    assert sender.count("connection.sendall(") == 1 and "MovJ" not in sender and "MovL" not in sender and "EnableRobot" not in sender


def test_the_long_conveyor_has_a_stop_of_its_own_and_it_sends_the_stop_level_only():
    """The user, 14 Dec 2026: "stop button for long conveyor". One DOInstant to the Nova 2, the stop level, no run active."""
    run, m1_net, nova_net = service(v2(v2__long_run_on_value=1))
    code, reply = api_routes.handle_post(context(run=run), "/api/run/long-stop", {})
    assert code == 200 and reply["ok"] and nova_net.commands(DASHBOARD) == ["DOInstant(3,0)"] and m1_net.connections == []
    assert reply["message"] == "Long conveyor: stop: Long conveyor start and stop: Nova 2 DO3 = 0 (long conveyor stopped)."
    run, _m1_net, nova_net = service(v2(v2__long_run_on_value=0))  # a conveyor that runs at level 0 stops at 1
    assert long_stop(run)["ok"] and nova_net.commands(DASHBOARD) == ["DOInstant(3,1)"]


@pytest.mark.parametrize("changes, active, words", [
    ({"v2__long_run_on_value": 1}, True, "a run is active: use Pause or the SOFTWARE STOP"),
    ({"v2__long_run_on_value": None}, False, "v2.long_run_on_value is not set or not confirmed"),
    ({"v2__long_run_on_value": 1, "nova__teacher_approval": None}, False, "nova.teacher_approval is not set"),
    ({"v2__long_run_on_value": 1, "v2__long_run_do": None}, False, "v2.long_run_do is not set"),
])
def test_the_long_conveyors_stop_sends_nothing_when_it_is_not_sure(changes, active, words):
    run, m1_net, nova_net = service(v2(**changes), active=active)
    reply = long_stop(run)
    assert not reply["ok"] and words in reply["message"] and nova_net.connections == [] and m1_net.connections == []
    if not active:
        assert "the physical emergency stop" in reply["message"]


def test_a_stop_the_nova_2_refuses_is_said_with_the_way_out():
    run, _m1_net, nova_net = service(v2(v2__long_run_on_value=1))
    nova_net.replies["DOInstant"] = "-1,{},DOInstant(3,0);"
    reply = long_stop(run)
    assert not reply["ok"] and "DOInstant(3,0) refused by the robot" in reply["message"] and "the physical emergency stop" in reply["message"]
