"""The V2 cell in the console: its settings, its read-only signal rows and the refusal of the V1 run. No hardware."""

import struct

import pytest

from cell_live.checks import build_checks, nova_checks
from cell_live.checks.dobot import FeedbackCheck
from cell_live.checks.nova import PACKET_BYTES, TEST_VALUE
from cell_live.checks.v2_build import v2_signal_checks
from cell_live.checks.v2_io import NOT_PROOF, Bits, V2SignalCheck, m1_bits, nova_bits
from cell_live.config_store import LAB_FIELDS, check_type
from cell_live.control import cell_guard, gate
from cell_live.dobot_link import DobotLink
from cell_live.live_config import load_live_config
from cell_live.status import NOT_OBSERVABLE, OK, UNKNOWN
from cell_live.tests.cellview_fakes import cell_config
from cell_live.tests.fakes import DOBOT_API, FakeRobot, feedback_bytes
from cell_live.v2_cell import CONVEYORS, NO_RUN_YET, SENSORS, is_v2, signals

V1_ONLY = {"object_belt_do3", "object_belt_dir", "object_belt_power", "calibration", "box_belt_nano"}
V2_SIGNALS = ["long_run", "long_dir", "belt_a_run", "belt_a_dir", "belt_b_run", "belt_b_dir", "sensor_nova", "sensor_m1"]
SKETCH = {  # one way to read the hand sketch of 2 Dec, used here as test values only
    "v2__long_robot": "nova2", "v2__long_run_do": 3, "v2__long_dir_do": 4,
    "v2__belt_a_robot": "m1pro", "v2__belt_a_run_do": 3, "v2__belt_a_dir_do": 5,
    "v2__belt_b_robot": "m1pro", "v2__belt_b_run_do": 4, "v2__belt_b_dir_do": 6,
    "v2__sensor_nova_robot": "nova2", "v2__sensor_nova_di": 1, "v2__sensor_m1_robot": "m1pro", "v2__sensor_m1_di": 2,
}


SEEN_AT_THE_CELL = ("belt_a_run_on_value", "belt_b_run_on_value")
NOT_SET = {f"v2__{key}": None for key in (
    "long_robot", "long_run_do", "long_dir_do", "belt_a_robot", "belt_a_run_do", "belt_a_dir_do", "belt_b_robot", "belt_b_run_do",
    "belt_b_dir_do", "sensor_nova_robot", "sensor_nova_di", "sensor_m1_robot", "sensor_m1_di", *SEEN_AT_THE_CELL)}  # as before the I/O list


def v2_config(**changes):
    return cell_config(cell__layout="v2_draft", **{**NOT_SET, **changes})


def m1_link(outputs=0, inputs=0, robot=None):
    robot = robot or FakeRobot(packet=feedback_bytes(outputs=outputs, inputs=inputs))
    return DobotLink("192.168.1.6", 29999, 30004, 0.5, load_api=lambda: DOBOT_API, connect=robot.connect), robot


def nova_packet(outputs=0, inputs=0):
    data = bytearray(PACKET_BYTES)
    struct.pack_into("<3Q", data, 8, inputs, outputs, 5)
    struct.pack_into("<Q", data, 48, TEST_VALUE)
    return bytes(data)


class NovaSocket:
    def __init__(self, data):
        self.data, self.sent = data, []

    def settimeout(self, timeout_s):
        pass

    def recv(self, size):
        part, self.data = self.data[:size], self.data[size:]
        return part

    def sendall(self, data):
        self.sent.append(data)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


def built(config, outputs=0, inputs=0, nova_outputs=0, nova_inputs=0):
    """(checks by id, the M1 Pro fake, the Nova 2 socket) with one feedback packet read from each robot."""
    link, robot = m1_link(outputs, inputs)
    socket = NovaSocket(nova_packet(nova_outputs, nova_inputs))
    nova = nova_checks(config, local_addresses=lambda: None, connect=lambda address, timeout=None: socket)
    feedback = FeedbackCheck(link, 2.0)
    checks = {check.id: check for check in v2_signal_checks(config, link, feedback, nova[0])}
    assert feedback.run().state == OK and nova[0].run().state == OK
    checks["dobot_feedback"], checks["nova_feedback"] = feedback, nova[0]
    return checks, robot, socket


