"""Depth snapshots: control/depth_snapshot.py and POST /api/depth/snapshot.

Synthetic depth only, no camera: nothing here is measured. Every snapshot goes to tmp_path."""

import json
import re
import threading
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from cell_live.app import LiveApp
from cell_live.control import depth_stream
from cell_live.control.depth_snapshot import DEPTH_SNAPSHOTS_DIR, MAX_SNAPSHOTS, save_snapshot
from cell_live.control.runlog import file_sha256
from cell_live.live_config import REPO_ROOT
from cell_live.server import is_control_request
from cell_live.tests.baseline import CONFIG
from cell_live.tests.test_control_static import _calls, _sources
from cell_live.tests.test_realsense_depth import FakeFrames, open_source
from cell_live.tests.test_realsense_source import with_kind
from cell_live.tests.test_web_logs_config import copied_config
from cell_live.tests.web_fakes import Served, context, drive

np = pytest.importorskip("numpy")
PATH, OTHER_PC = "/api/depth/snapshot", "192.168.1.50"
FILES = ["color.jpg", "depth_u16le.bin", "meta.json"]
WIDTH_PX, HEIGHT_PX = 160, 120
UNIT_M = 0.00100001  # made up: with it, another order of multiplication gives other depths
AREA_MM = [156.08, 274.43, -94.88, 183.63]  # control.pick_area_mm in live_config.json
NOW_S = 1_796_000_000.0  # wall-clock time (30 Nov 2026); the session has its own clock
STAMP = time.strftime("%Y%m%d_%H%M%S", time.localtime(NOW_S))


def scene_depth():
    """A belt about 600 mm from the camera and a little tilted, a card, a candy, noise and missing values."""
    lines, columns = np.mgrid[0:HEIGHT_PX, 0:WIDTH_PX]
    random = np.random.default_rng(3)
    depth_mm = 600.0 + 0.05 * columns - 0.03 * lines + random.normal(0.0, 0.8, lines.shape)
    depth_mm[20:46, 30:61] -= 2.0  # the card
    depth_mm[60:86, 90:121] -= 14.0  # the candy
    depth_mm[random.random(lines.shape) < 0.3] = 0.0  # so many windows have an even number of values
    depth_mm[95:, :50] = 0.0
    return np.rint(depth_mm).astype(np.uint16)


def found(kind, *box, **more):
    return {"type": kind, "conf": 0.9, "box": np.array(box, dtype=np.float32), "edge": False, **more}


def robot_pixel(x_mm, y_mm):
    return 12.3 + 1.137 * (x_mm - AREA_MM[0]), 9.7 + 0.3331 * (y_mm - AREA_MM[2])


def make_vision(depth=None):
    """The vision service after a detection. The camera has read a newer picture since, with another depth."""
    depth = scene_depth() if depth is None else depth
    source, module = open_source((WIDTH_PX, HEIGHT_PX))
    lens = {"fx_px": 152.7, "fy_px": 152.9, "ppx_px": 80.3, "ppy_px": 59.8}  # made up, as 32-bit numbers: long decimals
    source._intrinsics = {**source.color_intrinsics(), **{key: float(np.float32(value)) for key, value in lens.items()}}
    source.depth_unit_m = UNIT_M
    picture = np.full((HEIGHT_PX, WIDTH_PX, 3), 90, dtype=np.uint8)
    module.frames = iter([FakeFrames(picture, depth), FakeFrames(picture, depth + 100)])
    frame, encoded = source.read(), []
    source.read()
    objects = [found("card", 30.1, 20.2, 60.3, 45.7), found("candy", 90.4, 60.6, 120.9, 85.2),
               found("box", 70.5, 2.5, 88.5, 30.5), found("card", 140.2, 90.4, 160.0, 118.3, edge=np.bool_(True)),
               found("candy", 100.7, 20.1, 118.6, 40.9, off_belt=True)]

    def imencode(ending, seen):
        encoded.append((ending, seen))
        return True, SimpleNamespace(tobytes=lambda: b"a jpeg")

    session = SimpleNamespace(source=lambda: source, latest=(frame, objects, 105.0), clock=lambda: 105.25, H=object(),
                              pick_area_mm=list(AREA_MM), robot_pixel=robot_pixel)
    return SimpleNamespace(config=with_kind("realsense"), session=session, stream_max_fps=1000.0, encoded=encoded,
                           choton=SimpleNamespace(vision_lib=SimpleNamespace(cv2=SimpleNamespace(imencode=imencode))))


