"""Outputs switched while no run is active: the SOFTWARE STOP, the "Stop object belt" button and, on the V2
cell, the switches of the two small conveyors.

Only DOExecute(channel, level) is sent, to the M1 Pro's dashboard port. No motion, no enabling, no robot e-stop:
the arm is not touched. The Nova 2 gets only what the output test and the long conveyor's Stop send: one conveyor
output of the v2 settings (DOInstant, AOInstant), once nova.teacher_approval is recorded. These are the exceptions to
"outputs only through the gate" (decided by Sazzad: the stops on 17 Nov, the V2 conveyor switches and the output test
on 3 Dec 2026, the long conveyor's Stop on 14 Dec 2026).

- V1 cell: DO3 (belt stop level) and DO16 (enable off) for the object belt, DO1 and DO2 (suction, blow-off) for the
  gripper. A level that is not confirmed is not used: its off level could be the run level. The box belt cannot
  be stopped from here (BOX_BELT_NOTE).
- V2 cell: the stop level of both small conveyors (v2_belts.py) and DO1, DO2. A switch of one small conveyor sets its
  direction and its run level. The long conveyor is on the Nova 2: it has a Stop of its own (long_stop: its stop level
  only) and a Run (long_run, the user, 16 Dec 2026: "add run button for it"): direction toward the M1 Pro, speed and
  run level, stopped by itself after LONG_RUN_MAX_S; the small conveyors' switches do not touch it (v2_belts.LONG_NOTE).
"""

from __future__ import annotations

import socket
import threading
from typing import Any

from cell_sim.drivers.dobot_tcp_robot import parse_reply

from ..v2_cell import is_v2
from .gate import NOT_FOR_A_RUN
from .v2_belts import BELTS, LONG_NOTE, belt_outputs, stop_outputs
from .v2_outputs import output_command

# The long conveyor's Run stops by itself after this many seconds (ASSUMED, for the user's Run button of 16 Dec 2026:
# about the time a box needs from one box sensor to the other at the 520 to 570 mm/s measured on 3 Dec), so a Run
# that nobody stops cannot carry a box off the end. Stop stops it before.
LONG_RUN_MAX_S = 1.0

BOX_BELT_NOTE = ("the box belt is not stopped by software: it runs on its UNO, which has no link to the robot "
                 "or this PC. Stop it with the physical emergency stop or its power supply")
BELT = (("belt_do", "belt_on_value", "object belt stopped"), ("belt_enable_do", "belt_enable_on_value", "object belt not enabled"))
GRIPPER = (("vacuum_do", "suction off"), ("blow_do", "blow-off off"))


def off_levels(config: Any, belt_only: bool) -> tuple[list[tuple[int, int, str]], list[str]]:
    """(channel, off level, words) for each output to switch off, and why any is left out."""
    pairs, left_out = [], []
    if is_v2(config):
        pairs, left_out = stop_outputs(config)
    else:
        for do_key, level_key, words in BELT:
            channel, on = config.value("dobot", do_key), config.value("dobot", level_key)
            unconfirmed = config.status("dobot", level_key) in NOT_FOR_A_RUN
            if channel is None or on is None or unconfirmed:
                name = f"dobot.{do_key}" if channel is None else f"dobot.{level_key}"
                left_out.append(f"{name} is not set or not confirmed: '{words}' not sent")
            else:
                pairs.append((int(channel), 1 - int(on), words))
    if not belt_only:
        pairs += [(int(config.value("dobot", key)), 0, words) for key, words in GRIPPER if config.value("dobot", key) is not None]
    return pairs, left_out


def _reply(connection: socket.socket) -> str:
    data = b""
    while not data.rstrip().endswith(b";"):
        chunk = connection.recv(1024)
        if not chunk:
            raise ConnectionError("the robot closed the dashboard port")
        data += chunk
    return data.decode("utf-8", "replace").strip()


def _send(link: Any, pairs: list[tuple[int, int, str]], problems: list[str], note: str, timeout_s: float) -> dict[str, Any]:
    """Set outputs of the M1 Pro now, in order: (channel, level, words) each."""
    commands = [(f"DOExecute({channel},{level})", f"DO{channel} = {level} ({words})") for channel, level, words in pairs]
    return _send_commands(link, commands, problems, note, timeout_s)


