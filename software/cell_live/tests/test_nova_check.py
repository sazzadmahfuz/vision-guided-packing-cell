"""The Nova 2 checks (checks/nova.py): one feedback packet read, nothing sent; readiness never OK. Fake sockets, no hardware."""

import copy
import shutil
import struct

from cell_live.checks import nova_checks
from cell_live.checks.nova import (
    PACKET_BYTES, READINESS_ITEMS, TEST_VALUE, NovaFeedbackCheck, NovaReadinessCheck, decode, nova_link, on_bits,
)
from cell_live.config_store import ConfigStore
from cell_live.live_config import DEFAULT_LIVE_CONFIG_PATH, load_live_config
from cell_live.status import FAIL, NOT_OBSERVABLE, OK, WARN
from cell_live.tests.baseline import CONFIG

NOT_SET_TEXT = "reads the settings only (the Nova 2 moves only through a run's safety gate, which checks its own values); {} of 4 items not set"


def packet(mode=5, outputs=0b101, pose=(250.5, -30.0, 120.0, 180.0, 0.0, 90.0), test_value=TEST_VALUE):
    """A feedback packet in the layout of the Dobot V4 guide (pages 155-158)."""
    data = bytearray(PACKET_BYTES)
    struct.pack_into("<3Q", data, 8, 0, outputs, mode)
    struct.pack_into("<Q", data, 48, test_value)
    struct.pack_into("<6d", data, 432, 10.0, -20.0, 30.0, 0.0, 90.0, 0.0)
    struct.pack_into("<6d", data, 624, *pose)
    return bytes(data)


class FakeLink:
    def __init__(self, data, chunk=600):
        self.data, self.chunk, self.sent = data, chunk, []

    def settimeout(self, timeout_s):
        pass

    def recv(self, size):
        part, self.data = self.data[:min(size, self.chunk)], self.data[min(size, self.chunk):]
        return part

    def sendall(self, data):  # the check must never send
        self.sent.append(data)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


def check(link=None, ip="192.168.5.1", error=None, subnet=None, addresses=lambda: None):
    def connect(address, timeout=None):
        if error is not None:
            raise error
        assert address == (ip, 30004)  # the feedback port only, never the dashboard
        return link

    return NovaFeedbackCheck(nova_link(ip, 30004, 2.0, connect=connect), 5.0, subnet, addresses)


class NoConnect:
    """A connect that fails the test: these checks must decide without the network."""

    def __init__(self):
        self.tried = []

    def __call__(self, address, timeout=None):
        self.tried.append(address)
        raise AssertionError(f"a connection to {address} was tried")


def test_a_packet_is_decoded_at_the_offsets_of_the_v4_guide():
    fields = decode(packet())
    assert fields["valid"] and fields["robot_mode"] == 5 and fields["digital_outputs"] == 0b101
    assert fields["pose_mm_deg"] == [250.5, -30.0, 120.0, 180.0, 0.0, 90.0] and fields["joints_deg"][:3] == [10.0, -20.0, 30.0]
    assert on_bits(0b101) == [1, 3]


def test_an_enabled_robot_is_ok_and_nothing_is_sent():
    link = FakeLink(packet())
    result = check(link).run()
    assert result.state == OK and link.sent == []
    assert result.detail == ("mode 5 ENABLE (enabled and idle); tool at (250.5, -30, 120) mm; outputs on: [1, 3]; "
                             "safety byte 0x00 (guide p.158; polarity CONFIRM, I20)")
    assert result.data["robot_mode_name"].startswith("ENABLE") and result.latency_ms is not None


def test_an_alarm_or_a_collision_is_a_warning():
    assert check(FakeLink(packet(mode=9))).run().state == WARN
    assert check(FakeLink(packet(mode=11))).run().state == WARN
    assert check(FakeLink(packet(mode=4))).run().state == OK  # disabled is a normal state between runs


def test_without_an_address_the_robot_is_not_observable():
    result = NovaFeedbackCheck(nova_link(None, 30004, 2.0), 5.0).run()
    assert result.state == NOT_OBSERVABLE and "nova.ip" in result.detail


def test_an_unreachable_robot_and_a_packet_of_another_layout_fail_with_the_reason():
    unreachable = check(error=TimeoutError("timed out")).run()
    assert unreachable.state == FAIL and "Nova 2 at 192.168.5.1:30004 gave no state packet" in unreachable.detail
    assert "the Nova 2's network cable" in unreachable.detail and "192.168.1.x" not in unreachable.detail  # not the M1 Pro hint
    other_layout = check(FakeLink(packet(test_value=0x1122334455667788))).run()
    assert other_layout.state == FAIL and "does not have the V4 layout" in other_layout.detail
    closed = check(FakeLink(packet()[:500])).run()
    assert closed.state == FAIL and "closed the connection" in closed.detail


def test_a_pc_with_no_address_on_the_nova_network_is_not_observable_without_connecting():
    connect = NoConnect()
    result = NovaFeedbackCheck(nova_link("192.168.5.1", 30004, 2.0, connect=connect), 5.0, "192.168.5.0/24",
                               lambda: ["10.0.0.7", "172.20.1.4"]).run()
    assert connect.tried == [] and result.state == NOT_OBSERVABLE and result.latency_ms is None
    assert result.detail.startswith("this laptop has no 192.168.5.x address (found: 10.0.0.7, 172.20.1.4)")
    assert result.data["laptop_ipv4"] == ["10.0.0.7", "172.20.1.4"] and result.data["laptop_subnet"] == "192.168.5.0/24"
    empty = NovaFeedbackCheck(nova_link("192.168.5.1", 30004, 2.0, connect=connect), 5.0, "192.168.5.0/24", lambda: []).run()
    assert connect.tried == [] and "(found: none)" in empty.detail


