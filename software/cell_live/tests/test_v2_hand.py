"""Home and the jog pad from the Run screen to the robot's ports (control/v2_hand.py, v2_hand_arms.py,
v2_hand_gate.py, hand_presses.py). Both robots are stand-ins. No hardware. FIXED TEST DATA: no number here is a
measurement of the cell.

What must hold: nothing is sent before the operator's switch, the gate and the arm token; Home ends at the park
place and never goes down; a jog moves one checked step per press, inside the limits of a run, and a refused press
moves nothing; no gripper output is switched on, no conveyor moves, no joint move but the Nova 2's one to its park
place; and an interruption leaves the arm where it stands."""

import threading
import time

import pytest

from cell_live import api_routes
from cell_live.control import hand_presses, v2_hand
from cell_live.control.robot_client import ControlRefused
from cell_live.tests.mark_drive_fakes import PARK, cell, wait_for_end
from cell_live.tests.v2_fakes import DASHBOARD

MOVE_PORT = 30003
HEIGHTS = {"v2__m1_card_pick_z_mm": 60.0, "v2__nova_candy_pick_z_mm": 150.0, "v2__nova_candy_place_z_mm": 200.0}  # the lowest taught height of each arm


def post(backend, action, **body):
    code, reply = api_routes.handle_post(backend, f"/api/run/{action}", body)
    assert code == 200
    return reply


def other(tmp_path, name):
    """A folder for a second stand-in cell of one test."""
    (tmp_path / name).mkdir()
    return tmp_path / name


def wait_for_state(backend, state, limit_s=5.0):
    deadline_s = time.monotonic() + limit_s
    while backend.run.status()["state"] != state and time.monotonic() < deadline_s:
        time.sleep(0.01)
    assert backend.run.status()["state"] == state


def begin(backend, robot, what, hand_on_estop=True):
    return post(backend, "hand-start", robot=robot, what=what, hand_on_estop=hand_on_estop)


def step(backend, axis, amount):
    return post(backend, "hand-press", axis=axis, step=amount)


def m1_moves(net):
    return [[float(number) for number in command[5:-1].split(",")] for command in net.commands(MOVE_PORT) if command.startswith("MovL")]


def nova_moves(net):
    return [[float(number) for number in command[11:-2].split(",")] for command in net.commands(DASHBOARD) if command.startswith("MovL(pose={")]


def test_nothing_goes_to_a_robot_without_the_operators_switch_and_a_wrong_request_is_refused(tmp_path):
    backend = cell(tmp_path, "m1", **HEIGHTS)
    refused = begin(backend, "m1", "jog", hand_on_estop=False)
    assert not refused["ok"] and "hand on the emergency stop" in refused["message"] and not backend.run.active
    assert not begin(backend, "m1", "dance")["ok"] and not begin(backend, "robot3", "home")["ok"]
    assert not step(backend, "x", 10)["ok"] and "no jog is active" in step(backend, "x", 10)["message"]
    for net in (backend.m1_net, backend.nova_net):
        assert not any(command.startswith(("EnableRobot", "MovL", "MovJ", "DO", "ToolDO")) for _port, command in net.sent)