def _send_commands(link: Any, commands: list[tuple[str, str]], problems: list[str], note: str, timeout_s: float) -> dict[str, Any]:
    """Send the commands now, in order, with one short connection to that robot's dashboard port. Never raises."""
    if link is None:
        return {"ok": False, "sent": [], "problems": ["no robot link in this backend"], "note": note}
    if link.control_session is not None:
        why = ("the Calibration tab holds this robot: press Let go there first (the SOFTWARE STOP does that too)"
               if getattr(link.control_session, "for_calibration", False) else "a run holds the robot: use Pause or the SOFTWARE STOP")
        return {"ok": False, "sent": [], "problems": [why], "note": note}
    sent: list[str] = []
    try:
        with link._lock:  # one conversation with the robot at a time (the checks wait)
            with link.open_control_socket(link.dashboard_port, timeout_s) as connection:
                for command, words in commands:
                    connection.sendall(command.encode("utf-8"))
                    reply = _reply(connection)
                    if callable(getattr(link, "_trace", None)):  # the console's trace bar shows every command and its reply
                        link._trace(link.dashboard_port, command, reply, None)
                    if parse_reply(reply)[0] == 0:
                        sent.append(words)
                    else:
                        problems.append(f"{command} refused by the robot: {reply}")
    except (OSError, ConnectionError) as error:  # RobotHeld / RobotUnreachable are ConnectionErrors
        problems.append(f"robot not reached: {error}")
    return {"ok": bool(sent) and not problems, "sent": sent, "problems": problems, "note": note}


def outputs_off(link: Any, config: Any, belt_only: bool = False, timeout_s: float = 2.0) -> dict[str, Any]:
    """Switch the outputs off now. Never raises."""
    pairs, problems = off_levels(config, belt_only)
    return _send(link, pairs, problems, LONG_NOTE if is_v2(config) else BOX_BELT_NOTE, timeout_s)


def belt_switch(service: Any, belt: str, action: str, timeout_s: float = 2.0) -> dict[str, Any]:
    """Run or stop one small conveyor of the V2 cell for the operator. service: the run service (its link, its
    settings, whether a run is active). Refused during a run and whenever a setting it needs is missing."""
    what, config = f"{BELTS.get(belt, belt)}: {action}", getattr(service, "config", None)
    if getattr(service, "active", False) or config is None:
        why = "a run is active: use Pause or the SOFTWARE STOP" if config is not None else "this backend has no robot and no settings"
        result = {"ok": False, "sent": [], "problems": [why], "note": LONG_NOTE}
    else:
        pairs, problems = belt_outputs(config, belt, action)
        result = (_send(getattr(service, "link", None), pairs, [], LONG_NOTE, timeout_s) if pairs
                  else {"ok": False, "sent": [], "problems": problems, "note": LONG_NOTE})
    done = "; ".join(result["sent"]) or "nothing switched"
    problems_text = f" Not done: {'; '.join(result['problems'])}." if result["problems"] else ""
    return {**result, "message": f"{what}: {done}.{problems_text}"}


def long_stop(service: Any, timeout_s: float = 2.0) -> dict[str, Any]:
    """Stop the long conveyor for the operator (the user, 14 Dec 2026: "stop button for long conveyor"): its
    start-and-stop output to its STOP level, with no run active. One command to the robot that owns the output (the
    Nova 2: DOInstant), never its run level, never another output. During a run the Pause stops every conveyor."""
    config = getattr(service, "config", None)
    if getattr(service, "active", False) or config is None:
        why = "a run is active: use Pause or the SOFTWARE STOP" if config is not None else "this backend has no robot and no settings"
        result = {"ok": False, "sent": [], "problems": [why], "note": ""}
    else:
        on = config.value("v2", "long_run_on_value") if is_v2(config) else None
        sure = on in (0, 1) and not isinstance(on, bool) and config.status("v2", "long_run_on_value") not in NOT_FOR_A_RUN
        robot, command, words, problems = (output_command(config, "long_run", 1 - on) if sure else
                                           ("", "", "", ["v2.long_run_on_value is not set or not confirmed: the long conveyor's stop level is not known. "
                                                         "Use the physical emergency stop"]))
        nova_check = getattr(getattr(service, "poller", None), "checks", {}).get("nova_feedback")
        link = getattr(nova_check, "link", None) if robot == "nova2" else getattr(service, "link", None)
        result = (_send_commands(link, [(command, f"{words} (long conveyor stopped)")], [], "", timeout_s) if command
                  else {"ok": False, "sent": [], "problems": problems, "note": ""})
    done = "; ".join(result["sent"]) or "nothing sent"
    problems_text = f" Not done: {'; '.join(result['problems'])}. If it still runs: the physical emergency stop." if result["problems"] else ""
    return {**result, "message": f"Long conveyor: stop: {done}.{problems_text}"}


