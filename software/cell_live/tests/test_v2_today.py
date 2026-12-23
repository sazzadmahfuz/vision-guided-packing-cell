"""One whole box through the run service with the settings of 10 Dec 2026 switched on together: the pick check, the
candy laid along the box, the tool correction, two belt cycles. The stand-in robots answer like the real ones; the
stand-in camera no longer shows a thing once an arm has carried it away."""

import time
from types import SimpleNamespace

from cell_live.tests import test_v2_arms as base
from cell_live.tests.v2_fakes import DASHBOARD, ready_config, robots

TODAY = {"v2__candy_by": "arm", "v2__card_by": "arm", "v2__lid_by": "arm", "v2__pick_check": "on", "v2__feed_cycles": 2,
         "v2__candy_long_side": "along", "v2__candy_gap_y_mm": 0, "v2__nova_tool_dy_mm": -10,  # over the taught values of the other tests
         "v2__nova_park_joints": "0, 0, 0, 0, 0, 0"}  # the stand-in Nova 2 reports all joints at 0: its wrist is not wound


def cell(tmp_path, monkeypatch, things_leave=True):
    m1, m1_net, nova, nova_net = robots()
    nova_net.pose, nova_net.inputs = [-400.0, 0.0, 300.0, 180.0, 0.0, 90.0], base.AT_NOVA

    def m1_reports():  # the stand-in M1 Pro is where its last straight move sent it
        sent = [command for command in m1_net.commands(30003) if command.startswith("MovL")]
        pose = [float(number) for number in sent[-1][5:-1].split(",")] if sent else base.M1_RIGHT["pose_xyzr"]
        return SimpleNamespace(fields={**base.M1_RIGHT, "pose_xyzr": pose})

    def seen(frame):  # candies leave in the order they are taken (the first listed lies nearest the belt's end), then card and lid
        candies, m1_grips = nova_net.commands(DASHBOARD).count("ToolDOInstant(1,1)"), m1_net.commands(DASHBOARD).count("DOExecute(1,1)")
        gone = {*range(candies), *([2] if m1_grips >= 1 else []), *([4] if m1_grips >= 2 else [])} if things_leave else set()
        return [{**row, "gone": True, "v": 20.0} if index in gone else dict(row) for index, row in enumerate(base.SEEN)]

    m1.last_packet, m1.read_feedback = SimpleNamespace(fields=dict(base.M1_RIGHT)), m1_reports
    nova_net.on_command = lambda command: setattr(nova_net, "inputs", {base.AT_NOVA: base.AT_M1, base.AT_M1: 0}.get(nova_net.inputs, 0)) if command == "DOInstant(3,1)" else None
    camera = base.Camera(seen)
    camera.latest = ("frame", seen(None), 0.0)
    for module in (base.v2_arms, base.v2_hover, base.v2_arm_runs):
        monkeypatch.setattr(module, "robot_points", lambda session, config, frame, objects, robot="m1pro": (
            [None if one.get("gone") else point for one, point in zip(objects, base.POINTS[robot])], ""))
    monkeypatch.setattr(base.v2_hover, "calibrations", lambda config: ({}, {"m1pro": base.OK_CAL, "nova2": base.OK_CAL}))
    poller = base.Poller(nova)
    poller.checks["nova_feedback"].last = (0.0, {"robot_mode": 5, "pose_mm_deg": list(nova_net.pose), "digital_inputs": base.AT_NOVA})
    service = base.V2RunService(ready_config(**{**base.TAUGHT, **TODAY}), m1, poller, out_dir=tmp_path, vision_service=base.VisionService(camera))
    return service, m1_net, nova_net


def until(predicate, timeout_s=15.0):
    deadline_s = time.monotonic() + timeout_s
    while not predicate() and time.monotonic() < deadline_s:
        time.sleep(0.01)
    assert predicate()


def test_one_box_goes_through_with_all_of_todays_settings_on(tmp_path, monkeypatch):
    service, m1_net, nova_net = cell(tmp_path, monkeypatch)
    body = {"hand_on_estop": True, "boxes": 1}
    gate = service.gate(body)
    assert gate["ok"], gate["problems"]
    assert gate["speeds"]["nova"]["value"] == 10 and gate["speeds"]["m1"]["value"] == 10
    assert service.start({"token": service.arm(body)["token"], "boxes": 1})["started"]
    until(lambda: service.status()["finished"])
    status = service.status()
    assert status["fault"] == "" and status["pause_reason"] == "", status
    assert status["box_results"] == [{"box": 1, "result": "done", "placed": ["candy", "candy", "card"], "lid": "closed by the M1 Pro"}]
    assert nova_net.commands(DASHBOARD).count("ToolDOInstant(1,1)") == 2 and m1_net.commands(DASHBOARD).count("DOExecute(1,1)") == 2
    assert nova_net.commands(DASHBOARD)[-1] == "DisableRobot()" and m1_net.commands(DASHBOARD)[-1] == "DisableRobot()"


def test_a_candy_that_is_not_lifted_pauses_the_run_and_abort_ends_it_with_both_arms_parked(tmp_path, monkeypatch):
    service, m1_net, nova_net = cell(tmp_path, monkeypatch, things_leave=False)
    body = {"hand_on_estop": True, "boxes": 1}
    assert service.start({"token": service.arm(body)["token"], "boxes": 1})["started"]
    until(lambda: service.status()["state"] == "PAUSED")
    status = service.status()
    assert "the Nova 2 did not lift the candy" in status["pause_reason"], status["pause_reason"]
    moves = [command for command in nova_net.commands(DASHBOARD) if command.startswith("MovL(pose={")]
    assert moves[-1].startswith("MovL(pose={-400.000,0.000,300.000")  # it waits at its park place
    service.abort()
    until(lambda: service.status()["finished"])
    assert service.status()["box_results"][0]["placed"] == [] and nova_net.commands(DASHBOARD)[-1] == "DisableRobot()"
