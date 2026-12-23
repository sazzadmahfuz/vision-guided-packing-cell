"""How much of the cell a camera sees from a given height, how many mm one pixel covers, and how much depth noise
to expect from the D435. Standard library only.

A CALCULATION from data-sheet values, not a measurement: the camera looks straight down, the lens is
treated as distortion-free (pinhole). For a wide-angle lens this does not hold, and the row says so.

Angles and their sources:
- Intel RealSense D435, colour 69 x 42 deg, depth 87 x 58 deg (Intel RealSense D435 product page; tolerance +-3 deg).
- Waveshare GC2093 2MP USB Camera (A), 144 deg horizontal, 77.6 deg vertical, distortion below -27 %
  (Waveshare product page). Rashmika's camera, notebooks/week-04/Rashmika/Waveshare_YOLO11_Detection.

Depth noise of the D435: RMS (mm) = distance^2 x subpixel / (focal length x baseline), where the focal length (px) is
half the picture width / tan(half the field of view). Sources, all in planning/research_d435_nova2.md: rows D9
(formula), D5 (87 deg, 50 mm baseline) and D4 (nearest distance). The subpixel value 0.08 px is ASSUMED: section 1.3
takes it from the white paper's own example. A plain or shiny belt can be worse, so lab tests I12 and I17
measure the noise on our belt.

    python -m cell_live.analysis.camera_view_size --height-mm 650
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass

PINHOLE_LIMIT_DEG = 100.0  # above this the flat-picture formula is far off for a real lens
DEPTH_DEG = 87.0  # D435 depth, horizontal; row D5 gives it for the 16:9 sizes, so 640 x 480 has no noise row
BASELINE_MM = 50.0  # D435, between its two depth cameras (row D5)
SUBPIXEL_PX = 0.08  # ASSUMED, see above
MIN_Z_MM = {(1280, 720): 280.0, (848, 480): 195.0, (640, 480): 175.0, (640, 360): 150.0}  # depth size in px (row D4)
NOISE_SIZES_PX = ((1280, 720), (848, 480))  # the two depth sizes of section 1.3


@dataclass(frozen=True)
class Camera:
    name: str
    horizontal_deg: float
    vertical_deg: float
    width_px: int
    height_px: int


CAMERAS = (
    Camera("RealSense D435 colour, 1280 x 720", 69.0, 42.0, 1280, 720),
    Camera("RealSense D435 colour, 1920 x 1080", 69.0, 42.0, 1920, 1080),
    Camera("RealSense D435 depth, 1280 x 720", 87.0, 58.0, 1280, 720),
    Camera("Waveshare GC2093 (A), 1920 x 1080", 144.0, 77.6, 1920, 1080),
)


def side_mm(angle_deg: float, height_mm: float) -> float:
    """Length on a flat belt seen under angle_deg from height_mm, camera looking straight down."""
    return 2.0 * height_mm * math.tan(math.radians(angle_deg) / 2.0)


def view(camera: Camera, height_mm: float) -> dict[str, float | str | bool]:
    width_mm, depth_mm = side_mm(camera.horizontal_deg, height_mm), side_mm(camera.vertical_deg, height_mm)
    return {
        "camera": camera.name, "height_mm": height_mm, "width_mm": round(width_mm), "depth_mm": round(depth_mm),
        "mm_per_px": round(width_mm / camera.width_px, 2),
        "flat_formula_holds": camera.horizontal_deg <= PINHOLE_LIMIT_DEG,
    }


def px_for(size_mm: float, mm_per_px: float) -> int:
    """How many pixels an object of size_mm covers."""
    return round(size_mm / mm_per_px)


def depth_rms_mm(distance_mm: float, width_px: int, hfov_deg: float = DEPTH_DEG, baseline_mm: float = BASELINE_MM,
                 subpixel: float = SUBPIXEL_PX) -> float:
    """Depth noise (RMS, mm) to expect at distance_mm with a depth picture width_px wide. CALCULATION, not measured."""
    focal_px = width_px / 2.0 / math.tan(math.radians(hfov_deg) / 2.0)
    return distance_mm ** 2 * subpixel / (focal_px * baseline_mm)


def noise_line(size_px: tuple[int, int], distance_mm: float) -> str:
    name, nearest_mm = f"RealSense D435 depth, {size_px[0]} x {size_px[1]}", MIN_Z_MM[size_px]
    if distance_mm < nearest_mm:
        return f"{name:<38} too near: this depth size needs at least {nearest_mm:g} mm"
    return f"{name:<38} {depth_rms_mm(distance_mm, size_px[0]):.2f} mm RMS   (nearest distance {nearest_mm:g} mm)"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Seen area, mm per pixel and D435 depth noise of the candidate cameras (CALCULATION, not measured).")
    parser.add_argument("--height-mm", type=float, required=True, help="camera above the belt surface, mm")
    args = parser.parse_args(argv)
    print(f"CALCULATION from data-sheet angles, camera {args.height_mm:g} mm above the belt, looking straight down")
    for camera in CAMERAS:
        row = view(camera, args.height_mm)
        note = "" if row["flat_formula_holds"] else "  (wide-angle lens: not valid without lens correction)"
        print(f"{row['camera']:<38} {row['width_mm']:>5} x {row['depth_mm']:<5} mm   {row['mm_per_px']:.2f} mm/px{note}")
    print(f"D435 depth noise on a flat belt {args.height_mm:g} mm away: CALCULATION (data sheet, not measured), "
          f"subpixel {SUBPIXEL_PX:g} px is ASSUMED")
    for size_px in NOISE_SIZES_PX:
        print(noise_line(size_px, args.height_mm))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