def save(vision, parent):
    return save_snapshot(context(vision=vision, snapshots_dir=parent), clock=lambda: NOW_S)


def post(ctx, path=PATH, client_ip="127.0.0.1"):
    code, reply = drive(ctx, "POST", path, client_ip)
    return code, json.loads(reply.split(b"\r\n\r\n", 1)[1])


def saved_meta(reply):
    text = (Path(reply["folder"]) / "meta.json").read_text(encoding="utf-8")
    return json.loads(text, parse_constant=lambda name: pytest.fail(f"{name} is not strict JSON"))


def names(folder):
    return sorted(path.name for path in Path(folder).iterdir())


def test_a_snapshot_is_three_files_of_the_picture_the_latest_detections_came_from(tmp_path):
    vision, parent = make_vision(), tmp_path / "depth_snapshots"
    with closing(Served(context(vision=vision, run=SimpleNamespace(active=False), snapshots_dir=parent))) as server:
        code, reply = server.post(PATH)
    folder = Path(reply["folder"])
    assert (code, reply) == (200, {"ok": True, "message": f"depth snapshot saved: {folder.as_posix()}",
                                   "folder": folder.as_posix(), "files": FILES, "count": 1, "limit": 100})
    assert folder.parent == parent and re.fullmatch(r"\d{8}_\d{6}", folder.name) and names(folder) == FILES
    frame, source = vision.session.latest[0], vision.session.source()
    [(ending, picture)] = vision.encoded
    assert ending == ".jpg" and picture is frame  # the camera's own picture, not the copy with the overlay
    assert (folder / "color.jpg").read_bytes() == b"a jpeg"
    depth = (folder / "depth_u16le.bin").read_bytes()
    assert depth == source.depth_for(frame).astype("<u2").tobytes() == scene_depth().astype("<u2").tobytes()


def test_meta_json_is_strict_and_keeps_every_number_unrounded(tmp_path):
    vision = make_vision()
    code, reply = save(vision, tmp_path)
    frame, objects, _time_s = vision.session.latest
    quality, heights = depth_stream.measure_frame(vision, vision.session.source(), frame, objects)
    assert code == 200 and quality["state"] == "OK"
    assert [height is not None for height, _note in heights] == [True, True, False, False, False]
    x_min, x_max, y_min, y_max = AREA_MM
    assert saved_meta(reply) == {
        "kind": "MEASURED: one camera picture with its depth, display only (no robot move uses it)",
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(NOW_S)),
        "detections_age_s": 0.25,  # from the session's clock, not from the wall clock
        "color": {"width_px": 160, "height_px": 120},
        "depth": {"width_px": 160, "height_px": 120, "format": "uint16 little-endian row-major, 0 = no value",
                  "unit_m": UNIT_M, "aligned_to": "color (rs.align)"},
        "intrinsics": vision.session.source().color_intrinsics(),
        "view_range_mm": [250.0, 900.0],
        "pick_area_mm": AREA_MM,
        "pick_area_corners_px": [list(robot_pixel(*corner)) for corner in
                                 ((x_min, y_min), (x_max, y_min), (x_max, y_max), (x_min, y_max))],
        "detections": [{"type": item["type"], "box": item["box"].tolist(), "edge": bool(item["edge"]),
                        "off_belt": item.get("off_belt", False), "height_mm": height, "height_note": note}
                       for item, (height, note) in zip(objects, heights)],
        "depth_quality": quality,
        "rule": {"plane_grid": list(depth_stream.PLANE_GRID), "object_grid": depth_stream.OBJECT_GRID,
                 "height_percentile": depth_stream.HEIGHT_PERCENTILE, "min_height_samples": depth_stream.MIN_HEIGHT_SAMPLES,
                 "depth_window_px": 5, "min_valid_pct": CONFIG.value("camera", "depth_quality_min_valid_pct"),
                 "max_rms_mm": CONFIG.value("camera", "depth_quality_max_rms_mm")},
        "config_sha256": file_sha256(CONFIG.path),
        "calibration_sha256": file_sha256(CONFIG.path_value("calibration", "file")),
    }
    assert "missing" not in (file_sha256(CONFIG.path), file_sha256(CONFIG.path_value("calibration", "file")))


