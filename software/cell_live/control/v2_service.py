"""The run of the V2 cell behind the Run screen: gate, Arm, Start and the operator's actions.

It is the V1 run service (service.py) with other parts: the V2 gate (v2_gate.py), the conveyors and box sensors
(v2_devices.py) in place of a robot session, and the V2 steps (v2_cycle.py). The arm tokens, Pause, Resume, Skip,
Abort, the snapshot for the screens and the camera session are the shared ones.

This run (v2.run_stage = conveyors) moves no arm and sets no gripper output. Outputs go to both robots only after
Start with a one-time arm token; nothing goes to the Nova 2 without nova.teacher_approval (the gate's first item).
The SOFTWARE STOP with no run active also stops the long conveyor here, when its stop level is known.
"""

from __future__ import annotations

from typing import Any

from .idle_stop import _send_commands, outputs_off
from .run_context import BoxState  # noqa: F401 (the controller's box record; named here for readers)
from .runlog import RunLog
from .service import RunService, _idle_reply
from .states import StepFault
from .v2_cycle import V2RunController
from .v2_devices import NovaInputs, Sender, V2Cell, conveyors_from, sensors_from
from .v2_arm_gate import check
from .v2_gate import V2Facts
from .v2_hand import launch as launch_hand
from .v2_hand_gate import asked as hand_asked, hand_facts
from .v2_arm_runs import launch_m1_card, launch_nova_hover, launch_nova_park
from .v2_arms import launch_cycle, robots_used
from .v2_hover import arm_facts, launch_hover, nova_facts
from .v2_mark_gate import mark_facts
from .v2_mark_run import launch as launch_marks
from .v2_now import area_lines, sensor_lines, speeds
from .v2_outputs import output_command
from .v2_steps import V2Context, V2Limits
from ..v2_cell import pick_zones

LOG_WORDS = "V2 cell, conveyors only: no arm moves, candies, card and lid by hand"
LONG_NOT_STOPPED = "the long conveyor is NOT stopped by this: use the physical emergency stop"


