"""The status bytes in the Nova 2's packet (checks/nova.py): their offsets, the safety byte and its config key, the robot
type, and numbers JSON has no word for. Fake sockets, no hardware. Every run() here also checks that only port 30004 was
opened, that nothing was sent and that the browser can read the data."""

import copy
import json
import struct

import pytest

from cell_live.checks import nova_checks
from cell_live.checks.nova import ROBOT_TYPES, NovaFeedbackCheck, decode, nova_link
from cell_live.config_store import ConfigStore
from cell_live.live_config import LiveConfig, load_live_config
from cell_live.status import FAIL, OK, WARN
from cell_live.tests.baseline import CONFIG
from cell_live.tests.test_nova_check import FakeLink, packet

KEY = "safety_low_active_confirmed"
PLAIN = "mode 5 ENABLE (enabled and idle); tool at (250.5, -30, 120) mm; outputs on: [1, 3]"
OTHER_ROBOT = "the controller at 192.168.5.1 reports a {} (type {}), not a Nova 2: check nova.ip; "
GUIDE_TYPES = (  # every row of the table on pages 159-160 of the guide named in checks/nova.py
    "3 CR3, 5 CR5, 7 CR7, 10 CR10, 12 CR12, 16 CR16, 101 Nova 2, 103 Nova 5, 113 CR3A, 115 CR5A, 116 CR5AF, 117 CR7A, "
    "120 CR10A, 121 CR10AF, 122 CR12A, 126 CR16A, 127 CR20AF, 130 CR20A, 150 Magician E6, 160 New Nova 2, 161 New Nova 5, "
    "162 New Nova 2S, 203 CR3V, 205 CR5V, 207 CR7V, 210 CR10V, 212 CR12V, 216 CR16V, 220 CR20V")


def entry(value=True, status="VERIFIED"):
    return {"value": value, "unit": "test", "source": "test only", "status": status}


def status_packet(safety=0xFF, robot_type=0, **options):
    data = bytearray(packet(**options))
    data[1031], data[1420] = robot_type, safety
    return bytes(data)


def run(data, key=None):
    link, opened = FakeLink(data), []
    robot = nova_link("192.168.5.1", 30004, 2.0, connect=lambda address, timeout=None: opened.append(address) or link)
    result = NovaFeedbackCheck(robot, 5.0, safety_low_active_confirmed=key).run()
    assert opened == [("192.168.5.1", 30004)] and link.sent == []
    json.dumps(result.data, allow_nan=False)
    return result


def test_every_new_field_comes_from_its_own_place_in_the_packet():
    data = bytearray(packet())
    struct.pack_into("<3d", data, 56, -1.5, 37.5, -2.5)  # the speed ratio between two other numbers
    data[1024:1042] = range(180, 198)  # other values in the bytes around the fields
    data[1419:1422] = (198, 0, 199)
    for offset, value in ((1025, 0x21), (1026, 1), (1029, 2), (1031, 162), (1038, 3), (1420, 0x9D)):
        data[offset] = value
    old, new = decode(packet()), decode(bytes(data))
    bits = new.pop("safety_bits")
    assert {key: value for key, value in new.items() if value != old[key]} == {
        "speed_ratio": 37.5, "brake_bits": 0x21, "enable_status": 1, "error_status": 2, "robot_type": 162,
        "robot_type_name": "New Nova 2S", "collision_state": 3, "safety_state": 0x9D, "safety_state_hex": "0x9d",
    }
    assert bits == [{"bit": bit, "name": name, "value": value} for bit, name, value in (
        (0, "Emergency stop", 1), (1, "Protective stop", 0), (2, "Reduced mode", 1), (3, "Non-stop status", 1),
        (4, "In motion", 1), (5, "System emergency stop", 0), (6, "User emergency stop", 0), (7, "Safety home output", 1))]
    assert "active" not in json.dumps([new, bits])  # raw values only: the data does not say what a 0 means


