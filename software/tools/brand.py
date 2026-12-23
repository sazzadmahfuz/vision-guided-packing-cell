"""The CrossPoint brand files, drawn by this code (original work of the project; nothing is copied).

    python -m tools.brand            writes the files below (from software/)

The name is the team's own: CrossPoint Product Factory was the made-up customer of Robotics Project 1 (autumn 2026),
and the console of Project 2 carries it on (the user, 14 Dec 2026). The mark: two lines that cross, open in the
middle, and one point where they meet. The point is the place the camera gives an arm; the two lines are the two
robots' ways to it. Falling line azure, rising line cyan, the point white.

  cell_live/web/assets/brand/crosspoint-mark.svg         the mark alone, for dark ground
  cell_live/web/assets/brand/crosspoint-mark-light.svg   the mark alone, for light ground
  cell_live/web/assets/brand/crosspoint-logo.svg         mark and name (primary logo, dark ground)
  cell_live/web/assets/brand/crosspoint-logo-light.svg   mark and name, light ground
  cell_live/web/assets/brand/crosspoint-icon.svg         the mark on its tile (application icon)
  cell_live/web/assets/brand/crosspoint-icon-1024.png, -256.png
  cell_desktop/assets/crosspoint.ico                     16 to 256 px, for the program, the installer and the shortcuts

Pillow draws the PNG and ICO files (imported only here, lazily). The SVG files need nothing.
"""

from __future__ import annotations

import argparse
import base64
from pathlib import Path

SOFTWARE = Path(__file__).resolve().parents[1]
WEB_BRAND = SOFTWARE / "cell_live" / "web" / "assets" / "brand"
DESKTOP_ASSETS = SOFTWARE / "cell_desktop" / "assets"
NAME_FONT = SOFTWARE / "cell_live" / "web" / "assets" / "fonts" / "space-grotesk-latin-700-normal.woff2"

NAME, NAME_FIRST, NAME_SECOND = "CrossPoint", "Cross", "Point"  # the second word carries the accent colour
AZURE, CYAN = "#3d8bff", "#38d3ee"  # the falling line and the rising line (theme.css: --azure, --cyan)
POINT_ON_DARK, POINT_ON_LIGHT = "#f2f6ff", "#0e1626"  # the point, and the first word of the name
ACCENT_ON_DARK, ACCENT_ON_LIGHT = "#74b3ff", "#1f66d6"  # the second word of the name (theme.css: --accent)
TILE_TOP, TILE_BOTTOM, TILE_EDGE = "#16223a", "#070b14", "#2b3b5c"
GLOW_OPACITY = 0.34  # of the azure light behind the mark on the tile
CENTRE = 32.0  # the mark's own drawing area is 64 x 64
ARM_FROM, ARM_TO = 13.0, 26.5  # along its line: where an arm begins and ends, counted from the middle
ARM_WIDTH = 7.5
POINT_RADIUS = 6.0
DIAGONAL = 2 ** -0.5
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def arms() -> list[tuple[tuple[float, float], tuple[float, float], str]]:
    """The four arms as (inner end, outer end, colour): the falling line first, then the rising one."""
    found = []
    for dx, dy, colour in ((-1, -1, AZURE), (1, 1, AZURE), (-1, 1, CYAN), (1, -1, CYAN)):
        inner = (round(CENTRE + dx * ARM_FROM * DIAGONAL, 2), round(CENTRE + dy * ARM_FROM * DIAGONAL, 2))
        outer = (round(CENTRE + dx * ARM_TO * DIAGONAL, 2), round(CENTRE + dy * ARM_TO * DIAGONAL, 2))
        found.append((inner, outer, colour))
    return found


def mark_parts(point_colour: str) -> str:
    """The mark as SVG elements, in its own 64 x 64 area."""
    lines = "".join(f'<path d="M{x0:g} {y0:g} L{x1:g} {y1:g}" fill="none" stroke="{colour}" stroke-width="{ARM_WIDTH:g}" '
                    'stroke-linecap="round"/>' for (x0, y0), (x1, y1), colour in arms())
    return f'{lines}<circle cx="{CENTRE:g}" cy="{CENTRE:g}" r="{POINT_RADIUS:g}" fill="{point_colour}"/>'


def mark_svg(point_colour: str = POINT_ON_DARK) -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="{NAME}">{mark_parts(point_colour)}</svg>\n'


def icon_svg() -> str:
    """The application icon: the mark on a dark tile with round corners and a quiet azure light behind it."""
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" role="img" aria-label="' + NAME + '">'
            f'<defs><linearGradient id="tile" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{TILE_TOP}"/>'
            f'<stop offset="1" stop-color="{TILE_BOTTOM}"/></linearGradient>'
            f'<radialGradient id="glow"><stop offset="0" stop-color="{AZURE}" stop-opacity="{GLOW_OPACITY:g}"/>'
            f'<stop offset="1" stop-color="{AZURE}" stop-opacity="0"/></radialGradient></defs>'
            f'<rect x="4" y="4" width="248" height="248" rx="56" fill="url(#tile)" stroke="{TILE_EDGE}" stroke-width="2"/>'
            '<circle cx="128" cy="128" r="104" fill="url(#glow)"/>'
            f'<g transform="translate(48 48) scale(2.5)">{mark_parts(POINT_ON_DARK)}</g></svg>\n')