def test_home_lifts_the_m1_pro_straight_up_and_brings_it_to_its_park_place_and_never_goes_down(tmp_path):
    backend = cell(tmp_path, "m1", **HEIGHTS)
    net = backend.m1_net
    net.pose = [150.0, 250.0, 120.0, -30.0, 0.0, 0.0]  # left low somewhere inside its reach
    backend.link.read_feedback()
    started = begin(backend, "m1", "home")
    assert started["ok"] and "park place" in started["message"], started
    status = wait_for_end(backend)
    assert status["finished"] and status["fault"] == "" and status["pause_reason"] == "", status
    moves = m1_moves(net)
    assert moves[0][:3] == [150.0, 250.0, 200.0] and moves[-1][:3] == [215.0, 100.0, 200.0]  # straight up first, then the park place
    assert {move[2] for move in moves} == {200.0} and {move[3] for move in moves} == {-30.0}  # one height, the taught tool angle
    dashboard = net.commands(DASHBOARD)
    assert dashboard[:4] == ["ClearError()", "EnableRobot()", "SpeedFactor(10)", "SetArmOrientation(1)"] and dashboard[-1] == "DisableRobot()"
    assert not any(command.startswith("DOExecute") and not command.endswith(",0)") for command in dashboard)  # the gripper only ever off
    assert not any(command.startswith(("DOExecute(3", "DOExecute(4", "DOExecute(5", "DOExecute(6")) for command in dashboard)  # no conveyor
    assert backend.nova_net.commands(DASHBOARD) == []
    first = open(status["run_log"], encoding="utf-8").readline()
    assert "M1 Pro to its park place on the operator's press (Home)" in first and "no going down, no vacuum, no conveyor; speed 10 %" in first


def test_home_of_the_nova_2_goes_straight_where_it_can_and_by_its_one_joint_move_from_the_far_side(tmp_path):
    backend = cell(tmp_path, "nova", **HEIGHTS)
    net = backend.nova_net
    net.pose = [-450.0, 200.0, 300.0, 180.0, 0.0, 90.0]
    backend.poller.checks["nova_feedback"].last = (0.0, {"robot_mode": 5, "pose_mm_deg": list(net.pose), "joints_deg": list(net.joints)})
    assert begin(backend, "nova", "home")["ok"]
    status = wait_for_end(backend)
    sent = net.commands(DASHBOARD)
    assert status["fault"] == "" and nova_moves(net)[-1][:3] == [-400.0, 0.0, 300.0] and not any(command.startswith("MovJ") for command in sent)

    far = cell(other(tmp_path, "far"), "nova", **HEIGHTS)  # on the far side of its base, outside its workspace box, and low
    net = far.nova_net
    net.pose = [300.0, -336.0, 250.0, 180.0, 0.0, 90.0]
    far.poller.checks["nova_feedback"].last = (0.0, {"robot_mode": 5, "pose_mm_deg": list(net.pose), "joints_deg": list(net.joints)})
    assert not begin(far, "nova", "jog")["ok"]  # a jog asks for an arm inside its box: Home is the way back
    started = begin(far, "nova", "home")
    assert started["ok"], started
    status = wait_for_end(far)
    sent = net.commands(DASHBOARD)
    assert status["fault"] == "" and status["pause_reason"] == "", status
    assert nova_moves(net) == []  # no straight move can be sent from out there, not even the lift
    joint = [command for command in sent if command.startswith("MovJ")]
    assert len(joint) == 1 and joint[0].startswith("MovJ(joint={-216.33,") and "SpeedFactor(10)" in sent and sent[-1] == "DisableRobot()"
    assert not any(command.startswith(("DOInstant", "AOInstant")) for command in sent)
    assert not any(command.startswith("ToolDOInstant") and not command.endswith(",0)") for command in sent)


