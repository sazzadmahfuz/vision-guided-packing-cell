"""Fixed test data for console screenshots of the V2 cell (python -m tools.console_screens --cell v2 ...).

FIXED TEST DATA, not the cell: no robot, camera or network device is used. Two pictures are possible:

    --cell v2               the settings as they are in live_config.json today: no V2 channel is set yet
    --cell v2-test-values   with made-up channels and levels (TEST_VALUES), to see the rows when they can be read
    --cell v2-run           with every value of the run made up (the tests' READY), stopped at a step done by hand

TEST_VALUES is one way to read the team's hand sketch of 2 Dec; it is NOT the I/O list of the cell and nothing is
saved. The words of the conveyor, sensor and calibration rows are the real checks' own, run on fixed bits and on the
calibration files as they are on this PC. The gate on the Run screen is the real V2 gate (control/v2_gate.py) on
these values; Arm, Start and every other action are refused, and the run of v2-run is a fixed snapshot.
"""

from __future__ import annotations

import copy
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from cell_live.checks import build_checks
from cell_live.control.v2_gate import V2Facts, check
from cell_live.live_config import LiveConfig
from cell_live.poller import Poller
from cell_live.status import OK
from cell_live.tests.v2_fakes import READY, Camera
from cell_live.tests.web_fakes import context

from .console_fakes import FIXED_RESULTS, REFUSED, FixedVision, ReadOnlyConfigStore, fixed_checks, screen_config

TEST_VALUES: dict[str, Any] = {  # made up for the picture; NOT the cell's I/O list
    "long_robot": "nova2", "long_run_do": 3, "long_run_on_value": 1, "long_dir_do": 4, "long_dir_forward_value": 0,
    "belt_a_robot": "m1pro", "belt_a_run_do": 3, "belt_a_run_on_value": 0, "belt_a_dir_do": 5, "belt_a_dir_forward_value": 1,
    "belt_b_robot": "m1pro", "belt_b_run_do": 4, "belt_b_run_on_value": 0, "belt_b_dir_do": 6, "belt_b_dir_forward_value": 1,
    "sensor_nova_robot": "nova2", "sensor_nova_di": 1, "sensor_nova_active_value": 1,
    "sensor_m1_robot": "m1pro", "sensor_m1_di": 2,  # its level is left unset: the row then shows the raw bit only
}
M1_BITS = {"digital_outputs": 0b101000, "digital_inputs": 0b10}  # DO4 and DO6 on, DI2 on
NOVA_BITS = {"digital_outputs": 0b100, "digital_inputs": 0b0}  # DO3 on, no input on
NOVA_OK = (OK, "mode 5 ENABLE; tool at (250.5, -30, 120) mm; outputs on: [3]",
           {"robot_mode": 5, "pose_mm_deg": [250.5, -30.0, 120.0, 180.0, 0.0, 90.0], "outputs_on": [3], **NOVA_BITS})
V1_ROWS = ("calibration", "box_belt_nano")  # rows the V2 cell does not have


def _row(time_s: str, state: str, event: str) -> dict[str, str]:
    return {"time_s": time_s, "box": "1", "state": state, "event": event, "fault": ""}


BY_HAND = {"state": "PAUSED", "step": "NOVA_PLACE_CANDY", "step_elapsed_s": 12.0, "box": 1, "boxes": 3, "fault": "",
           "pause_reason": "by hand: put the 2 candies into the box (the Nova 2 does not move in this run), then Resume",
           "outputs": ["Long conveyor stopped", "Belt A (candy) stopped", "Belt B (cards) stopped"], "box_results": [],
           "finished": False, "run_log": "", "last_arm": None, "events": [
               _row("0.0", "BOX_TO_NOVA", "enter BOX_TO_NOVA"),
               _row("3.1", "BOX_TO_NOVA", "the box is at the Nova 2: its box sensor sees it"),
               _row("3.1", "FEED_CANDY", "enter FEED_CANDY"),
               _row("7.4", "FEED_CANDY", "2 candy in the pick area, seen in 3 pictures in a row"),
               _row("7.9", "NOVA_PLACE_CANDY", "enter NOVA_PLACE_CANDY")]}
