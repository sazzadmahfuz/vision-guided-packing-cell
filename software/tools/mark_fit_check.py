"""How good would a 3D calibration from a FEW fixed marks be? Checked on the crosses of real calibration files.

    python -m tools.mark_fit_check [FILE ...] [--marks 4]

Without a file: the two calibrations the console uses now (v2.calib3d_m1_file, v2.calib3d_nova_file).

The idea it tests (the user, 13 Dec 2026): permanent marks beside each belt instead of new tape crosses every time.
A calibration file holds, for every cross, the camera's point and the robot's point. This tool takes every choice of
--marks crosses as if they were the permanent marks, fits the calibration from them alone (the same rigid fit the
console and Choton's script use) and looks how far it puts each OTHER cross from where the cup really touched it,
in the robot's x and y (heights are taught, not calibrated). It also says whether such a cross lay inside the marks
(between them) or outside (the fit is stretched beyond its marks there).

Real data, read only: no robot, no camera. The crosses were clicked and touched by hand, so each carries about a
millimetre of its own; the numbers are therefore an upper limit of what marks found by the camera itself would give.
"""

from __future__ import annotations

import argparse
import itertools
import json
import statistics
import sys
from pathlib import Path
from typing import Any, Iterable

from cell_live.adapters import calib3d
from cell_live.adapters.rigid_fit import FitError, fit
from cell_live.live_config import load_live_config

Point = tuple[float, float]


def hull(points: Iterable[Point]) -> list[Point]:
    """The convex outline of the points, counter-clockwise (Andrew's monotone chain)."""
    ordered = sorted(set(points))
    if len(ordered) < 3:
        return ordered

    def turn(o: Point, a: Point, b: Point) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    def half(sequence: Iterable[Point]) -> list[Point]:
        chain: list[Point] = []
        for point in sequence:
            while len(chain) >= 2 and turn(chain[-2], chain[-1], point) <= 0:
                chain.pop()
            chain.append(point)
        return chain[:-1]

    return half(ordered) + half(reversed(ordered))


def area_mm2(outline: list[Point]) -> float:
    return abs(sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(outline, outline[1:] + outline[:1]))) / 2.0


def inside(outline: list[Point], point: Point) -> bool:
    """True when the point lies inside the counter-clockwise outline or on its border."""
    if len(outline) < 3:
        return False
    return all((b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0]) >= 0
               for a, b in zip(outline, outline[1:] + outline[:1]))


def xy_error_mm(result: dict[str, Any], camera_mm: list[float], robot_mm: list[float]) -> float:
    """Distance in the robot's x and y between where the fit puts the camera's point and where the cup touched."""
    rows, shift = result["R"], result["t"]
    put = [sum(rows[axis][k] * camera_mm[k] for k in range(3)) + shift[axis] for axis in range(2)]
    return ((put[0] - robot_mm[0]) ** 2 + (put[1] - robot_mm[1]) ** 2) ** 0.5


def leave_out(camera: list[list[float]], robot: list[list[float]], marks: int) -> list[dict[str, Any]]:
    """One row per usable choice of `marks` crosses: {"marks": indices, "area_mm2", "inside": errors of the other
    crosses that lie between the marks, "outside": errors of those beyond them}. A choice on one line is left out."""
    rows = []
    for chosen in itertools.combinations(range(len(camera)), marks):
        try:
            result = fit([camera[i] for i in chosen], [robot[i] for i in chosen])
        except FitError:
            continue
        outline = hull((robot[i][0], robot[i][1]) for i in chosen)
        row: dict[str, Any] = {"marks": chosen, "area_mm2": area_mm2(outline), "inside": [], "outside": []}
        for other in range(len(camera)):
            if other not in chosen:
                where = "inside" if inside(outline, (robot[other][0], robot[other][1])) else "outside"
                row[where].append(xy_error_mm(result, camera[other], robot[other]))
        rows.append(row)
    return rows


def spread(values: list[float]) -> str:
    if not values:
        return "none"
    ordered = sorted(values)
    high = ordered[min(len(ordered) - 1, int(0.9 * len(ordered)))]
    return f"median {statistics.median(ordered):.1f} mm, 9 of 10 under {high:.1f} mm, worst {ordered[-1]:.1f} mm ({len(ordered)} readings)"


def report(path: Path, marks: int) -> list[str]:
    found = calib3d.load(path)
    if not found:
        return [f"{path}: not a 3D calibration file"]
    camera, robot = found["camera_points_mm"], found["robot_points_mm"]
    count = len(camera)
    lines = [f"{path.name}  ({found.get('robot')}, made {found.get('created')}, {count} crosses)"]
    whole = fit(camera, robot)
    lines.append(f"  all {count} crosses, each judged by the fit it is part of: "
                 f"mean {statistics.mean(xy_error_mm(whole, c, r) for c, r in zip(camera, robot)):.1f} mm in x and y, "
                 f"3D mean {whole['mean_error_mm']:.2f} mm (the file says {found.get('mean_error_mm', float('nan')):.2f})")
    if count <= marks:
        return lines + [f"  only {count} crosses: nothing is left to judge a fit from {marks} marks"]
    one_out = [value for row in leave_out(camera, robot, count - 1) for value in row["inside"] + row["outside"]]
    lines.append(f"  fit from {count - 1}, judged on the one left out: {spread(one_out)}")
    rows = leave_out(camera, robot, marks)
    if not rows:
        return lines + [f"  no choice of {marks} crosses gives a fit"]
    lines.append(f"  fit from {marks} crosses as marks ({len(rows)} choices), judged on the other {count - marks}:")
    lines.append(f"    crosses between the marks: {spread([value for row in rows for value in row['inside']])}")
    lines.append(f"    crosses beyond the marks:  {spread([value for row in rows for value in row['outside']])}")
    widest = max(rows, key=lambda row: row["area_mm2"])
    tightest = min(rows, key=lambda row: row["area_mm2"])
    for words, row in (("widest marks", widest), ("closest marks", tightest)):
        errors = row["inside"] + row["outside"]
        lines.append(f"    {words}: crosses {', '.join(str(i + 1) for i in row['marks'])} span {row['area_mm2'] / 100:.0f} cm2: "
                     f"the others lie {statistics.mean(errors):.1f} mm off on average, worst {max(errors):.1f} mm")
    return lines


def default_files() -> list[Path]:
    config = load_live_config()
    return [path for path in (config.path_value("v2", "calib3d_m1_file"), config.path_value("v2", "calib3d_nova_file")) if path]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.mark_fit_check", description=__doc__.split("\n\n")[0])
    parser.add_argument("files", nargs="*", type=Path, help="3D calibration files (default: the two in use)")
    parser.add_argument("--marks", type=int, default=4, help="how many crosses stand in for the permanent marks (4)")
    args = parser.parse_args(argv)
    if args.marks < 4:
        parser.error("the rigid fit needs 4 marks or more")
    print("REAL crosses of saved calibration files, read only. Errors in the robot's x and y.")
    for path in args.files or default_files():
        try:
            print("\n".join(report(path, args.marks)))
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
            print(f"{path}: {error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