def test_a_jog_of_the_m1_pro_moves_one_checked_step_per_press_inside_the_limits_of_a_run(tmp_path):
    backend = cell(tmp_path, "m1", **HEIGHTS)
    net = backend.m1_net
    started = begin(backend, "m1", "jog")
    assert started["ok"] and "one step per press" in started["message"], started
    assert net.commands(MOVE_PORT) == []  # switched on, and it stands
    done = step(backend, "x", 10)
    assert done["ok"] and done["pose"][:3] == [225.0, 100.0, 205.0] and m1_moves(net) == [[225.0, 100.0, 205.0, -30.0]], done
    up = step(backend, "z", 5)  # it stands above its travel height already
    assert not up["ok"] and "outside what a jog of the M1 Pro may reach: 59 mm" in up["message"] and "to 200 mm" in up["message"], up
    assert step(backend, "z", -50)["ok"] and step(backend, "z", -50)["ok"] and step(backend, "z", -45)["ok"]  # 60 mm: its lowest taught height
    low = step(backend, "z", -5)
    assert not low["ok"] and "z = 55.0 mm is outside" in low["message"] and len(m1_moves(net)) == 4  # a refused press moves nothing
    turned = step(backend, "r", 15)
    assert turned["ok"] and m1_moves(net)[-1] == [225.0, 100.0, 60.0, -15.0]
    for _press in range(5):
        assert step(backend, "r", 15)["ok"]
    assert m1_moves(net)[-1][3] == 60.0 and "at most a quarter turn" in step(backend, "r", 15)["message"]
    far = [step(backend, "y", 50) for _press in range(5)]
    assert far[0]["ok"] and not far[-1]["ok"] and "from the M1 Pro, allowed 175 to 375 mm" in far[-1]["message"], far
    assert not step(backend, "x", 80)["ok"] and not step(backend, "q", 5)["ok"] and not step(backend, "x", 0)["ok"]
    shown = api_routes.handle_get(backend, "/api/run/hand")[1]
    assert shown["active"]["robot"] == "m1" and shown["active"]["what"] == "jog" and shown["active"]["state"] == "M1_JOG"
    assert shown["active"]["floor_z_mm"] == 59.0 and shown["active"]["ceiling_z_mm"] == 200.0 and shown["robots"]["m1"]["pose"][2] == 60.0
    ended = post(backend, "hand-press", do="done")
    assert ended["ok"] and "switched off where it stands" in ended["message"]
    status = wait_for_end(backend)
    dashboard = net.commands(DASHBOARD)
    assert status["finished"] and status["fault"] == "" and dashboard[-1] == "DisableRobot()"
    assert all(175.0 <= (move[0] ** 2 + move[1] ** 2) ** 0.5 <= 375.0 and 59.0 <= move[2] <= 205.0 for move in m1_moves(net))
    assert not any(command.startswith("DOExecute") and not command.endswith(",0)") for command in dashboard)
    assert not any(command.startswith("MovJ") for _port, command in net.sent) and backend.nova_net.commands(DASHBOARD) == []


def test_a_jog_of_the_nova_2_keeps_its_box_its_floor_and_300_mm_from_its_base_and_its_own_rules_refuse_the_rest(tmp_path):
    backend = cell(tmp_path, "nova", **HEIGHTS)
    net = backend.nova_net
    assert begin(backend, "nova", "jog")["ok"]
    assert step(backend, "x", 50)["ok"] and step(backend, "x", 50)["ok"]  # from (-400, 0) to 300 mm from its base
    near = step(backend, "x", 50)
    assert not near["ok"] and "from the Nova 2's own base, nearer than 300 mm" in near["message"] and len(nova_moves(net)) == 2
    assert step(backend, "z", -50)["ok"] and step(backend, "z", -50)["ok"] and step(backend, "z", -50)["ok"]  # 150 mm: its lowest taught height
    assert not step(backend, "z", -5)["ok"] and "outside what a jog of the Nova 2 may reach: 149 mm" in step(backend, "z", -5)["message"]
    turned = step(backend, "r", 30)
    assert turned["ok"] and nova_moves(net)[-1] == [-300.0, 0.0, 150.0, 180.0, 0.0, 120.0], turned
    arm = backend.run.hand.arm
    for command in ("MovL(pose={-300.000,0.000,100.000,180.000,0.000,90.000})", "ToolDOInstant(1,1)", "DOInstant(3,1)", "AOInstant(1,2.0)",
                    "MovJ(joint={0.00,0.00,0.00,0.00,0.00,0.00})"):
        with pytest.raises(ControlRefused):  # below its floor, the gripper on, a conveyor, a joint move that is not the park one
            arm.send(command)
    home = post(backend, "hand-press", do="home")  # Home pressed in the jog: lift, then the park place
    assert home["ok"] and "at its park place" in home["message"], home
    assert nova_moves(net)[-2][:3] == [-300.0, 0.0, 300.0] and nova_moves(net)[-1] == [-400.0, 0.0, 300.0, 180.0, 0.0, 90.0]
    assert post(backend, "hand-press", do="done")["ok"]
    status = wait_for_end(backend)
    sent = net.commands(DASHBOARD)
    assert status["fault"] == "" and sent[:4] == ["ClearError()", "Stop()", "EnableRobot()", "SpeedFactor(10)"] and sent[-1] == "DisableRobot()"
    assert not any(command.startswith(("DOInstant", "AOInstant", "MovJ")) for command in sent) and backend.m1_net.commands(DASHBOARD) == []