def logo_svg(text_colour: str, accent_colour: str) -> str:
    """Mark and name. The name's font travels inside the file, so the logo looks the same everywhere."""
    font = base64.b64encode(NAME_FONT.read_bytes()).decode("ascii")
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 316 64" role="img" aria-label="' + NAME + '">'
            f'<defs><style>@font-face{{font-family:"CrossPoint Name";font-weight:700;src:url(data:font/woff2;base64,{font}) format("woff2")}}</style></defs>'
            f'{mark_parts(text_colour)}'
            '<text x="78" y="45" font-family="\'CrossPoint Name\', \'Segoe UI\', Arial, sans-serif" font-weight="700" font-size="38" '
            f'letter-spacing="-0.8"><tspan fill="{text_colour}">{NAME_FIRST}</tspan><tspan fill="{accent_colour}">{NAME_SECOND}</tspan></text></svg>\n')


def _rgb(colour: str) -> tuple[int, int, int]:
    return tuple(int(colour[index:index + 2], 16) for index in (1, 3, 5))  # type: ignore[return-value]


def icon_image(size: int):
    """The application icon as a Pillow image, size x size px, drawn four times larger and scaled down."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter  # lazy: only this tool needs Pillow

    big = size * 4
    top, bottom = _rgb(TILE_TOP), _rgb(TILE_BOTTOM)
    shade = Image.new("RGBA", (big, big))
    rows = ImageDraw.Draw(shade)
    for y in range(big):
        share = y / max(1, big - 1)
        rows.line([(0, y), (big, y)], fill=(*(round(top[k] + (bottom[k] - top[k]) * share) for k in range(3)), 255))
    mask = Image.new("L", (big, big), 0)
    edge = big * 4 / 256
    ImageDraw.Draw(mask).rounded_rectangle((edge, edge, big - edge, big - edge), radius=big * 56 / 256, fill=255)
    tile = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    tile.paste(shade, (0, 0), mask)
    glow = Image.new("RGBA", (big, big), (*_rgb(AZURE), 0))
    reach = big * 62 / 256
    ImageDraw.Draw(glow).ellipse((big / 2 - reach, big / 2 - reach, big / 2 + reach, big / 2 + reach), fill=(*_rgb(AZURE), round(255 * GLOW_OPACITY)))
    glow = glow.filter(ImageFilter.GaussianBlur(big * 26 / 256))
    glow.putalpha(ImageChops.multiply(glow.getchannel("A"), mask))
    tile = Image.alpha_composite(tile, glow)
    draw = ImageDraw.Draw(tile)
    draw.rounded_rectangle((edge, edge, big - edge, big - edge), radius=big * 56 / 256, outline=(*_rgb(TILE_EDGE), 255), width=max(1, round(big * 2 / 256)))
    scale, shift = big * 2.5 / 256, big * 48 / 256
    place = lambda point: (shift + point[0] * scale, shift + point[1] * scale)  # noqa: E731 (short local helper)
    half = ARM_WIDTH * scale / 2
    for inner, outer, colour in arms():
        ends = [place(inner), place(outer)]
        draw.line(ends, fill=(*_rgb(colour), 255), width=round(half * 2))
        for x, y in ends:  # round ends
            draw.ellipse((x - half, y - half, x + half, y + half), fill=(*_rgb(colour), 255))
    (x, y), radius = place((CENTRE, CENTRE)), POINT_RADIUS * scale
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=(*_rgb(POINT_ON_DARK), 255))
    return tile.resize((size, size), Image.LANCZOS)


def svg_files() -> dict[str, str]:
    return {"crosspoint-mark.svg": mark_svg(POINT_ON_DARK), "crosspoint-mark-light.svg": mark_svg(POINT_ON_LIGHT),
            "crosspoint-icon.svg": icon_svg(), "crosspoint-logo.svg": logo_svg(POINT_ON_DARK, ACCENT_ON_DARK),
            "crosspoint-logo-light.svg": logo_svg(POINT_ON_LIGHT, ACCENT_ON_LIGHT)}


def write_all(web_dir: Path = WEB_BRAND, desktop_dir: Path = DESKTOP_ASSETS) -> list[Path]:
    web_dir.mkdir(parents=True, exist_ok=True)
    desktop_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in svg_files().items():
        (web_dir / name).write_text(text, encoding="utf-8", newline="\n")
        written.append(web_dir / name)
    for size in (1024, 256):
        icon_image(size).save(web_dir / f"crosspoint-icon-{size}.png")
        written.append(web_dir / f"crosspoint-icon-{size}.png")
    icon_image(256).save(desktop_dir / "crosspoint.ico", sizes=[(size, size) for size in ICO_SIZES])
    written.append(desktop_dir / "crosspoint.ico")
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.brand", description="Write the CrossPoint logo and icon files.")
    parser.add_argument("--web", type=Path, default=WEB_BRAND, help="folder for the SVG and PNG files")
    parser.add_argument("--desktop", type=Path, default=DESKTOP_ASSETS, help="folder for the .ico file")
    args = parser.parse_args(argv)
    for path in write_all(args.web, args.desktop):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
