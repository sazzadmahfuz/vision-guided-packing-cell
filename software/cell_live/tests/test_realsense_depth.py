"""The depth of each colour frame, the depth size and the colour intrinsics of the RealSense D435 source.

No camera: a stand-in for pyrealsense2 in the pattern of test_realsense_source.py."""

import gc
import itertools
import threading
import time
import weakref
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")

from cell_live.adapters.realsense_source import (DEPTH_SIZES_PX, KEPT_DEPTHS, RealSenseSource,  # noqa: E402
                                                 RealSenseUnavailable, depth_size_px)
from cell_live.control.vision_session import VisionSession  # noqa: E402
from cell_live.depth_plane import deproject  # noqa: E402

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
        return FakeFrame(self.color)

    def get_depth_frame(self):
        return FakeFrame(self.depth)


def numbered_frames(width_px=WIDTH_PX, height_px=HEIGHT_PX, wait_s=0.0):
    """Endless new frames: frame n has the depth 300 + n mm everywhere (n = 0, 1, 2, ...)."""
    for number in itertools.count():
        if wait_s:
            threading.Event().wait(wait_s)
        yield FakeFrames(np.full((height_px, width_px, 3), number % 256, dtype=np.uint8),
                         np.full((height_px, width_px), 300 + number, dtype=np.uint16))


class FakePipeline:
    def __init__(self, module):
        self.module = module

    def start(self, config):
        self.module.started = config.streams
        scale = SimpleNamespace(get_depth_scale=lambda: 0.001)  # 1 unit = 1 mm, as a D435 reports
        found = SimpleNamespace(width=np.int32(self.module.size_px[0]), height=np.int32(self.module.size_px[1]),
                                fx=np.float32(610.5), fy=np.float32(611.25), ppx=np.float32(321.0), ppy=np.float32(239.5),
                                model="distortion.inverse_brown_conrady", coeffs=[np.float32(0.0)] * 5)
        video = SimpleNamespace(get_intrinsics=lambda: found)
        streams = {"color": SimpleNamespace(as_video_stream_profile=lambda: video)}
        return SimpleNamespace(get_device=lambda: SimpleNamespace(first_depth_sensor=lambda: scale),
                               get_stream=lambda kind: streams[kind])

    def wait_for_frames(self, timeout_ms):
        return next(self.module.frames)

    def stop(self):
        self.module.stopped = True


def fake_realsense(size_px=(WIDTH_PX, HEIGHT_PX), wait_s=0.0):
    module = SimpleNamespace(frames=numbered_frames(*size_px, wait_s=wait_s), started=None, stopped=False, size_px=size_px,
                             stream=SimpleNamespace(color="color", depth="depth"), format=SimpleNamespace(bgr8="bgr8", z16="z16"))
    module.pipeline = lambda: FakePipeline(module)
    module.context = lambda: SimpleNamespace(query_devices=lambda: ["D435"])

    def config():
        streams = []
        return SimpleNamespace(streams=streams, enable_stream=lambda *a: streams.append(a))

    module.config = config
    module.align = lambda to: SimpleNamespace(process=lambda frames: frames)
    return module


def open_source(size_px=(WIDTH_PX, HEIGHT_PX), wait_s=0.0):
    module = fake_realsense(size_px, wait_s)
    return RealSenseSource(size_px[0], size_px[1], 30, loader=lambda: module, numpy_loader=lambda: np), module


def test_the_depth_size_fits_the_colour_size():
    assert depth_size_px(1280, 720) == (1280, 720)
    assert depth_size_px(1920, 1080) == (1280, 720)  # the D435 has no 1920 x 1080 depth mode
    assert depth_size_px(848, 480) == (848, 480)
    assert depth_size_px(320, 240) == (640, 480)
    with pytest.raises(RealSenseUnavailable, match="1000 x 1000"):
        depth_size_px(1000, 1000)
    assert (1280, 720) in DEPTH_SIZES_PX and len(DEPTH_SIZES_PX) == 6


def test_the_depth_stream_is_asked_at_a_depth_size():
    _source, module = open_source(size_px=(1920, 1080))
    assert ("color", 1920, 1080, "bgr8", 30) in module.started
    assert ("depth", 1280, 720, "z16", 30) in module.started


