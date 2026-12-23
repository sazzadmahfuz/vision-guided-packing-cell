"""RealSense D435 source (adapters/realsense_source.py) and the depth stream. No camera: a stand-in for pyrealsense2."""

import copy
import sys
from array import array
from types import SimpleNamespace

import pytest

from cell_live.__main__ import main
from cell_live.adapters.realsense_source import RealSenseSource, RealSenseUnavailable, list_devices, source_factory
from cell_live.checks import build_checks
from cell_live.control.depth_stream import depth_jpeg, depth_state, view_range_mm
from cell_live.live_config import LiveConfig
from cell_live.status import NOT_OBSERVABLE
from cell_live.tests.baseline import CONFIG

np = pytest.importorskip("numpy")
WIDTH_PX, HEIGHT_PX = 64, 48


class FakeFrame:
    def __init__(self, data):
        self.data = data

    def get_data(self):
        return self.data


class FakeFrames:
    def __init__(self, color, depth):
        self.color, self.depth = color, depth

    def get_color_frame(self):
        return FakeFrame(self.color) if self.color is not None else None

    def get_depth_frame(self):
        return FakeFrame(self.depth) if self.depth is not None else None


class FakePipeline:
    def __init__(self, module):
        self.module = module

    def start(self, config):
        self.module.starts += 1
        if self.module.no_device:
            raise RuntimeError("No device connected")
        self.module.started = config.streams
        scale = SimpleNamespace(get_depth_scale=lambda: 0.001)  # 1 unit = 1 mm, as a D435 reports
        return SimpleNamespace(get_device=lambda: SimpleNamespace(first_depth_sensor=lambda: scale))

    def wait_for_frames(self, timeout_ms):
        return self.module.frames.pop(0)

    def stop(self):
        self.module.stopped = True


def fake_realsense(frames=(), no_device=False):
    module = SimpleNamespace(frames=list(frames), no_device=no_device, started=None, stopped=False, starts=0,
                             stream=SimpleNamespace(color="color", depth="depth"), format=SimpleNamespace(bgr8="bgr8", z16="z16"))
    module.pipeline = lambda: FakePipeline(module)
    module.context = lambda: SimpleNamespace(query_devices=lambda: [] if module.no_device else ["D435"])
    module.config = lambda: SimpleNamespace(streams=[], enable_stream=lambda *a: None)
    module.align = lambda to: SimpleNamespace(process=lambda frames: frames)
    return module


def frames(depth_mm=500, hole=False, color=True):
    depth = np.full((HEIGHT_PX, WIDTH_PX), depth_mm, dtype=np.uint16)
    if hole:
        depth[20:28, 30:38] = 0  # no depth value there
    picture = np.full((HEIGHT_PX, WIDTH_PX, 3), 90, dtype=np.uint8) if color else None
    return FakeFrames(picture, depth)


def test_a_frame_comes_with_the_depth_at_its_pixels():
    module = fake_realsense([frames(depth_mm=500, hole=True)])
    source = RealSenseSource(WIDTH_PX, HEIGHT_PX, 30, loader=lambda: module, numpy_loader=lambda: np)
    frame = source.read()
    assert frame.shape == (HEIGHT_PX, WIDTH_PX, 3) and source.depth_unit_m == 0.001
    assert source.depth_mm_at(10, 10) == 500.0
    assert source.depth_mm_at(33.6, 23.7) is None  # inside the hole: no value, never a guess
    assert source.depth_mm_at(29, 23) == 500.0  # at the rim of the hole: the median of the valid depths around it
    assert source.depth_mm_at(-5, 10) is None and source.depth_mm_at(10, HEIGHT_PX + 3) is None  # outside the picture
    source.release()
    assert module.stopped


