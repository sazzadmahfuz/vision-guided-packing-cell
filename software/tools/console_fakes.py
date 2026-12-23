"""Fixed test data for the console screenshots (tools/console_screens.py). No robot, camera or network device.

Every number and text here is FIXED TEST DATA, chosen so the screens have something to show. None is measured and
none describes the cell: the run log, the component results, the detections and the depth heights are made up for
the pictures (no D435 is attached to this laptop). The object-belt output texts and the Nova 2 readiness text are
the real checks' own words, run on the fixed feedback packet and live_config.json (real_check_results). Nothing here
moves a robot or writes an output: every run action and every settings save answers "refused".
"""

from __future__ import annotations

import base64
import contextlib
import copy
import csv
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

from cell_live import api_routes
from cell_live.checks import build_checks
from cell_live.config_store import ConfigStore
from cell_live.live_config import LiveConfig, load_live_config
from cell_live.poller import Poller
from cell_live.status import NOT_OBSERVABLE, OK, CheckResult
from cell_live.tests.web_fakes import FakeVisionService, FixedCheck, context

TEST = "[fixed test data] "  # in front of every detail, so a cut-off line still says it
REFUSED = "refused: this console shows fixed test data for screenshots, there is no run and no robot"
NOT_ON_BELT = "measured only on the object belt (CONFIRM)"
FRAMES_PER_STREAM = 3  # SETTING: frames sent per MJPEG reply, then the reply ends so the page can finish loading
STREAM_MAX_FPS = 10.0  # SETTING: frames per second of the test streams (3 frames take 0.3 s)
PICTURE_PX = (1280, 720)  # SETTING: width, height of the test pictures, the size the camera check expects
# An 8 x 8 grey JPEG, used when OpenCV is not installed (made once with cv2.imencode, quality 50).
GREY_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABALDA4MChAODQ4SERATGCgaGBYWGDEjJR0oOjM9PDkzODdASFxOQERXRTc4UG1RV19iZ2hnPk1xeXBk"
    "eFxlZ2P/2wBDARESEhgVGC8aGi9jQjhCY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2P/wAARCAAIAAgDASIA"
    "AhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0Kx"
    "wRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ip"
    "qrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREA"
    "AgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldY"
    "WVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3"
    "+Pn6/9oADAMBAAIRAxEAPwDMooooA//Z")

# The outputs on while a run picks: DO1 (vacuum), DO3, DO4 (held at its forward level by the run, robot_session.py)
# and DO16. What each level means is not written here: the real checks say it from live_config.json (REAL_TEXT_IDS).
FEEDBACK_DATA = {"pose_xyzr": [301.2, -118.4, 63.7, -73.8], "robot_mode": 7, "robot_mode_name": "ROBOT_MODE_RUNNING",
                 "digital_outputs_on": [1, 3, 4, 16], "digital_inputs_on": [], "bit_order": "bit 0 = channel 1 (CONFIRM)",
                 "enable_status": 1, "error_status": 0, "packet_age_s": 0.0}
REAL_TEXT_IDS = ("object_belt_do3", "object_belt_dir", "object_belt_power", "nova_readiness")
FIXED_RESULTS: dict[str, tuple[str, str, dict[str, Any]]] = {  # id -> (state, detail, data); REAL_TEXT_IDS come from fixed_results
    "dobot_dashboard": (OK, "Connected; robot mode 7 ROBOT_MODE_RUNNING; no alarms", {"robot_mode": 7}),
    "dobot_feedback": (OK, "Packet OK; pose x=301.2 y=-118.4 z=63.7 mm r=-73.8 deg; enabled=1", FEEDBACK_DATA),
    "camera": (OK, "camera in use by the vision session: 1280x720, 30.0 frames/s, last frame 0.3 s ago",
               {"width_px": 1280, "height_px": 720, "fps": 30.0, "frame_age_s": 0.3, "in_use_by_run": True}),
    "vision_model": (OK, "model loaded, classes ['box', 'candy', 'card', 'lid'], confidence limit 0.5", {}),
    "calibration": (OK, "created 2026-11-28T15:10:00, mean error 1.90 mm, 5 points", {"points": 5}),
    "robodk": (OK, "RoboDK API answers at 127.0.0.1:20500", {}),
    "box_belt_nano": (NOT_OBSERVABLE, "the UNO is not connected to this laptop: it runs the box belt on its own sensor, "
                                      "and the camera confirms the box", {}),
    "nova_feedback": (NOT_OBSERVABLE, "this laptop has no 192.168.5.x address, so no connection to the Nova 2 was tried: "
                                      "connect this PC to the Nova 2's network", {"reason": "not on the Nova 2 network"}),
}


