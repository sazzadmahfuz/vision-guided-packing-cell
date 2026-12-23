"""Positions for each robot on the V2 cell (adapters/calib3d.py, control/vision_v2.py), from the two 3D
calibration files. FIXED TEST DATA: calibrations and depth pictures are made here; no camera, no robot, and no
number in this file is a measurement of the cell."""

import importlib.util
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from cell_live import api_routes
from cell_live.adapters import calib3d
from cell_live.control.vision_v2 import V2_NOTE, v2_reply, v2_summary
from cell_live.tests.cellview_fakes import cell_config
from cell_live.tests.web_fakes import context

np = pytest.importorskip("numpy")
CHOTON = Path(__file__).resolve().parents[3] / "vision" / "box_colour"  # the teammate's realsense_lib.py
INTRINSICS = {"width_px": 1280, "height_px": 720, "fx_px": 910.8, "fy_px": 909.0, "ppx_px": 647.6, "ppy_px": 366.3}
TURN = math.radians(90.0)
ROTATION = [[math.cos(TURN), -math.sin(TURN), 0.0], [math.sin(TURN), math.cos(TURN), 0.0], [0.0, 0.0, -1.0]]  # the camera looks down
ROTATION[1] = [-value for value in ROTATION[1]]  # a proper rotation again (no mirror)
SHIFT = [300.0, 50.0, 800.0]
BELT_MM, CANDY_TOP_MM = 760.0, 742.0  # distance from the camera to the belt and to the top of a candy (made up)


def calibration(tmp_path, robot, mean=1.4, **changes):
    points = [[100.0 + 40 * n, -50.0 + 30 * n, 80.0 if n not in (2, 5) else 120.0] for n in range(8)]
    content = {"robot": robot, "created": "2026-12-04 10:00:00", "R": ROTATION, "t": SHIFT, "mean_error_mm": mean, "max_error_mm": mean + 1,
               "intrinsics": {"width": 1280, "height": 720, "fx": 910.8, "fy": 909.0, "cx": 647.6, "cy": 366.3},
               "camera_points_mm": points, "robot_points_mm": points, "pixels": [[0, 0]] * 8, **changes}
    path = tmp_path / f"calib3d_{robot}.json"
    path.write_text(json.dumps(content), encoding="utf-8")
    return path


def depth_picture(candy_box):
    """A flat belt with one candy on it, in the raw units of the camera (1 unit = 1 mm here)."""
    depth = np.full((720, 1280), BELT_MM, dtype=np.uint16)
    x1, y1, x2, y2 = candy_box
    depth[y1:y2, x1:x2] = CANDY_TOP_MM
    depth[y1:y1 + 3, x1:x2] = 0  # a strip without depth, as a shiny wrapper gives
    return depth


class Source:
    np = np
    depth_unit_m = 0.001

    def __init__(self, depth, intrinsics=INTRINSICS):
        self.depth, self.intrinsics = depth, intrinsics

    def depth_for(self, frame):
        return self.depth

    def color_intrinsics(self):
        return dict(self.intrinsics)


def vision(tmp_path, objects, depth, m1=True, nova=True, nova_mean=1.6, intrinsics=INTRINSICS):
    files = {"v2__calib3d_m1_file": str(calibration(tmp_path, "m1") if m1 else tmp_path / "none_m1.json"),
             "v2__calib3d_nova_file": str(calibration(tmp_path, "nova", mean=nova_mean) if nova else tmp_path / "none_nova.json")}
    config = cell_config(**{"cell__layout": "v2_draft", **files})
    session = SimpleNamespace(latest=("frame", objects, 0.0), source=lambda: Source(depth, intrinsics))
    rows = [{"type": one["type"], "conf": one["conf"], "color": "red", "edge": False, "x_robot": 1.0, "reachable": False} for one in objects]
    summary = {"state": "OK", "reason": "", "source": "live", "counts": {"candy": len(objects)}, "detections": rows,
               "ready": True, "feed": {"stop": True}, "usable": {"candy": 1}, "camera": {"width_px": 1280}}
    return SimpleNamespace(config=config, session=session, summary=lambda: summary), summary


CANDY = {"type": "candy", "conf": 0.9, "box": (600, 300, 700, 340), "u": 650.0, "v": 320.0, "edge": False}


def test_the_maths_is_chotons(tmp_path):
    spec = importlib.util.spec_from_file_location("choton_week6_realsense_lib", CHOTON / "realsense_lib.py")
    his = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(his)  # numpy only: the camera library is optional in his file
    his_intrinsics = {"fx": 910.8, "fy": 909.0, "cx": 647.6, "cy": 366.3}
    point = calib3d.camera_point(INTRINSICS, 650.0, 320.0, 742.0)
    assert point == pytest.approx(list(his.deproject(his_intrinsics, 650.0, 320.0, 742.0)))
    found = calib3d.load(calibration(tmp_path, "m1"))
    assert calib3d.robot_point(found, point) == pytest.approx(list(his.cam_to_robot(found, point)), abs=0.06)  # ours is rounded to 0.1 mm
    depth = depth_picture(CANDY["box"]).astype(np.float32)
    middle = depth[310:331, 625:676]  # his rule: the middle half of the box, the 20th percentile of what has depth
    assert calib3d.top_depth_mm(np, depth, CANDY["box"], 1.0) == pytest.approx(float(np.percentile(middle[middle > 0], 20)))