def test_depth_raw_gives_the_depth_of_that_very_frame_as_little_endian_bytes():
    module = fake_realsense([frames(depth_mm=500, hole=True), frames(depth_mm=258)])
    source = RealSenseSource(WIDTH_PX, HEIGHT_PX, 30, loader=lambda: module, numpy_loader=lambda: np)
    first, second = source.read(), source.read()
    raw = source.depth_raw(first)  # a newer frame was read since, but this is the depth of the first one
    assert set(raw) == {"width_px", "height_px", "depth_unit_m", "data"}
    assert (raw["width_px"], raw["height_px"], raw["depth_unit_m"]) == (WIDTH_PX, HEIGHT_PX, 0.001)
    assert type(raw["width_px"]) is type(raw["height_px"]) is int and type(raw["data"]) is bytes
    values = array("H", raw["data"])
    if sys.byteorder == "big":
        values.byteswap()
    assert list(values) == source.depth_for(first).ravel().tolist() and set(values) == {0, 500}  # row by row
    assert source.depth_raw(second)["data"][:2] == bytes([2, 1])  # 258 = 0x0102: the low byte comes first
    assert source.depth_raw(first.copy()) is None  # not a frame that the source read


def test_depth_raw_gives_the_values_of_the_camera_and_not_mm():
    module = fake_realsense([frames(depth_mm=500, hole=True)])
    source = RealSenseSource(WIDTH_PX, HEIGHT_PX, 30, loader=lambda: module, numpy_loader=lambda: np)
    frame = source.read()
    source.depth_unit_m = 0.0001  # as if the camera used another depth unit
    raw = source.depth_raw(frame)
    assert raw["data"] == source.depth_for(frame).astype("<u2").tobytes() and raw["depth_unit_m"] == 0.0001


def test_the_depth_picture_is_white_near_black_far_and_black_without_a_value():
    module = fake_realsense([frames(depth_mm=250, hole=True), frames(depth_mm=900), frames(depth_mm=575)])
    source = RealSenseSource(WIDTH_PX, HEIGHT_PX, 30, loader=lambda: module, numpy_loader=lambda: np)
    assert source.depth_picture(250, 900) is None  # no frame read yet
    source.read()
    near = source.depth_picture(250, 900)
    assert near.shape == (HEIGHT_PX, WIDTH_PX, 3) and near[5, 5, 0] == 255 and near[24, 34, 0] == 0
    source.read()
    assert source.depth_picture(250, 900)[5, 5, 0] == 0
    source.read()
    assert 126 <= source.depth_picture(250, 900)[5, 5, 0] <= 128  # half way


def test_without_a_camera_the_start_is_never_asked():
    """pyrealsense2 waits 15 s for a camera inside pipeline.start() and lets no other thread run meanwhile
    (measured 14 Dec 2026): the whole console and the desktop window stood still. So the cameras are counted first."""
    module = fake_realsense(no_device=True)
    with pytest.raises(RealSenseUnavailable, match="no RealSense camera is connected"):
        RealSenseSource(WIDTH_PX, HEIGHT_PX, 30, loader=lambda: module, numpy_loader=lambda: np)
    assert module.starts == 0

    def broken():
        raise RuntimeError("backend failed")

    module.context = lambda: SimpleNamespace(query_devices=broken)
    with pytest.raises(RealSenseUnavailable, match="could not be listed: backend failed"):
        RealSenseSource(WIDTH_PX, HEIGHT_PX, 30, loader=lambda: module, numpy_loader=lambda: np)
    assert module.starts == 0

    seen = fake_realsense([frames()])
    RealSenseSource(WIDTH_PX, HEIGHT_PX, 30, loader=lambda: seen, numpy_loader=lambda: np)
    assert seen.starts == 1


def test_no_camera_no_colour_frame_and_no_package_are_reported():
    with pytest.raises(RealSenseUnavailable, match="did not start"):
        RealSenseSource(WIDTH_PX, HEIGHT_PX, 30, loader=lambda: fake_realsense(no_device=True), numpy_loader=lambda: np)
    source = RealSenseSource(WIDTH_PX, HEIGHT_PX, 30, loader=lambda: fake_realsense([frames(color=False)]), numpy_loader=lambda: np)
    with pytest.raises(RuntimeError, match="no colour frame"):
        source.read()

    def missing():
        raise RealSenseUnavailable("Python package 'pyrealsense2' is not installed")

    with pytest.raises(RealSenseUnavailable, match="not installed"):
        RealSenseSource(WIDTH_PX, HEIGHT_PX, 30, loader=missing, numpy_loader=lambda: np)