class PacketLink:
    """Stands in for DobotLink in the object-belt output checks: one fixed feedback packet, read just now."""

    def __init__(self, outputs_on: list[int]) -> None:
        bits = sum(1 << (channel - 1) for channel in outputs_on)  # bit 0 = channel 1, as on_channels reads it
        self.last_packet = SimpleNamespace(fields={"digital_outputs": bits})

    def feedback_failed_since_last_packet(self) -> None:
        return None

    def packet_age_s(self) -> float:
        return 0.0


def real_check_results(config: LiveConfig) -> dict[str, CheckResult]:
    """The real checks that read only a feedback packet or live_config.json, run once: the three object-belt outputs
    on the fixed packet (FEEDBACK_DATA) and the Nova 2 readiness. Their words follow live_config.json. No socket opens."""
    checks = build_checks(config, link=PacketLink(FEEDBACK_DATA["digital_outputs_on"]))
    return {check.id: check.run() for check in checks if check.id in REAL_TEXT_IDS}


def fixed_results(config: LiveConfig) -> dict[str, tuple[str, str, dict[str, Any]]]:
    """FIXED_RESULTS and the results of real_check_results, as id -> (state, detail, data)."""
    real = real_check_results(config)
    return {**FIXED_RESULTS, **{check_id: (result.state, result.detail, dict(result.data)) for check_id, result in real.items()}}

# Fixed test data: the checks that time a reply in the real code (a socket or the model load); the others give None.
FIXED_LATENCY_MS = {"dobot_dashboard": 4.0, "dobot_feedback": 2.0, "vision_model": 850.0, "robodk": 1.5}

RUN_LOG = """# TEST DATA written by tools/console_fakes.py for console screenshots: not a run of the cell
time_s,box,state,event,command,reply,detections,fault
2.000,1,WAIT_BOX,enter WAIT_BOX,,,,
61.200,1,BOX_DONE,"box 1: done; placed ['red candy', 'white card', 'red candy']; lid on",,,,
63.000,2,WAIT_BOX,enter WAIT_BOX,,,,
66.400,2,FEED_OBJECTS,enter FEED_OBJECTS,,,,
74.800,2,LOOK,enter LOOK,,,,
78.900,2,PICK_PLACE,enter PICK_PLACE,,,,
78.900,2,PICK_PLACE,"pick candy 1/2: red candy, turn +0 deg",,,"candy 0.93 (288.4, -131.0) +0deg",
82.500,2,PICK_PLACE,port 29999,"DO(1,1)","0,{},DO(1,1);",,
"""


def log_rows() -> list[dict[str, str]]:
    """The rows of RUN_LOG without its first line, as control/runlog.py keeps them for the run state (all texts)."""
    return list(csv.DictReader(RUN_LOG.splitlines()[1:]))


def screen_config(camera_kind: str = "realsense") -> LiveConfig:
    """live_config.json as loaded now, copied in memory with camera.kind set for the pictures and the object belt
    levels of 17 Nov (locked in the file since the cell is rewired for V2; the pictures show a V1 picking run). Nothing is saved."""
    live = load_live_config()
    raw = copy.deepcopy(live.raw)
    raw["camera"]["kind"]["value"], raw["cell"]["layout"]["value"] = camera_kind, "v1"  # console_fakes_v2.py has the V2 cell
    for key, level in (("belt_on_value", 0), ("belt_dir_forward_value", 1), ("belt_enable_on_value", 1)):
        raw["dobot"][key].update(value=level, status="VERIFIED")
    return LiveConfig(raw, live.path)


def fixed_checks(real_checks: list[Any], results: dict[str, tuple[str, str, dict[str, Any]]]) -> list[FixedCheck]:
    """One fixed result (from fixed_results) per real check, with the real check's id, name, kind and interval. A real
    check without a result stops the tool: the screens would show it as UNKNOWN and look like a fault."""
    missing = [check.id for check in real_checks if check.id not in results]
    if missing:
        raise KeyError(f"tools/console_fakes.py has no fixed result for the check(s) {missing}: add them to FIXED_RESULTS")
    fixed = []
    for check in real_checks:
        state, detail, data = results[check.id]
        stand_in = FixedCheck(check.id, CheckResult(state, TEST + detail, FIXED_LATENCY_MS.get(check.id), dict(data)), getattr(check, "kind", "hardware"))
        stand_in.name, stand_in.interval_s = check.name, check.interval_s
        fixed.append(stand_in)
    return fixed


