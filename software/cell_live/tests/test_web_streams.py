"""The page's live pictures (js/streams.js). A live picture is one request that never ends, and a browser allows six
requests to one server. On 14 Dec 2026 at the cell five pictures left over from the Live and Vision screens and the
event stream used all six: the Run screen stayed at "Checking the gate" and every other request of the page waited.
Measured the same day in headless Edge with a stand-in server and this file's helper: six pictures only taken off
the page kept six requests open and the next request did not arrive within 16 s; ended by name, none stayed open."""

import re
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "web" / "js"
FILES = {path.name: path.read_text(encoding="utf-8") for path in JS.glob("*.js")}
STREAMS = ("/api/camera.mjpg", "/api/depth.mjpg")


def test_every_live_picture_is_made_by_the_helper_and_ended_by_name():
    helper = FILES["streams.js"]
    assert "export function livePicture(path, alt)" in helper and "export function endPicture(picture)" in helper
    assert re.search(r"picture\.src = NOTHING;\s+picture\.remove\(\);", helper)  # a new source ends the request; taking it off the page does not
    for name, text in FILES.items():
        for stream in STREAMS:
            for line in (line for line in text.splitlines() if stream in line and not line.lstrip().startswith("//")):
                assert name in ("vision.js", "depth.js") and f'livePicture("{stream}"' in line, f"{name}: {line.strip()}"
        assert not re.search(r'h\("img",\s*\{\s*src:\s*`/api/', text), f"{name} makes a live picture without the helper"


def test_a_panel_ends_its_picture_before_a_new_one_when_the_camera_stops_and_when_it_is_closed():
    for name, stream in (("vision.js", STREAMS[0]), ("depth.js", STREAMS[1])):
        text = FILES[name]
        assert 'import { endPicture, livePicture } from "./streams.js";' in text
        made = text.index(f'livePicture("{stream}"')
        assert "stream = endPicture(stream);" in text[made - 120:made], f"{name}: the picture before is ended first"
        assert re.search(r"function close\(\) \{\s+closed = true;(\s+streaming = false;)?\s+stream = endPicture\(stream\);\s+\}", text), name
        assert "if (closed) return;" in text, f"{name}: an answer that comes after the screen was left starts no picture"
        assert text.count("stream = endPicture(stream);") >= 2 + (name == "vision.js")


def test_the_screens_with_live_pictures_close_both_panels_when_they_are_left():
    for name in ("show.js", "vision.js"):
        leaving = [line for line in FILES[name].splitlines() if line.strip().startswith("return () =>")]
        assert leaving and "camera.close(); depth.close();" in leaving[-1], f"{name}: {leaving[-1:]}"
    users = sorted(name for name, text in FILES.items() if "cameraPanel(" in text or "depthPanel(" in text)
    assert users == ["depth.js", "show.js", "vision.js"]  # a new screen with a live picture needs its own close