def test_the_v2_settings_hold_rashmikas_io_list_and_no_level_that_was_not_tested():
    config = load_live_config()
    lab = [key for key in config.raw["v2"] if key.endswith(("_robot", "_do", "_di", "_ao", "_value", "_v")) and "_tool_" not in key]  # the I/O list and its levels
    assert len(lab) == 3 * 5 + 3 + 2 * 3 and all(f"v2.{key}" in LAB_FIELDS for key in lab)  # + the speed output and its two voltages
    stated = {"long_robot": "nova2", "long_run_do": 3, "long_dir_do": 4, "long_speed_ao": 1, "belt_a_robot": "m1pro",
              "belt_b_robot": "m1pro", "sensor_nova_robot": "nova2", "sensor_m1_robot": "nova2"}  # what the list says in words
    stated["belt_a_run_do"] = 3  # seen at the cell on 3 Dec: with DO3 on the candy belt stands
    inferred = {"belt_a_dir_do": 5, "belt_b_run_do": 4, "belt_b_dir_do": 6, "sensor_nova_di": 7, "sensor_m1_di": 8}
    for key in lab:
        entry = config.entry("v2", key)
        if key in stated:
            assert (entry["value"], entry["status"]) == (stated[key], "VERIFIED"), key
        elif key in inferred:  # which numbered conveyor or sensor is which: from the numbering, to check on the cell
            # ASSUMED from the list until the cell says otherwise; then what was seen there, with that source. The list
            # can be wrong: on 3 Dec the sensor at the Nova 2 answered on input 2, not 7
            if entry["status"] == "ASSUMED":
                assert entry["value"] == inferred[key], key
            else:
                assert entry["status"] == "VERIFIED" and "at the cell" in entry["source"] and 1 <= entry["value"] <= 24, key
        else:  # a level or a voltage: not set and CONFIRM until the cell gives it, then a value with a source
            assert key.endswith(("_value", "_v")), key
            if entry["value"] is None:
                assert entry["status"] == "CONFIRM", key
            else:
                chosen = ("SETTING",) if key == "long_speed_ao_v" else ()  # the operator sets this voltage on the Run screen before a run (10 Dec 2026)
                assert entry["status"] in ("VERIFIED", "ASSUMED", *chosen) and entry["source"].strip(), key
    assert (config.status("nova", "gripper_do"), config.value("nova", "gripper_do")) == ("CONFIRM", None)
    assert "TOOL DO 1" in config.entry("nova", "gripper_do")["source"]
    assert check_type(LAB_FIELDS["v2.long_robot"], "nova2") == "" and "must be one of" in check_type(LAB_FIELDS["v2.long_robot"], "uno")
    assert "must be from 1 to 24" in check_type(LAB_FIELDS["v2.sensor_m1_di"], 25) and check_type(LAB_FIELDS["v2.belt_a_run_on_value"], 0) == ""
    for robot in ("m1", "nova"):
        assert config.value("v2", f"calib3d_{robot}_file") in (  # Choton's script, or the console's Calibration screen (in use since 14 Dec 2026)
            f"notebooks/week-06/Choton/code/config/calib3d_{robot}.json", f"software/cell_live/calibration/calib3d_{robot}.json")
    assert [config.value("v2", key) for key in ("calib3d_mean_error_goal_mm", "calib3d_mean_error_redo_mm", "calib3d_crosses_min")] == [2.0, 3.0, 6]


def test_the_settings_file_names_the_v2_cell_as_connected_on_3_dec():
    config = load_live_config()
    assert is_v2(config) and config.value("cell", "layout") == "v2_draft" and config.value("camera", "kind") == "realsense"
    assert (config.value("dobot", "ip"), config.value("nova", "ip")) == ("192.168.1.6", "192.168.1.5")  # one network now
    assert config.status("nova", "ip") == "VERIFIED" and "robot type 101 (Nova 2)" in config.entry("nova", "ip")["source"]
    assert config.value("nova", "laptop_subnet") == "192.168.1.0/24" and config.status("nova", "laptop_subnet") == "ASSUMED"
    assert config.value("nova", "controller") == "V4"
    assert config.value("nova", "gripper_do") is None  # its gripper is on the tool outputs (v2.nova_*_tool_do)
    limits = config.value("nova", "workspace_limits_mm")  # entered at the cell, never by a test
    assert limits is None or len(str(limits).split(",")) == 6
    cap = config.value("nova", "speed_cap_percent")  # entered on the Settings screen at the cell, never by a program
    assert cap is None or (isinstance(cap, int) and 1 <= cap <= 100)
    approval = config.value("nova", "teacher_approval")  # entered on the Settings screen at the cell, never by a program
    assert approval is None or gate.looks_like_approval(approval)


