"""The conveyors and box sensors of a V2 run (control/v2_devices.py) against stand-ins for both robots' ports.
No hardware. What must hold: each output goes to the robot that owns it, as the immediate command of that
controller; every command is logged; a refusal or a lost robot stops the run; and nothing but conveyor outputs
is ever sent."""

import time

import pytest

from cell_live.control.states import StepFault
from cell_live.control.v2_devices import Conveyor, NovaInputs, Sender, V2Cell, conveyors_from, sensors_from
from cell_live.tests.control_fakes import FakeClock, FakeLog
from cell_live.tests.v2_fakes import AT_M1, AT_NOVA, DASHBOARD, FEEDBACK, ready_config, robots

ALLOWED = ("DOExecute", "DOInstant", "AOInstant")  # the only commands this run may send


def cell(config=None):
    m1, m1_net, nova, nova_net = robots()
    log = FakeLog()
    config = config or ready_config()
    made = V2Cell(conveyors_from(config), sensors_from(config), Sender({"m1pro": m1, "nova2": nova}, log.command), NovaInputs(nova))
    return made, m1_net, nova_net, log


def test_a_conveyor_sets_direction_then_speed_then_its_run_level():
    long = Conveyor("long", "Long conveyor", "nova2", 3, 1, 4, 0, 1, 2.0)
    assert [command for command, _words in long.start()] == ["DOInstant(4,0)", "AOInstant(1,2.00)", "DOInstant(3,1)"]
    assert long.stop() == [("DOInstant(3,0)", "Long conveyor stopped")]
    belt = Conveyor("belt_a", "Belt A (candy)", "m1pro", 3, 0, 5, 1)  # it runs with its stop output OFF
    assert [command for command, _words in belt.start()] == ["DOExecute(5,1)", "DOExecute(3,0)"]
    assert belt.stop() == [("DOExecute(3,1)", "Belt A (candy) stopped")]
    assert Conveyor("belt_b", "Belt B (cards)", "m1pro", 4, 0).start() == [("DOExecute(4,0)", "Belt B (cards) runs")]


def test_the_settings_become_three_conveyors_and_two_sensors():
    found = conveyors_from(ready_config())
    assert list(found) == ["long", "belt_a", "belt_b"]
    assert found["long"] == Conveyor("long", "Long conveyor", "nova2", 3, 1, 4, 0, 1, 2.0)
    assert found["belt_b"] == Conveyor("belt_b", "Belt B (cards)", "m1pro", 4, 0, 6, 0)
    assert sensors_from(ready_config()) == {"nova": (7, 1), "m1": (8, 1)}
    bare = conveyors_from(ready_config(v2__belt_b_dir_do=None, v2__long_speed_ao=None))
    assert bare["belt_b"].dir_level is None and bare["long"].speed_v is None  # then no such command is sent
    assert [command for command, _words in bare["long"].start()] == ["DOInstant(4,0)", "DOInstant(3,1)"]
    zero = conveyors_from(ready_config(v2__long_speed_ao_v=0))["long"]  # 0 V: no speed command, never "AOInstant(1,0.00)"
    assert zero.speed_ao is None and zero.speed_v is None and zero.start() == bare["long"].start()


def test_each_output_goes_to_its_own_robot_and_into_the_run_log():
    made, m1_net, nova_net, log = cell()
    made.run("long")
    made.run("belt_a")
    made.stop("long")
    assert nova_net.commands(DASHBOARD) == ["DOInstant(4,0)", "AOInstant(1,2.00)", "DOInstant(3,1)", "DOInstant(3,0)"]
    assert m1_net.commands(DASHBOARD) == ["DOExecute(5,1)", "DOExecute(3,0)"]
    assert made.running == {"belt_a"}
    assert [row["event"] for row in log.rows] == [f"port {DASHBOARD}"] * 6  # every command, with its reply


def test_all_conveyors_go_to_their_stop_level_and_a_failure_is_said_not_raised():
    made, m1_net, nova_net, _log = cell()
    made.run("belt_b")
    assert made.outputs_off() == ["Long conveyor stopped", "Belt A (candy) stopped", "Belt B (cards) stopped"]
    assert nova_net.commands(DASHBOARD) == ["DOInstant(3,0)"] and m1_net.commands(DASHBOARD)[-2:] == ["DOExecute(3,1)", "DOExecute(4,1)"]
    assert made.running == set() and made.software_estop() == made.outputs_off()
    nova_net.unreachable = True
    reports = made.outputs_off()
    assert reports[0].startswith("Long conveyor NOT stopped: the Nova 2 was not reached for DOInstant(3,0)") and reports[1:] == [
        "Belt A (candy) stopped", "Belt B (cards) stopped"]


def test_a_refusal_or_a_lost_robot_is_a_fault():
    made, m1_net, nova_net, _log = cell()
    nova_net.replies["DOInstant"] = "-1,{},DOInstant(3,1);"
    with pytest.raises(StepFault, match=r"the Nova 2 refused DOInstant\(4,0\): -1"):
        made.run("long")
    m1_net.unreachable = True
    with pytest.raises(StepFault, match="the M1 Pro was not reached for DOExecute"):
        made.run("belt_a")
    no_nova = Sender({"m1pro": None, "nova2": None}, lambda *row: None)
    with pytest.raises(StepFault, match="no link to the Nova 2"):
        no_nova.send("nova2", [("DOInstant(3,0)", "stop")])


