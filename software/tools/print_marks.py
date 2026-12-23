"""The printed marks for the robots' tools, as SVG sheets at their real size.

    python -m tools.print_marks --out DIR

One sheet per robot (cell_live/adapters/tool_mark.py: M1 Pro code 11, Nova 2 code 22, OpenCV's DICT_4X4_50), each
with the code MARK_SIDE_MM wide, a white edge of a quarter of that around it (the camera needs the edge), a cut line
and a 50 mm line to check the print with a ruler. Print at 100 % ("actual size", no fit to page) on matt paper and
glue it flat on a stiff plate fixed to the tool, facing up. Standard library only: the codes' cells are constants.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from cell_live.adapters.tool_mark import MARK_CELLS, MARK_IDS, MARK_SIDE_MM

NAMES = {"m1": "M1 Pro", "nova": "Nova 2"}
EDGE_SHARE = 0.25  # white edge around the code, as a share of its side
CHECK_MM = 50.0  # the ruler line


def sheet(robot_key: str, side_mm: float = MARK_SIDE_MM) -> str:
    """The SVG text of one robot's sheet, in millimetres."""
    number = MARK_IDS[robot_key]
    cells = MARK_CELLS[number]
    cell_mm, edge_mm = side_mm / len(cells), side_mm * EDGE_SHARE
    plate_mm = side_mm + 2 * edge_mm
    width_mm, height_mm = 130.0, plate_mm + 34.0  # wide enough for the two lines of words
    left, top = (width_mm - plate_mm) / 2, 8.0
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_mm:g}mm" height="{height_mm:g}mm" viewBox="0 0 {width_mm:g} {height_mm:g}">',
             f'<rect x="0" y="0" width="{width_mm:g}" height="{height_mm:g}" fill="white"/>',
             f'<rect x="{left:g}" y="{top:g}" width="{plate_mm:g}" height="{plate_mm:g}" fill="white" stroke="black" stroke-width="0.2" stroke-dasharray="1.5 1.5"/>',
             f'<rect x="{left + edge_mm:g}" y="{top + edge_mm:g}" width="{side_mm:g}" height="{side_mm:g}" fill="black"/>']
    for row, line in enumerate(cells):
        for column, cell in enumerate(line):
            if cell == "1":
                parts.append(f'<rect x="{left + edge_mm + column * cell_mm:.4f}" y="{top + edge_mm + row * cell_mm:.4f}" '
                             f'width="{cell_mm:.4f}" height="{cell_mm:.4f}" fill="white"/>')
    text_y = top + plate_mm + 7.0
    check_left = (width_mm - CHECK_MM) / 2
    parts += [f'<text x="{width_mm / 2:g}" y="{text_y:g}" font-family="Arial, sans-serif" font-size="3.2" text-anchor="middle">'
              f'{NAMES[robot_key]}: tool mark, code {number}, {side_mm:g} mm wide. Cut on the dashed line.</text>',
              f'<line x1="{check_left:g}" y1="{text_y + 9:g}" x2="{check_left + CHECK_MM:g}" y2="{text_y + 9:g}" stroke="black" stroke-width="0.3"/>',
              *(f'<line x1="{x:g}" y1="{text_y + 7:g}" x2="{x:g}" y2="{text_y + 11:g}" stroke="black" stroke-width="0.3"/>' for x in (check_left, check_left + CHECK_MM)),
              f'<text x="{width_mm / 2:g}" y="{text_y + 15:g}" font-family="Arial, sans-serif" font-size="3.2" text-anchor="middle">'
              f'This line must measure {CHECK_MM:g} mm: print at 100 %, not fitted to the page.</text>', "</svg>"]
    return "\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.print_marks", description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path, help="folder for the SVG sheets")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    for robot_key in MARK_IDS:
        file = args.out / f"tool_mark_{robot_key}_code{MARK_IDS[robot_key]}_{MARK_SIDE_MM:g}mm.svg"
        file.write_text(sheet(robot_key), encoding="utf-8", newline="\n")
        print(file.resolve())
    print("Print at 100 % on matt paper and check the 50 mm line with a ruler.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
