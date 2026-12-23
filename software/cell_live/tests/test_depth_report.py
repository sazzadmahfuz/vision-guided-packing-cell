"""analysis/depth_report.py: the numbers of a saved depth snapshot, worked out again without the camera.

Synthetic depth only, no camera: nothing here is measured. Every snapshot goes to tmp_path."""

import json
import os
import subprocess
import sys
from array import array
from pathlib import Path
from types import SimpleNamespace

import pytest

from cell_live.analysis import depth_report
from cell_live.control import depth_stream
from cell_live.tests.test_depth_snapshot import HEIGHT_PX, WIDTH_PX, make_vision, save, saved_meta

SOFTWARE = Path(depth_report.__file__).resolve().parents[2]
SAME_HEIGHTS = "so these heights can differ from the saved ones"
NEW_NUMBERS = "number difference: the depth quality or a height is not the one in meta.json"
NOT_FLAT = "the object belt is not flat in the depth picture: "
REMOVED = object()


def saved_numbers(meta):
    return meta["depth_quality"], [(row["height_mm"], row["height_note"]) for row in meta["detections"]]


def change(*keys, value):
    """A function that sets or removes one value in the meta.json of a folder."""
    def edit(folder):
        meta = part = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        for key in keys[:-1]:
            part = part[key]
        part[keys[-1]] = value
        if value is REMOVED:
            del part[keys[-1]]
        (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")

    return edit


def meta_text(text):
    return lambda folder: (folder / "meta.json").write_text(text, encoding="utf-8")


def no_intrinsics(vision):
    source = vision.session.source()
    parts = ("depth_picture", "depth_raw", "depth_for", "depth_samples")
    camera = SimpleNamespace(**{name: getattr(source, name) for name in parts})
    vision.session.source = lambda: camera


def limit(key, value):
    return lambda vision: vision.config.raw["camera"][key].update(value=value)


@pytest.fixture
def snapshot(tmp_path):
    return Path(save(make_vision(), tmp_path)[1]["folder"])


@pytest.mark.parametrize("change_it, state, note", [
    (lambda vision: None, "OK", ""),
    # without detections the card and the candy count as belt
    (lambda vision: setattr(vision.session, "latest", (vision.session.latest[0], [], 105.0)), "WARN", NOT_FLAT),
    (limit("depth_quality_max_rms_mm", 0.01), "WARN", NOT_FLAT),
    (limit("depth_quality_max_rms_mm", None), "UNKNOWN", "camera.depth_quality_max_rms_mm is not set in live_config.json"),
    (no_intrinsics, "UNKNOWN", "the camera gives no colour intrinsics"),
    (lambda vision: setattr(vision.session, "H", None), "UNKNOWN", depth_stream.NO_CALIBRATION),
    (lambda vision: setattr(vision.session, "pick_area_mm", None), "UNKNOWN",
     "no pick area in the picture (control.pick_area_mm and the camera calibration)")])
def test_the_report_gives_exactly_the_heights_and_the_quality_of_the_snapshot(tmp_path, change_it, state, note):
    vision = make_vision()
    change_it(vision)
    frame, objects, _time_s = vision.session.latest
    live = depth_stream.measure_frame(vision, vision.session.source(), frame, objects)
    reply = save(vision, tmp_path)[1]
    found = depth_report.report(Path(reply["folder"]))
    assert saved_numbers(saved_meta(reply)) == live == saved_numbers(found) and found["differences"] == []
    assert found["depth_quality"]["state"] == state and found["depth_quality"]["note"].startswith(note)


def test_each_depth_sample_is_the_one_of_the_camera_adapter(tmp_path):
    vision = make_vision()
    frame, source, folder = vision.session.latest[0], vision.session.source(), Path(save(vision, tmp_path)[1]["folder"])
    values = depth_report._depth_values(folder / "depth_u16le.bin", WIDTH_PX, HEIGHT_PX)
    saved = depth_report.SavedDepth(values, WIDTH_PX, HEIGHT_PX, source.depth_unit_m, None)
    # steps of 1.5 px: whole and half pixels, the border, outside the picture and the area without depth
    pixels = [(1.5 * column, 1.5 * line) for column in range(-3, 111) for line in range(-3, 84)]
    samples = source.depth_samples(frame, pixels)
    assert saved.depth_samples(None, pixels) == samples and None in samples
    assert any(sample is not None and round(2 * sample) % 2 for sample in samples)  # the mean of the two middle values


def test_the_text_starts_with_the_measured_line_and_has_one_line_per_detection(snapshot, capsys):
    assert depth_report.main([str(snapshot)]) == 0
    title, quality, *rows = capsys.readouterr().out.splitlines()
    assert title == (f"MEASURED from snapshot {snapshot.as_posix()}: camera data, heights above the fitted belt plane, "
                     "display only")
    found, heights = saved_numbers(saved_meta({"folder": snapshot}))
    assert quality == (f"depth quality OK: {found['valid_pct']} % of the pick area has depth, belt plane RMS "
                       f"{found['plane_rms_mm']} mm, camera {found['camera_height_mm']} mm above the belt")
    assert rows == [f"card (box 30, 20 to 60, 46 px): {heights[0][0]} mm, {heights[0][1]}",
                    f"candy (box 90, 61 to 121, 85 px): {heights[1][0]} mm, {heights[1][1]}",
                    "box (box 70, 2 to 88, 30 px): no height, measured only on the object belt (CONFIRM)",
                    "card (box 140, 90 to 160, 118 px): no height, at a picture edge",
                    f"candy (box 101, 20 to 119, 41 px): no height, {depth_stream.OUTSIDE}"]
    assert heights[0][0] > 1.0 and heights[1][0] > 10.0 and heights[1][1].endswith("depth values, display only")


def test_the_text_gives_the_reason_when_there_is_no_depth_check(tmp_path, capsys):
    vision = make_vision()
    vision.session.H = None
    assert depth_report.main([save(vision, tmp_path)[1]["folder"]]) == 0
    _title, quality, first, *_rows = capsys.readouterr().out.splitlines()
    assert quality == ("depth quality UNKNOWN: unknown % of the pick area has depth, belt plane RMS unknown mm, "
                       f"camera unknown mm above the belt; {depth_stream.NO_CALIBRATION}")
    assert first == "card (box 30, 20 to 60, 46 px): no height, no depth check (see the depth quality)"


def test_json_prints_the_same_report_as_strict_json(snapshot, capsys):
    assert depth_report.main([str(snapshot), "--json"]) == 0
    found = json.loads(capsys.readouterr().out, parse_constant=lambda name: pytest.fail(f"{name} is not strict JSON"))
    assert found == depth_report.report(snapshot) and set(found) == {"title", "depth_quality", "detections", "differences"}


def test_the_report_names_each_difference_between_the_saved_rule_and_this_code(snapshot, capsys, monkeypatch):
    for edit in (change("rule", "plane_grid", value=[10, 8]), change("rule", "trim_mm", value=2.5),
                 change("rule", "depth_window_px", value=REMOVED)):
        edit(snapshot)
    assert depth_report.main([str(snapshot)]) == 0
    assert capsys.readouterr().out.splitlines()[7:] == [
        f"rule difference: plane_grid is [10, 8] in meta.json and [12, 8] in this code, {SAME_HEIGHTS}",
        f"rule difference: depth_window_px is not saved in meta.json and 5 in this code, {SAME_HEIGHTS}",
        f"rule difference: trim_mm is 2.5 in meta.json and not used in this code, {SAME_HEIGHTS}"]
    monkeypatch.setattr(depth_stream, "HEIGHT_PERCENTILE", 20.0)  # a newer rule in this code: other heights
    assert depth_report.report(snapshot)["differences"][1:] == [
        f"rule difference: height_percentile is 80.0 in meta.json and 20.0 in this code, {SAME_HEIGHTS}",
        f"rule difference: depth_window_px is not saved in meta.json and 5 in this code, {SAME_HEIGHTS}",
        f"rule difference: trim_mm is 2.5 in meta.json and not used in this code, {SAME_HEIGHTS}", NEW_NUMBERS]


def test_the_limits_come_from_the_snapshot_and_a_changed_number_is_named(snapshot):
    change("rule", "max_rms_mm", value=0.01)(snapshot)
    found = depth_report.report(snapshot)
    assert found["depth_quality"]["state"] == "WARN" and found["differences"] == [NEW_NUMBERS]


def test_a_changed_depth_quality_is_named_also_when_every_height_is_the_same(snapshot, capsys):
    change("depth_quality", "plane_rms_mm", value=9.9)(snapshot)
    assert depth_report.report(snapshot)["differences"] == [NEW_NUMBERS]
    assert depth_report.main([str(snapshot), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["differences"] == [NEW_NUMBERS]


BROKEN = "{folder}/meta.json is broken: "


@pytest.mark.parametrize("break_it, error", [
    (lambda folder: (folder / "meta.json").unlink(), "no meta.json in {folder}: this is not a complete snapshot"),
    (meta_text("{"), BROKEN + "Expecting property name"),
    (meta_text("[]"), BROKEN + "list indices must be integers"),
    (meta_text("[" * 100_000), BROKEN),
    (meta_text('{"detections_age_s": NaN}'), BROKEN + "NaN is not a number"),
    (meta_text('{"detections_age_s": 1e999}'), BROKEN + "1e999 is not a number"),
    (lambda folder: (folder / "meta.json").write_bytes(bytes([255])), BROKEN),  # not UTF-8
    (change("kind", value=REMOVED), BROKEN + "'kind' is missing"),
    (change("kind", value="SIMULATION, assumed parameters"),
     "{folder}/meta.json is not a saved camera snapshot: kind is 'SIMULATION, assumed parameters'"),
    (change("rule", value=REMOVED), BROKEN + "'rule' is missing"),
    (change("rule", "min_valid_pct", value=REMOVED), BROKEN + "'min_valid_pct' is missing"),
    (change("intrinsics", "ppx_px", value=REMOVED), BROKEN + "'ppx_px' is missing"),
    (change("rule", "max_rms_mm", value="3 mm"), BROKEN + "could not convert"),
    (change("rule", value=[]), BROKEN),
    (change("depth", "format", value="PNG"), BROKEN + "depth is "),
    (change("depth", "width_px", value=0), BROKEN + "depth is "),
    (change("depth", "height_px", value=120.0), BROKEN + "depth is "),
    (change("depth", "unit_m", value="0.001"), BROKEN + "[160, 120, '0.001'] is not a list of 3 numbers"),
    (change("intrinsics", "fx_px", value=0), BROKEN + "the colour intrinsics have no focal length"),
    (change("intrinsics", "fx_px", value=10 ** 400), BROKEN + "int too large to convert to float"),
    (change("pick_area_mm", value=5), BROKEN + "5 is not a list of 4 numbers"),
    (change("pick_area_mm", value=[1.0, 2.0, 3.0]), BROKEN + "[1.0, 2.0, 3.0] is not a list of 4 numbers"),
    (change("pick_area_mm", value=None), BROKEN),  # corners without an area
    (change("pick_area_corners_px", value=[[1.0, 2.0]]), BROKEN + "zip() argument 2 is shorter"),
    (change("detections", value=5), BROKEN),
    (change("detections", 0, "box", value=[True, 2.0, 3.0, 4.0]), BROKEN + "[True, 2.0, 3.0, 4.0] is not a list of 4"),
    (change("detections", 0, "edge", value="false"), BROKEN + "edge and off_belt must be true or false"),
    (lambda folder: (folder / "depth_u16le.bin").write_bytes(bytes(10)),
     "{folder}/depth_u16le.bin has 10 bytes: 160 x 120 px need 38400 bytes"),
    (lambda folder: (folder / "depth_u16le.bin").unlink(), "[Errno 2] No such file or directory: ")])
def test_a_missing_or_broken_file_is_exit_code_2_with_the_reason_on_stderr(snapshot, capsys, break_it, error):
    break_it(snapshot)
    assert depth_report.main([str(snapshot)]) == 2
    printed = capsys.readouterr()
    assert printed.out == "" and printed.err.startswith(error.replace("{folder}", snapshot.as_posix()))
    assert len(printed.err.splitlines()) == 1


def test_a_robot_point_that_is_not_a_saved_corner_is_exit_code_2(snapshot, capsys, monkeypatch):
    monkeypatch.setattr(depth_report, "measure_frame", lambda view, *_rest: view.session.robot_pixel(1.0, 2.0))
    assert depth_report.main([str(snapshot)]) == 2
    assert capsys.readouterr().err.startswith("no pixel for the robot point (1.0, 2.0) mm: ")


def test_the_depth_file_is_little_endian_on_every_machine(tmp_path, monkeypatch):
    path = tmp_path / "depth_u16le.bin"
    path.write_bytes(array("H", [258, 0]).tobytes())  # 258 = 0x0102, in the byte order of this machine
    for byteorder, expected in (("little", [258, 0]), ("big", [513, 0])):  # a big-endian machine swaps: 513 = 0x0201
        monkeypatch.setattr(depth_report, "sys", SimpleNamespace(byteorder=byteorder))
        assert list(depth_report._depth_values(path, 2, 1)) == expected


def test_the_command_runs_with_the_standard_library_only(snapshot):
    code = ("import runpy, sys\ntry:\n    runpy.run_module('cell_live.analysis.depth_report', run_name='__main__')\n"
            "finally:\n    print({'numpy', 'cv2', 'pyrealsense2', 'ultralytics', 'torch'} & set(sys.modules))")
    done = subprocess.run([sys.executable, "-c", code, str(snapshot)], cwd=SOFTWARE, capture_output=True, text=True,
                          encoding="utf-8", timeout=60, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert (done.returncode, done.stderr) == (0, "")
    first, *_rest, last = done.stdout.splitlines()
    assert first.startswith(f"MEASURED from snapshot {snapshot.as_posix()}: ") and last == "set()"


def test_the_command_itself_ends_with_exit_code_2_for_another_kind_of_data(snapshot):
    change("kind", value="SIMULATION, assumed parameters")(snapshot)
    done = subprocess.run([sys.executable, "-m", "cell_live.analysis.depth_report", str(snapshot)], cwd=SOFTWARE,
                          capture_output=True, text=True, encoding="utf-8", timeout=60,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert (done.returncode, done.stdout) == (2, "") and "is not a saved camera snapshot" in done.stderr
