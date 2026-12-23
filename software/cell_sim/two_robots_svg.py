"""Hand-written SVG of python -m cell_sim.two_robots: one box per strategy as a timeline (standard library only).

Lanes per strategy: M1 Pro, Nova 2 and the box zone (who holds it). Width 1200 px; times in s along x.
"""

from __future__ import annotations

import math
from xml.sax.saxutils import escape

# SETTING: picture layout, not measured
WIDTH_PX, LEFT_PX, RIGHT_PX = 1200, 110, 40
HEADER_PX, PANEL_PX, LANE_PX, LANE_GAP_PX, FOOTER_PX = 188, 140, 26, 4, 96
TICK_S = 5  # one grid line every 5 s
CHAR_WIDTH_PX, LEGEND_CHAR_WIDTH_PX, LABEL_PAD_PX, SWATCH_STEP_PX, LEGEND_GAP_PX = 6.6, 6.4, 8, 28, 22
LANES = ("M1 Pro", "Nova 2", "box zone")
INK, INK_SOFT, SURFACE, GRID = "#0b0b0b", "#52514e", "#fcfcfb", "#e4e3df"
FILLS = {  # kind -> (fill, fill opacity)
    "M1 Pro": ("#2a78d6", 1.0), "Nova 2": ("#eb6834", 1.0),
    "away M1 Pro": ("#2a78d6", 0.4), "away Nova 2": ("#eb6834", 0.4),
    "move": ("#b5b4ae", 1.0), "wait": ("#ecebe7", 1.0), "handover": ("#8a8984", 1.0),
    "not allowed": ("url(#hatch)", 1.0),
}
LEGEND = (
    ("M1 Pro", "M1 Pro working"), ("Nova 2", "Nova 2 working"),
    ("away M1 Pro", "light: part away from the box"), ("move", "park move"),
    ("wait", "waiting or parked"), ("handover", "handover of the box zone"), ("not allowed", "both over the box: NOT ALLOWED"),
)
FOOTER = (
    "Park over_box_slot (349.6, 38.7, z 174.1 mm, used in V1): no two-robot time. Every M1 Pro pick call begins and ends with a move",
    "above the box slot without asking whether the box zone is free (no lock), so the Nova 2 cannot be let in safely. The clear_of_box",
    "pose is not chosen (CONFIRM: the home pose is a candidate); parking there changes the robot motion and needs the user's request",
    "and the teacher's approval. No Nova 2 motion was run. m1_alone is built from the V1 means, so it is no check of V1.",
)


def _text(x: float, y: float, words: str, size_px: int = 13, weight: str = "normal", anchor: str = "start",
          colour: str = INK) -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size_px}" font-weight="{weight}" text-anchor="{anchor}" '
            f'fill="{colour}">{escape(words)}</text>')


def _bar(x_px: float, y_px: float, width_px: float, kind: str, label: str) -> list[str]:
    fill, opacity = FILLS[kind]
    inset_px = 1.0 if width_px > 3 else 0.0  # 2 px surface gap between neighbouring bars
    parts = [f'<rect x="{x_px + inset_px:.1f}" y="{y_px:.1f}" width="{max(width_px - 2 * inset_px, 0.5):.1f}" '
             f'height="{LANE_PX}" rx="3" fill="{fill}" fill-opacity="{opacity}"/>']
    if len(label) * CHAR_WIDTH_PX + LABEL_PAD_PX < width_px:
        if kind == "not allowed":
            label_width_px = len(label) * CHAR_WIDTH_PX + LABEL_PAD_PX + 4
            parts.append(f'<rect x="{x_px + (width_px - label_width_px) / 2:.1f}" y="{y_px + 5:.1f}" '
                         f'width="{label_width_px:.1f}" height="{LANE_PX - 10}" fill="{SURFACE}"/>')
        parts.append(_text(x_px + width_px / 2, y_px + LANE_PX / 2 + 4, label, 12, anchor="middle"))
    return parts