def test_the_cell_in_use_decides_which_rows_the_console_has():
    assert not is_v2(cell_config()) and is_v2(v2_config()) and not is_v2(object())
    link, _robot = m1_link()
    v1 = [check.id for check in build_checks(cell_config(), link)]
    v2 = [check.id for check in build_checks(v2_config(), link)]
    assert V1_ONLY <= set(v1) and not set(V2_SIGNALS) & set(v1) and "calib3d_m1" not in v1
    assert v2 == ["dobot_dashboard", "dobot_feedback", *V2_SIGNALS, "camera", "vision_model", "calib3d_m1", "calib3d_nova", "robodk",
                  "nova_feedback", "nova_readiness"]
    assert [signal.device for signal in signals(v2_config())] == [device for device, _name, _prefix in CONVEYORS for _ in "12"] + [
        device for device, _name, _prefix in SENSORS]


def test_a_signal_without_its_settings_is_not_observable_and_names_them():
    checks, robot, socket = built(v2_config())
    for name in V2_SIGNALS:
        result = checks[name].run()
        assert result.state == NOT_OBSERVABLE and "not set: enter the final I/O list on the Settings screen" in result.detail, name
    assert checks["long_run"].run().detail.startswith("v2.long_robot and v2.long_run_do not set")
    assert checks["sensor_m1"].name == "Box sensor at the M1 Pro (robot not set, channel not set)"
    half = built(v2_config(v2__belt_a_robot="m1pro"))[0]["belt_a_run"]
    assert half.run().detail.startswith("v2.belt_a_run_do not set") and half.name == "Belt A (candy) start and stop (M1 Pro, channel not set)"
    assert checks["dobot_feedback"].triggers == () and checks["nova_feedback"].triggers == ()


def test_each_row_reads_the_bit_of_its_own_robot_and_says_what_it_can():
    config = v2_config(**SKETCH, v2__belt_a_run_on_value=0, v2__sensor_nova_active_value=1, v2__sensor_m1_active_value=None)
    checks, _robot, _socket = built(config, outputs=0b001000, inputs=0b10, nova_outputs=0b100, nova_inputs=0b1)
    assert checks["dobot_feedback"].triggers == ("belt_a_run", "belt_a_dir", "belt_b_run", "belt_b_dir", "sensor_m1")
    assert checks["nova_feedback"].triggers == ("long_run", "long_dir", "sensor_nova")
    run_a = checks["belt_a_run"].run()  # M1 Pro DO3 is off, and 0 is the level that runs Belt A
    assert run_a.state == OK and run_a.detail == f"M1 Pro DO3 commanded OFF (the level that should run it); {NOT_PROOF}"
    assert run_a.data["commanded_level"] == 0 and run_a.data["means"] is True and run_a.data["device"] == "candy_belt"
    run_b = checks["belt_b_run"].run()  # M1 Pro DO4 is on; its level is not confirmed, so the row gives the raw bit only
    assert run_b.detail == f"M1 Pro DO4 commanded ON; {NOT_PROOF}; v2.belt_b_run_on_value not confirmed, so the level has no meaning yet"
    assert run_b.data["means"] is None and checks["belt_b_run"].name == "Belt B (cards) start and stop (M1 Pro, DO4)"
    long_run = checks["long_run"].run()  # the Nova 2's own packet: DO3 on
    assert long_run.state == OK and long_run.detail.startswith("Nova 2 DO3 commanded ON") and long_run.data["robot"] == "nova2"
    assert checks["long_dir"].run().detail.startswith("Nova 2 DO4 commanded OFF")
    assert checks["sensor_nova"].run().detail == "Nova 2 DI1 is ON (sees a box)" and checks["sensor_nova"].run().data["means"] is True
    assert checks["sensor_m1"].run().detail.startswith("M1 Pro DI2 is ON; v2.sensor_m1_active_value not confirmed")