def test_the_colour_intrinsics_are_python_numbers_and_deproject_a_pixel():
    source, _module = open_source()
    intrinsics = source.color_intrinsics()
    assert set(intrinsics) == {"width_px", "height_px", "fx_px", "fy_px", "ppx_px", "ppy_px", "model", "coeffs"}
    assert type(intrinsics["width_px"]) is int and type(intrinsics["height_px"]) is int
    assert all(type(intrinsics[key]) is float for key in ("fx_px", "fy_px", "ppx_px", "ppy_px"))
    assert type(intrinsics["model"]) is str and all(type(value) is float for value in intrinsics["coeffs"])
    x_mm, y_mm, z_mm = deproject(321.0 + 61.05, 239.5, 500.0, intrinsics)
    assert (x_mm, y_mm, z_mm) == pytest.approx((50.0, 0.0, 500.0))
    intrinsics["coeffs"].append(1.0)  # a copy: the caller cannot change the source's own
    assert len(source.color_intrinsics()["coeffs"]) == 5


def test_an_old_frame_keeps_its_own_depth_until_it_is_freed():
    source, _module = open_source()
    old = source.read()
    for _ in range(5):
        newest = source.read()
    assert source.depth_for(old)[0, 0] == 300 and source.depth_for(newest)[0, 0] == 305
    assert source.depth_samples(old, [(10, 10), (-3, 4), (10, HEIGHT_PX + 2)]) == [300.0, None, None]
    assert source.depth_mm_at(10, 10) == 305.0  # depth_mm_at still answers for the newest frame
    assert source.depth_for(old.copy()) is None and source.depth_samples(old.copy(), [(1, 1)]) == [None]
    key = id(old)
    assert key in source._kept
    del old
    gc.collect()
    assert key not in source._kept and list(source._kept) == [id(newest)]  # the frames in between were freed too


def test_a_kept_depth_is_given_only_to_its_own_frame():
    source, _module = open_source()
    frame, other = source.read(), source.read()
    source._kept[id(frame)] = (weakref.ref(other), source.depth_for(other))  # as if id(frame) had been reused
    assert source.depth_for(frame) is None and source.depth_samples(frame, [(1, 1)]) == [None]
    assert source.depth_for(other)[0, 0] == 301


def test_at_most_the_newest_frames_keep_their_depth():
    source, _module = open_source()
    frames = [source.read() for _ in range(KEPT_DEPTHS + 6)]
    assert len(source._kept) == KEPT_DEPTHS == 64
    assert all(source.depth_for(frame) is None for frame in frames[:6])
    assert source.depth_for(frames[6])[0, 0] == 306 and source.depth_for(frames[-1])[0, 0] == 300 + KEPT_DEPTHS + 5
    samples = source.depth_samples(frames[-1], [(5, 5)])
    assert type(samples[0]) is float


def test_reading_and_asking_at_the_same_time_raises_nothing():
    source, _module = open_source()
    shared, errors, lock, rounds = [source.read()], [], threading.Lock(), [0]

    def reader():
        try:
            for _ in range(200):
                frame = source.read()
                with lock:
                    shared[:] = (shared + [frame])[-80:]
                time.sleep(0)  # hand the interpreter to the asking thread
        except Exception as error:  # noqa: BLE001 (any error fails the test below)
            errors.append(error)

    thread = threading.Thread(target=reader)
    thread.start()
    while thread.is_alive():
        rounds[0] += 1
        with lock:
            frames = list(shared)
        for frame in frames:
            try:
                depth = source.depth_for(frame)
                values = source.depth_samples(frame, [(3, 3), (30, 20)])
                assert depth is None or depth.shape == (HEIGHT_PX, WIDTH_PX)
                assert all(value is None or type(value) is float for value in values)
            except Exception as error:  # noqa: BLE001
                errors.append(error)
        del frames
    thread.join()
    assert errors == [] and rounds[0] > 0


def test_the_frame_the_vision_session_detected_on_has_its_depth():
    source, module = open_source(wait_s=0.02)  # 64 frames at 0.02 s each: the frame stays kept for over 1 s
    choton = SimpleNamespace(yolo_lib=SimpleNamespace(detect=lambda frame, model, settings, H: []),
                             vision_lib=SimpleNamespace(load_homography=lambda: None))
    session = VisionSession(choton, {"camera_index": 0}, 1, 2.0, make_source=lambda settings: source,
                            load_model=lambda settings: object())
    session.start()
    try:
        frame = session.read()
        session.detect(frame)
        assert session.latest[0] is frame and session.source() is source
        values = source.depth_samples(session.latest[0], [(10, 10), (-1, -1)])
        assert type(values[0]) is float and 300.0 <= values[0] < 400.0 and values[1] is None
    finally:
        session.stop()
    assert module.stopped
