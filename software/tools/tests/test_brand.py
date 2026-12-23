"""The CrossPoint logo and icon files: drawn by tools/brand.py, complete, and the saved files are what it draws."""

import xml.etree.ElementTree as ET

import pytest

from tools import brand

SVG = "{http://www.w3.org/2000/svg}"


def rgb(colour):
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def test_the_mark_is_two_lines_that_cross_and_one_point_where_they_meet():
    root = ET.fromstring(brand.mark_svg())
    assert root.attrib["viewBox"] == "0 0 64 64" and root.attrib["aria-label"] == "CrossPoint"
    arms = root.findall(f"{SVG}path")
    assert [arm.attrib["stroke"] for arm in arms] == [brand.AZURE, brand.AZURE, brand.CYAN, brand.CYAN]
    point = root.findall(f"{SVG}circle")
    assert len(point) == 1 and (float(point[0].attrib["cx"]), float(point[0].attrib["cy"])) == (brand.CENTRE, brand.CENTRE)
    (a_in, a_out, _), (b_in, b_out, _), (c_in, c_out, _), (d_in, d_out, _) = brand.arms()
    mirror = lambda p: (round(2 * brand.CENTRE - p[0], 2), round(2 * brand.CENTRE - p[1], 2))  # noqa: E731
    assert mirror(a_in) == b_in and mirror(a_out) == b_out and mirror(c_in) == d_in and mirror(c_out) == d_out  # each line is straight
    assert a_out[0] < brand.CENTRE and a_out[1] < brand.CENTRE and c_out[0] < brand.CENTRE and c_out[1] > brand.CENTRE  # one falls, one rises
    assert brand.ARM_FROM - brand.ARM_WIDTH / 2 > brand.POINT_RADIUS + 2  # the lines stay open around the point
    assert brand.ARM_TO * brand.DIAGONAL + brand.ARM_WIDTH / 2 < brand.CENTRE  # and inside the drawing area


def test_the_logo_carries_the_name_in_two_colours_and_its_own_font():
    text = brand.logo_svg(brand.POINT_ON_DARK, brand.ACCENT_ON_DARK)
    root = ET.fromstring(text)
    words = root.find(f"{SVG}text").findall(f"{SVG}tspan")
    assert "".join(word.text for word in words) == "CrossPoint" == brand.NAME
    assert [word.attrib["fill"] for word in words] == [brand.POINT_ON_DARK, brand.ACCENT_ON_DARK]
    assert "data:font/woff2;base64," in text and "http" not in text.replace('xmlns="http://www.w3.org/2000/svg"', "")


def test_no_brand_colour_is_a_yellow():
    """The user, 14 Dec 2026: no yellow in the software. A yellow has much red and green and little blue."""
    for colour in (brand.AZURE, brand.CYAN, brand.POINT_ON_DARK, brand.POINT_ON_LIGHT, brand.ACCENT_ON_DARK,
                   brand.ACCENT_ON_LIGHT, brand.TILE_TOP, brand.TILE_BOTTOM, brand.TILE_EDGE):
        red, green, blue = rgb(colour)
        assert blue >= min(red, green), colour


def test_the_saved_svg_files_are_what_the_tool_draws():
    saved = {path.name: path.read_text(encoding="utf-8") for path in brand.WEB_BRAND.glob("*.svg")}
    assert saved == brand.svg_files()
    assert sorted(saved) == ["crosspoint-icon.svg", "crosspoint-logo-light.svg", "crosspoint-logo.svg",
                             "crosspoint-mark-light.svg", "crosspoint-mark.svg"]


def test_the_start_screen_of_the_window_shows_the_same_mark():
    splash = (brand.DESKTOP_ASSETS / "splash.html").read_text(encoding="utf-8")
    assert brand.mark_parts(brand.POINT_ON_DARK) in splash and "Cross<span>Point</span>" in splash


def test_every_brand_file_is_written_and_the_ico_has_all_sizes(tmp_path):
    image = pytest.importorskip("PIL.Image")
    written = brand.write_all(tmp_path / "web", tmp_path / "desktop")
    assert sorted(path.name for path in written) == [
        "crosspoint-icon-1024.png", "crosspoint-icon-256.png", "crosspoint-icon.svg", "crosspoint-logo-light.svg", "crosspoint-logo.svg",
        "crosspoint-mark-light.svg", "crosspoint-mark.svg", "crosspoint.ico"]
    with image.open(tmp_path / "desktop" / "crosspoint.ico") as icon:
        assert sorted(icon.info["sizes"]) == [(size, size) for size in brand.ICO_SIZES]
    with image.open(tmp_path / "web" / "crosspoint-icon-1024.png") as big:
        assert big.size == (1024, 1024) and big.mode == "RGBA"
        assert big.getpixel((2, 2))[3] == 0  # outside the round corner: clear
        assert big.getpixel((512, 512))[:3] == rgb(brand.POINT_ON_DARK)  # the point in the middle
        red, green, blue = big.getpixel((372, 372))[:3]  # on the falling line: azure
        assert blue > 200 and blue > red + 100


def test_the_program_icon_and_the_png_files_are_in_the_repository():
    assert (brand.DESKTOP_ASSETS / "crosspoint.ico").stat().st_size > 5000
    for name in ("crosspoint-icon-1024.png", "crosspoint-icon-256.png"):
        assert (brand.WEB_BRAND / name).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert not list(brand.WEB_BRAND.glob("celldeck*")) and not list(brand.DESKTOP_ASSETS.glob("celldeck*"))  # the name before