def test_the_port_is_read_when_an_address_fits_or_the_addresses_cannot_be_read():
    on_network = FakeLink(packet())
    assert check(on_network, subnet="192.168.5.0/24", addresses=lambda: ["10.0.0.7", "192.168.5.20"]).run().state == OK
    assert on_network.sent == []
    assert check(FakeLink(packet()), subnet="192.168.5.0/24", addresses=lambda: None).run().state == OK  # lookup failed


def test_a_nova_ip_outside_the_subnet_or_a_bad_subnet_skips_the_address_test():
    asked = []
    moved = check(FakeLink(packet()), ip="10.1.1.9", subnet="192.168.5.0/24", addresses=lambda: asked.append(1) or ["10.0.0.7"])
    assert moved.run().state == OK and asked == []  # nova.ip changed on the Settings screen: the subnet says nothing about it
    assert NovaFeedbackCheck(None, 5.0, "192.168.5.0/33").laptop_subnet is None
    assert NovaFeedbackCheck(None, 5.0, None).laptop_subnet is None


def test_the_live_config_has_the_nova_section_and_both_checks_are_built_from_it():
    connect = NoConnect()
    feedback, readiness = nova_checks(CONFIG, local_addresses=lambda: ["10.0.0.7"], connect=connect)
    assert (feedback.id, readiness.id) == ("nova_feedback", "nova_readiness")
    assert (feedback.link.ip, feedback.link.feedback_port) == ("192.168.5.1", 30004)
    assert str(feedback.laptop_subnet) == "192.168.5.0/24" and readiness.interval_s == 300.0
    assert feedback.run().state == NOT_OBSERVABLE and connect.tried == []  # this PC is not on 192.168.5.x: nothing is tried
    unknowns = set(CONFIG.unknowns())
    assert "nova.ip" not in unknowns and CONFIG.status("nova", "ip") == "FROM PHOTO"
    assert {"nova.controller", *(f"nova.{key}" for key in READINESS_ITEMS)} <= unknowns
    assert CONFIG.status("nova", "laptop_subnet") == "ASSUMED"
    for key in READINESS_ITEMS:
        assert CONFIG.value("nova", key) is None and "before ANY Nova 2 motion code" in CONFIG.entry("nova", key)["source"]


def test_readiness_is_a_warning_that_lists_the_items_not_set():
    result = NovaReadinessCheck(CONFIG.raw["nova"], 300.0).run()
    assert result.state == WARN and result.latency_ms is None
    assert result.detail == NOT_SET_TEXT.format(4) + (": nova.speed_cap_percent, nova.workspace_limits_mm, nova.gripper_do, "
                                                      "nova.teacher_approval")
    assert result.data["motion_code"] is True and len(result.data["not_set"]) == 4  # control/v2_nova.py, behind a run's gate


def test_readiness_is_never_ok_even_with_all_four_items_set():
    nova = copy.deepcopy(CONFIG.raw["nova"])
    for key, value in (("speed_cap_percent", 20), ("workspace_limits_mm", [[100, 400], [-200, 200], [0, 150]]),
                       ("gripper_do", 1), ("teacher_approval", "Test Teacher, 2026-01-01")):
        nova[key] = {"value": value, "unit": "test", "source": "test only", "status": "VERIFIED"}
    result = NovaReadinessCheck(nova, 300.0).run()
    assert result.state == WARN and result.detail == NOT_SET_TEXT.format(0) and result.data["not_set"] == []


def test_an_assumed_item_a_bad_approval_and_a_missing_item_count_as_not_set():
    nova = copy.deepcopy(CONFIG.raw["nova"])
    nova["speed_cap_percent"] = {"value": 20, "unit": "%", "source": "test only", "status": "ASSUMED"}
    nova["teacher_approval"] = {"value": "yes", "unit": "test", "source": "test only", "status": "VERIFIED"}
    del nova["gripper_do"]
    detail = NovaReadinessCheck(nova, 300.0).run().detail
    assert detail.startswith(NOT_SET_TEXT.format(4)) and "nova.speed_cap_percent (still ASSUMED)" in detail
    assert "nova.gripper_do (missing from live_config.json)" in detail
    assert "nova.teacher_approval (needs the teacher's name and the date)" in detail


def test_nova_ip_and_the_controller_version_are_set_on_the_settings_screen(tmp_path):
    path = tmp_path / "live_config.json"
    shutil.copy2(DEFAULT_LIVE_CONFIG_PATH, path)
    store = ConfigStore(lambda: load_live_config(path))
    saved = store.save({"section": "nova", "key": "controller", "value": "V4", "status": "VERIFIED", "source": "test only"})
    assert saved["saved"] is True and load_live_config(path).value("nova", "controller") == "V4"
    refused = store.save({"section": "nova", "key": "controller", "value": "V9", "status": "VERIFIED", "source": "test 2"})
    assert refused["saved"] is False and "must be one of" in refused["problems"][0]
    assert store.save({"section": "nova", "key": "ip", "value": "192.168.5.7", "status": "VERIFIED", "source": "test 3"})["saved"]
    assert load_live_config(path).value("nova", "ip") == "192.168.5.7"
    assert store.save({"section": "nova", "key": "gripper_do", "value": 1, "status": "VERIFIED", "source": "x"})["saved"] is False
