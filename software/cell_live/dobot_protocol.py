"""Shared pieces of the Dobot TCP/IP protocol: loading Dobot's dobot_api.py, reading its replies, the feedback
packet's size and test value, the robot mode names and the digital output bits. Standard library only.

dobot_api.py (vendor copy, MIT) is not an installed package: it is loaded from the path in live_config.json
(dobot.api_path).
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

REPLY_PATTERN = re.compile(r"^\s*(-?\d+)\s*,\s*\{(.*)\}\s*,", re.DOTALL)

READ_ONLY_COMMANDS = frozenset({"GetErrorID()", "RobotMode()", "GetPose()"})
FEEDBACK_PACKET_BYTES = 1440  # TCP-IP-4Axis-Python-main/main.py GetFeed
FEEDBACK_TEST_VALUE = 0x123456789ABCDEF  # main.py GetFeed: a packet is valid if test_value matches
# TCP-IP-4Axis-Python-main/ui.py LABEL_ROBOT_MODE (3 is blank there)
ROBOT_MODE_NAMES = {
    1: "ROBOT_MODE_INIT", 2: "ROBOT_MODE_BRAKE_OPEN", 4: "ROBOT_MODE_DISABLED", 5: "ROBOT_MODE_ENABLE",
    6: "ROBOT_MODE_BACKDRIVE", 7: "ROBOT_MODE_RUNNING", 8: "ROBOT_MODE_RECORDING", 9: "ROBOT_MODE_ERROR",
    10: "ROBOT_MODE_PAUSE", 11: "ROBOT_MODE_JOG",
}

_loaded: dict[Path, ModuleType] = {}


class DobotUnavailable(RuntimeError):
    """dobot_api.py, numpy/tkinter, or the robot connection is not available."""


def load_dobot_api(api_path: Path) -> ModuleType:
    """Load Dobot's dobot_api.py from a file path (it is not an installed package)."""
    if api_path in _loaded:
        return _loaded[api_path]
    if not api_path.is_file():
        raise DobotUnavailable(f"dobot_api.py not found at {api_path} (live_config.json dobot.api_path)")
    spec = importlib.util.spec_from_file_location("dobot_api", api_path)
    if spec is None or spec.loader is None:
        raise DobotUnavailable(f"cannot load {api_path}")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except ImportError as error:  # dobot_api imports numpy and tkinter at load time
        raise DobotUnavailable(
            f"dobot_api.py needs a package that is missing ({error}). Run: python -m pip install numpy"
        ) from error
    _loaded[api_path] = module
    return module


def parse_reply(reply: str) -> tuple[int | None, str]:
    """'0,{1.0,2.0},GetPose();' -> (0, '1.0,2.0'). (None, reply) if the shape is unknown."""
    match = REPLY_PATTERN.match(reply or "")
    if match is None:
        return None, reply or ""
    return int(match.group(1)), match.group(2)


def reply_numbers(inside: str) -> list[float]:
    return [float(number) for number in re.findall(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", inside)]


def on_channels(bits: int) -> list[int]:
    """1-based channel numbers whose bit is set (bit 0 = channel 1, ASSUMED)."""
    bits &= 0xFFFFFFFFFFFFFFFF
    return [index + 1 for index in range(64) if bits >> index & 1]
