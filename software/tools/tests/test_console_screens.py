"""The screenshot tool and its fixed test data: offline, no browser, no robot, no camera."""

import datetime
import json
import time
import urllib.request
from pathlib import Path

import pytest

from cell_live import api_routes
from cell_live.analysis.run_progress import PROGRESS_KEYS
from cell_live.api_routes import handle_get
from cell_live.checks import build_checks, relay_do3
from cell_live.control import depth_stream
from cell_live.control.depth_stream import QUALITY_KEYS
from cell_live.control.runlog import COLUMNS
from cell_live.server import WEB_DIR
from cell_live.status import STATES
from cell_live.tests.web_fakes import Served
from tools import console_fakes, console_screens
from tools.console_fakes import fixed_checks, fixed_depth_heights, fixed_results, screen_config, screen_context

NEEDED_IDS = {"dobot_dashboard", "dobot_feedback", "object_belt_do3", "object_belt_dir", "object_belt_power", "camera",
              "vision_model", "calibration", "robodk", "box_belt_nano", "nova_feedback", "nova_readiness"}


def strict_get(ctx, path):
    code, body = handle_get(ctx, path)
    assert code == 200
    return json.loads(json.dumps(body, allow_nan=False))  # the server's default=str would hide a non-JSON value


@pytest.fixture
def ctx(tmp_path):
    with fixed_depth_heights():
        yield screen_context(tmp_path)


def test_every_real_check_has_a_fixed_result_with_the_real_name():
    config = screen_config()
    real = build_checks(config)
    assert NEEDED_IDS <= {check.id for check in real}
    fixed = fixed_checks(real, fixed_results(config))
    assert [(check.id, check.name, check.interval_s) for check in fixed] == [(c.id, c.name, c.interval_s) for c in real]
    assert all(check.result.state in STATES and check.result.detail.startswith("[fixed test data] ") for check in fixed)


def test_a_check_without_a_fixed_result_stops_the_tool():
    config = screen_config()
    real = build_checks(config) + [type("NewCheck", (), {"id": "new_device", "name": "New", "interval_s": 1.0})()]
    with pytest.raises(KeyError, match="new_device"):
        fixed_checks(real, fixed_results(config))


def test_the_mix_of_states_is_the_one_the_pictures_describe():
    results = fixed_results(screen_config())
    assert results["box_belt_nano"][0] == "NOT_OBSERVABLE" and "UNO is not connected" in results["box_belt_nano"][1]
    assert results["nova_feedback"][0] == "NOT_OBSERVABLE" and "192.168.5.x" in results["nova_feedback"][1]
    assert results["nova_readiness"][0] == "WARN"
    assert sum(state == "OK" for state, _detail, _data in results.values()) == len(results) - 3


def test_the_belt_and_readiness_texts_are_the_real_checks_words_for_a_picking_run():
    config = screen_config()
    results = fixed_results(config)
    meanings = {"object_belt_do3": "DO3 commanded ON (belt should be stopped)",  # the run stops the belt to pick
                "object_belt_dir": "DO4 commanded ON (forward: objects move towards the robot)",
                "object_belt_power": "DO16 commanded ON (the level that enables the belt)"}
    for check_id, words in meanings.items():
        assert results[check_id][1] == f"{words}; {relay_do3.NOT_PROOF}", (check_id, results[check_id][1])
    readiness = next(check for check in build_checks(config) if check.id == "nova_readiness").run()
    assert results["nova_readiness"][:2] == (readiness.state, readiness.detail)
    assert "(still CONFIRM)" not in readiness.detail  # a value that is not set is named alone


def test_the_run_reply_has_progress_from_the_test_log(ctx):
    body = strict_get(ctx, "/api/run")
    assert body["state"] == "PICK_PLACE" and (body["box"], body["boxes"]) == (2, 3)
    progress = body["progress"]
    assert progress is not None and set(progress) == set(PROGRESS_KEYS)
    assert progress["boxes_done"] == 1 and progress["last_box_s"] == 61.2 and progress["current_box_s"] > 0
    with open(body["run_log"], encoding="utf-8") as log:
        assert "TEST DATA" in log.readline()