def test_the_top_of_an_object_is_found_and_too_little_depth_gives_none():
    depth = depth_picture(CANDY["box"])
    assert calib3d.top_depth_mm(np, depth, CANDY["box"], 1.0) == CANDY_TOP_MM  # the candy, not the belt around it
    assert calib3d.top_depth_mm(np, depth, (10, 10, 60, 40), 1.0) == BELT_MM
    assert calib3d.top_depth_mm(np, np.zeros((720, 1280), dtype=np.uint16), CANDY["box"], 1.0) is None
    assert calib3d.top_depth_mm(np, depth, (600, 300, 604, 303), 1.0) is None  # fewer than 10 pixels


def test_each_detection_gets_its_place_for_both_robots(tmp_path):
    seen, summary = vision(tmp_path, [CANDY], depth_picture(CANDY["box"]))
    reply = v2_reply(seen, summary)
    row = reply["detections"][0]
    point = calib3d.camera_point(INTRINSICS, 650.0, 320.0, CANDY_TOP_MM)
    expected = [round(sum(ROTATION[r][k] * point[k] for k in range(3)) + SHIFT[r], 1) for r in range(3)]
    assert row["depth_mm"] == CANDY_TOP_MM and row["xyz"] == {"m1pro": expected, "nova2": expected} and row["v2"] is True
    assert expected[2] == pytest.approx(800.0 - CANDY_TOP_MM)  # the camera looks down: robot z = 800 - distance
    assert "x_robot" not in row and "reachable" not in row and reply["ready"] is False and reply["usable"] == {}  # no V1 value
    assert reply["calibrations"]["m1pro"]["state"] == "OK" and reply["calibrations"]["nova2"]["mean_error_mm"] == 1.6
    assert reply["positions_note"].startswith("top of each object in each robot's own mm") and "3D calibration" in reply["v2"]


def test_a_calibration_above_the_limit_gives_no_position_and_a_missing_one_neither(tmp_path):
    seen, summary = vision(tmp_path, [CANDY], depth_picture(CANDY["box"]), nova_mean=6.86)  # as the Nova 2 file of 3 Dec
    reply = v2_reply(seen, summary)
    assert set(reply["detections"][0]["xyz"]) == {"m1pro"} and reply["calibrations"]["nova2"]["state"] == "FAIL"
    assert "mean error above 3 mm" in reply["calibrations"]["nova2"]["words"]
    (tmp_path / "none").mkdir()
    none, summary = vision(tmp_path / "none", [CANDY], depth_picture(CANDY["box"]), m1=False, nova=False)
    reply = v2_reply(none, summary)
    assert "xyz" not in reply["detections"][0] and reply["positions_note"] == "no usable 3D calibration: no position in robot mm"
    assert reply["v2"] == V2_NOTE and reply["calibrations"]["m1pro"]["state"] == "FAIL"


def test_no_depth_another_picture_size_and_changed_detections_give_no_number(tmp_path):
    no_depth, summary = vision(tmp_path, [CANDY], None)
    reply = v2_reply(no_depth, summary)
    assert reply["detections"][0]["depth_mm"] is None and reply["detections"][0]["xyz"] == {} and "no depth picture" in reply["positions_note"]
    other, summary = vision(tmp_path, [CANDY], depth_picture(CANDY["box"]), intrinsics={**INTRINSICS, "width_px": 1920, "height_px": 1080})
    reply = v2_reply(other, summary)
    assert "xyz" not in reply["detections"][0] and "calibrated with a 1280 x 720 picture, the camera now gives 1920 x 1080" in reply["positions_note"]
    changed, summary = vision(tmp_path, [CANDY, {**CANDY, "type": "card"}], depth_picture(CANDY["box"]))
    summary["detections"] = summary["detections"][:1]
    assert "the detections changed" in v2_reply(changed, summary)["positions_note"]


def test_the_vision_route_uses_it_on_the_v2_cell_only(tmp_path):
    seen, summary = vision(tmp_path, [CANDY], depth_picture(CANDY["box"]))
    code, reply = api_routes.handle_get(context(vision=seen), "/api/vision")
    assert code == 200 and reply["detections"][0]["xyz"]["m1pro"] and reply["depth_quality"] is None and "v2" in reply
    assert v2_summary(summary)["detections"][0] == {"type": "candy", "conf": 0.9, "color": "red", "edge": False, "top_edge": None,
                                                    "bottom_edge": None, "v2": True}