IDLE = {"state": "IDLE", "step": "", "step_elapsed_s": None, "box": None, "boxes": None, "pause_reason": "", "fault": "",
        "outputs": [], "box_results": [], "finished": False, "run_log": "", "events": [], "last_arm": None}


class GateOnlyRun:
    """The real V2 gate on the in-memory settings and fixed rows; every action is refused. by_hand: a fixed
    snapshot of a run that waits at a step done by hand (then the gate answers as during a run)."""

    def __init__(self, config: LiveConfig, results: dict[str, tuple[str, str, dict[str, Any]]], by_hand: bool) -> None:
        self.config, self.results, self.active = config, results, by_hand

    def status(self) -> dict[str, Any]:
        return copy.deepcopy(BY_HAND if self.active else IDLE)

    def gate(self, body: Any = None) -> dict[str, Any]:
        if self.active:
            return {"active": True, "ok": False, "items": [], "problems": ["a run is active"], "notes": [], "cell": []}
        rows = {robot: dict(zip(("state", "detail", "data"), self.results[name])) if name in self.results else None
                for robot, name in (("m1pro", "dobot_dashboard"), ("nova2", "nova_feedback"))}
        operator = {"hand_on_estop": (body or {}).get("hand_on_estop") is True, "boxes": (body or {}).get("boxes")}
        report = check(V2Facts(config=self.config, vision=Camera().status(), robots=rows, operator=operator))
        return {"active": False, "ok": report.ok, "items": report.items, "problems": report.problems, "notes": report.notes, "cell": []}

    def _refused(self, body: Any = None) -> dict[str, Any]:
        return {"ok": False, "message": REFUSED}

    def arm(self, body: Any = None) -> dict[str, Any]:
        return {"armed": False, "problems": [REFUSED], "notes": []}

    start = pause = resume = skip = abort = estop = belt_stop = clear_alarm = _refused


def v2_config(camera_kind: str = "realsense", test_values: bool = False, ready: bool = False) -> LiveConfig:
    """The settings in memory with the V2 cell selected, and TEST_VALUES (or the tests' READY) when asked. Nothing is saved."""
    live = screen_config(camera_kind)
    raw = copy.deepcopy(live.raw)
    raw["cell"]["layout"]["value"] = "v2_draft"
    for key, value in (TEST_VALUES.items() if test_values else ()):
        raw["v2"][key].update(value=value, status="SETTING", source="FIXED TEST DATA of tools/console_fakes_v2.py, not the cell")
    for name, value in (READY.items() if ready else ()):
        section, key = name.split(".")
        raw[section][key].update(value=value, status="SETTING", source="FIXED TEST DATA of cell_live/tests/v2_fakes.py, not the cell")
    return LiveConfig(raw, live.path)


def v2_results(config: LiveConfig, test_values: bool) -> dict[str, tuple[str, str, dict[str, Any]]]:
    """id -> (state, detail, data): the fixed results of the V1 pictures for the rows both cells have, and the real
    V2 checks' own words for the conveyors, the sensors, the two calibrations and the Nova 2 readiness."""
    m1_link = SimpleNamespace(last_packet=SimpleNamespace(fields=M1_BITS), feedback_failed_since_last_packet=lambda: None,
                              packet_age_s=lambda: 0.0)
    checks = {check.id: check for check in build_checks(config, link=m1_link)}  # built, never started: no socket opens
    results = {key: value for key, value in FIXED_RESULTS.items() if key not in V1_ROWS}
    if test_values:
        checks["nova_feedback"].last = (time.monotonic(), dict(NOVA_BITS))
        results["nova_feedback"] = NOVA_OK
    real = [name for name in checks if name not in results]  # they read fixed bits, a file or live_config.json
    return {**results, **{name: (result.state, result.detail, dict(result.data)) for name, result in
                          ((name, checks[name].run()) for name in real)}}


def v2_screen_context(log_folder: Path, camera_kind: str = "realsense", test_values: bool = False,
                      by_hand: bool = False) -> SimpleNamespace:
    config = v2_config(camera_kind, test_values, ready=by_hand)
    results = v2_results(config, test_values or by_hand)
    poller = Poller(fixed_checks(build_checks(config), results))
    return context(poller=poller, run=GateOnlyRun(config, results, by_hand), vision=FixedVision(config),
                   config_store=ReadOnlyConfigStore(lambda: config), unknowns=config.unknowns)