def test_a_second_press_is_not_taken_while_the_arm_still_does_the_first(tmp_path):
    backend = cell(tmp_path, "m1", **HEIGHTS)
    net = backend.m1_net
    assert begin(backend, "m1", "jog")["ok"]
    net.blocked["Sync"] = threading.Event()  # the first move does not end until the test lets it
    answers = []
    first = threading.Thread(target=lambda: answers.append(step(backend, "x", 10)), daemon=True)
    first.start()
    deadline_s = time.monotonic() + 5.0
    while not m1_moves(net) and time.monotonic() < deadline_s:
        time.sleep(0.01)
    second = step(backend, "y", 10)
    assert not second["ok"] and "one step per press" in second["message"] and len(m1_moves(net)) == 1
    net.blocked["Sync"].set()
    first.join(5.0)
    assert answers and answers[0]["ok"] and len(m1_moves(net)) == 1  # the press that was refused did not wait in a queue
    assert step(backend, "y", 10)["ok"] and len(m1_moves(net)) == 2
    post(backend, "abort")
    wait_for_end(backend)


def test_a_second_press_on_home_or_jog_does_not_open_the_robot_a_second_time(tmp_path):
    backend = cell(tmp_path, "m1", **HEIGHTS)
    net = backend.m1_net
    net.blocked["EnableRobot"] = threading.Event()  # the first start stays in its opening of the robot until the test lets it on
    answers = []
    first = threading.Thread(target=lambda: answers.append(begin(backend, "m1", "jog")), daemon=True)
    first.start()
    deadline_s = time.monotonic() + 5.0
    while "EnableRobot()" not in net.commands(DASHBOARD) and time.monotonic() < deadline_s:
        time.sleep(0.01)
    second = begin(backend, "m1", "home")
    assert not second["ok"] and hand_presses.STARTING in second["message"], second
    token = backend.run.arm({"hand_on_estop": True, "boxes": 1, "hand": {"robot": "m1", "what": "home"}})["token"]
    late = backend.run.start({"token": token, "boxes": 1})  # the same guard for a Start that comes from anywhere else
    assert not late["started"] and late["problems"] == ["a run is starting: wait for its answer"]
    net.blocked["EnableRobot"].set()
    first.join(10.0)
    assert answers and answers[0]["ok"] and net.commands(DASHBOARD).count("EnableRobot()") == 1
    assert post(backend, "hand-press", do="done")["ok"] and wait_for_end(backend)["finished"]


def test_pause_abort_and_the_software_stop_leave_the_arm_where_it_stands(tmp_path):
    backend = cell(tmp_path, "m1", **HEIGHTS)
    net = backend.m1_net
    assert begin(backend, "m1", "jog")["ok"] and step(backend, "x", 10)["ok"]
    assert not begin(backend, "nova", "home")["ok"]  # one run at a time: the other arm's Home waits
    post(backend, "pause")
    wait_for_state(backend, "PAUSED")
    paused = step(backend, "x", 10)
    assert not paused["ok"] and "is PAUSED: press Resume" in paused["message"]
    post(backend, "resume")
    wait_for_state(backend, "M1_JOG")
    assert step(backend, "x", 10)["ok"] and len(m1_moves(net)) == 2
    post(backend, "abort")
    status = wait_for_end(backend)
    assert status["finished"] and len(m1_moves(net)) == 2 and net.commands(DASHBOARD)[-1] == "DisableRobot()"  # no drive to the park place

    stopped = cell(other(tmp_path, "stop"), "m1", **HEIGHTS)
    assert begin(stopped, "m1", "jog")["ok"] and step(stopped, "y", 10)["ok"]
    post(stopped, "estop")
    after = step(stopped, "y", 10)
    assert not after["ok"] and "FAULT" in after["message"] and len(m1_moves(stopped.m1_net)) == 1
    assert "EmergencyStop()" in stopped.m1_net.commands(DASHBOARD)
    post(stopped, "abort")
    assert wait_for_end(stopped)["finished"] and len(m1_moves(stopped.m1_net)) == 1


