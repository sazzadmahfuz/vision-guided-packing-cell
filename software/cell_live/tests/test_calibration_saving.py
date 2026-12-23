"""What the Calibration tab saves (control/calibration_session.py save and teach, control/calibration_files.py):
the calibration file and the settings that name it or hold a taught place. Robots, camera and the settings store
are stand-ins; every file goes to tmp_path. No hardware, and none of these numbers is a measurement."""

import json

import pytest

np = pytest.importorskip("numpy")

from cell_live.adapters import calib3d  # noqa: E402
from cell_live.config_store import LAB_FIELDS  # noqa: E402
from cell_live.control import calibration_files as files  # noqa: E402
from cell_live.control.calibration_view import state  # noqa: E402
from cell_live.tests.calibration_fakes import CROSSES_PX, JOINTS, Backend, Store, calibrate, camera_point, robot_point  # noqa: E402
from cell_live.tests.v2_fakes import ready_config  # noqa: E402

FILE_KEYS = ("v2.calib3d_m1_file", "v2.calib3d_nova_file")


@pytest.fixture
def backend(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "CALIBRATION_DIR", tmp_path / "never_the_real_folder")
    for name in FILE_KEYS:  # Save and use names its file in these two settings: the console must be allowed to change them
        assert LAB_FIELDS[name] == ("text",)
    made = []

    def make(**values):
        made.append(Backend(tmp_path, **values))
        return made[-1]

    yield make
    for one in made:
        one.calibration.let_go("end of the test")


def test_save_and_use_writes_the_file_and_names_it_in_the_settings(backend, tmp_path):
    one = backend()
    session = calibrate(one, "m1", off_mm=0.5)
    reply = session.save()
    path = tmp_path / "calibration" / "calib3d_m1.json"
    assert reply["ok"] and path.is_file() and not (tmp_path / "never_the_real_folder").exists()
    assert reply["message"].startswith(f"In use now for the M1 Pro: {path} (8 crosses, mean error 0.") and reply["message"].endswith(
        "The taught heights, the park places and the travel heights stay as they are.")
    (saved,) = one.config_store.saved
    assert (saved["section"], saved["key"], saved["value"], saved["status"]) == ("v2", "calib3d_m1_file", str(path), "VERIFIED")
    assert saved["source"].startswith("made on the Calibration tab on 20") and "the M1 Pro guided by hand to 8 crosses, mean error 0." in saved["source"]
    assert one.reloads == 1 and session.holding  # the backend's parts are built again once; the robot stays held
    loaded = calib3d.load(path)
    assert loaded["robot"] == "m1" and loaded["pixels"] == [list(cross) for cross in CROSSES_PX] and len(loaded["robot_points_mm"]) == 8
    assert loaded["intrinsics"] == {"width": 160, "height": 120, "fx": 610.5, "fy": 611.25, "cx": 321.0, "cy": 239.5}
    for u, v in CROSSES_PX:  # the file gives the console the places the robot touched, within the careless half millimetre
        assert calib3d.robot_point(loaded, camera_point(u, v)) == pytest.approx(robot_point(u, v), abs=0.6)
    now = state(session)
    assert now["saved"] == {"ok": True, "words": reply["message"], "file": str(path)} and now["steps"][5] == {"id": "result", "open": True, "done": True}
    assert now["next"].startswith("Done: the calibration is in use.")
    session.remove()  # a cross changes: what was saved is no longer what the page shows
    assert state(session)["saved"] is None


def test_a_file_inside_the_repo_is_named_from_the_repo_root():
    assert files.CALIBRATION_DIR.parts[-3:] == ("software", "cell_live", "calibration")
    assert files.setting_path(files.CALIBRATION_DIR / "calib3d_nova.json") == "software/cell_live/calibration/calib3d_nova.json"
    assert "notebooks" not in files.CALIBRATION_DIR.parts  # the teammates' folders are never written