def _legend(y_px: float) -> list[str]:
    parts, x_px = [], LEFT_PX
    for kind, words in LEGEND:
        fill, opacity = FILLS[kind]
        if x_px + SWATCH_STEP_PX + len(words) * LEGEND_CHAR_WIDTH_PX > WIDTH_PX - RIGHT_PX:
            x_px, y_px = LEFT_PX, y_px + 20
        parts.append(f'<rect x="{x_px}" y="{y_px - 11}" width="22" height="14" rx="3" fill="{fill}" fill-opacity="{opacity}"/>')
        parts.append(_text(x_px + SWATCH_STEP_PX, y_px, words, 12, colour=INK_SOFT))
        x_px += SWATCH_STEP_PX + len(words) * LEGEND_CHAR_WIDTH_PX + LEGEND_GAP_PX
    return parts


def _panel(top_px: float, heading: str, segments: list, px_per_s: float, axis_end_s: int) -> list[str]:
    parts = [_text(LEFT_PX, top_px + 14, heading, 13, "bold")]
    lanes_top_px = top_px + 24
    lanes_bottom_px = lanes_top_px + len(LANES) * (LANE_PX + LANE_GAP_PX)
    for tick_s in range(0, axis_end_s + 1, TICK_S):
        x_px = LEFT_PX + tick_s * px_per_s
        parts.append(f'<line x1="{x_px:.1f}" y1="{lanes_top_px - 2}" x2="{x_px:.1f}" y2="{lanes_bottom_px:.1f}" '
                     f'stroke="{GRID}" stroke-width="1"/>')
        parts.append(_text(x_px, lanes_bottom_px + 13, f"{tick_s} s", 11, anchor="middle", colour=INK_SOFT))
    for row, lane in enumerate(LANES):
        y_px = lanes_top_px + row * (LANE_PX + LANE_GAP_PX)
        parts.append(_text(LEFT_PX - 10, y_px + LANE_PX / 2 + 4, lane, 13, anchor="end"))
        for segment in (s for s in segments if s.lane == lane and s.end_s > s.start_s):
            x_px = LEFT_PX + segment.start_s * px_per_s
            parts += _bar(x_px, y_px, (segment.end_s - segment.start_s) * px_per_s, segment.kind, segment.text)
    return parts


def render_svg(panels: list[tuple[str, float, list]], input_lines: list[str]) -> str:
    """panels: (heading, s of picks and lid, segments) per strategy; input_lines: the inputs and what is not counted."""
    axis_end_s = int(math.ceil(max(total_s for _, total_s, _ in panels) / TICK_S) * TICK_S)
    px_per_s = (WIDTH_PX - LEFT_PX - RIGHT_PX) / axis_end_s
    height_px = HEADER_PX + len(panels) * PANEL_PX + FOOTER_PX
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH_PX}" height="{height_px}" '
        f'viewBox="0 0 {WIDTH_PX} {height_px}" font-family="Segoe UI, Arial, sans-serif">',
        "<title>SIMULATION, assumed parameters: picks and lid of one box with the M1 Pro and a Nova 2</title>",
        '<defs><pattern id="hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        f'<rect width="8" height="8" fill="{SURFACE}"/><line x1="0" y1="0" x2="0" y2="8" stroke="{INK_SOFT}" stroke-width="3"/>'
        "</pattern></defs>",
        f'<rect width="{WIDTH_PX}" height="{height_px}" fill="{SURFACE}"/>',
        _text(LEFT_PX, 34, "SIMULATION, assumed parameters: picks and lid of one box, M1 Pro and Nova 2 (timing only)", 20, "bold"),
        _text(LEFT_PX, 58, "One box per strategy, park clear_of_box (not chosen). Not a hardware result.", 14, colour=INK_SOFT),
    ]
    parts += [_text(LEFT_PX, 80 + 20 * n, line, 13, colour=INK_SOFT) for n, line in enumerate(input_lines)]
    parts += _legend(HEADER_PX - 36)
    for n, (heading, _, segments) in enumerate(panels):
        parts += _panel(HEADER_PX + n * PANEL_PX, heading, segments, px_per_s, axis_end_s)
    footer_top_px = HEADER_PX + len(panels) * PANEL_PX + 10
    parts += [_text(LEFT_PX, footer_top_px + 20 * n, line, 13) for n, line in enumerate(FOOTER)]
    parts.append("</svg>")
    return "\n".join(parts) + "\n"