def test_the_box_sensors_are_read_from_the_nova_2_all_the_time():
    made, m1_net, nova_net, _log = cell()
    made.open()
    try:
        assert (made.sees_box("nova"), made.sees_box("m1")) == (False, False)
        for inputs, expected in ((AT_NOVA, (True, False)), (AT_M1, (False, True)), (AT_NOVA | AT_M1 | 1, (True, True)), (1, (False, False))):
            nova_net.inputs = inputs
            deadline_s = time.monotonic() + 1.0
            while (made.sees_box("nova"), made.sees_box("m1")) != expected and time.monotonic() < deadline_s:
                time.sleep(0.005)
            assert (made.sees_box("nova"), made.sees_box("m1")) == expected
        assert nova_net.sent == [] and m1_net.connections == []  # reading sends nothing, and only the Nova 2 is read
        assert {connection.port for connection in nova_net.connections} == {FEEDBACK}
    finally:
        made.close()
    assert nova_net.connections[0].closed


def test_a_sensor_that_sees_a_box_at_level_0_is_read_that_way():
    made, _m1_net, nova_net, _log = cell(ready_config(v2__sensor_nova_active_value=0))
    made.open()
    try:
        assert made.sees_box("nova") is True and made.sees_box("m1") is False  # input 7 is 0: that sensor sees a box
    finally:
        made.close()


def test_inputs_that_are_no_longer_fresh_are_a_fault_not_an_empty_conveyor():
    _m1, _m1_net, nova, nova_net = robots()
    clock = FakeClock()
    inputs = NovaInputs(nova, clock)
    inputs.start()
    inputs.wait_first()
    assert inputs.level(7) == 0
    nova_net.feedback_silent = True
    time.sleep(0.05)  # the reader meets the silence and ends
    clock.advance(1.0)
    with pytest.raises(StepFault, match="the Nova 2's inputs are not read any more .*a box sensor cannot be seen"):
        inputs.level(7)
    inputs.stop()


def test_a_port_that_does_not_answer_or_sends_another_packet_stops_the_start():
    _m1, _m1_net, nova, nova_net = robots()
    nova_net.valid = False
    wrong = NovaInputs(nova)
    wrong.start()
    with pytest.raises(StepFault, match="does not have the V4 layout"):
        wrong.wait_first()
    nova_net.unreachable = True
    with pytest.raises(StepFault, match="the Nova 2's feedback port was not reached"):
        NovaInputs(nova).start()
    with pytest.raises(StepFault, match="no link to the Nova 2"):
        NovaInputs(None).start()


def test_only_conveyor_outputs_are_ever_sent():
    made, m1_net, nova_net, _log = cell()
    for key in ("long", "belt_a", "belt_b"):
        made.run(key)
        made.stop(key)
    made.outputs_off()
    sent = [command for _port, command in m1_net.sent + nova_net.sent]
    assert sent and all(command.split("(")[0] in ALLOWED for command in sent)
    assert not any(command.startswith(("ToolDO", "Mov", "Enable", "Disable")) for command in sent)
    channels = {command for command in sent if command.startswith("DOExecute")}
    assert not any(command.startswith(("DOExecute(1,", "DOExecute(2,")) for command in channels)  # the M1 Pro's gripper


def test_a_cut_feedback_stream_is_lined_up_again_and_the_inputs_stay_read():
    """Measured on the Nova 2 on 14 Dec 2026: after 1 s without a read its controller cuts one packet short and every
    later packet stands shifted. Until then that ended the reading for the rest of the run (six runs of that day)."""
    import struct

    from cell_live.checks.nova import PACKET_BYTES
    from cell_live.control.v2_devices import MARK, newest_packet

    def packet(inputs):
        return bytes(8) + struct.pack("<Q", inputs) + bytes(32) + MARK + bytes(PACKET_BYTES - 56)

    stream = packet(1) + packet(2)[:400] + packet(3) + packet(4) + packet(5)[:700]
    pending, lined, seen = b"", 0, []
    for at in range(0, len(stream), 997):  # as the bytes come, in pieces of any size
        got, pending, again = newest_packet(pending + stream[at:at + 997])
        lined += again
        if got is not None:
            seen.append(struct.unpack_from("<Q", got, 8)[0])
    assert seen == [1, 3, 4] and lined == 1  # the cut packet is never taken for a whole one
    assert newest_packet(packet(7) + packet(8)) == (packet(8), b"", False)
    assert newest_packet(packet(7)[300:] + packet(8) + packet(9)[:10]) == (packet(8), packet(9)[:10], True)
    assert newest_packet(bytes(3000))[0] is None and newest_packet(bytes(3000))[2] is True  # no test value at all


def test_a_run_says_at_its_end_that_the_feedback_stream_was_cut():
    made, _m1_net, _nova_net, _log = cell()
    made.open()
    assert made.inputs.note() == ""
    made.inputs.lined_up, made.inputs.longest_gap_s = 2, 1.4
    assert "was cut 2 time(s) and lined up again (longest time this program did not read it: 1.4 s; cut at" in made.close()[-1]