def long_run(service: Any, timeout_s: float = 2.0) -> dict[str, Any]:
    """Run the long conveyor toward the M1 Pro for the operator (the user, 16 Dec 2026: "add run button for it"),
    with no run active: its direction to the forward level, its speed (v2.long_speed_ao_v, when set) and its
    start-and-stop output to the run level, on the Nova 2. It stops by itself after LONG_RUN_MAX_S."""
    config = getattr(service, "config", None)
    commands: list[tuple[str, str]] = []
    problems: list[str] = []
    robot = ""
    if getattr(service, "active", False) or config is None:
        problems.append("a run is active: use Pause or the SOFTWARE STOP" if config is not None else "this backend has no robot and no settings")
    elif not is_v2(config):
        problems.append("only on the V2 cell")
    else:
        volts = config.value("v2", "long_speed_ao_v")
        wanted = [("long_dir", "long_dir_forward_value"), ("long_speed", None), ("long_run", "long_run_on_value")]
        for name, key in wanted:
            if key is None:
                if not volts:
                    continue
                value = volts
            else:
                value = config.value("v2", key)
                if value not in (0, 1) or isinstance(value, bool) or config.status("v2", key) in NOT_FOR_A_RUN:
                    problems.append(f"v2.{key} is not set or not confirmed")
                    break
            robot, command, words, why = output_command(config, name, value)
            if why or not command:
                problems.extend(why or [f"{name}: no command"])
                break
            commands.append((command, words))
    if problems or not commands:
        result = {"ok": False, "sent": [], "problems": problems, "note": ""}
    else:
        nova_check = getattr(getattr(service, "poller", None), "checks", {}).get("nova_feedback")
        link = getattr(nova_check, "link", None) if robot == "nova2" else getattr(service, "link", None)
        result = _send_commands(link, commands, [], "", timeout_s)
        if result["ok"]:
            timer = threading.Timer(LONG_RUN_MAX_S, long_stop, args=(service,))
            timer.daemon = True
            timer.start()
    done = "; ".join(result["sent"]) or "nothing sent"
    problems_text = f" Not done: {'; '.join(result['problems'])}." if result["problems"] else ""
    stops = f" It stops by itself after {LONG_RUN_MAX_S:g} s, or press Stop." if result["ok"] else ""
    return {**result, "message": f"Long conveyor: run toward the M1 Pro: {done}.{stops}{problems_text}"}


def output_test(service: Any, name: Any, value: Any, timeout_s: float = 2.0) -> dict[str, Any]:
    """Set one conveyor output of the V2 cell to one level for the operator (v2_outputs.py says which command, and
    refuses what is not sure). The Nova 2's link is the one its feedback check reads with. Never during a run."""
    config = getattr(service, "config", None)
    if getattr(service, "active", False) or config is None:
        why = "a run is active: use Pause or the SOFTWARE STOP" if config is not None else "this backend has no robot and no settings"
        result = {"ok": False, "sent": [], "problems": [why], "note": ""}
    else:
        robot, command, words, problems = output_command(config, name, value)
        nova_check = getattr(getattr(service, "poller", None), "checks", {}).get("nova_feedback")
        link = getattr(nova_check, "link", None) if robot == "nova2" else getattr(service, "link", None)
        result = (_send_commands(link, [(command, words)], [], "", timeout_s) if command
                  else {"ok": False, "sent": [], "problems": problems, "note": ""})
    done = "; ".join(result["sent"]) or "nothing sent"
    problems_text = f" Not done: {'; '.join(result['problems'])}." if result["problems"] else ""
    return {**result, "message": f"output test: {done}.{problems_text}"}
