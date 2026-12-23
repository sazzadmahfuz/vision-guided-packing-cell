"""Live check acceptance: hardware absent -> FAIL or NOT_OBSERVABLE; one socket owner."""

import ast
from pathlib import Path

from cell_live.checks import build_checks
from cell_live.tests.baseline import v1_cell_config
from cell_live.checks.nova import nova_link
from cell_live.dobot_link import DobotLink
from cell_live.poller import Poller
from cell_live.status import FAIL, NOT_OBSERVABLE, WARN
from cell_live.tests.fakes import DOBOT_API, FakeCapture, FakeRobot, fake_cv2

PACKAGE_DIR = Path(__file__).resolve().parents[1]
HARDWARE_COMPONENTS = ("dobot_dashboard", "dobot_feedback", "object_belt_do3", "object_belt_dir", "object_belt_power",
                       "camera", "robodk", "box_belt_nano", "nova_feedback")
SOCKET_CALLS = {"create_connection", "socket", "connect", "_connect", "connect_ex", "socketpair"}
SOCKET_OWNERS = {"dobot_link.py", "robodk.py"}  # robodk.py: RoboDK on this PC, never the robot


def _no_robodk(address, timeout=None):
    raise ConnectionRefusedError(10061, "refused")


def test_with_the_hardware_absent_every_hardware_component_is_fail_or_not_observable():
    config = v1_cell_config()
    robot = FakeRobot(failure="timeout")  # robot powered off or cable out
    link = DobotLink(config.value("dobot", "ip"), 29999, 30004, 0.5, load_api=lambda: DOBOT_API, connect=robot.connect)
    checks = build_checks(config, link)
    by_id = {check.id: check for check in checks}
    by_id["robodk"].connect = _no_robodk  # RoboDK closed
    by_id["camera"].cv2_loader = lambda: fake_cv2(FakeCapture(opens=False))  # unplugged
    nova = FakeRobot(failure="timeout")  # this PC on the Nova 2's network, the Nova 2 powered off: no test reaches it
    by_id["nova_feedback"].link = nova_link(config.value("nova", "ip"), config.value("nova", "feedback_port"), 0.5,
                                            connect=nova.connect)
    by_id["nova_feedback"].local_addresses = lambda: ["192.168.5.20"]
    poller = Poller(checks)
    for component_id in poller.checks:  # the same order as python -m cell_live --once
        poller.check_now(component_id)
    statuses = {status["id"]: status for status in poller.snapshot()}
    for component_id in HARDWARE_COMPONENTS:
        status = statuses[component_id]
        assert status["state"] in (FAIL, NOT_OBSERVABLE), f"{component_id}: {status['state']} {status['detail']}"
        assert status["detail"] and status["last_ok_at"] is None and status["latency_ms"] is None
    assert statuses["dobot_dashboard"]["data"]["reason"] == "unreachable"
    assert all(address[1] in (29999, 30004) for address in robot.connects)  # never the move port 30003
    assert nova.connects == [(config.value("nova", "ip"), 30004)] and nova.sent == []  # the Nova 2's feedback port only
    readiness = statuses["nova_readiness"]  # reads only the config: a reminder that is never OK, so not in the list above
    assert readiness["state"] == WARN and readiness["last_ok_at"] is None and "4 of 4 items not set" in readiness["detail"]


def test_only_dobot_link_opens_robot_sockets():
    owners_seen = set()
    for path in PACKAGE_DIR.rglob("*.py"):
        if "tests" in path.parts:
            continue
        calls = {
            node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(node, ast.Call)
        }
        opened = calls & SOCKET_CALLS
        assert not opened or path.name in SOCKET_OWNERS, f"{path.name} opens sockets: {opened}"
        if opened:
            owners_seen.add(path.name)
    assert owners_seen == SOCKET_OWNERS  # the scan really finds the socket calls it guards


def test_the_robodk_check_points_at_robodk_not_at_the_robot():
    config = v1_cell_config()
    robodk = next(check for check in build_checks(config) if check.id == "robodk")
    assert (robodk.host, robodk.port) == (config.value("robodk", "host"), config.value("robodk", "port"))
    assert robodk.host != config.value("dobot", "ip")
