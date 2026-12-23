"""The Nova 2 as an arm of the V2 cell (control/v2_nova.py): what it may be sent, how a move is known to be done.
The robot is a stand-in for its dashboard and feedback ports. No hardware."""

import time

import pytest

from cell_live.control.robot_client import ControlRefused
from cell_live.control.states import StepFault
from cell_live.control.v2_nova import NovaArm, limits_from, outside
from cell_live.tests.control_fakes import FakeLog
from cell_live.tests.v2_fakes import DASHBOARD, robots

BOX_LIMITS = (-700.0, -100.0, -500.0, 500.0, 0.0, 500.0)


def nova_arm(net_changes=None, timeout_s=2.0):
    _m1, _m1_net, nova, net = robots()
    net.pose = [-400.0, 0.0, 300.0, 180.0, 0.0, 90.0]
    for name, value in (net_changes or {}).items():
        setattr(net, name, value)
    from cell_live.control.v2_devices import NovaInputs
    inputs = NovaInputs(nova)
    inputs.start()
    inputs.wait_first()
    log = FakeLog()
    arm = NovaArm(nova, inputs, 10, BOX_LIMITS, (1, 2), {"do": {3, 4}, "ao": 1, "ao_max_v": 5.0, "stop": {3: 0}}, timeout_s, log.command,
                  sleep=lambda s: time.sleep(min(s, 0.005)))
    return arm, net, inputs, log


def test_the_workspace_box_is_six_numbers_and_says_what_lies_outside():
    assert limits_from("-700, -100, -500, 500, 0, 500") == BOX_LIMITS and limits_from("1, 2, 3") is None
    assert limits_from("0, -1, 0, 1, 0, 1") is None and limits_from("somewhere") is None and limits_from(None) is None
    assert outside(BOX_LIMITS, [-300.0, 100.0, 300.0]) == ""
    assert outside(BOX_LIMITS, [-300.0, 600.0, 300.0]) == "y = 600 mm is outside -500 to 500 mm (nova.workspace_limits_mm)"


def test_the_nova_2_moves_straight_waits_for_its_own_feedback_and_uses_only_its_gripper():
    arm, net, inputs, log = nova_arm()
    try:
        arm.open()
        assert net.commands(DASHBOARD) == ["ClearError()", "Stop()", "EnableRobot()", "SpeedFactor(10)"]
        arm.hold_from(arm.pose())
        arm.move_to(-300.0, 100.0, 300.0)
        assert net.commands(DASHBOARD)[-1] == "MovL(pose={-300.000,100.000,300.000,180.000,0.000,90.000})"  # the tool's direction is kept
        arm.grip()
        arm.release()
        assert net.commands(DASHBOARD)[-4:] == ["ToolDOInstant(1,1)", "ToolDOInstant(1,0)", "ToolDOInstant(2,1)", "ToolDOInstant(2,0)"]
        assert arm.send("DOInstant(3,1)").startswith("0,") and arm.send("AOInstant(1,1.50)").startswith("0,")  # the long conveyor, through this connection
        dashboards = [connection for connection in net.connections if connection.port == DASHBOARD]
        assert len(dashboards) == 1 and len(log.rows) == len(net.sent)  # one connection for the whole run; every command logged
    finally:
        assert arm.close()[-1] == "Nova 2 disabled" and net.commands(DASHBOARD)[-1] == "DisableRobot()"
        inputs.stop()


def test_what_the_nova_2_can_never_be_sent():
    arm, net, inputs, _log = nova_arm()
    try:
        arm.open()
        sent = list(net.sent)
        for command, why in (("MovL(pose={-300,600,300,180,0,90})", "y = 600 mm is outside"), ("MovL(pose={-300,100,-5,180,0,90})", "z = -5 mm is outside"),
                             ("MovJ(pose={-300,100,300,180,0,90})", "not on this run's list"), ("ToolDOInstant(3,1)", "not an output of the gripper"),
                             ("DOInstant(7,1)", "not an output of the long conveyor"), ("AOInstant(1,6.00)", "above its limit"),
                             ("SpeedFactor(80)", "the speed of this run is 10 %"), ("StartDrag()", "not on this run's list")):
            with pytest.raises(ControlRefused, match=why):
                arm.send(command)
        assert net.sent == sent  # a refused command is not sent
        assert arm.software_estop()[0].startswith("Stop() sent") and net.commands(DASHBOARD)[-3:] == ["Stop()", "ToolDOInstant(1,0)", "ToolDOInstant(2,0)"]
        for command in ("MovL(pose={-300,100,300,180,0,90})", "ToolDOInstant(1,1)", "DOInstant(3,1)", "EnableRobot()"):
            with pytest.raises(ControlRefused, match="the software stop is active"):
                arm.send(command)
        assert arm.send("DOInstant(3,0)").startswith("0,")  # the conveyor's stop level still goes out
    finally:
        arm.close()
        inputs.stop()


def test_a_move_that_does_not_arrive_or_ends_in_an_error_is_a_fault():
    arm, net, inputs, _log = nova_arm({"arrives": False}, timeout_s=0.2)
    try:
        arm.open()
        with pytest.raises(StepFault, match=r"did not arrive at \(-300, 100, 300\) within 0.2 s"):
            arm.move_to(-300.0, 100.0, 300.0)
        net.mode = 9
        with pytest.raises(StepFault, match="stopped with mode 9 ERROR"):
            arm.move_to(-300.0, 100.0, 300.0)
        net.replies["MovL"] = "-1,{},MovL(pose={});"
        with pytest.raises(StepFault, match="the Nova 2 refused MovL"):
            arm.move_to(-300.0, 100.0, 300.0)
    finally:
        arm.close()
        inputs.stop()


def test_the_joint_move_to_the_park_place_is_not_sent_when_the_arm_cannot_be_watched():
    """Run 20261214_165738: the reading of the Nova 2 had ended, the pause sent the joint move and could not see it."""
    arm, net, inputs, _log = nova_arm()
    arm.park_joints = [0.0, 10.0, -90.0, 0.0, 90.0, 0.0]
    arm.open()
    inputs.stop()
    time.sleep(0.6)  # older than the 0.5 s a reading may be
    with pytest.raises(StepFault, match="inputs are not read any more"):
        arm.to_park_joints()
    assert not any(command.startswith(("MovJ", "SpeedFactor(15")) for command in net.commands(DASHBOARD))
