"""The object-belt plane and the heights above it (depth_plane.py). Standard library only: points are built here."""

import json
import math
import random

from cell_live import depth_plane
from cell_live.depth_plane import (QUALITY_KEYS, camera_height_mm, deproject, fit_plane, height_mm, percentile, quality,
                                   quality_unknown, rms_mm)

# A stand-in camera for the arithmetic only (not the D435's numbers): 1280 x 720 px picture.
INTRINSICS = {"fx_px": 900.0, "fy_px": 900.0, "ppx_px": 640.0, "ppy_px": 360.0, "width_px": 1280.0, "height_px": 720.0}
BELT_MM = 600.0  # distance of the camera from the tilted plane in these tests


def unit(vector):
    length = math.sqrt(sum(value * value for value in vector))
    return tuple(value / length for value in vector)


TILTED = unit((math.sin(math.radians(5.0)), math.sin(math.radians(12.0)), 1.0))  # belt seen at a slant


def depth_on(u_px, v_px, normal, offset_mm):
    """Depth (z, mm) where the ray through a pixel meets the plane normal . p = offset_mm."""
    ray = ((u_px - INTRINSICS["ppx_px"]) / INTRINSICS["fx_px"], (v_px - INTRINSICS["ppy_px"]) / INTRINSICS["fy_px"], 1.0)
    return offset_mm / sum(n * r for n, r in zip(normal, ray))


def belt_points(noise_mm=0.3, seed=7, step_px=40):
    rng = random.Random(seed)
    return [deproject(u, v, depth_on(u, v, TILTED, BELT_MM) + rng.gauss(0.0, noise_mm), INTRINSICS)
            for u in range(200, 1081, step_px) for v in range(100, 621, step_px)]


def angle_deg(a, b):
    return math.degrees(math.acos(min(1.0, abs(sum(x * y for x, y in zip(a, b))))))


def test_a_pixel_on_the_optical_axis_lies_on_the_axis():
    assert deproject(640, 360, 500.0, INTRINSICS) == (0.0, 0.0, 500.0)
    x_mm, y_mm, z_mm = deproject(1090, 360, 600.0, INTRINSICS)
    assert math.isclose(x_mm, 300.0) and y_mm == 0.0 and z_mm == 600.0


def test_a_tilted_plane_is_recovered():
    plane = fit_plane(belt_points())
    normal, offset_mm = plane
    assert angle_deg(normal, TILTED) < 0.5
    assert abs(offset_mm - BELT_MM) < 0.5 and camera_height_mm(plane) == offset_mm
    assert math.isclose(math.sqrt(sum(value * value for value in normal)), 1.0)
    assert normal[2] > 0  # from the camera towards the belt, so heights are positive towards the camera
    assert rms_mm(belt_points(), plane) < 0.5


def test_points_far_from_the_plane_are_trimmed():
    points = belt_points()
    lifted = [(x, y, z - 60.0) if index % 60 == 0 else (x, y, z) for index, (x, y, z) in enumerate(points)]
    assert sum(1 for a, b in zip(points, lifted) if a != b) >= 5
    untrimmed = depth_plane._fit(lifted)
    assert abs(untrimmed[1] - BELT_MM) > 0.5  # one least-squares fit is pulled towards the stray points
    normal, offset_mm = fit_plane(lifted)
    assert angle_deg(normal, TILTED) < 0.5 and abs(offset_mm - BELT_MM) < 0.5


def test_a_20_mm_block_measures_20_mm():
    plane = fit_plane(belt_points())
    rng = random.Random(3)
    top = [deproject(u, v, depth_on(u, v, TILTED, BELT_MM - 20.0) + rng.gauss(0.0, 0.2), INTRINSICS)
           for u in range(600, 700, 10) for v in range(300, 400, 10)]
    heights = [height_mm(point, plane) for point in top]
    assert abs(percentile(heights, 90) - 20.0) <= 0.5
    assert abs(sum(heights) / len(heights) - 20.0) <= 0.5
    assert abs(height_mm(deproject(640, 360, depth_on(640, 360, TILTED, BELT_MM), INTRINSICS), plane)) < 0.5


def test_too_few_points_or_no_plane_gives_none():
    spread = belt_points(step_px=200)  # 5 columns x 3 rows of pixels
    assert fit_plane(spread[:depth_plane.MIN_PLANE_POINTS - 1]) is None
    assert fit_plane([]) is None
    assert fit_plane([(10.0 * i, 5.0 * i, 600.0 + i) for i in range(30)]) is None  # all on one line
    assert fit_plane([(1.0, 2.0, 600.0)] * 30) is None  # all in one place
    assert fit_plane(spread[:depth_plane.MIN_PLANE_POINTS]) is not None


def test_the_percentile_interpolates_between_ranks():
    assert percentile([4, 1, 3, 2], 50) == 2.5
    assert percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11], 90) == 10.0
    assert percentile([7.0], 90) == 7.0 and percentile([], 90) is None
    assert percentile([1, 2], 150) == 2.0 and percentile([1, 2], -5) == 1.0


def test_the_quality_is_ok_up_to_the_limits_and_warn_past_them():
    at_limits = quality(50.0, 3.0, 612.34, 50, 3.0)
    assert at_limits == {"state": "OK", "valid_pct": 50.0, "plane_rms_mm": 3.0, "camera_height_mm": 612.3, "note": ""}
    assert quality(49.96, 2.96, 600.0, 50, 3.0)["state"] == "OK"  # judged as the screen shows it: 50.0 % and 3.0 mm
    few = quality(49.9, 1.0, 600.0, 50, 3.0)
    assert few["state"] == "WARN" and "49.9 %" in few["note"] and "camera.depth_quality_min_valid_pct" in few["note"]
    rough = quality(80.0, 3.1, 600.0, 50, 3.0)
    assert rough["state"] == "WARN" and "3.1 mm" in rough["note"] and "camera.depth_quality_max_rms_mm" in rough["note"]
    both = quality(10.0, 9.0, 600.0, 50, 3.0)
    assert "min_valid_pct" in both["note"] and "max_rms_mm" in both["note"]
    no_plane = quality(80.0, None, None, 50, 3.0)
    assert no_plane["state"] == "WARN" and "no plane" in no_plane["note"] and no_plane["camera_height_mm"] is None
    assert quality(None, None, None, 50, 3.0)["state"] == "WARN"
    assert quality(80.0, float("nan"), 600.0, 50, 3.0)["plane_rms_mm"] is None
    for result in (at_limits, few, rough, both, no_plane, quality_unknown("no detection yet")):
        assert tuple(result) == QUALITY_KEYS
        json.dumps(result, allow_nan=False)