@pytest.mark.parametrize("safety, text", [(0xFE, "0xfe"), (0x00, "0x00"), (0xFF, "0xff")])
def test_without_the_key_the_raw_byte_ends_the_detail_and_does_not_change_the_lamp(safety, text):
    result = run(status_packet(safety), entry(None, "CONFIRM"))
    assert (result.state, result.detail) == (OK, f"{PLAIN}; safety byte {text} (guide p.158; polarity CONFIRM, I20)")


@pytest.mark.parametrize("key", [None, {}, entry(None, "CONFIRM"), entry(False), entry(1), entry(1.0), entry("true"),
                                 entry(True, "ASSUMED"), entry(True, "CONFIRM")])
def test_only_a_true_that_is_not_assumed_or_confirm_turns_the_stop_words_on(key):
    result = run(status_packet(0xFE), key)
    assert result.state == OK and result.detail.endswith("; safety byte 0xfe (guide p.158; polarity CONFIRM, I20)")


@pytest.mark.parametrize("safety, words", [
    (0xFE, "emergency stop active (byte 1420 = 0xfe, bit 0)"),
    (0xFD, "protective stop active (byte 1420 = 0xfd, bit 1)"),
    (0x9F, "system emergency stop and user emergency stop active (byte 1420 = 0x9f, bits 5, 6)"),
    (0x00, "emergency stop and protective stop and system emergency stop and user emergency stop active "
           "(byte 1420 = 0x00, bits 0, 1, 5, 6)"),
])
def test_with_the_key_true_a_stop_bit_at_0_is_a_warning_and_its_words_come_first(safety, words):
    result = run(status_packet(safety), entry())
    assert (result.state, result.detail) == (WARN, f"{words}; {PLAIN}")


@pytest.mark.parametrize("safety", [0xFF, 0xFB, 0xF7, 0xEF, 0x7F, 0x63])  # no 0 bit, bit 2, 3, 4 or 7 at 0, all four at 0
def test_with_the_key_true_the_other_bits_change_nothing(safety):
    result = run(status_packet(safety), entry())
    assert (result.state, result.detail) == (OK, PLAIN)


@pytest.mark.parametrize("number, model", [(5, "CR5"), (103, "Nova 5"), (161, "New Nova 5"), (220, "CR20V")])
def test_a_known_type_that_is_not_a_nova_2_is_a_warning(number, model):
    result = run(status_packet(robot_type=number))
    assert result.state == WARN and result.detail.startswith(OTHER_ROBOT.format(model, number) + PLAIN)


@pytest.mark.parametrize("number, name", [(101, "Nova 2"), (160, "New Nova 2"), (162, "New Nova 2S"), (0, None), (255, None)])
def test_a_nova_2_and_an_unknown_type_number_add_nothing(number, name):
    result = run(status_packet(robot_type=number), entry())
    assert (result.state, result.detail, result.data["robot_type_name"]) == (OK, PLAIN, name)


@pytest.mark.parametrize("mode, words", [(9, "mode 9 ERROR (uncleared alarm); "), (11, "mode 11 COLLISION; ")])
def test_an_alarm_and_a_collision_stay_a_warning_and_the_new_words_do_not_replace_theirs(mode, words):
    alone = run(status_packet(mode=mode), entry())
    assert alone.state == WARN and alone.detail.startswith(words)
    together = run(status_packet(0xFE, 5, mode=mode), entry())
    assert together.state == WARN and together.detail.startswith(
        "emergency stop active (byte 1420 = 0xfe, bit 0); " + OTHER_ROBOT.format("CR5", 5) + words)


@pytest.mark.parametrize("key", [None, entry()])
@pytest.mark.parametrize("robot_type, other", [(101, ""), (5, OTHER_ROBOT.format("CR5", 5))])
@pytest.mark.parametrize("mode, words", [(3, "POWEROFF"), (5, "ENABLE (enabled and idle)"), (9, "ERROR (uncleared alarm)"),
                                         (11, "COLLISION")])
