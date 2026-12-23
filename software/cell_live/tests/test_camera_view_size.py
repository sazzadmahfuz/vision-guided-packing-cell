"""Seen area of a camera from a height and the D435 depth noise (analysis/camera_view_size.py): formulas, no camera."""

import math

import pytest

from cell_live.analysis.camera_view_size import CAMERAS, MIN_Z_MM, Camera, depth_rms_mm, main, px_for, side_mm, view


def test_a_90_degree_view_sees_twice_its_height():
    assert math.isclose(side_mm(90.0, 500.0), 1000.0)
    assert math.isclose(side_mm(69.0, 650.0), 893.5, abs_tol=0.1)  # D435 colour, horizontal


def test_the_d435_colour_view_at_650_mm():
    row = view(CAMERAS[0], 650.0)
    assert (row["width_mm"], row["depth_mm"], row["mm_per_px"]) == (893, 499, 0.7) and row["flat_formula_holds"]
    assert view(CAMERAS[1], 650.0)["mm_per_px"] == 0.47  # same lens, 1920 px wide
    assert px_for(20.0, 0.7) == 29


def test_a_wide_angle_lens_is_marked_as_not_valid_for_the_flat_formula():
    waveshare = next(camera for camera in CAMERAS if camera.name.startswith("Waveshare"))
    assert view(waveshare, 650.0)["flat_formula_holds"] is False
    assert view(Camera("narrow", 60.0, 40.0, 1280, 720), 650.0)["flat_formula_holds"] is True


def test_the_command_prints_one_row_per_camera_and_says_it_is_a_calculation(capsys):
    assert main(["--height-mm", "650"]) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("CALCULATION from data-sheet angles") and printed.count("mm/px") == len(CAMERAS)
    assert "not valid without lens correction" in printed


@pytest.mark.parametrize("width_px, table_mm", [
    (848, [0.32, 0.57, 0.90, 1.29, 2.29, 3.58]),
    (1280, [0.21, 0.38, 0.59, 0.85, 1.52, 2.37]),
])
def test_the_depth_noise_is_the_table_in_the_research_file(width_px, table_mm):
    distances_mm = (300, 400, 500, 600, 800, 1000)  # planning/research_d435_nova2.md section 1.3 (CALCULATION)
    assert [round(depth_rms_mm(distance_mm, width_px), 2) for distance_mm in distances_mm] == table_mm


def test_the_depth_noise_follows_each_part_of_the_formula():
    noise_mm = depth_rms_mm(600.0, 848)
    assert math.isclose(depth_rms_mm(1200.0, 848), 4 * noise_mm)  # distance squared
    assert math.isclose(depth_rms_mm(600.0, 1696), noise_mm / 2)  # focal length
    assert math.isclose(depth_rms_mm(600.0, 848, baseline_mm=100.0), noise_mm / 2)
    assert math.isclose(depth_rms_mm(600.0, 848, subpixel=0.16), 2 * noise_mm)
    assert math.isclose(depth_rms_mm(600.0, 200, hfov_deg=90.0), 600.0 ** 2 * 0.08 / (100.0 * 50.0))


def test_the_command_labels_the_noise_and_gives_none_below_the_nearest_distance(capsys):
    assert MIN_Z_MM == {(1280, 720): 280.0, (848, 480): 195.0, (640, 480): 175.0, (640, 360): 150.0}  # row D4
    assert main(["--height-mm", "250"]) == 0
    label, hd, wide = capsys.readouterr().out.splitlines()[-3:]
    assert "250 mm away: CALCULATION (data sheet, not measured), subpixel 0.08 px is ASSUMED" in label
    assert "1280 x 720" in hd and hd.endswith("too near: this depth size needs at least 280 mm") and "RMS" not in hd
    assert "848 x 480" in wide and wide.endswith("0.22 mm RMS   (nearest distance 195 mm)")
    assert main(["--height-mm", "280"]) == 0 and "too near" not in capsys.readouterr().out  # exactly at the limit