def test_the_rows_send_nothing_and_open_no_connection():
    checks, robot, socket = built(v2_config(**SKETCH))
    connects, sent = len(robot.connects), list(robot.sent)
    for name in V2_SIGNALS:
        assert checks[name].run().state == OK, name
    assert len(robot.connects) == connects and robot.sent == sent and socket.sent == []


def test_what_cannot_be_read_is_never_shown_as_a_level():
    config = v2_config(**SKETCH)
    link, _robot = m1_link()
    never_read = V2SignalCheck(signals(config)[2], {"m1pro": m1_bits(link)}, 2.0, {"m1pro": 6.0}).run()
    assert never_read.state == UNKNOWN and never_read.detail == "M1 Pro DO3: no feedback packet read yet"
    old = V2SignalCheck(signals(config)[2], {"m1pro": lambda: Bits(0, 0, 9.0)}, 2.0, {"m1pro": 6.0}).run()
    assert old.state == UNKNOWN and "9.0 s old" in old.detail
    lost = V2SignalCheck(signals(config)[2], {"m1pro": lambda: Bits(problem="M1 Pro feedback not readable (timed out)")}, 2.0, {"m1pro": 6.0}).run()
    assert lost.state == NOT_OBSERVABLE and "cannot be observed: M1 Pro feedback not readable (timed out)" in lost.detail
    no_nova = V2SignalCheck(signals(config)[0], {"m1pro": m1_bits(link)}, 2.0, {"m1pro": 6.0}).run()
    assert no_nova.state == NOT_OBSERVABLE and "the Nova 2 has no address in the settings" in no_nova.detail

    class Feedback:
        last = None

    reader = nova_bits(Feedback, clock=lambda: 100.0)
    assert reader() == Bits()
    Feedback.last = (98.0, "no route to host")
    assert reader().problem == "Nova 2 feedback not readable (no route to host)"
    Feedback.last = (98.0, {"digital_outputs": 4, "digital_inputs": 1})
    assert reader() == Bits(4, 1, 2.0)


@pytest.mark.parametrize("layout, refused", [("v1", False), ("v2_draft", True)])
def test_the_v1_run_is_never_armed_on_the_v2_cell(monkeypatch, layout, refused):
    """Whatever the other gate items say: the V1 run service never arms on the V2 cell, which has other wiring
    (and its own run service, test_v2_service.py)."""
    monkeypatch.setattr(gate, "check", lambda facts: gate.GateReport(problems=[], notes=["a V1 note"], items=[{"number": 1, "ok": True}]))
    report = cell_guard.check(gate.GateFacts(config=cell_config(cell__layout=layout), choton_robot=None))
    assert report.ok is not refused
    if refused:  # one item only: the items and notes of the V1 gate are not about this cell
        assert report.problems == [NO_RUN_YET] and report.notes == [] and report.items == [
            {"number": 0, "title": "The V1 cycle is not for this cell", "ok": False, "problems": [NO_RUN_YET]}]
        assert "is never run on it" in NO_RUN_YET and "V1 cycle of 17 Nov" in NO_RUN_YET


def test_the_service_asks_the_guard_not_the_bare_gate():
    from cell_live.control import service

    assert service.check is cell_guard.check


def test_on_the_v2_cell_no_detection_is_marked_out_of_reach_so_the_picture_does_not_turn_every_box_grey():
    """3 Dec 2026 at the cell: without a robot position every detection got reachable = False, and Choton's
    overlay draws such a box grey. The reach is the V1 cell's rule; the V2 cell has no robot position yet."""
    from cell_live.control.vision_service import VisionService

    seen = [{"type": "candy", "conf": 0.72, "box": (10, 10, 60, 40), "u": 35.0, "v": 25.0, "edge": False}]
    on_v2 = VisionService(v2_config(), lambda folder: None)
    objects = [dict(one) for one in seen]
    on_v2._mark_reach(objects)
    assert "reachable" not in objects[0]
    on_v1 = VisionService(cell_config(), lambda folder: None)
    objects = [dict(one) for one in seen]
    on_v1._mark_reach(objects)
    assert objects[0]["reachable"] is False  # the V1 cell: no position from the 2D calibration, so it is not picked
