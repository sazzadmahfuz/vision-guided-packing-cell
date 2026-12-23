"""What the Calibration tab writes: the calibration file, in the format of the teammate's script, and the settings
that name it or hold a taught place. Standard library only.

The file is software/cell_live/calibration/calib3d_<robot>.json with the keys of save_calib in
notebooks/week-06/Choton/code/realsense_lib.py (robot, created, R, t, mean_error_mm, max_error_mm, intrinsics,
camera_points_mm, robot_points_mm, pixels); the one before is kept as calib3d_<robot>_previous.json. Nothing is
written into notebooks/. Settings go through the Settings screen's own store (config_store.save: lab fields only,
a new source, the old file kept as .bak), all of one press or none, and then the backend's parts are built again once.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ..adapters import calib3d
from ..adapters.tool_mark import MARK_IDS, MARK_SIDE_MM
from ..checks.calibration3d import ONE_HEIGHT, ONE_HEIGHT_MARK, TWO_HEIGHTS_MM, rotation_problem
from ..checks.v2_build import calibration3d_checks
from ..config_store import LAB_FIELDS, check_type
from ..live_config import REPO_ROOT, load_live_config
from ..status import FAIL, OK, WARN

CALIBRATION_DIR = Path(__file__).resolve().parents[1] / "calibration"
# notebooks/week-06/Choton/Calibration_guide.md: goal mean < 2 mm, above 3 mm make it again, 6 to 8 crosses
# (v2.calib3d_mean_error_goal_mm, _redo_mm and calib3d_crosses_min hold the same numbers and are read first)
GOAL_MM, REDO_MM, CROSSES_MIN = 2.0, 3.0, 6
STAYS = "The taught heights, the park places and the travel heights stay as they are."


def _v2(config: Any, key: str) -> Any:
    return (((getattr(config, "raw", None) or {}).get("v2") or {}).get(key) or {}).get("value")


def limits(config: Any) -> tuple[float, float, int]:
    """(goal mm, limit mm, crosses the guide asks for), from the settings the calibration rows use."""
    found = [_v2(config, key) for key in ("calib3d_mean_error_goal_mm", "calib3d_mean_error_redo_mm", "calib3d_crosses_min")]
    goal_mm, redo_mm, least = (value if isinstance(value, (int, float)) else default for value, default in zip(found, (GOAL_MM, REDO_MM, CROSSES_MIN)))
    return float(goal_mm), float(redo_mm), int(least)


def judge(fit: dict[str, Any], robot_points_mm: list[list[float]], config: Any) -> dict[str, Any]:
    """The lamp of a fit, by the rules the calibration row uses afterwards (checks/calibration3d.py)."""
    goal_mm, redo_mm, least = limits(config)
    mean_mm, worst_mm, heights = fit["mean_error_mm"], fit["max_error_mm"], [point[2] for point in robot_points_mm]
    notes = []
    if len(robot_points_mm) < least:
        notes.append(f"only {len(robot_points_mm)} crosses, the guide asks for {least} or more")
    if max(heights) - min(heights) < TWO_HEIGHTS_MM:
        notes.append(ONE_HEIGHT_MARK if fit.get("offset_mm") is not None else ONE_HEIGHT)
    numbers = f"mean error {mean_mm:.2f} mm, worst cross {worst_mm:.2f} mm, {len(robot_points_mm)} crosses"
    if mean_mm > redo_mm:
        return {"state": FAIL, "notes": notes, "words": f"{numbers}: above the limit of {redo_mm:g} mm, so it cannot be saved. Use Record "
                "again on the cross with the largest error, with the tip exactly on the cross"}
    if mean_mm > goal_mm:
        return {"state": WARN, "notes": notes, "words": f"{numbers}: above the goal of {goal_mm:g} mm, under the limit of {redo_mm:g} mm. It can be used"}
    return {"state": WARN if notes else OK, "notes": notes, "words": f"{numbers}: within the goal of {goal_mm:g} mm"}


def file_content(robot_key: str, fit: dict[str, Any], intrinsics: dict[str, Any], crosses: list[dict[str, Any]]) -> dict[str, Any]:
    """The calibration as save_calib writes it. intrinsics: of the frozen picture (RealSenseSource.color_intrinsics)."""
    robot_points = fit.get("robot_points_mm") or [cross["robot_mm"] for cross in crosses]  # of a mark: where the mark was
    mark = {} if fit.get("offset_mm") is None else {"tool_mark": {
        "id": MARK_IDS[robot_key], "side_mm": MARK_SIDE_MM, "mark_on": fit["mark_on"], "offset_mm": list(fit["offset_mm"]),
        "offset_from": fit["offset_from"], "readings": sum(1 for cross in crosses if cross.get("mark"))},
        # where the tool's TIP stood for each row (robot_points_mm holds the mark's places): the calibration drive goes there again
        "tip_points_mm": [list(cross["robot_mm"]) for cross in crosses]}
    return {"robot": robot_key, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "R": fit["R"], "t": fit["t"],
            "mean_error_mm": fit["mean_error_mm"], "max_error_mm": fit["max_error_mm"],
            "intrinsics": {"width": intrinsics["width_px"], "height": intrinsics["height_px"], "fx": intrinsics["fx_px"],
                           "fy": intrinsics["fy_px"], "cx": intrinsics["ppx_px"], "cy": intrinsics["ppy_px"]},
            "camera_points_mm": [list(cross["camera_mm"]) for cross in crosses],
            "robot_points_mm": [list(point) for point in robot_points],
            "pixels": [[cross["u"], cross["v"]] for cross in crosses], **mark}


def saved_mark(config: Any, robot_key: str) -> dict[str, Any] | None:
    """{"mark_on", "offset_mm"}: where the tool's mark sat when the calibration in use was made, or None."""
    try:
        found = calib3d.load(config.path_value("v2", f"calib3d_{robot_key}_file")) or {}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    mark = found.get("tool_mark")
    return mark if isinstance(mark, dict) and mark.get("mark_on") and mark.get("offset_mm") is not None else None


