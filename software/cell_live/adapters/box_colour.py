"""The colour of a box or a lid: green, blue, pink or red.

Choton's box_color of 10 Dec 2026 (notebooks/week-06/Choton/code/yolo_lib.py, README "Box colour"): the edge ring
of the thing's frame votes, not its middle (white inside, candies, the Santa picture); 59 of 59 right on his labelled
boxes and lids of that day. The console detects with his older library (choton.folder), so this file loads the newer
one from its path under a name of its own and uses that one function. It needs his vision_lib, which the console
has loaded by the time a run looks at a lid; before that, and on any failure, the colour is "unknown".
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any, Callable

COLOURS = ("green", "blue", "pink", "red")  # Choton's BOX_COLOURS
UNKNOWN = "unknown"
_NAME = "choton_box_colour_lib"


def colour_reader(lib_path: Any) -> Callable[[Any, dict[str, Any]], str]:
    """(frame, found) -> the colour of the box or lid in that detection's frame, or "unknown"."""
    def colour(frame: Any, found: dict[str, Any]) -> str:
        if "box" not in found or not lib_path:
            return UNKNOWN
        try:
            lib = sys.modules.get(_NAME)
            if lib is None:
                if "vision_lib" not in sys.modules or not Path(lib_path).is_file():
                    return UNKNOWN  # his vision_lib is not loaded yet: loading it here would shadow the console's own copy
                spec = importlib.util.spec_from_file_location(_NAME, str(lib_path))
                lib = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(lib)
                sys.modules[_NAME] = lib
            name = lib.box_color(frame, found["box"])[0]
        except Exception:  # a colour is never a reason for a run to stop: the general heights are used
            return UNKNOWN
        return name if name in COLOURS else UNKNOWN

    return colour
