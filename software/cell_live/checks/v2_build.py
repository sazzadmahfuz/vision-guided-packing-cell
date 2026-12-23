"""Build the checks that only the V2 cell has: its conveyor and sensor signals and the two 3D calibrations."""

from __future__ import annotations

from typing import Any

from ..dobot_link import DobotLink
from ..live_config import LiveConfig
from ..v2_cell import ROBOTS, signals
from .calibration3d import Calibration3DCheck
from .v2_io import V2SignalCheck, m1_bits, nova_bits


def v2_signal_checks(config: LiveConfig, link: DobotLink, feedback: Any, nova_feedback: Any | None) -> list[V2SignalCheck]:
    """One read-only row per output and input of the V2 conveyors and sensors. Each robot's feedback check
    gets the rows that read its packet as triggers, so they follow every new packet."""
    readers, max_age_s = {"m1pro": m1_bits(link)}, {"m1pro": 3 * feedback.interval_s}
    if nova_feedback is not None and nova_feedback.link is not None:
        readers["nova2"], max_age_s["nova2"] = nova_bits(nova_feedback), 3 * nova_feedback.interval_s
    intervals = {"m1pro": feedback.interval_s, "nova2": getattr(nova_feedback, "interval_s", feedback.interval_s)}
    checks = [V2SignalCheck(signal, readers, intervals.get(signal.robot or "", feedback.interval_s), max_age_s)
              for signal in signals(config)]
    feedback.triggers = tuple(check.id for check in checks if check.signal.robot == "m1pro")
    if nova_feedback is not None:
        nova_feedback.triggers = tuple(check.id for check in checks if check.signal.robot == "nova2")
    return checks


def calibration3d_checks(config: LiveConfig) -> list[Calibration3DCheck]:
    interval_s = config.poll_interval_s("v2", 30.0)
    goal_mm, redo_mm, crosses_min = (config.value("v2", key) for key in (
        "calib3d_mean_error_goal_mm", "calib3d_mean_error_redo_mm", "calib3d_crosses_min"))
    return [Calibration3DCheck(key, name, config.path_value("v2", f"calib3d_{key}_file"), interval_s, float(goal_mm), float(redo_mm),
                               int(crosses_min)) for key, name in (("m1", ROBOTS["m1pro"]), ("nova", ROBOTS["nova2"]))]