def test_everything_comes_from_one_session_and_its_latest_picture_is_read_once(tmp_path):
    class Session(SimpleNamespace):
        @property
        def latest(self):
            vision.session = None  # the camera is started again now, so there is a new session
            return self.pictures.pop()  # a second read would fail

    vision = make_vision()
    parts = vars(vision.session)
    session = vision.session = Session(pictures=[parts.pop("latest")], **parts)
    assert saved_meta(save(vision, tmp_path)[1])["depth_quality"]["state"] == "OK" and session.pictures == []


def test_an_empty_belt_is_saved_too(tmp_path):
    vision = make_vision(np.full((HEIGHT_PX, WIDTH_PX), 600, dtype=np.uint16))  # a flat belt 600 mm from the camera
    vision.session.latest = (vision.session.latest[0], [], 105.0)
    code, reply = save(vision, tmp_path)
    meta = saved_meta(reply)
    assert code == 200 and meta["detections"] == [] and meta["depth_quality"] == {
        "state": "OK", "valid_pct": 100.0, "plane_rms_mm": 0.0, "camera_height_mm": 600.0, "note": ""}


def test_each_refusal_says_why_in_the_order_of_the_checks_and_saves_nothing(tmp_path):
    vision, parent = make_vision(), tmp_path / "depth_snapshots"
    folders = [f"20261130_{number:06d}" for number in range(98)] + ["20261130_120000 empty belt", "20261130_120000_2"]
    for name in folders + ["old"]:  # a renamed folder and one that is not complete count, "old" and a file do not
        (parent / name).mkdir(parents=True)
    (parent / "20261130_130000").write_text("not a folder", encoding="utf-8")
    before, ctx = names(parent), context(vision=vision, run=SimpleNamespace(active=False), snapshots_dir=parent)

    def refused(error):
        assert post(ctx) == (409, {"ok": False, "error": error}) and names(parent) == before

    # from the last check to the first: every new problem is the one that the reply names
    refused(f"100 snapshots in {parent.as_posix()}: move them away first")
    frame, *rest = vision.session.latest
    vision.session.latest = (frame.copy(), *rest)
    refused("depth for this picture is no longer kept: press again")
    vision.session.latest = None
    refused("no picture with detections yet")
    vision.session.source = lambda: None
    refused("the RealSense is not started: open Vision and press Start camera")
    vision.config = CONFIG  # camera.kind is usb
    refused(depth_stream.NO_DEPTH_CAMERA)
    ctx.vision = None
    refused(depth_stream.NO_DEPTH_CAMERA)
    ctx.run.active = True
    refused("a run is active: save depth snapshots between runs")


def test_the_route_is_not_there_without_a_folder():
    with closing(Served(context(vision=make_vision()))) as server:
        assert server.post(PATH) == (404, {"error": f"unknown path {PATH}"}) and server.get(PATH)[0] == 404


def test_a_disk_error_is_a_500_and_an_unfinished_folder_has_no_meta_json(tmp_path, monkeypatch):
    blocked = tmp_path / "a_file"
    blocked.write_text("not a folder", encoding="utf-8")
    code, reply = post(context(vision=make_vision(), snapshots_dir=blocked))
    assert code == 500 and reply == {"ok": False, "error": reply["error"]}
    assert re.match(re.escape(f"could not write {blocked.as_posix()}: ") + ".", reply["error"])

    def no_space(*_arguments):
        raise OSError(28, "No space left on device")

    for number, method in enumerate(("replace", "write_bytes"), start=1):  # meta.json, then already the first file
        monkeypatch.setattr(Path, method, no_space)
        folder = tmp_path / "depth_snapshots" / (STAMP if number == 1 else f"{STAMP}_{number}")
        error = f"could not write {folder.as_posix()}: [Errno 28] No space left on device"
        assert save(make_vision(), folder.parent) == (500, {"ok": False, "error": error})
        assert folder.is_dir() and "meta.json" not in names(folder)


def fail(*_arguments):
    raise RuntimeError("camera unplugged")


NO_JPEG, NOT_MEASURED = "could not make the JPEG of the camera picture: ", "could not measure the depth of this picture: "