@pytest.mark.parametrize("off_mm, lamp, saved", [(0.5, "OK", True), (2.6, "WARN", True), (3.6, "FAIL", False)])
def test_a_mean_error_above_3_mm_cannot_be_saved(backend, tmp_path, off_mm, lamp, saved):
    one = backend()
    session = calibrate(one, "nova", off_mm=off_mm)
    result = session.result()
    assert result["state"] == lamp and result["can_save"] is saved and (2.0 < session.work.fit["mean_error_mm"] <= 3.0) == (lamp == "WARN")
    reply = session.save()
    assert reply["ok"] is saved and (tmp_path / "calibration" / "calib3d_nova.json").exists() is saved
    assert len(one.config_store.saved) == (1 if saved else 0) and one.reloads == (1 if saved else 0)
    if not saved:
        assert reply["message"] == "the mean error is above the limit" and "cannot be saved" in result["words"]


def test_nothing_is_saved_before_every_cross_has_its_position_or_during_a_run(backend, tmp_path):
    one = backend()
    session = calibrate(one, "m1")
    session.add_cross(50, 50)  # a ninth cross that the robot has not touched
    assert session.save()["message"] == "record the robot's position at every cross first (4 or more)"
    session.remove()
    one.run.active = True
    assert session.save() == {"ok": False, "message": "a run is active: nothing is saved during a run"}
    assert session.teach("park")["message"].endswith("a run is active: settings cannot change now")
    assert not (tmp_path / "calibration").exists() and one.config_store.saved == [] and one.reloads == 0


def test_while_the_setting_is_not_a_lab_field_the_file_is_written_and_the_page_says_it_is_not_in_use(backend, tmp_path, monkeypatch):
    monkeypatch.delitem(LAB_FIELDS, "v2.calib3d_m1_file")
    one = backend()
    session = calibrate(one, "m1")
    reply = session.save()
    assert not reply["ok"] and (tmp_path / "calibration" / "calib3d_m1.json").is_file() and one.config_store.saved == []
    assert "NOT IN USE: v2.calib3d_m1_file is not a lab field: the console cannot change it (config_store.LAB_FIELDS)" in reply["message"]
    assert state(session)["saved"]["ok"] is False and state(session)["steps"][5]["done"] is False


def test_the_park_place_and_the_travel_height_of_the_m1_pro(backend):
    one = backend(config=ready_config(v2__m1_card_place_z_mm=150.1, v2__m1_card_pick_z_mm=77.0, v2__m1_tool_r_deg=-70.4))
    session = one.calibration
    session.choose("m1")
    assert session.teach("park")["message"] == "connect the robot first: the place is read while this tab holds it"
    session.hold(True)
    one.m1_net.pose = [251.34, -160.26, 181.07, -68.0, 0.0, 0.0]
    reply = session.teach("park")
    assert reply == {"ok": True, "message": "Saved for the M1 Pro: park place x 251.3, y -160.3 mm (v2.m1_park_x_mm, v2.m1_park_y_mm). "
                                           "The next run uses it; the gate on the Run screen checks it"}
    assert [(entry["key"], entry["value"], entry["status"]) for entry in one.config_store.saved] == [
        ("m1_park_x_mm", 251.3, "VERIFIED"), ("m1_park_y_mm", -160.3, "VERIFIED")]
    source = one.config_store.saved[0]["source"]
    assert source.startswith("taught on the Calibration tab on ") and source.endswith(
        "the M1 Pro guided by hand to its park place, it reported x 251.3, y -160.3, z 181.1 mm") and one.reloads == 1
    assert session.taught["notes"] == ["The tool angle of every move stays v2.m1_tool_r_deg = -70.4 deg: this press does not change it"]
    one.m1_net.pose[2] = 140.0
    assert session.teach("travel")["ok"] and one.config_store.saved[-1]["key"] == "m1_travel_z_mm" and one.config_store.saved[-1]["value"] == 140.0
    assert session.taught["notes"] == ["NOT ABOVE EVERY TAUGHT HEIGHT: v2.m1_card_place_z_mm = 150.1 mm. The gate refuses a run until the "
                                       "travel height is above them"]
    assert one.sent("m1") == ["ClearError()", "EnableRobot()", "StartDrag()"] and state(session)["steps"][6]["done"]  # teaching sends nothing


