"""The depth quality and the heights of a saved depth snapshot, worked out again without the camera.

    python -m cell_live.analysis.depth_report <folder> [--json]

<folder> is one snapshot that the console saved (control/depth_snapshot.py). Its depth goes through the console's own
code, depth_stream.measure_frame(), with the pixels and the limits from meta.json, so the same rule gives the same
numbers. The report names each part of the rule that is different in this code, and says when a number is different.
Exit code 2: meta.json is missing or broken, its kind is not the one the console saves (so nothing else is called
MEASURED), or the depth file is missing or has the wrong size.
Standard library only. DISPLAY ONLY: no robot move uses these numbers.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from array import array
from pathlib import Path
from statistics import median
from types import SimpleNamespace
from typing import Any, Iterable

from ..adapters.realsense_source import DEPTH_WINDOW_PX
from ..control.depth_snapshot import DEPTH_FILE, DEPTH_FORMAT, KIND, LIMIT_NAMES, META_FILE, code_rule, corners_mm
from ..control.depth_stream import LIMIT_KEYS, measure_frame

LENS = ("fx_px", "fy_px", "ppx_px", "ppy_px")  # the intrinsics that depth_plane.deproject() uses


class SnapshotError(Exception):
    """The folder is not a complete snapshot. The text says why."""


class SavedDepth:
    """The depth file in place of the camera, for measure_frame(). It holds one frame, so frame is not used."""

    def __init__(self, values: array, width_px: int, height_px: int, unit_m: float, intrinsics: Any) -> None:
        self.values, self.width_px, self.height_px, self.unit_m = values, width_px, height_px, unit_m
        if intrinsics is not None:  # without them measure_frame() gives the same reason as on the console
            self.color_intrinsics = lambda: intrinsics

    def depth_for(self, frame: Any) -> array:
        return self.values

    def depth_samples(self, frame: Any, pixels: Iterable[tuple[float, float]]) -> list[float | None]:
        return [self._median_mm(float(u), float(v)) for u, v in pixels]

    def _median_mm(self, u: float, v: float) -> float | None:
        """The same number as RealSenseSource._median_mm() with DEPTH_WINDOW_PX."""
        half = DEPTH_WINDOW_PX // 2
        row, column = int(round(v)), int(round(u))
        if not (0 <= row < self.height_px and 0 <= column < self.width_px):
            return None
        first, end = max(0, column - half), min(self.width_px, column + half + 1)
        starts = [line * self.width_px for line in range(max(0, row - half), min(self.height_px, row + half + 1))]
        valid = [value for start in starts for value in self.values[start + first:start + end] if value > 0]
        return float(median(valid)) * self.unit_m * 1000.0 if valid else None


def _finite(text: str) -> float:
    if not math.isfinite(float(text)):  # NaN, Infinity or a number that is too large for a float
        raise ValueError(f"{text} is not a number")
    return float(text)


def _numbers(values: Any, count: int) -> list[float]:
    # type() and not isinstance(): true is not a number, and a text is not a list
    if type(values) is not list or len(values) != count or any(type(value) not in (int, float) for value in values):
        raise ValueError(f"{values!r} is not a list of {count} numbers")
    return [float(value) for value in values]


def _depth_values(path: Path, width_px: int, height_px: int) -> array:
    data, size_bytes = path.read_bytes(), width_px * height_px * 2
    if len(data) != size_bytes:
        raise SnapshotError(f"{path.as_posix()} has {len(data)} bytes: {width_px} x {height_px} px need {size_bytes} bytes")
    values = array("H", data)
    if sys.byteorder == "big":  # the file is little-endian
        values.byteswap()
    return values


def _measure(folder: Path, meta: dict[str, Any]) -> tuple[dict[str, Any], list[tuple[float | None, str]]]:
    """measure_frame() on the saved depth. A null in meta.json gives the same reason as on the console."""
    depth, lens, area_mm, corners = (meta[key] for key in ("depth", "intrinsics", "pick_area_mm", "pick_area_corners_px"))
    size = depth["width_px"], depth["height_px"], depth["unit_m"]
    if depth["format"] != DEPTH_FORMAT or {type(size[0]), type(size[1])} != {int} or min(_numbers([*size], 3)) <= 0:
        raise ValueError(f"depth is {depth}, but it needs the format {DEPTH_FORMAT!r}, whole pixels and numbers above 0")
    objects = [{key: found[key] for key in ("type", "box", "edge", "off_belt")} for found in meta["detections"]]
    for found in objects:
        found["box"] = None if found["box"] is None else _numbers(found["box"], 4)
        if {type(found["edge"]), type(found["off_belt"])} != {bool}:
            raise ValueError(f"edge and off_belt must be true or false: {found}")
    lens = None if lens is None else dict(zip(LENS, _numbers([lens[key] for key in LENS], 4)))
    area_mm = None if area_mm is None else _numbers(area_mm, 4)
    pixels = {}
    if corners is not None:
        pixels = dict(zip(corners_mm(area_mm), [_numbers(pixel, 2) for pixel in corners], strict=True))

    def robot_pixel(x_mm: float, y_mm: float) -> list[float]:
        if (x_mm, y_mm) not in pixels:
            raise SnapshotError(f"no pixel for the robot point ({x_mm}, {y_mm}) mm: {META_FILE} has only the corners of the "
                                "pick area")
        return pixels[x_mm, y_mm]

    session = SimpleNamespace(pick_area_mm=area_mm, H=corners, robot_pixel=robot_pixel)
    camera = {key: {"value": meta["rule"][name]} for key, name in zip(LIMIT_KEYS, LIMIT_NAMES)}
    view = SimpleNamespace(session=session, config=SimpleNamespace(raw={"camera": camera}))
    return measure_frame(view, SavedDepth(_depth_values(folder / DEPTH_FILE, *size[:2]), *size, lens), None, objects)


def _differences(meta: dict[str, Any], numbers: tuple[dict[str, Any], list[tuple[float | None, str]]]) -> list[str]:
    saved, code = meta["rule"], code_rule()
    found = [f"rule difference: {name} is {saved.get(name, 'not saved')} in {META_FILE} and {code.get(name, 'not used')} "
             "in this code, so these heights can differ from the saved ones"
             for name in {**code, **saved} if name not in LIMIT_NAMES and saved.get(name) != code.get(name)]
    if numbers != (meta["depth_quality"], [(row["height_mm"], row["height_note"]) for row in meta["detections"]]):
        found.append(f"number difference: the depth quality or a height is not the one in {META_FILE}")
    return found


def report(folder: Path) -> dict[str, Any]:
    """The numbers of one snapshot, and what is different from its meta.json."""
    path = folder / META_FILE
    if not path.is_file():
        raise SnapshotError(f"no {META_FILE} in {folder.as_posix()}: this is not a complete snapshot")
    try:
        meta = json.loads(path.read_text(encoding="utf-8"), parse_float=_finite, parse_constant=_finite)
        if meta["kind"] != KIND:
            raise SnapshotError(f"{path.as_posix()} is not a saved camera snapshot: kind is {meta['kind']!r}")
        depth_quality, heights = _measure(folder, meta)
        rows = [{"type": found["type"], "box": found["box"], "height_mm": height, "height_note": note}
                for found, (height, note) in zip(meta["detections"], heights)]
        differences = _differences(meta, (depth_quality, heights))
    except KeyError as error:
        raise SnapshotError(f"{path.as_posix()} is broken: {error} is missing") from error
    except (ArithmeticError, RecursionError, TypeError, ValueError) as error:
        raise SnapshotError(f"{path.as_posix()} is broken: {error}") from error
    title = f"MEASURED from snapshot {folder.as_posix()}: camera data, heights above the fitted belt plane, display only"
    return {"title": title, "depth_quality": depth_quality, "detections": rows, "differences": differences}


def _lines(found: dict[str, Any]) -> list[str]:
    quality = {key: "unknown" if value is None else value for key, value in found["depth_quality"].items()}
    text = ("depth quality {state}: {valid_pct} % of the pick area has depth, belt plane RMS {plane_rms_mm} mm, "
            "camera {camera_height_mm} mm above the belt").format(**quality)
    lines = [found["title"], f"{text}; {quality['note']}" if quality["note"] else text]
    for row in found["detections"]:
        place = " (box {:.0f}, {:.0f} to {:.0f}, {:.0f} px)".format(*row["box"]) if row["box"] else ""
        height = "no height" if row["height_mm"] is None else f"{row['height_mm']} mm"
        lines.append(f"{row['type']}{place}: {height}, {row['height_note']}")
    return lines + found["differences"]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m cell_live.analysis.depth_report", description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="the folder of one snapshot")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    arguments = parser.parse_args(argv)
    try:
        found = report(arguments.folder)
    except (SnapshotError, OSError) as error:
        print(error, file=sys.stderr)
        return 2
    print(json.dumps(found, indent=2, allow_nan=False) if arguments.json else "\n".join(_lines(found)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
