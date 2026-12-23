"""The robot held by the Calibration tab (control/calibration_robot.py): what Connect sends to each robot and in
which order, that no move can be sent, and that the robot is let go. Both robots are stand-ins for their dashboard
and feedback ports. No hardware."""

import re
from pathlib import Path

import pytest

from cell_live.checks.dobot import DashboardCheck
from cell_live.control.calibration_robot import ALLOWED, KINDS, HeldRobot, RobotProblem, held_for_calibration, read_robot, state_words
from cell_live.control.idle_stop import _send_commands
from cell_live.status import FAIL, OK, WARN
from cell_live.tests.calibration_fakes import JOINTS, links
from cell_live.tests.v2_fakes import DASHBOARD

SOURCE = Path(__file__).resolve().parents[1] / "control" / "calibration_robot.py"
MOVES = ("MovL", "MovJ", "MovLIO", "MovJIO", "JointMovJ", "RelMovL", "RelMovJ", "MoveJog", "Arc", "Circle", "ServoJ", "ServoP", "RunScript")


def held(robot):
    m1, m1_net, nova, nova_net = links()
    link, net = (m1, m1_net) if robot == "m1" else (nova, nova_net)
    seen = []
    return HeldRobot(KINDS[robot], link, sleep=lambda seconds: seen.append(("wait", seconds)), on_command=lambda *sent: seen.append(sent)), link, net, seen


def test_connect_sends_the_m1_pro_only_its_three_commands_in_order_and_let_go_two_more():
    robot, link, net, seen = held("m1")
    robot.open()
    assert net.commands(DASHBOARD) == ["ClearError()", "EnableRobot()", "StartDrag()"] and robot.dragging
    assert seen[2] == ("wait", 1.5) and [entry[0] for entry in seen] == ["ClearError()", "EnableRobot()", "wait", "StartDrag()"]
    assert link.control_session is robot and robot.describe() == "in use by the Calibration tab (hand-guiding on)"
    robot.drag(False)
    robot.drag(True)
    assert robot.close() == ["M1 Pro hand-guiding off", "M1 Pro disabled"]
    assert net.commands(DASHBOARD)[3:] == ["StopDrag()", "StartDrag()", "StopDrag()", "DisableRobot()"]
    assert link.control_session is None and not robot.dragging
    dashboards = [connection for connection in net.connections if connection.port == DASHBOARD]
    assert len(dashboards) == 1 and dashboards[0].closed  # one connection for the whole session, closed at the end


def test_connect_sends_the_nova_2_clear_stop_enable_and_never_switches_its_hand_guiding():
    robot, link, net, _seen = held("nova")
    robot.open()
    assert net.commands(DASHBOARD) == ["ClearError()", "Stop()", "EnableRobot()"] and not robot.dragging
    with pytest.raises(RobotProblem, match="press the drag button on its arm"):
        robot.drag(True)
    assert robot.close() == ["Nova 2 disabled"] and net.commands(DASHBOARD) == ["ClearError()", "Stop()", "EnableRobot()", "DisableRobot()"]
    assert link.control_session is None


@pytest.mark.parametrize("robot", ["m1", "nova"])
def test_nothing_but_the_six_commands_can_be_sent_and_never_a_move(robot):
    made, _link, net, _seen = held(robot)
    made.open()
    before = list(net.sent)
    for command in ("MovL(215,203,200,0)", "MovJ(joint={0,0,0,0,0,0})", "MovL(pose={-300,100,300,180,0,90})", "MoveJog(J1+)",
                    "DOExecute(1,1)", "DOInstant(3,1)", "ToolDOInstant(1,1)", "SpeedFactor(50)", "EnableRobot(1)", "GetErrorID()"):
        with pytest.raises(RobotProblem, match="is not sent by the Calibration tab"):
            made._send(command)
    assert net.sent == before  # a refused command never reaches the socket
    made.close()
    assert set(command for _port, command in net.sent) <= set(ALLOWED)


def test_the_source_of_the_held_robot_names_no_move_and_no_output():
    text = SOURCE.read_text(encoding="utf-8")
    code = re.sub(r'""".*?"""', "", text, flags=re.DOTALL)
    assert not [word for word in (*MOVES, "DOExecute", "DOInstant", "ToolDO", "AOInstant", "SpeedFactor", "EmergencyStop") if re.search(rf"\b{word}\b", code)]
    assert set(re.findall(r'"([A-Z][A-Za-z]+)\(\)"', code)) == {command[:-2] for command in ALLOWED}  # every command text in the file is an allowed one


