"""The V2 run from the Run screen's side (control/v2_service.py): gate, Arm, Start, the operator's actions,
the run log. Both robots are stand-ins for their dashboard and feedback ports; the camera is a stand-in. No hardware."""

import time

import pytest

from cell_live import app as app_module
from cell_live.cellview.api import cell_replay
from cell_live.control.service import RunService
from cell_live.control.v2_service import V2RunService
from cell_live.logs_api import LogNotFound
from cell_live.tests.cellview_fakes import cell_config
from cell_live.tests.v2_fakes import AT_M1, AT_NOVA, DASHBOARD, Camera, Poller, VisionService, ready_config, robots, thing

SET = [thing("candy", 750), thing("candy", 850), thing("card", 400, 260)]  # the card at the end of its area
BODY = {"hand_on_estop": True, "boxes": 1}


def wait_for(predicate, timeout_s=3.0):
    deadline_s = time.monotonic() + timeout_s
    while not predicate() and time.monotonic() < deadline_s:
        time.sleep(0.005)
    assert predicate()


def make(tmp_path, config=None, seen=lambda frame: SET):
    m1, m1_net, nova, nova_net = robots()
    service = V2RunService(config or ready_config(), m1, Poller(nova), out_dir=tmp_path, vision_service=VisionService(Camera(seen)))
    return service, m1_net, nova_net


def started(service):
    armed = service.arm(BODY)
    assert armed["armed"], armed
    reply = service.start({"token": armed["token"], "boxes": 1})
    assert reply["started"], reply
    return reply


def resume_at(service, step):
    wait_for(lambda: service.status()["state"] == "PAUSED" and service.status()["step"] == step)
    assert service.resume()["ok"]


def test_the_gate_passes_only_with_the_operators_tick_and_never_gives_a_token(tmp_path):
    service, m1_net, nova_net = make(tmp_path)
    gate = service.gate(BODY)
    assert gate["ok"] and gate["active"] is False and len(gate["items"]) == 12 and "token" not in gate
    assert "no arm moves in this run" in gate["notes"][0]
    refused = service.gate({"hand_on_estop": False, "boxes": 1})
    assert not refused["ok"] and refused["problems"] == ["tick 'hand on the emergency stop' (the physical button is the real stop)"]
    assert m1_net.sent == [] and nova_net.sent == []  # looking at the gate sends nothing


def test_arm_is_refused_while_a_value_is_missing_and_nothing_is_sent(tmp_path):
    service, m1_net, nova_net = make(tmp_path, ready_config(v2__long_run_on_value=None))
    reply = service.arm(BODY)
    assert reply["armed"] is False and any("v2.long_run_on_value is not set" in problem for problem in reply["problems"])
    assert service.start({"token": "made-up", "boxes": 1}) == {"started": False, "problems": ["no valid arm token: press Arm first"]}
    assert m1_net.sent == [] and nova_net.sent == [] and not service.active


def test_a_token_starts_one_run_with_the_armed_box_count(tmp_path):
    service, _m1_net, _nova_net = make(tmp_path)
    token = service.arm({"hand_on_estop": True, "boxes": 2})["token"]
    reply = service.start({"token": token, "boxes": 3})
    assert reply == {"started": False, "problems": ["the box count (3) differs from the armed one (2): press Arm again"]}
    assert service.start({"token": token, "boxes": 2})["started"] is False  # used up
    started(service)
    assert service.arm(BODY)["problems"] == ["a run is active: abort it first"]
    assert service.start({"token": "x", "boxes": 1})["problems"] == ["a run is already active"]
    assert service.gate(BODY)["problems"] == ["a run is active"]
    service.stop()


