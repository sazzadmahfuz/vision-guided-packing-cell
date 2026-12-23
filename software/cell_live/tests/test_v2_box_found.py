"""The box's place when the camera gives no box, and a run that starts with the box at the M1 Pro (8 Dec 2026)."""

import time
from types import SimpleNamespace

from cell_live.control.run_context import BoxState
from cell_live.control.v2_pick_steps import m1_close_lid, m1_place_card
from cell_live.tests import test_v2_arms as base
from cell_live.tests.v2_fakes import DASHBOARD, ready_config, robots, thing

FILLED = [thing("candy", 800, 250), thing("candy", 830, 280), thing("card", 358, 293), thing("candy", 276, 567), thing("lid", 416, 570)]
COVERED = [*FILLED[:3], thing("card", 276, 567, edge=True), FILLED[4]]


def test_a_filled_box_is_found_by_what_lies_in_it_and_its_place_is_kept_for_the_lid():
    """Run 20261208_160939: at the M1 Pro the box with two candies was 'candy 0.82', and the camera gave no box."""
    ctx, box = base.context(base.POINTS), BoxState(1)
    ctx.vision.detect = lambda frame: FILLED
    m1_place_card(ctx, box)
    assert ctx.m1.calls[1:3] == [(215, 203, 200), (-10, 266, 200)] and ctx.m1.calls[-3:] == [(215, 203, 130), "release", (215, 203, 200)]
    assert box.placed == [{"type": "card"}] and [round(number) for number in box.box_at["m1pro"][:2]] == [215, 203]
    ctx.m1.calls.clear()
    ctx.vision.detect = lambda frame: COVERED  # nothing whole at the box any more: the place found for the card is used
    m1_close_lid(ctx, box)
    assert ctx.m1.calls[-4:] == [(215, 203, 125), "release", (215, 203, 200), (215, 100, 200)] and box.lid == "closed by the M1 Pro"


def test_a_box_that_stands_at_the_m1_pro_at_the_start_begins_there(tmp_path, monkeypatch):
    m1, m1_net, nova, nova_net = robots()
    nova_net.pose, nova_net.inputs = [-400.0, 0.0, 300.0, 180.0, 0.0, 90.0], base.AT_M1

    def m1_reports():  # the stand-in M1 Pro is where its last straight move sent it
        sent = [command for command in m1_net.commands(30003) if command.startswith("MovL")]
        pose = [float(number) for number in sent[-1][5:-1].split(",")] if sent else base.M1_RIGHT["pose_xyzr"]
        return SimpleNamespace(fields={**base.M1_RIGHT, "pose_xyzr": pose})

    m1.last_packet, m1.read_feedback = SimpleNamespace(fields=dict(base.M1_RIGHT)), m1_reports
    nova_net.on_command = lambda command: setattr(nova_net, "inputs", 0) if command == "DOInstant(3,1)" else None
    camera = base.Camera(lambda frame: base.SEEN)
    camera.latest = ("frame", base.SEEN, 0.0)
    for module in (base.v2_arms, base.v2_hover, base.v2_arm_runs):
        monkeypatch.setattr(module, "robot_points", lambda session, config, frame, objects, robot="m1pro": (base.POINTS[robot], ""))
    monkeypatch.setattr(base.v2_hover, "calibrations", lambda config: ({}, {"m1pro": base.OK_CAL, "nova2": base.OK_CAL}))
    config = ready_config(**base.TAUGHT, v2__candy_by="arm", v2__card_by="arm", v2__lid_by="arm")
    poller = base.Poller(nova)
    poller.checks["nova_feedback"].last = (0.0, {"robot_mode": 5, "pose_mm_deg": list(nova_net.pose), "digital_inputs": base.AT_M1})
    service = base.V2RunService(config, m1, poller, out_dir=tmp_path, vision_service=base.VisionService(camera))
    body = {"hand_on_estop": True, "boxes": 1}
    assert service.gate(body)["ok"]
    reply = service.start({"token": service.arm(body)["token"], "boxes": 1})
    assert reply["started"] and any("a box stands at the M1 Pro" in note for note in reply["notes"]), reply
    deadline_s = time.monotonic() + 10.0
    while not service.status()["finished"] and time.monotonic() < deadline_s:
        time.sleep(0.01)
    status = service.status()
    assert status["box_results"] == [{"box": 1, "result": "done", "placed": ["card"], "lid": "closed by the M1 Pro"}], status
    assert not any(command.startswith("MovL(pose={") for command in nova_net.commands(DASHBOARD))  # the Nova 2 stays where it stands


def test_the_box_leads_and_the_lid_rides_behind_whatever_the_camera_calls_them():
    """Run 20261208_164444: the filled box was 'candy 0.87', the lid behind it 'box 0.89', and the card went onto the lid."""
    places = {"m1pro": [None, None, [-10.0, 266.0, 98.0], [225.0, 95.0, 105.0], [222.0, 228.0, 110.0]]}
    ctx, box = base.context({**base.POINTS, **places}), BoxState(1)
    ctx.vision.detect = lambda frame: [*base.SEEN[:3], thing("candy", 113, 567), thing("box", 270, 567)]
    m1_place_card(ctx, box)
    assert (225, 95, 130) in ctx.m1.calls and not any(isinstance(call, tuple) and call[:2] == (222, 228) for call in ctx.m1.calls)
    ctx.m1.calls.clear()
    m1_close_lid(ctx, box)
    assert ctx.m1.calls[1:5] == [(225, 95, 200), (222, 228, 200), (222, 228, 115), "grip"] and ctx.m1.calls[-4] == (225, 95, 125)
    assert box.lid == "closed by the M1 Pro"
