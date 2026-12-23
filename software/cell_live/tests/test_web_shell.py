"""The frame of the console (CrossPoint look): name and mark, side bar with one own picture per screen, the stop always in view."""

import colorsys
import re
import xml.etree.ElementTree as ET
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
SHELL = (WEB / "css" / "shell.css").read_text(encoding="utf-8")
APP_JS = (WEB / "js" / "app.js").read_text(encoding="utf-8")
DESKTOP_JS = (WEB / "js" / "desktop.js").read_text(encoding="utf-8")
ROUTES = re.findall(r'<a href="#/\w+" data-route="(\w+)"', INDEX)


def served(path: str) -> Path:
    assert path.startswith("/web/"), path
    return WEB / path[len("/web/"):]


def test_the_name_and_the_mark_are_on_the_page_and_no_placeholder_is():
    assert "<title>CrossPoint:" in INDEX and '<div class="brand-name">Cross<b>Point</b></div>' in INDEX
    assert ".brand-name b { font-weight: inherit; color: var(--brand); }" in SHELL  # the second word in the accent colour
    icon = re.search(r'<link rel="icon" type="image/svg\+xml" href="([^"]+)">', INDEX).group(1)
    mark = re.search(r'<img class="brand-mark" src="([^"]+)"', INDEX).group(1)
    for path in (icon, mark):
        assert ET.parse(served(path)).getroot().attrib["aria-label"] == "CrossPoint"
    assert 'href="data:,"' not in INDEX  # the empty icon of before


def is_yellow(red: int, green: int, blue: int) -> bool:
    """Yellow, amber and gold: a hue between orange and lime with real colour in it (greys and whites are not)."""
    hue, saturation, value = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)
    return 35 <= hue * 360 <= 75 and saturation > 0.25 and value > 0.3


def test_no_colour_of_the_console_is_a_yellow():
    """The user, 14 Dec 2026: no yellow signs. Attention is iris (a soft violet); the HARDWARE badge is pale azure."""
    assert is_yellow(0xE6, 0xBB, 0x63) and is_yellow(0xCF, 0x96, 0x1F)  # the two ambers of before are caught
    theme = (WEB / "css" / "theme.css").read_text(encoding="utf-8")
    colours = [tuple(int(found[i:i + 2], 16) for i in (0, 2, 4)) for found in re.findall(r"#([0-9a-f]{6})\b", theme)]
    colours += [tuple(int(part) for part in found) for found in re.findall(r"rgba\((\d+), (\d+), (\d+),", theme)]
    assert len(colours) > 60
    assert [colour for colour in colours if is_yellow(*colour)] == []
    for name in ("--warn", "--warn-lamp", "--warn-on-ink", "--badge"):
        for value in re.findall(rf"{name}: #([0-9a-f]{{6}});", theme):
            red, green, blue = (int(value[i:i + 2], 16) for i in (0, 2, 4))
            assert blue > red and blue > green, f"{name} #{value}"  # violet or azure: blue leads
    from cell_live.control import overlay

    for blue, green, red in (overlay.AREA_BGR, overlay.LINE_BGR, overlay.MARK_BGR):  # what is drawn on the camera picture
        assert not is_yellow(red, green, blue)
    assert ".badge-hardware" in SHELL and "color: var(--badge);" in SHELL and "var(--indigo)" not in SHELL


def test_every_screen_has_its_own_picture_and_a_tooltip():
    assert ROUTES == ["overview", "show", "cell", "run", "vision", "calibration", "logs", "settings", "help"]
    pictures = {}
    for route in ROUTES:
        rule = re.search(rf'\.nav a\[data-route="{route}"\] \{{ --icon: url\("([^"]+)"\); \}}', SHELL)
        assert rule, f"no picture for {route}"
        root = ET.parse(served(rule.group(1))).getroot()
        assert root.attrib["viewBox"] == "0 0 24 24" and len(root) >= 1
        pictures[route] = served(rule.group(1)).read_text(encoding="utf-8")
        assert re.search(rf'data-route="{route}"[^>]*title="[^"]{{12,}}"', INDEX), f"{route} has no tooltip for the narrow side bar"
    assert len(set(pictures.values())) == len(ROUTES)  # nine different pictures
    for button in re.findall(r'data-icon="(\w+)"', INDEX):
        assert f'.side-key[data-icon="{button}"]' in SHELL and (WEB / "assets" / "icons" / f"{button}.svg").is_file()


def test_the_pictures_are_plain_drawings():
    for path in sorted((WEB / "assets" / "icons").glob("*.svg")) + sorted((WEB / "assets" / "brand").glob("*.svg")):
        text = path.read_text(encoding="utf-8")
        assert "<script" not in text and "href=" not in text, path.name
        assert not re.findall(r"https?://(?!www\.w3\.org/2000/svg\")", text), path.name


def test_the_stop_and_the_hardware_badge_are_in_the_header_not_in_the_side_bar():
    header = re.search(r'<header class="topbar">(.*?)</header>', INDEX, flags=re.DOTALL).group(1)
    side = re.search(r'<aside class="sidebar"[^>]*>(.*?)</aside>', INDEX, flags=re.DOTALL).group(1)
    for part in ('id="stop"', "SOFTWARE STOP", "physical emergency stop first", "HARDWARE", 'id="conn"', 'id="cycle"'):
        assert part in header and part not in side, part
    assert 'id="nav"' in side and 'id="theme"' in side and 'id="viewer"' in side
    assert re.search(r"\.topbar \{[^}]*position: fixed", SHELL) and re.search(r"\.rail \{[^}]*position: fixed", SHELL)


def test_the_side_bar_is_wide_or_narrow_and_remembers_the_choice():
    assert ':root[data-side="closed"] { --side-w: 64px; }' in SHELL
    assert re.search(r'@media \(max-width: \d+px\) \{ :root:not\(\[data-side="open"\]\) \{ --side-w: 64px; \} \}', SHELL)
    assert "@container side (max-width: 120px)" in SHELL
    assert 'localStorage.setItem("side", document.documentElement.dataset.side)' in APP_JS
    assert 'document.getElementById("side").addEventListener("click", toggleSide);' in APP_JS


def test_dark_is_the_first_theme_and_one_window_can_ask_for_the_other():
    assert '<html lang="en" data-theme="dark">' in INDEX
    assert 'localStorage.getItem("theme") || "dark"' in APP_JS
    assert 'new URLSearchParams(location.search).get("theme")' in APP_JS


def test_a_screen_comes_in_once_when_it_is_chosen():
    assert APP_JS.count('replay(host, "enter")') == 1
    route = re.search(r"async function route\(\) \{(.*?)\n\}", APP_JS, flags=re.DOTALL).group(1)
    assert 'replay(host, "enter")' in route
    layout = (WEB / "css" / "layout.css").read_text(encoding="utf-8")
    assert re.search(r"\.screen-host\.enter \{ animation: screen-in [\d.]+s var\(--ease\) 1; \}", layout)  # once, never in a loop


def test_the_desktop_window_is_optional_for_the_page():
    assert "mountDesktop();" in APP_JS
    assert "window.pywebview" in DESKTOP_JS and "pywebviewready" in DESKTOP_JS
    for call in ("app_info()", "open_viewer()", "toggle_fullscreen()"):
        assert f"api.{call}" in DESKTOP_JS
    second = re.search(r'<button id="second" class="([^"]+)"', INDEX).group(1)
    assert "hidden" in second.split()  # shown only by desktop.js, when the window offers it