def test_one_box_from_start_to_the_run_log(tmp_path):
    service, m1_net, nova_net = make(tmp_path)

    def box_moves(command):  # the box rides the long conveyor: to the Nova 2, then to the M1 Pro, then away
        if command == "DOInstant(3,1)":
            nova_net.inputs = {0: AT_NOVA, AT_NOVA: AT_M1, AT_M1: 0}[nova_net.inputs]

    nova_net.on_command = box_moves
    reply = started(service)
    for step in ("NOVA_PLACE_CANDY", "M1_PLACE_CARD", "M1_CLOSE_LID"):
        resume_at(service, step)
    wait_for(lambda: service.status()["finished"])
    status = service.status()
    assert status["state"] == "IDLE" and status["box_results"] == [{"box": 1, "result": "done", "placed": [], "lid": "by hand"}]
    long_on = ["DOInstant(4,0)", "AOInstant(1,2.00)", "DOInstant(3,1)"]
    sent = nova_net.commands(DASHBOARD)
    assert sent[0] == "DOInstant(3,0)"  # before the first step every conveyor is set to its stop level
    assert [index for index in range(len(sent)) if sent[index:index + 3] == long_on].__len__() == 3  # to each robot, and out
    assert sent[-1] == "DOInstant(3,0)" and set(sent) == {"DOInstant(3,0)", *long_on}
    assert set(m1_net.commands(DASHBOARD)) == {"DOExecute(3,1)", "DOExecute(4,1)"}  # the items lay ready: no small belt ran
    text = open(reply["run_log"], encoding="utf-8").read()
    first = text.splitlines()[0]
    assert first.startswith("# HARDWARE RUN; V2 cell, conveyors only: no arm moves, candies, card and lid by hand; boxes requested 1; ")
    assert "teacher approval: M1 Pro: Test Teacher, 2026-12-03; Nova 2: Test Teacher, 2026-12-03" in first
    for words in ("enter BOX_TO_NOVA", "the box is at the Nova 2", "PAUSED (by hand: put the 2 candies", "operator: retry",
                  "enter BOX_OUT", "the box has left the M1 Pro stop", "box 1: done", "run finished"):
        assert words in text, words
    assert "DOInstant(3,1)" in text and "0,{},DOInstant(3,1);" in text  # each command with the robot's reply


def test_a_small_belt_feeds_until_the_camera_sees_its_items(tmp_path):
    seen = {"candies": False}
    service, m1_net, nova_net = make(tmp_path, seen=lambda frame: SET if seen["candies"] else [thing("card", 400, 260)])
    nova_net.inputs = AT_NOVA
    m1_net.on_command = lambda command: seen.update(candies=True) if command == "DOExecute(3,0)" else None  # Belt A runs: they come
    started(service)
    wait_for(lambda: service.status()["state"] == "PAUSED" and service.status()["step"] == "NOVA_PLACE_CANDY")
    sent = m1_net.commands(DASHBOARD)
    assert sent[:2] == ["DOExecute(3,1)", "DOExecute(4,1)"] and sent[2:5] == ["DOExecute(5,1)", "DOExecute(3,0)", "DOExecute(3,1)"]
    assert service.detecting is False and service.status()["pause_reason"].startswith("by hand: put the 2 candies")
    assert service.abort()["ok"]
    wait_for(lambda: service.status()["finished"])


def test_a_robot_that_does_not_answer_refuses_the_start(tmp_path):
    service, m1_net, nova_net = make(tmp_path)
    token = service.arm(BODY)["token"]
    nova_net.unreachable = True
    reply = service.start({"token": token, "boxes": 1})
    assert reply["started"] is False and "the Nova 2's feedback port was not reached" in reply["problems"][0]
    assert not service.active and m1_net.sent == []
    logs = list(tmp_path.glob("*.csv"))
    assert len(logs) == 1 and "start refused" in logs[0].read_text(encoding="utf-8")


def test_the_software_stop_stops_all_three_conveyors(tmp_path):
    service, m1_net, nova_net = make(tmp_path)
    reply = service.estop()  # no run active
    assert nova_net.commands(DASHBOARD) == ["DOInstant(3,0)"] and m1_net.commands(DASHBOARD)[:2] == ["DOExecute(3,1)", "DOExecute(4,1)"]
    assert reply["ok"] and "all three conveyors were set to their stop level" in reply["message"]
    started(service)
    wait_for(lambda: "DOInstant(3,1)" in nova_net.commands(DASHBOARD))
    during = service.estop()
    assert during["outputs"] == ["Long conveyor stopped", "Belt A (candy) stopped", "Belt B (cards) stopped"]
    wait_for(lambda: service.status()["state"] == "FAULT")
    assert nova_net.commands(DASHBOARD)[-1] == "DOInstant(3,0)" and service.abort()["ok"]
    wait_for(lambda: service.status()["finished"])