def test_the_run_events_are_the_rows_of_the_test_log(ctx):
    body = strict_get(ctx, "/api/run")
    events = body["events"]
    assert all(tuple(row) == COLUMNS and all(isinstance(text, str) for text in row.values()) for row in events)
    assert len(events) == len(Path(body["run_log"]).read_text(encoding="utf-8").splitlines()) - 2  # test line and header
    pick, newest = events[-2:]  # the texts control/cycle_steps.py and control/runlog.py write
    assert (pick["event"], newest["event"]) == ("pick candy 1/2: red candy, turn +0 deg", "port 29999")
    entered = [row for row in events if row["event"].startswith("enter ")][-1]
    assert (newest["box"], newest["state"], entered["event"]) == (str(body["box"]), body["state"], f"enter {body['step']}")
    assert body["step_elapsed_s"] == round(float(newest["time_s"]) - float(entered["time_s"]), 1)


def test_the_vision_reply_has_the_depth_keys_and_the_gates_frame_limit(ctx):
    body = strict_get(ctx, "/api/vision")
    assert body["counts"] == {"card": 1, "candy": 2, "box": 1, "lid": 1}
    assert set(body["depth_quality"]) == set(QUALITY_KEYS) and body["depth_quality"]["state"] == "OK"
    assert isinstance(body["frame_max_age_s"], float)
    assert body["depth"]["available"] is True
    heights = {row["type"]: (row["height_mm"], row["height_note"]) for row in body["detections"]}
    assert isinstance(heights["card"][0], float) and isinstance(heights["candy"][0], float)
    assert heights["box"] == (None, "measured only on the object belt (CONFIRM)") == heights["lid"]


def test_the_components_reply_lists_every_fixed_check(ctx):
    for check_id in ctx.poller.checks:
        ctx.poller.check_now(check_id)
    components = strict_get(ctx, "/api/components")["components"]
    assert {component["id"] for component in components} == {check.id for check in build_checks(screen_config())}
    assert all(component["state"] != "UNKNOWN" for component in components)


def test_with_a_usb_camera_there_is_no_depth_picture_and_no_heights(tmp_path):
    with console_screens.depth_patch("usb"):  # what main() does for --camera usb
        ctx = screen_context(tmp_path, "usb")
        body = strict_get(ctx, "/api/vision")
    assert not hasattr(ctx.vision.session.source(), "depth_picture")  # as a real usb source
    assert body["depth"]["available"] is False and body["depth_quality"] is None
    assert all(row["height_mm"] is None for row in body["detections"])


def test_the_tool_patches_the_depth_heights_only_for_the_realsense():
    with console_screens.depth_patch("usb"):
        assert api_routes.depth_view is depth_stream.depth_view
    with console_screens.depth_patch("realsense"):
        assert api_routes.depth_view is console_fakes.fixed_depth_view
    assert api_routes.depth_view is depth_stream.depth_view


def test_the_depth_patch_is_undone_after_use_and_after_an_error():
    with fixed_depth_heights():
        assert api_routes.depth_view is console_fakes.fixed_depth_view
    assert api_routes.depth_view is depth_stream.depth_view
    with pytest.raises(RuntimeError), fixed_depth_heights():
        raise RuntimeError("stop inside")
    assert api_routes.depth_view is depth_stream.depth_view


def test_the_file_name_says_test_fakes():
    name = console_screens.screen_file_name("show", datetime.date(2026, 11, 29))
    assert name == "console_show_TEST_FAKES_not_the_cell_29nov.png" and "TEST_FAKES" in name
    tagged = console_screens.screen_file_name("show", datetime.date(2026, 11, 30), "viewer")
    assert tagged == "console_show_viewer_TEST_FAKES_not_the_cell_30nov.png"


@pytest.mark.parametrize("bad", ["a/b", "a\\b", "..", "two words", "x" * 21])
def test_a_tag_that_is_not_one_short_word_is_refused(bad, tmp_path, capsys):
    with pytest.raises(SystemExit):
        console_screens.parse_args(["--out", str(tmp_path), "--tag", bad])
    assert "--tag must be one word" in capsys.readouterr().err