def test_no_part_of_the_text_hides_another_part(key, robot_type, other, mode, words):
    result = run(status_packet(0xFE, robot_type, mode=mode), key)
    stop = "emergency stop active (byte 1420 = 0xfe, bit 0); " if key else ""
    raw = "" if key else "; safety byte 0xfe (guide p.158; polarity CONFIRM, I20)"
    assert result.detail == f"{stop}{other}mode {mode} {words}; tool at (250.5, -30, 120) mm; outputs on: [1, 3]{raw}"
    assert result.state == (WARN if key or other or mode in (9, 11) else OK)
    assert result.data["safety_state_hex"] == "0xfe" and result.latency_ms is not None


def test_the_robot_types_are_the_29_rows_of_the_guide():
    assert len(ROBOT_TYPES) == 29
    assert ", ".join(f"{number} {name}" for number, name in ROBOT_TYPES.items()) == GUIDE_TYPES


def test_a_wrong_test_value_stays_a_fail_whatever_the_new_bytes_say():
    result = run(status_packet(0xFE, 5, mode=9, test_value=0x11), entry())
    assert result.state == FAIL and "does not have the V4 layout (test value 0x11)" in result.detail
    assert "active" not in result.detail and "not a Nova 2" not in result.detail


@pytest.mark.parametrize("number", [float("nan"), float("inf"), float("-inf")])
def test_a_number_that_json_has_no_word_for_becomes_null(number):
    data = bytearray(status_packet(pose=(number, -30.0, 120.0, 180.0, 0.0, number)))
    struct.pack_into("<d", data, 64, number)
    struct.pack_into("<d", data, 432, number)
    result = run(bytes(data), entry())
    assert (result.state, result.detail) == (OK, PLAIN.replace("250.5", "unknown"))
    assert result.data["speed_ratio"] is None and result.data["joints_deg"] == [None, -20.0, 30.0, 0.0, 90.0, 0.0]
    assert result.data["pose_mm_deg"] == [None, -30.0, 120.0, 180.0, 0.0, None]


@pytest.mark.parametrize("key, state", [(None, OK), (entry(None, "CONFIRM"), OK), (entry(True, "CONFIRM"), OK),
                                        (entry(), WARN)])
def test_the_key_comes_from_the_config_and_a_missing_key_counts_as_null(key, state):
    raw, link = copy.deepcopy(CONFIG.raw), FakeLink(status_packet(0xFE))
    raw["nova"].pop(KEY, None)
    raw["nova"].update({KEY: key} if key else {})
    feedback = nova_checks(LiveConfig(raw), lambda: None, connect=lambda address, timeout=None: link)[0]
    assert feedback.run().state == state and link.sent == []


@pytest.mark.parametrize("key", [entry(None, "CONFIRM"), entry()])
def test_null_and_true_both_load_and_stay_when_the_settings_screen_saves_another_field(key, tmp_path):
    raw, path = copy.deepcopy(CONFIG.raw), tmp_path / "live_config.json"
    raw["nova"][KEY] = key
    path.write_text(json.dumps(raw), encoding="utf-8")
    store = ConfigStore(lambda: load_live_config(path))
    assert store.save({"section": "nova", "key": "controller", "value": "V4", "status": "VERIFIED", "source": "test 1"})["saved"]
    assert load_live_config(path).entry("nova", KEY) == key
    assert [row["value"] for row in store.describe()["entries"] if row["key"] == KEY] == [key["value"]]


def test_the_shipped_config_has_null_for_the_key():
    shipped = load_live_config().entry("nova", KEY)
    assert (shipped["value"], shipped["status"]) == (None, "CONFIRM"), "key changed after I20? Change this test with it"
    assert "I20" in shipped["source"] and f"nova.{KEY}" in load_live_config().unknowns()