@pytest.mark.parametrize("changes, why", [
    ({"v2__long_run_on_value": None}, "v2.long_run_on_value is not set: its stop level is not known"),
    ({"nova__teacher_approval": None}, "nova.teacher_approval"),
])
def test_the_software_stop_says_when_it_cannot_stop_the_long_conveyor(tmp_path, changes, why):
    service, m1_net, nova_net = make(tmp_path, ready_config(**changes))
    reply = service.estop()
    assert nova_net.sent == [] and m1_net.commands(DASHBOARD)[:2] == ["DOExecute(3,1)", "DOExecute(4,1)"]
    assert reply["ok"] is False and why in reply["message"]
    assert "the long conveyor is NOT stopped by this: use the physical emergency stop" in reply["message"]


def test_pause_and_the_belt_stop_key(tmp_path):
    service, _m1_net, nova_net = make(tmp_path, ready_config(v2__box_travel_timeout_s=30.0))
    assert service.belt_stop() == {"ok": False, "message": "no run is active: use Stop on the conveyor's own switch, or the SOFTWARE STOP"}
    started(service)
    wait_for(lambda: "DOInstant(3,1)" in nova_net.commands(DASHBOARD))
    assert service.belt_stop()["ok"]
    wait_for(lambda: service.status()["state"] == "PAUSED")
    assert service.status()["pause_reason"] == "paused by the operator" and nova_net.commands(DASHBOARD)[-1] == "DOInstant(3,0)"
    assert service.clear_alarm()["message"].startswith("no arm moves in this run")
    service.stop()
    assert not service.active


def test_each_cell_gets_its_own_run_service(monkeypatch):
    built = []
    monkeypatch.setattr(app_module, "load_live_config", lambda path=None: built[-1])
    for config, wanted in ((ready_config(), V2RunService), (cell_config(cell__layout="v1"), RunService)):
        built.append(config)
        assert type(app_module.LiveApp().run) is wanted


def test_a_v2_log_is_not_played_with_the_v1_cell(tmp_path):
    from types import SimpleNamespace

    log = tmp_path / "20261203_150000.csv"
    log.write_text("# HARDWARE RUN; V2 cell, conveyors only: no arm moves, candies, card and lid by hand; boxes requested 1; x\n"
                   "time_s,box,state,event,command,reply,detections,fault\n", encoding="utf-8")
    with pytest.raises(LogNotFound, match="was recorded on the V2 cell: the Cell view cannot play a V2 run again yet"):
        cell_replay(SimpleNamespace(logs_dir=tmp_path, config=ready_config()), log.name)


def test_the_other_screens_get_their_answers_during_and_after_a_v2_run(tmp_path):
    """Run status with the box times, the Cell view's scene, the list of logs and one log: none of them is thrown
    by the V2 run's steps and rows."""
    from cell_live import api_routes
    from cell_live.checks import build_checks
    from cell_live.poller import Poller as RealPoller
    from cell_live.tests.web_fakes import context

    service, _m1_net, nova_net = make(tmp_path)
    nova_net.on_command = lambda command: setattr(nova_net, "inputs", AT_NOVA) if command == "DOInstant(3,1)" else None
    ctx = context(run=service, poller=RealPoller(build_checks(service.config)), logs_dir=tmp_path, config=service.config, vision=None)
    reply = started(service)
    wait_for(lambda: service.status()["state"] == "PAUSED")
    code, status = api_routes.handle_get(ctx, "/api/run")
    assert code == 200 and status["step"] == "NOVA_PLACE_CANDY" and status["box"] == 1 and "progress" in status
    code, cell = api_routes.handle_get(ctx, "/api/cell")
    assert code == 200 and cell["scene"]["run"]["state"] == "PAUSED" and cell["layout"]["name"] == "v2_draft"
    assert service.abort()["ok"]
    wait_for(lambda: service.status()["finished"])
    name = reply["run_log"].replace("\\", "/").rsplit("/", 1)[-1]
    code, logs = api_routes.handle_get(ctx, "/api/logs")
    assert code == 200 and name in str(logs)
    code, one = api_routes.handle_get(ctx, f"/api/logs/{name}")
    assert code == 200 and "V2 cell, conveyors only" in str(one)
    code, replay = api_routes.handle_get(ctx, f"/api/cell/replay/{name}")
    assert code == 404 and "recorded on the V2 cell" in str(replay)