def test_a_robot_that_refuses_to_enable_is_let_go_and_the_reason_is_told():
    robot, link, net, _seen = held("m1")
    net.replies["EnableRobot"] = "-1,{},EnableRobot();"
    with pytest.raises(RobotProblem, match=r"the M1 Pro refused EnableRobot\(\): -1,\{\},EnableRobot\(\); .*Let go again: M1 Pro disabled"):
        robot.open()
    assert net.commands(DASHBOARD) == ["ClearError()", "EnableRobot()", "DisableRobot()"]  # no hand-guiding after a refused enable
    assert link.control_session is None and robot._connection is None


def test_a_robot_that_is_not_there_is_a_sentence_and_nothing_stays_marked():
    robot, link, net, _seen = held("nova")
    net.unreachable = True
    with pytest.raises(RobotProblem, match="the Nova 2's dashboard port was not reached"):
        robot.open()
    assert link.control_session is None and net.sent == []
    silent, link, net, _seen = held("m1")
    silent.open()
    net.silent.add("DisableRobot")  # the cable is pulled before Let go
    reports = silent.close()
    assert reports[0] == "M1 Pro hand-guiding off" and reports[1].startswith("M1 Pro NOT disabled: the M1 Pro did not answer DisableRobot()")
    assert link.control_session is None and silent.problem.startswith("no answer to DisableRobot()")


def test_while_the_robot_is_held_the_checks_and_the_idle_switches_leave_its_dashboard_port_alone():
    robot, link, net, _seen = held("m1")
    robot.open()
    row = DashboardCheck(link, alarms=None, interval_s=2.0).run()
    assert row.state == OK and row.detail == "Dashboard in use by the Calibration tab (hand-guiding on)"
    switched = _send_commands(link, [("DOExecute(3,1)", "Belt A stopped")], [], "", 0.5)
    assert switched["sent"] == [] and switched["problems"] == [
        "the Calibration tab holds this robot: press Let go there first (the SOFTWARE STOP does that too)"]
    assert held_for_calibration(None, link) == "the Calibration tab holds the M1 Pro: press Let go there first"
    assert [connection.port for connection in net.connections] == [DASHBOARD]  # no second dashboard client
    robot.close()
    assert held_for_calibration(link, None, object()) == ""


def test_the_position_is_read_from_the_feedback_port_of_each_robot():
    m1, m1_net, nova, nova_net = links()
    m1_net.pose, m1_net.mode = [215.5, 203.25, 81.0, -30.0, 0.0, 0.0], 6
    assert read_robot(KINDS["m1"], m1) == {"pose": [215.5, 203.25, 81.0, -30.0], "joints": [-20.0, 88.0, 205.0, 0.0], "mode": 6}
    assert read_robot(KINDS["nova"], nova) == {"pose": [-321.0, 387.4, 222.2, -175.4, -2.4, 43.9], "joints": JOINTS, "mode": 5}
    assert m1_net.sent == [] and nova_net.sent == []  # reading sends nothing
    nova_net.valid = False
    with pytest.raises(RobotProblem, match="without a usable position"):
        read_robot(KINDS["nova"], nova)
    m1_net.feedback_silent = True
    with pytest.raises(RobotProblem, match="the M1 Pro's position was not read"):
        read_robot(KINDS["m1"], m1)


def test_a_recorded_position_needs_an_arm_that_stands_still():
    m1, m1_net, _nova, _nova_net = links()
    moves = iter([[100.0, 0.0, 80.0, 0.0], [100.4, 0.0, 80.0, 0.0], [103.0, 0.0, 80.0, 0.0]])  # where the arm is at each reading

    def step(seconds):
        m1_net.pose = next(moves)

    robot = HeldRobot(KINDS["m1"], m1, sleep=step)
    m1_net.pose = next(moves)
    assert robot.still_pose()["pose"][:3] == [100.4, 0.0, 80.0]  # 0.4 mm apart: still
    with pytest.raises(RobotProblem, match="moved 2.6 mm while its position was read: hold the tip still"):
        robot.still_pose()


def test_the_lamp_is_ok_only_while_the_robot_is_enabled():
    assert state_words(KINDS["m1"], 5) == (OK, "enabled (mode 5 ROBOT_MODE_ENABLE)")
    assert state_words(KINDS["nova"], 6) == (OK, "enabled (mode 6 BACKDRIVE (drag mode))")
    assert state_words(KINDS["m1"], 4) == (WARN, "not enabled (mode 4 ROBOT_MODE_DISABLED)")
    assert state_words(KINDS["m1"], 9)[0] == FAIL and state_words(KINDS["nova"], 11)[0] == FAIL and state_words(KINDS["m1"], 11)[0] == WARN
    assert "Connect again" in state_words(KINDS["nova"], 9)[1] and state_words(KINDS["nova"], None) == (WARN, "not enabled (mode None unknown mode)")