@pytest.mark.parametrize("options, start", [([], "console_show_TEST_FAKES_"), (["--tag", "viewer"], "console_show_viewer_TEST_FAKES_")])
def test_the_command_names_the_picture_with_the_tag(options, start, monkeypatch, tmp_path):
    names = []
    monkeypatch.setattr(console_screens, "find_browser", lambda: Path("no-browser.exe"))
    monkeypatch.setattr(console_screens, "take_checked_screen",
                        lambda _server, _browser, _url, out_file, _settle_s, _window_px: names.append(out_file.name) or "")
    assert console_screens.main(["--out", str(tmp_path), "--screens", "show", *options]) == 0
    assert len(names) == 1 and names[0].startswith(start)


def test_the_wrapper_adds_one_hidden_settle_picture_before_the_body_end():
    page = console_screens.wrap_page(b"<html><body><p>x</p></body></html>")
    assert page.count(console_screens.SETTLE_PATH.encode()) == 1 and b" hidden" in page
    assert page.index(console_screens.SETTLE_PATH.encode()) < page.index(b"</body>")
    assert b'loading="lazy"' not in page  # a lazy picture would not hold the load event


def test_the_wrapped_console_page_says_test_data_and_not_hardware():
    page = console_screens.wrap_page((WEB_DIR / "index.html").read_bytes())
    assert f">{console_screens.TEST_BADGE}</span>".encode() in page and b"(TEST DATA)</title>" in page
    assert b">HARDWARE<" not in page and b"(HARDWARE)" not in page


@pytest.mark.parametrize("bad", ["-1", "nan", "inf", "60"])
def test_a_settle_time_out_of_range_is_refused(bad, tmp_path, capsys):
    with pytest.raises(SystemExit):
        console_screens.parse_args(["--out", str(tmp_path), "--settle-s", bad])
    assert "--settle-s must be from 0 to" in capsys.readouterr().err


def test_the_viewer_flag_opens_the_screen_as_the_projector_does(tmp_path):
    assert console_screens.screen_url("http://127.0.0.1:1", "show") == "http://127.0.0.1:1/#/show"
    assert console_screens.screen_url("http://127.0.0.1:1", "show", True) == "http://127.0.0.1:1/?viewer=1#/show"
    assert console_screens.parse_args(["--out", str(tmp_path), "--viewer"]).viewer is True


def read(url):
    with urllib.request.urlopen(url, timeout=10) as reply:
        return reply.read()


def test_only_the_tools_server_wraps_the_page_and_delays_the_settle_picture(tmp_path):
    settle_s = 0.3
    with fixed_depth_heights():
        context = screen_context(tmp_path)
        server = console_screens.start_server(context, settle_s)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            wrapped = read(base + "/?viewer=1")
            assert console_screens.SETTLE_PATH.encode() in wrapped and b">HARDWARE<" not in wrapped
            start_s = time.monotonic()
            assert read(base + console_screens.SETTLE_PATH).startswith(b"GIF89a")
            assert time.monotonic() - start_s >= settle_s
            assert len(read(base + "/api/camera.mjpg").split(b"--frame")) - 1 == console_fakes.FRAMES_PER_STREAM  # it ends
            assert read(base + "/api/depth.mjpg").count(b"--frame") == console_fakes.FRAMES_PER_STREAM
            assert {"/", console_screens.SETTLE_PATH} <= server.seen_paths
        finally:
            server.shutdown()
            server.server_close()
    plain = Served(context)  # cell_live's own server, as the console runs it
    try:
        code, _headers, page = plain.get("/")
        assert code == 200 and console_screens.SETTLE_PATH.encode() not in page
        assert b">HARDWARE</span>" in page  # the real console keeps its badge
    finally:
        plain.close()


def test_no_browser_gives_an_exit_code_and_a_reason(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(console_screens, "find_browser", lambda: None)
    assert console_screens.main(["--out", str(tmp_path)]) != 0
    assert "no browser found" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_an_unknown_screen_is_refused(tmp_path, capsys):
    assert console_screens.main(["--out", str(tmp_path), "--screens", "show,kitchen"]) != 0
    assert "unknown screen" in capsys.readouterr().err


def test_the_browser_command_has_the_headless_flags_and_a_hard_stop(tmp_path):
    command = console_screens.browser_command(console_screens.BROWSERS[0], "http://127.0.0.1:1/#/show",
                                              tmp_path / "a.png", str(tmp_path), 12000)
    for flag in ("--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=1280,720", "--timeout=12000"):
        assert flag in command
    assert command[-1] == "http://127.0.0.1:1/#/show"
