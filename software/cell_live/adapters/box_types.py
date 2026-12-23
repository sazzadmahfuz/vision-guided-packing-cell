"""Choton's taught box heights: for each box colour and robot, the cup's z on the box's rim.

His plan B (notebooks/week-06/Choton/code/21_realsense_calibrate.py, keys b and i; yolo_lib.taught_box_heights):
config/settings.json, box_types.<colour>.<m1 or nova> = {"rim_z": .., "inside_z": ..}, robot z in mm, null until
taught. On 10 Dec 2026 all sixteen were null. The console reads the rims only: a rim is what an arm's travel height
has to clear, and a taught one is exact where the depth picture's reading of a rim is an estimate. The file is read
at each start of a run and never written: it is Choton's.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROBOTS = {"m1": "m1pro", "nova": "nova2"}  # his names for the robots -> their ids in this software


def rims(settings_path: Any) -> dict[str, dict[str, float]]:
    """colour -> robot id -> rim z in that robot's mm, only where one is taught. {} when the file or its box_types
    block is missing or cannot be read."""
    try:
        types = json.loads(Path(settings_path).read_text(encoding="utf-8")).get("box_types") or {}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}
    found: dict[str, dict[str, float]] = {}
    for colour, robots in types.items() if isinstance(types, dict) else ():
        for his, ours in ROBOTS.items():
            taught = robots.get(his) if isinstance(robots, dict) else None  # "_note" is text, not a box
            rim = taught.get("rim_z") if isinstance(taught, dict) else None
            if isinstance(rim, (int, float)) and not isinstance(rim, bool):
                found.setdefault(colour, {})[ours] = float(rim)
    return found