def write_file(folder: Path, robot_key: str, content: dict[str, Any]) -> Path:
    """Write calib3d_<robot>.json; the file that was there becomes calib3d_<robot>_previous.json. OSError when the
    new file does not read back as the calibration that was written."""
    folder.mkdir(parents=True, exist_ok=True)
    target, part = folder / f"calib3d_{robot_key}.json", folder / f"calib3d_{robot_key}.json.part"
    part.write_text(json.dumps(content, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    read_back = calib3d.load(part)
    if read_back != content or rotation_problem(read_back["R"]):
        part.unlink(missing_ok=True)
        raise OSError(f"{target.name} did not read back as the calibration that was fitted: nothing was replaced")
    same = lambda found: {**(found or {}), "created": ""} == {**content, "created": ""}  # noqa: E731 (short local helper)
    if target.exists() and not same(calib3d.load(target)):  # a second press of Save and use keeps the real file before
        target.replace(folder / f"calib3d_{robot_key}_previous.json")
    part.replace(target)
    return target


def setting_path(path: Path) -> str:
    """The path as a setting holds it: from the repo root when the file lies inside the repo."""
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def entry(key: str, value: Any, source: str) -> dict[str, Any]:
    return {"section": "v2", "key": key, "value": value, "status": "VERIFIED", "source": source}


def _refusal(one: dict[str, Any]) -> str:
    name = f"{one['section']}.{one['key']}"
    rule = LAB_FIELDS.get(name)
    if rule is None:
        return f"{name} is not a lab field: the console cannot change it (config_store.LAB_FIELDS)"
    why = check_type(rule, one["value"])
    return f"{name} = {one['value']!r} {why}" if why else ""


def save_settings(context: Any, entries: list[dict[str, Any]]) -> dict[str, Any]:
    """{"saved": names, "problems": why not, "reloaded": words}. All entries or none: each is checked before the
    first is written, and when a later one still fails, the ones already written get their old value back."""
    store, run = getattr(context, "config_store", None), getattr(context, "run", None)
    if store is None:
        return {"saved": [], "problems": ["this backend has no settings file"], "reloaded": ""}
    if run is not None and run.active:
        return {"saved": [], "problems": ["a run is active: settings cannot change now"], "reloaded": ""}
    problems = [why for why in map(_refusal, entries) if why]
    if problems:
        return {"saved": [], "problems": problems, "reloaded": ""}
    try:
        before = load_live_config(store.config_source().path).raw
    except (ValueError, OSError, AttributeError):  # LiveConfigError is a ValueError
        before = {}
    saved: list[dict[str, Any]] = []
    for one in entries:
        result = store.save(dict(one))
        if not result["saved"]:
            problems = [f"{one['section']}.{one['key']} was not saved: {'; '.join(result['problems'])}"]
            for done in saved:  # back to what it was: a park place must never be half the old one and half the new
                old = (before.get(done["section"]) or {}).get(done["key"])
                back = store.save({**done, "value": old["value"], "status": old["status"], "source": old["source"]}) if old else {"saved": False}
                problems.append(f"{done['section']}.{done['key']} " + ("was set back to its old value" if back["saved"]
                                else f"KEEPS ITS NEW VALUE {done['value']!r}: set it by hand on the Settings screen"))
            saved = []
            break
        saved.append(one)
    reload = getattr(context, "reload", None)
    return {"saved": [f"{one['section']}.{one['key']}" for one in saved], "problems": problems,
            "reloaded": reload() if callable(reload) and (saved or problems) else ""}


def taught_entries(kind: Any, what: str, reading: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    """(the settings one press of 'park place' or 'travel height' saves, what was taught in words)."""
    pose, when, key = reading["pose"], time.strftime("%d %b %Y, %H:%M:%S"), kind.key
    x_mm, y_mm, z_mm = (round(value, 1) for value in pose[:3])
    where = f"x {x_mm:.1f}, y {y_mm:.1f}, z {z_mm:.1f} mm"
    if what == "travel":
        source = f"taught on the Calibration tab on {when}: the {kind.name} guided by hand to its travel height, it reported {where}"
        return [entry(f"{key}_travel_z_mm", z_mm, source)], f"travel height {z_mm:.1f} mm"
    source = f"taught on the Calibration tab on {when}: the {kind.name} guided by hand to its park place, it reported {where}"
    entries = [entry(f"{key}_park_x_mm", x_mm, source), entry(f"{key}_park_y_mm", y_mm, source)]
    words = f"park place x {x_mm:.1f}, y {y_mm:.1f} mm"
    if key == "nova":  # a six-axis arm also needs its joint angles (its one joint move goes there) and the tool's direction
        joints, angles = reading.get("joints") or [], pose[3:6]
        if len(joints) < 6 or len(angles) < 3 or any(value is None for value in [*joints[:6], *angles]):
            raise ValueError("the Nova 2 did not report its six joint angles and its tool angles: nothing was saved")
        joint_text, angle_text = ", ".join(f"{value:.2f}" for value in joints[:6]), ", ".join(f"{value:.1f}" for value in angles)
        source += f", rx, ry, rz {angle_text} deg and the joint angles {joint_text} deg"
        entries += [entry("nova_park_joints", joint_text, source), entry("nova_tool_rxryrz_deg", angle_text, source)]
        words += f", joints {joint_text} deg, tool rx, ry, rz {angle_text} deg"
    return entries, words


def taught_notes(config: Any, key: str, what: str, entries: list[dict[str, Any]]) -> list[str]:
    """What a person should know after a press: what the gate will ask, and what stays as it was."""
    if what == "travel":
        travel_mm = entries[0]["value"]
        low = [f"v2.{name} = {one['value']:g} mm" for name, one in ((getattr(config, "raw", None) or {}).get("v2") or {}).items()
               if name.startswith(f"{key}_") and name.endswith(("_pick_z_mm", "_place_z_mm")) and isinstance(one.get("value"), (int, float))
               and one["value"] >= travel_mm]
        return [f"NOT ABOVE EVERY TAUGHT HEIGHT: {', '.join(low)}. The gate refuses a run until the travel height is above them"] if low else []
    if key == "m1":
        return [f"The tool angle of every move stays v2.m1_tool_r_deg = {_v2(config, 'm1_tool_r_deg')} deg: this press does not change it"]
    shifts = {name: _v2(config, name) for name in ("nova_tool_dx_mm", "nova_tool_dy_mm")}
    moved = ", ".join(f"v2.{name} = {value:g} mm" for name, value in shifts.items() if isinstance(value, (int, float)) and value)
    return [f"{moved} was set for the tool direction before this press: check it on the Settings screen"] if moved else []


def taught_now(config: Any, key: str) -> dict[str, Any]:
    """The taught values in the settings now, for the page."""
    names = [f"{key}_park_x_mm", f"{key}_park_y_mm", f"{key}_travel_z_mm", *(["nova_park_joints", "nova_tool_rxryrz_deg"] if key == "nova" else ["m1_tool_r_deg"])]
    return {name: _v2(config, name) for name in names}


def in_use(config: Any) -> dict[str, dict[str, Any]]:
    """Per robot (m1, nova): the calibration the console uses now, as its row judges it. {} without the v2 settings."""
    try:
        checks = calibration3d_checks(config)
    except (ValueError, KeyError, TypeError, AttributeError):  # LiveConfigError is a ValueError: no v2 section
        return {}
    found = {}
    for check in checks:
        result = check.run()  # reads the file: no camera, no robot
        found[check.robot_key] = {"file": setting_path(check.path) if check.path is not None else None, "state": result.state,
                                  "words": result.detail, **{name: result.data.get(name) for name in ("created", "mean_error_mm", "max_error_mm", "crosses")}}
    return found