def test_a_jog_without_a_press_ends_by_itself_and_the_arm_is_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(v2_hand, "IDLE_END_S", 0.0)
    backend = cell(tmp_path, "m1", **HEIGHTS)
    backend.run.clock = time.monotonic
    assert begin(backend, "m1", "jog")["ok"]
    status = wait_for_end(backend)
    assert status["finished"] and status["fault"] == "" and backend.m1_net.commands(DASHBOARD)[-1] == "DisableRobot()"
    assert "ended by itself" in backend.run.hand.said["message"] and m1_moves(backend.m1_net) == []


def test_the_screen_is_told_where_each_arm_stands_and_what_a_press_may_ask_for(tmp_path):
    backend = cell(tmp_path, "m1", **HEIGHTS)
    shown = api_routes.handle_get(backend, "/api/run/hand")[1]
    assert shown["possible"] and shown["active"] is None and shown["steps_mm"] == [1, 5, 10, 25] and shown["steps_deg"] == [5, 15]
    assert shown["robots"]["m1"] == {"name": "M1 Pro", "pose": [215.0, 100.0, 205.0, -30.0], "speed_percent": 10}
    assert shown["robots"]["nova"]["name"] == "Nova 2" and shown["robots"]["nova"]["pose"][:3] == PARK["nova"][:3]
    assert hand_presses.parse({"axis": "z", "step": -5}) == ("z", -5.0) and hand_presses.parse({"do": "home"}) == ("home",)
    assert "at most 50 mm" in hand_presses.parse({"axis": "x", "step": 51}) and "at most 30 deg" in hand_presses.parse({"axis": "r", "step": -31})
    assert hand_presses.parse({"axis": "x", "step": True}) == hand_presses.PRESS_WORDS


def test_the_gate_says_what_the_press_does_and_no_run_starts_while_the_calibration_screen_holds_a_robot(tmp_path):
    backend = cell(tmp_path, "nova", **HEIGHTS)
    body = {"hand_on_estop": True, "boxes": 1, "hand": {"robot": "nova", "what": "jog"}}
    gate = backend.run.gate(body)
    assert gate["ok"], gate["problems"]
    assert [item["title"] for item in gate["items"]][-2:] == ["Nova 2: robot answers, stands inside its box, wrist not wound", "Operator: hand on the emergency stop"]
    words = " ".join(gate["notes"])
    assert "Jog of the Nova 2" in words and "z from 149 to 500 mm" in words and "NOTHING looks at what stands under or beside the tool" in words
    home = backend.run.gate({**body, "hand": {"robot": "nova", "what": "home"}})
    assert home["ok"] and "ONE joint move to the park place at 15 %" in " ".join(home["notes"])
    refused = backend.run.gate({**body, "nova__x": 1, "hand": {"robot": "m1", "what": "home"}, "hand_on_estop": False})
    assert not refused["ok"] and refused["items"][-1]["problems"]
    session = backend.calibration
    code, held = api_routes.handle_post(backend, "/api/calibration/connect", {"estop_in_reach": True})
    assert code == 200 and held["ok"] and session.holding
    busy = begin(backend, "nova", "home")
    assert not busy["ok"] and busy["message"] and not backend.run.active
