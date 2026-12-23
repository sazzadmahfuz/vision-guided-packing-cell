"""Before an arm's step asks the camera, the arm goes to its park place (control/v2_pick_steps._park_first). No hardware."""

from cell_live.control.run_context import BoxState
from cell_live.control.v2_pick_steps import m1_place_card
from cell_live.tests.test_v2_arms import POINTS, context


def test_an_arm_that_is_not_at_its_park_place_goes_there_before_the_camera_is_asked():
    """8 Dec: the M1 Pro stood over the box after its heights were taught, and the camera saw no box."""
    ctx = context(POINTS)
    ctx.m1.at[:3] = [219.0, 142.0, 150.0]  # over the box, and lower than it travels
    m1_place_card(ctx, BoxState(1))
    assert ctx.m1.calls[:3] == ["hold", (219, 142, 200), (215, 100, 200)]  # straight up, then to the park place
    assert ctx.m1.calls[3:6] == ["hold", (215, 203, 200), (-10, 266, 200)]  # only then the carry


def test_the_nova_2_has_one_joint_move_to_its_taught_park_place_and_no_other():
    import time

    import pytest

    from cell_live.control.robot_client import ControlRefused
    from cell_live.control.v2_devices import NovaInputs
    from cell_live.control.v2_nova import NovaArm
    from cell_live.tests.control_fakes import FakeLog
    from cell_live.tests.v2_fakes import DASHBOARD, robots

    _m1, _m1_net, nova, net = robots()
    inputs = NovaInputs(nova)
    inputs.start()
    inputs.wait_first()
    arm = NovaArm(nova, inputs, 15, (-480.0, -70.0, -490.0, 420.0, 140.0, 330.0), (1, 2), {"do": {3, 4}, "ao": 1, "ao_max_v": 5.0, "stop": {3: 0}},
                  0.3, FakeLog().command, sleep=lambda s: time.sleep(min(s, 0.005)), park_joints=[0.0] * 6)  # the stand-in reports all joints at 0
    try:
        arm.open()
        arm.to_park_joints()
        assert net.commands(DASHBOARD)[-3:] == ["SpeedFactor(15)", "MovJ(joint={0.00,0.00,0.00,0.00,0.00,0.00})", "SpeedFactor(15)"]  # slowly, then the run's speed again
        with pytest.raises(ControlRefused, match="the only joint move is the one to the taught park place"):
            arm.send("MovJ(joint={10.00,0.00,0.00,0.00,0.00,0.00})")
    finally:
        arm.close()
        inputs.stop()


def test_a_straight_move_past_the_nova_2s_own_base_is_refused():
    """8 Dec: it stood at (302, -336) and its park place is at (-321, 387): the line between them passes 15 mm from the base."""
    from cell_live.control.v2_arms import _nova_way

    limits = (-480.0, -70.0, -490.0, 420.0, 140.0, 330.0)
    assert "passes 12 mm from the Nova 2's own base" in _nova_way(limits, 222.2, [302.0, -336.0, 300.0], [-321.0, 387.4], "its park place")
    assert "passes 277 mm" in _nova_way(limits, 222.2, [-236.0, -387.0, 222.0], [-321.0, 387.4], "its park place")  # 10 Dec: 252 mm was too near
    assert _nova_way(limits, 222.2, [-411.0, -140.0, 222.0], [-190.0, -394.0], "the box") == ""  # a carry stays 400 mm clear
    assert _nova_way(limits, 222.2, [-248.4, -44.3, 222.2], [-355.0, 130.0], "a place further out") == ""  # from too near it may move away


def test_both_arms_go_to_their_park_places_before_the_first_conveyor_of_a_box_moves():
    """8 Dec: after an aborted run the Nova 2 stood at its pick height on Belt A, and the next run fed candies against it."""
    from cell_live.control.v2_pick_steps import park_arms

    ctx = context(POINTS)
    ctx.nova.at[:3] = [-411.0, -89.0, 143.8]
    park_arms(ctx)
    assert ctx.nova.calls == ["hold", (-411, -89, 300), (-400, 0, 300)] and ctx.m1.calls == []  # the M1 Pro stands at its park place already


def test_the_nova_2_goes_round_its_base_from_above_the_box_to_its_park_place():
    """Run 20261210_145632: the straight line from (-190, -394) to its park place passed 252 mm from the base: alarm 69, Joint 3 at its limit."""
    from cell_live.control.v2_arms import _nova_way
    from cell_live.control.v2_moves import way_to_park
    from cell_live.control.v2_pick_steps import ArmSpec

    limits = (-480.0, -70.0, -490.0, 420.0, 140.0, 330.0)
    spec = ArmSpec("Nova 2", "nova2", 222.2, (-321.0, 387.4), {}, lambda start, end, name: _nova_way(limits, 222.2, start, end, name), lambda point: True)
    stops = way_to_park(spec, [-190.0, -393.6, 222.2])
    assert len(stops) == 2 and stops[1] == (-321.0, 387.4) and -480 < stops[0][0] < -440 and -80 < stops[0][1] < -30  # out over the far edge of Belt A
    assert way_to_park(spec, [-411.0, -140.0, 222.2]) == [(-321.0, 387.4)]  # from above Belt A the straight line is far enough out