@pytest.mark.parametrize("break_it, error", [
    (lambda vision: setattr(vision.choton.vision_lib.cv2, "imencode", lambda *_: (False, None)),
     NO_JPEG + "the picture could not be encoded"),
    (lambda vision: setattr(vision.choton.vision_lib.cv2, "imencode", fail), NO_JPEG + "camera unplugged"),
    (lambda vision: setattr(vision, "choton", None), NO_JPEG),
    (lambda vision: setattr(vision.session.source(), "color_intrinsics", fail), NOT_MEASURED + "camera unplugged"),
    (lambda vision: vision.session.latest[1][2]["box"].fill(np.nan), NOT_MEASURED)])  # NaN is not strict JSON
def test_a_picture_that_cannot_be_encoded_or_measured_gives_an_error_and_no_folder(tmp_path, break_it, error):
    vision = make_vision()
    break_it(vision)
    code, reply = save(vision, tmp_path / "depth_snapshots")
    assert code == 500 and set(reply) == {"ok", "error"} and reply["error"].startswith(error)
    assert not (tmp_path / "depth_snapshots").exists()


def test_snapshots_in_the_same_second_get_different_folders(tmp_path):
    replies = [save(make_vision(), tmp_path)[1] for _ in range(3)]
    assert [Path(reply["folder"]).name for reply in replies] == names(tmp_path) == [STAMP, f"{STAMP}_2", f"{STAMP}_3"]
    assert [reply["count"] for reply in replies] == [1, 2, 3]


def test_requests_at_the_same_time_never_share_a_folder_or_pass_the_limit(tmp_path):
    for number in range(MAX_SNAPSHOTS - 3):
        (tmp_path / f"20251130_{number:06d}").mkdir()
    vision, together, results = make_vision(), threading.Barrier(6, timeout=10.0), []
    encode = vision.choton.vision_lib.cv2.imencode
    vision.choton.vision_lib.cv2.imencode = lambda *arguments: time.sleep(0.01) or encode(*arguments)  # so that they overlap

    def press():
        together.wait()
        results.append(save(vision, tmp_path))

    threads = [threading.Thread(target=press) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10.0)
    saved = sorted(((reply["count"], Path(reply["folder"])) for code, reply in results if code == 200))
    assert [(count, folder.name) for count, folder in saved] == [(98, STAMP), (99, f"{STAMP}_2"), (100, f"{STAMP}_3")]
    assert all(names(folder) == FILES for _count, folder in saved)
    assert [reply["error"] for code, reply in results if code == 409] == [
        f"100 snapshots in {tmp_path.as_posix()}: move them away first"] * 3


def test_only_this_pc_can_save_a_snapshot_and_the_depth_picture_stays_open(tmp_path):
    vision, parent = make_vision(), tmp_path / "depth_snapshots"
    run = SimpleNamespace(active=False, start=lambda body: pytest.fail("another PC started a run"))
    ctx = context(vision=vision, run=run, snapshots_dir=parent)
    for path in (PATH, PATH + "/", "/api//depth/snapshot", "/api///run/start"):  # the routes read // and /// as /
        assert is_control_request(path) is True
        code, reply = post(ctx, path, OTHER_PC)
        assert code == 403 and "this PC only" in reply["error"] and not parent.exists()
    assert post(ctx)[0] == 200
    ctx.allow_remote_control = True  # started with --host
    assert post(ctx, client_ip=OTHER_PC)[0] == 200 and len(names(parent)) == 2
    ctx.allow_remote_control = False
    assert is_control_request("/api/depth.mjpg") is False
    sources = iter([vision.session.source(), None])  # one picture, then the camera is stopped
    vision.session.source = lambda: next(sources)
    code, reply = drive(ctx, "GET", "/api/depth.mjpg", OTHER_PC)
    assert code == 200 and b"a jpeg" in reply
    assert drive(context(), "GET", "/api/depth.mjpg", OTHER_PC)[0] == 503  # no camera: the reason, not 403


def test_the_console_saves_in_testing_and_only_the_route_saves(tmp_path):
    app = LiveApp(config_path=copied_config(tmp_path), logs_dir=tmp_path / "runs")  # built, not started: nothing connects
    assert app.snapshots_dir == DEPTH_SNAPSHOTS_DIR == REPO_ROOT / "testing" / "depth_snapshots"
    assert [path.name for path in _sources() if "save_snapshot" in _calls(path)] == ["api_routes.py"]