def with_kind(kind):
    raw = copy.deepcopy(CONFIG.raw)
    raw["camera"]["kind"]["value"] = kind
    return LiveConfig(raw, CONFIG.path)


def test_the_camera_kind_decides_who_opens_the_camera():
    assert CONFIG.value("camera", "kind") == "usb" and source_factory(CONFIG) is None  # the cell as it ran on 17 and 18 Nov
    realsense = with_kind("realsense")
    assert callable(source_factory(realsense))
    camera = next(check for check in build_checks(realsense) if check.id == "camera")
    result = camera.run()
    assert result.state == NOT_OBSERVABLE and "opened by the vision session only" in result.detail
    assert camera.name == "RealSense D435 camera"
    assert next(check for check in build_checks(CONFIG) if check.id == "camera").name == "USB camera"


def test_the_depth_stream_says_why_there_is_no_picture_and_gives_one_from_a_realsense():
    module = fake_realsense([frames(depth_mm=250)])
    source = RealSenseSource(WIDTH_PX, HEIGHT_PX, 30, loader=lambda: module, numpy_loader=lambda: np)
    source.read()
    encoded = []
    cv2 = SimpleNamespace(imencode=lambda ext, picture: (encoded.append(picture) or True, SimpleNamespace(tobytes=lambda: b"jpeg")))
    choton = SimpleNamespace(vision_lib=SimpleNamespace(cv2=cv2))

    usb = SimpleNamespace(config=CONFIG, session=None, choton=choton)
    assert depth_state(usb)["available"] is False and "gives no depth picture" in depth_state(usb)["reason"]
    assert depth_jpeg(usb) is None

    not_started = SimpleNamespace(config=with_kind("realsense"), session=None, choton=choton)
    assert "not started" in depth_state(not_started)["reason"]

    running = SimpleNamespace(config=with_kind("realsense"), session=SimpleNamespace(source=lambda: source), choton=choton)
    state = depth_state(running)
    assert state == {"available": True, "reason": "", "near_mm": 250.0, "far_mm": 900.0}
    assert depth_jpeg(running) == b"jpeg" and encoded[0][3, 3, 0] == 255
    assert view_range_mm(CONFIG) == (250.0, 900.0)


def fake_context(devices):
    keys = SimpleNamespace(name="name", serial_number="serial", firmware_version="firmware", usb_type_descriptor="usb")

    def device(values):
        return SimpleNamespace(supports=lambda key: key in values, get_info=lambda key: values[key])

    return SimpleNamespace(camera_info=keys, context=lambda: SimpleNamespace(query_devices=lambda: [device(v) for v in devices]))


def test_find_realsense_lists_each_camera_with_its_usb_link():
    module = fake_context([{"name": "Intel RealSense D435", "serial": "123", "firmware": "5.16", "usb": "3.2"},
                           {"name": "Intel RealSense D435", "serial": "456", "usb": "2.1"}])
    found = list_devices(loader=lambda: module)
    assert found[0] == {"name": "Intel RealSense D435", "serial": "123", "firmware": "5.16", "usb": "3.2", "usb3": True}
    assert found[1]["usb3"] is False and found[1]["firmware"] == ""  # a USB 2 link: only the low picture sizes
    assert list_devices(loader=lambda: fake_context([])) == []


def test_find_realsense_without_the_package_says_how_to_install_it(monkeypatch, capsys):
    def missing():
        raise RealSenseUnavailable("Python package 'pyrealsense2' is not installed. Install it with: python -m pip install pyrealsense2")

    monkeypatch.setattr("cell_live.__main__.list_devices", lambda: missing())
    assert main(["find-realsense"]) == 1 and "pip install pyrealsense2" in capsys.readouterr().err
    monkeypatch.setattr("cell_live.__main__.list_devices", lambda: [])
    assert main(["find-realsense"]) == 0
    printed = capsys.readouterr()
    assert printed.out.strip() == "[]" and "USB 3" in printed.err