def test_the_park_place_of_the_nova_2_comes_with_its_joints_and_its_tool_direction(backend):
    one = backend(config=ready_config(v2__nova_tool_dy_mm=-10))
    session = one.calibration
    session.choose("nova")
    session.hold(True)
    one.nova_net.pose = [-318.44, 390.06, 225.5, 179.96, 0.12, 44.0]
    assert session.teach("park")["ok"]
    saved = {entry["key"]: entry["value"] for entry in one.config_store.saved}
    assert saved == {"nova_park_x_mm": -318.4, "nova_park_y_mm": 390.1, "nova_park_joints": "-216.33, -34.51, -80.92, 29.65, 86.91, 9.63",
                     "nova_tool_rxryrz_deg": "180.0, 0.1, 44.0"} and one.reloads == 1  # four settings, the backend built again once
    assert [float(part) for part in saved["nova_park_joints"].split(",")] == JOINTS
    assert "rx, ry, rz 180.0, 0.1, 44.0 deg and the joint angles -216.33" in one.config_store.saved[2]["source"]
    assert session.taught["notes"] == ["v2.nova_tool_dy_mm = -10 mm was set for the tool direction before this press: check it on the Settings screen"]
    assert session.teach("travel")["ok"] and one.config_store.saved[-1]["value"] == 225.5 and one.config_store.saved[-1]["key"] == "nova_travel_z_mm"
    one.nova_net.joints = [float("nan"), *JOINTS[1:]]  # a joint angle that is not a number in the robot's packet
    assert session.teach("park")["message"] == "the Nova 2 did not report its six joint angles and its tool angles: nothing was saved"
    assert len(one.config_store.saved) == 5


class DiskStore(Store):
    """A store whose settings file is the real one in memory, so that an old value can be read and set back."""

    def __init__(self, path, refuse):
        super().__init__(refuse)
        self.path = path

    def config_source(self):
        return type("Config", (), {"path": self.path})()


def test_a_park_place_is_never_half_saved(backend, tmp_path):
    config = ready_config()
    path = tmp_path / "live_config.json"
    path.write_text(json.dumps(config.raw), encoding="utf-8")
    one = backend(config=config, store=DiskStore(path, {"v2.nova_park_joints": "the disk is full"}))
    session = one.calibration
    session.choose("nova")
    session.hold(True)
    reply = session.teach("park")
    assert not reply["ok"] and "v2.nova_park_joints was not saved: the disk is full" in reply["message"]
    assert "v2.nova_park_x_mm was set back to its old value; v2.nova_park_y_mm was set back to its old value" in reply["message"]
    was = config.raw["v2"]
    assert [(entry["key"], entry["value"], entry["source"]) for entry in one.config_store.saved[2:]] == [
        ("nova_park_x_mm", was["nova_park_x_mm"]["value"], was["nova_park_x_mm"]["source"]),
        ("nova_park_y_mm", was["nova_park_y_mm"]["value"], was["nova_park_y_mm"]["source"])]
    assert session.taught["ok"] is False and one.reloads == 1  # the console reads the file again, as it now is


def test_a_value_outside_its_range_refuses_the_whole_press_before_anything_is_written(backend):
    one = backend()
    session = one.calibration
    session.choose("m1")
    session.hold(True)
    one.m1_net.pose = [120.0, 950.0, 300.0, 0.0, 0.0, 0.0]
    assert session.teach("park")["message"] == "NOT saved (park place x 120.0, y 950.0 mm): v2.m1_park_y_mm = 950.0 must be from -900 to 900"
    assert "v2.m1_travel_z_mm = 300.0 must be from 0 to 245" in session.teach("travel")["message"]
    assert one.config_store.saved == [] and one.reloads == 0