class FixedRun:
    """A run in PICK_PLACE, box 2 of 3, whose run_log is the test log. Every action is refused."""

    active = False

    def __init__(self, run_log: Path) -> None:
        self.run_log = run_log

    def status(self) -> dict[str, Any]:
        return {"state": "PICK_PLACE", "step": "PICK_PLACE", "step_elapsed_s": 3.6, "box": 2, "boxes": 3, "pause_reason": "",
                "fault": "", "outputs": [], "box_results": ["box 1: done"], "finished": False, "run_log": str(self.run_log),
                "events": log_rows(), "last_arm": None}

    def _refused(self, body: Any = None) -> dict[str, Any]:
        return {"ok": False, "message": REFUSED}

    arm = start = gate = pause = resume = skip = abort = estop = belt_stop = clear_alarm = _refused


class ReadOnlyConfigStore(ConfigStore):
    """The settings as they are on disk now, for GET /api/config. A save is refused and writes nothing."""

    def save(self, body: dict[str, Any]) -> dict[str, Any]:
        return {"saved": False, "problems": [REFUSED]}


def detection(kind: str, conf: float, color: str, x_mm: float, y_mm: float, angle_deg: float, reachable: bool = True) -> dict[str, Any]:
    return {"type": kind, "conf": conf, "color": color, "x_robot": x_mm, "y_robot": y_mm, "angle": angle_deg, "edge": False,
            "top_edge": False, "reachable": reachable, "bottom_edge": False, "hidden_mm": None, "out_of_reach_mm": None,
            "out_of_reach_j1_deg": None}


DETECTIONS = [detection("candy", 0.93, "red", 288.4, -131.0, 0.0), detection("candy", 0.9, "red", 312.7, -96.5, 0.0),
              detection("card", 0.91, "white", 300.2, -118.6, 12.0), detection("box", 0.88, "brown", 369.1, 17.4, 0.0, False),
              detection("lid", 0.86, "brown", 372.0, 118.3, 0.0, False)]
PICTURE_SPOTS_PX = [(330, 470), (520, 380), (420, 560), (900, 330), (1120, 330)]  # SETTING: box centres in the test picture
CAMERA_STATUS = {"model_loaded": True, "running": True, "width_px": 1280, "height_px": 720, "fps": 30.0, "frame_age_s": 0.3,
                 "camera_error": ""}


def fixed_summary() -> dict[str, Any]:
    """The vision summary in the shape of control/vision_service.py summary(): 2 candies, 1 card, 1 box, 1 lid."""
    return {"state": "OK", "reason": "", "source": "run", "counts": {"card": 1, "candy": 2, "box": 1, "lid": 1},
            "usable": {"card": 1, "candy": 2}, "ready": True, "ready_frames": 3, "ready_needed": 3,
            "want": {"card": 1, "candy": 2}, "detections": [dict(row) for row in DETECTIONS], "camera": dict(CAMERA_STATUS),
            "feed": {"stop": True, "reason": "1 card and 2 candies in the pick area", "counts": "1 card, 2 candies",
                     "stop_y_mm": -60.0},
            "detections_age_s": 0.4, "box": {"ok": True, "words": "open box under the box slot"},
            "lid": {"ok": True, "words": "lid left of the box, in reach"}, "view_note": ""}


def stand_in_picture(depth: bool) -> bytes:
    """A JPEG that says it is a test picture (OpenCV when installed, imported here only), else an 8 x 8 grey JPEG."""
    try:
        import cv2
        import numpy
    except ImportError:
        return GREY_JPEG
    width_px, height_px = PICTURE_PX
    if depth:
        ramp = numpy.linspace(230, 30, width_px, dtype=numpy.uint8)
        picture = cv2.cvtColor(numpy.tile(ramp, (height_px, 1)), cv2.COLOR_GRAY2BGR)
    else:
        picture = numpy.full((height_px, width_px, 3), (58, 66, 72), numpy.uint8)
        for row, (x_px, y_px) in zip(DETECTIONS, PICTURE_SPOTS_PX):
            cv2.rectangle(picture, (x_px - 40, y_px - 30), (x_px + 40, y_px + 30), (90, 200, 120), 3)
            cv2.putText(picture, row["type"], (x_px - 38, y_px - 38), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (90, 200, 120), 2)
    words = "FIXED TEST DEPTH PICTURE: not the cell" if depth else "FIXED TEST PICTURE: not the cell"
    cv2.putText(picture, words, (40, 70), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (255, 255, 255), 3)
    ok, encoded = cv2.imencode(".jpg", picture)
    return encoded.tobytes() if ok else GREY_JPEG