class V2RunService(RunService):
    starting = False  # from Start until the run exists: the robots are being opened and enabled, nothing moves yet
    _start_stop = ""  # "estop" or "abort" pressed in that time: the run's controller does it before its first step
    _controller: Any = None

    @property
    def controller(self) -> Any:
        return self._controller

    @controller.setter
    def controller(self, made: Any) -> None:  # every launch sets it right before controller.start() (v2_cycle.py)
        self._controller = made
        if made is not None:
            made.asked_while_starting = lambda: self._start_stop

    def nova_link(self) -> Any:
        """The Nova 2's link: the one its feedback check reads with (None without nova.ip)."""
        return getattr(getattr(self.poller, "checks", {}).get("nova_feedback"), "link", None)

    @property
    def detecting(self) -> bool:
        """The run takes pictures only while a small belt feeds; in every other step the live view detects."""
        return self.active and getattr(self.controller.state, "value", "") in ("FEED_CANDY", "FEED_CARD")

    # Gate, Arm, Start

    def gate(self, body: dict[str, Any]) -> dict[str, Any]:
        """The gate item by item, for the live checklist. Never gives a token."""
        if self.active:
            return {"active": True, "ok": False, "items": [], "problems": ["a run is active"], "notes": [], "cell": []}
        report = check(self._v2_facts(self._operator(body)))
        return {"active": False, "ok": report.ok, "items": report.items, "problems": report.problems, "notes": report.notes,
                "cell": self._now(), "speeds": speeds(self.config)}

    def _now(self) -> list[dict[str, Any]]:
        """What the box sensors and the pick areas read right now (v2_now.py). It never blocks Arm."""
        last = getattr(getattr(self.poller, "checks", {}).get("nova_feedback"), "last", None)
        fields = last[1] if last and isinstance(last[1], dict) else {}
        latest = getattr(self.vision, "latest", None)
        return (sensor_lines(self.config, fields.get("digital_inputs"))
                + area_lines(self.config, latest[1] if latest else None, self.config.value("v2", "candies_per_box")))

    def arm(self, body: dict[str, Any]) -> dict[str, Any]:
        if self.active:
            return {"armed": False, "problems": ["a run is active: abort it first"], "notes": []}
        operator = self._operator(body)
        report = check(self._v2_facts(operator))
        self.last_report = {"problems": report.problems, "notes": report.notes}
        if not report.ok:
            return {"armed": False, "problems": report.problems, "notes": report.notes}
        token = self.tokens.issue(operator["boxes"], 0)  # this run has no speed percent: the token holds the box count
        self._armed_operator[token] = operator
        return {"armed": True, "token": token, "expires_in_s": self.tokens.lifetime_s, "notes": report.notes}

    def start(self, body: dict[str, Any]) -> dict[str, Any]:
        if self.active or self.starting:  # starting: another Start is opening the robots right now (Home and Jog are one press each)
            return {"started": False, "problems": ["a run is already active" if self.active else "a run is starting: wait for its answer"]}
        token = body.get("token")
        operator = self._armed_operator.pop(token, None) if isinstance(token, str) else None
        if operator is not None and body.get("boxes") != operator["boxes"]:
            self.tokens.redeem(token, operator["boxes"], 0)  # used up: a token works once
            return {"started": False, "problems": [f"the box count ({body.get('boxes')}) differs from the armed one "
                                                   f"({operator['boxes']}): press Arm again"]}
        problem = self.tokens.redeem(token, body.get("boxes"), 0)
        if problem or operator is None:
            return {"started": False, "problems": [problem or "no valid arm token: press Arm first"]}
        report = check(self._v2_facts(operator))  # checked again: things may have changed since Arm
        if not report.ok:
            return {"started": False, "problems": report.problems}
        self.starting, self._start_stop = True, ""
        try:
            reply = self._launch(operator, report.notes)
        finally:
            self.starting = False
        if self._start_stop and reply.get("started"):  # pressed while the robots were opened (review of 13 Dec 2026)
            pressed = "SOFTWARE STOP" if self._start_stop == "estop" else "Abort"
            reply["notes"] = [*reply.get("notes", []), f"{pressed} pressed while the run started: done before its first step"]
        return reply

    def _launch(self, operator: dict[str, Any], notes: list[str]) -> dict[str, Any]:
        if operator.get("calibrate"):  # the calibration drive, armed on the Calibration screen (v2_mark_run.py)
            return launch_marks(self, operator["calibrate"], notes)
        if operator.get("hand"):  # Home or the jog of one arm, pressed on the Run screen (v2_hand.py)
            return launch_hand(self, operator["hand"], notes)
        stage = self.config.value("v2", "run_stage")
        if stage == "m1_hover":  # an arm test: its own session and steps (v2_hover.py, v2_arms.py)
            return launch_hover(self, notes)
        if stage == "nova_hover":
            return launch_nova_hover(self, notes)
        if stage == "m1_card":
            return launch_m1_card(self, notes)
        if stage == "nova_park":
            return launch_nova_park(self, notes)
        if robots_used(self.config):  # the box cycle with a step done by its arm
            return launch_cycle(self, operator, notes)
        return self._launch_v2(operator, notes)

    def _launch_v2(self, operator: dict[str, Any], notes: list[str]) -> dict[str, Any]:
        config = self.config
        approval = f"M1 Pro: {config.value('dobot', 'teacher_approval')}; Nova 2: {config.value('nova', 'teacher_approval')}"
        log = RunLog(self.out_dir, 0, approval, operator["boxes"], {"live_config": config.path},
                     on_row=self._publish("trace"), what=LOG_WORDS)
        nova = self.nova_link()
        cell = V2Cell(conveyors_from(config), sensors_from(config), Sender({"m1pro": self.link, "nova2": nova}, log.command),
                      NovaInputs(nova, self.clock))
        try:
            cell.open()
            reports = cell.outputs_off()  # every conveyor to its stop level before the first step
            stuck = [report for report in reports if "NOT stopped" in report]
            if stuck:
                raise StepFault("; ".join(stuck))
        except StepFault as fault:
            cell.inputs.stop()  # nothing was started: no output is switched for a start that is refused
            log.event("start refused", fault=str(fault), state="IDLE")
            log.close()
            return {"started": False, "problems": [str(fault)]}
        log.event(f"outputs at the start: {'; '.join(reports)}", state="IDLE")
        value = lambda key: config.value("v2", key)  # noqa: E731 (short local helper)
        limits = V2Limits(
            box_travel_timeout_s=float(value("box_travel_timeout_s")), feed_timeout_s=float(value("feed_timeout_s")),
            settle_s=float(value("settle_s")), feed_frames=int(value("feed_frames")),
            box_out_extra_s=float(value("box_out_extra_s")), candies_per_box=int(value("candies_per_box")), zones=pick_zones(config),
            feed_cycles=int(value("feed_cycles") or 1))

        def build(controller: V2RunController) -> V2Context:
            return V2Context(cell, self.vision, limits, log, controller.checkpoint, controller.sleep, self.clock)

        self.controller = V2RunController(build, operator["boxes"], cell, log, on_change=self._publish("run"))
        self.controller.start()
        return {"started": True, "run_log": str(log.path), "notes": notes}

    # Stops with no run active

    def abort(self) -> dict[str, Any]:
        if not self.active and self.starting:
            self._start_stop = self._start_stop or "abort"
            return {"ok": True, "message": "abort noted while the run starts: it ends the moment it holds the robots, before a move"}
        return super().abort()

    def estop(self) -> dict[str, Any]:
        if self.active:
            return {"ok": True, "message": "software e-stop sent (not the physical emergency stop)", "outputs": self.controller.estop()}
        if self.starting:  # the starting run holds the robots' ports: the stop is sent through it the moment it exists
            self._start_stop = "estop"
            return {"ok": True, "message": "software stop noted while the run starts: sent the moment the run holds the robots, before a move "
                                           "(not the physical emergency stop)", "outputs": []}
        result = outputs_off(self.link, self.config)  # both small conveyors and the M1 Pro's gripper outputs
        on_level = self.config.value("v2", "long_run_on_value")
        _robot, command, words, problems = (output_command(self.config, "long_run", 1 - on_level) if on_level in (0, 1)
                                            else ("", "", "", ["v2.long_run_on_value is not set: its stop level is not known"]))
        long = (_send_commands(self.nova_link(), [(command, f"{words} (long conveyor stopped)")], [], "", 2.0) if command
                else {"sent": [], "problems": problems})
        note = result["note"] if not long["sent"] else "all three conveyors were set to their stop level"
        merged = {"ok": result["ok"] and bool(long["sent"]) and not long["problems"], "sent": result["sent"] + long["sent"],
                  "problems": result["problems"] + [f"{problem} ({LONG_NOT_STOPPED})" for problem in long["problems"]], "note": note}
        return _idle_reply("software stop with no run active", merged)

    def belt_stop(self) -> dict[str, Any]:
        """During a run: Pause (the pause stops every conveyor). Otherwise the small conveyors have their own switches."""
        if self.active:
            return self.pause()
        return {"ok": False, "message": "no run is active: use Stop on the conveyor's own switch, or the SOFTWARE STOP"}

    # Facts for the gate

    def _operator(self, body: dict[str, Any]) -> dict[str, Any]:
        calibrate = body.get("calibrate")  # m1 or nova: the calibration drive of that robot, whatever v2.run_stage says
        return {"hand_on_estop": body.get("hand_on_estop") is True, "boxes": body.get("boxes"),
                "calibrate": calibrate if calibrate in ("m1", "nova") else None, "clear": body.get("clear") is True,
                "hand": hand_asked(body.get("hand"))}  # Home or the jog of one arm (v2_hand.py), whatever v2.run_stage says

    def _v2_facts(self, operator: dict[str, Any]) -> V2Facts:
        checks = getattr(self.poller, "checks", {})
        robots = {key: self.poller.check_now(check_id).to_dict() if check_id in checks else None
                  for key, check_id in (("m1pro", "dobot_dashboard"), ("nova2", "nova_feedback"))}
        stage, used, calibrate = self.config.value("v2", "run_stage"), robots_used(self.config), operator.get("calibrate")
        if operator.get("hand") and not calibrate:  # the camera is not asked for: nothing there uses it
            arm, nova = hand_facts(self, operator["hand"]["robot"])
            return V2Facts(config=self.config, robots=robots, operator=operator, arm=arm, nova=nova)
        status = self.vision_service.ensure_started()
        if status.get("running"):
            self._wait_for_first_frame()
            status = self.vision_service.status()
        if calibrate:
            return V2Facts(config=self.config, vision=status, robots=robots, operator=operator, arm=arm_facts(self) if calibrate == "m1" else {},
                           nova=nova_facts(self) if calibrate == "nova" else {}, marks=mark_facts(self, calibrate))
        arm = arm_facts(self) if stage in ("m1_hover", "m1_card") or (stage == "conveyors" and "m1pro" in used) else {}
        nova = nova_facts(self) if stage in ("nova_hover", "nova_park") or (stage == "conveyors" and "nova2" in used) else {}
        return V2Facts(config=self.config, vision=status, robots=robots, operator=operator, arm=arm, nova=nova)