class FiniteFrames:
    """FRAMES_PER_STREAM frames, then None, counted per server thread: each MJPEG reply has its own thread, so
    every reply (camera and depth at the same time, and on every screen) gets its frames and then ends."""

    def __init__(self, frame: Any) -> None:
        self.frame, self._sent = frame, threading.local()

    def next(self) -> Any:
        sent = getattr(self._sent, "count", 0)
        self._sent.count = sent + 1 if sent < FRAMES_PER_STREAM else 0
        return self.frame if sent < FRAMES_PER_STREAM else None


class EncodedJpeg(bytes):
    def tobytes(self) -> bytes:
        return bytes(self)


class FixedVision(FakeVisionService):
    """Vision with the fixed summary, a finite camera stream and, with camera.kind = realsense, a finite depth stream
    through control/depth_stream.py's own code (session.source().depth_picture and the cv2 that encodes it)."""

    stream_max_fps = STREAM_MAX_FPS

    def __init__(self, config: LiveConfig) -> None:
        super().__init__(frames=(), summary=fixed_summary())
        self.config = config
        self._camera = FiniteFrames(stand_in_picture(depth=False))
        depth = FiniteFrames(stand_in_picture(depth=True))
        realsense = config.raw["camera"]["kind"]["value"] == "realsense"  # a usb source has no depth picture
        source = SimpleNamespace(depth_picture=lambda near_mm, far_mm: depth.next()) if realsense else SimpleNamespace()
        self.session = SimpleNamespace(source=lambda: source)
        self.choton = SimpleNamespace(vision_lib=SimpleNamespace(cv2=SimpleNamespace(
            imencode=lambda suffix, picture: (True, EncodedJpeg(picture)))))

    def jpeg(self) -> bytes | None:
        return self._camera.next()

    def summary(self) -> dict[str, Any]:
        return fixed_summary()

    def start_async(self) -> dict[str, Any]:
        return {"ok": False, "message": REFUSED}


FIXED_QUALITY = {"state": "OK", "valid_pct": 96.4, "plane_rms_mm": 1.8, "camera_height_mm": 612.0,
                 "note": "fixed test data: no D435 is attached to this laptop"}
FIXED_HEIGHTS_MM = {"card": 0.6, "candy": 17.5}  # fixed test data, not measured


def fixed_depth_view(vision: Any, summary: dict[str, Any]) -> dict[str, Any]:
    """In the shape of control/depth_stream.py depth_view(): fixed test data, because no D435 is attached."""
    rows = []
    for row in summary.get("detections") or []:
        height_mm = FIXED_HEIGHTS_MM.get(row.get("type"))
        rows.append({**row, "height_mm": height_mm, "height_note": "fixed test data" if height_mm is not None else NOT_ON_BELT})
    return {"depth_quality": dict(FIXED_QUALITY), "detections": rows}


@contextlib.contextmanager
def fixed_depth_heights() -> Iterator[None]:
    """Patches cell_live.api_routes.depth_view with fixed_depth_view in this process only, and always restores it."""
    original = api_routes.depth_view
    api_routes.depth_view = fixed_depth_view
    try:
        yield
    finally:
        api_routes.depth_view = original


def screen_context(log_folder: Path, camera_kind: str = "realsense") -> SimpleNamespace:
    """The console context of the screenshots: fixed checks (not started), the fixed run, vision and settings."""
    config = screen_config(camera_kind)
    run_log = Path(log_folder) / "TEST_DATA_console_screens.csv"
    run_log.write_text(RUN_LOG, encoding="utf-8")
    poller = Poller(fixed_checks(build_checks(config), fixed_results(config)))
    return context(poller=poller, run=FixedRun(run_log), vision=FixedVision(config),
                   config_store=ReadOnlyConfigStore(lambda: config), unknowns=config.unknowns)
