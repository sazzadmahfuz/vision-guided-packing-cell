"""Fixed values for the cellview tests, so that no test depends on what the lab writes into live_config.json or
Choton's files later. No hardware, no socket.

    python -m cell_live.tests.cellview_fakes      (from software/) writes the two fixture files of tests/data again:
    cell_timeline_fixture.json   the timeline of the hand-written log run_log_fixture.csv, with the resolved V1 layout
    cell_preview_fixture.json    the timeline of the normal box of the V2 cycle model (SIMULATION, assumed parameters)
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from cell_live.analysis.run_times import read_rows
from cell_live.cellview.arm import arm_from_layout
from cell_live.cellview.layout import load_layout
from cell_live.cellview.preview import timeline_from_v2
from cell_live.cellview.replay import timeline_from_log
from cell_live.live_config import LiveConfig, load_live_config
from cell_sim.v2_cycle import load_v2_config, run_box

DATA = Path(__file__).parent / "data"
FIXTURE_LOG = DATA / "run_log_fixture.csv"  # written by hand in the format of a run log; TEST DATA, not a run of the cell
TIMELINE_FIXTURE = DATA / "cell_timeline_fixture.json"
PREVIEW_FIXTURE = DATA / "cell_preview_fixture.json"
CALIBRATION = DATA / "homography_2026-11-12.json"  # Choton's 12 Nov file (copy)
LIVE_RUNS = Path(__file__).resolve().parents[3] / "testing" / "live_runs"  # git-ignored: only on the lab laptop
BELT_LEVELS = ("belt_on_value", "belt_dir_forward_value", "belt_enable_on_value")
FIXED = {  # the values of 17 Nov that the layouts read from live_config.json
    "dobot.link1_mm": 200, "dobot.link2_mm": 200, "dobot.arm_side": "left", "control.reach_min_mm": 175,
    "control.reach_max_mm": 375, "control.pick_area_mm": [156.08, 274.43, -94.88, 183.63], "control.feed_stop_y_mm": -15,
    "dobot.vacuum_do": 1, "dobot.blow_do": 2, "dobot.belt_do": 3, "dobot.belt_dir_do": 4, "dobot.belt_enable_do": 16,
    "camera.width_px": 1280, "camera.height_px": 720, "calibration.file": str(CALIBRATION), "cell.layout": "v1",
}
CHOTON_ROBOT = {  # the "robot" block of Choton's settings.json as taught on 17 Nov (the keys the layouts read)
    "home": [197.6, 302.4, 189.7, -36.9], "box_slots": [[349.6, 38.7]], "place_z": 135.6, "pick_z": 62.3,
    "pick_z_by_type": {"card": 62.3, "candy": 71.8}, "lid_pick_z": 86.3, "lid_place_z": 105.1, "_practice": False,
}


def cell_config(levels: tuple[int | None, int | None, int | None] = (None, None, None), **changes: Any) -> LiveConfig:
    """live_config.json in memory with the fixed values. levels: the object belt's run, forward and enable levels
    (None = not confirmed, as while the cell is rewired). changes: more "section.key" values, with dots as __."""
    live = load_live_config()
    raw = copy.deepcopy(live.raw)
    values = {**FIXED, **{name.replace("__", "."): value for name, value in changes.items()}}
    for name, value in values.items():
        section, key = name.split(".")
        raw.setdefault(section, {}).setdefault(key, {"unit": "test", "source": "fixed test value", "status": "SETTING"})
        raw[section][key]["value"] = value
        if value is None:
            raw[section][key]["status"] = "CONFIRM"
    for key, level in zip(BELT_LEVELS, levels):
        raw["dobot"][key].update(value=level, status="CONFIRM" if level is None else "VERIFIED")
    return LiveConfig(raw, live.path)


def layout(name: str = "v1", levels: tuple[int | None, int | None, int | None] = (None, None, None), **changes: Any) -> dict[str, Any]:
    return load_layout(name, cell_config(levels, **changes), copy.deepcopy(CHOTON_ROBOT))


def fixture_timeline(cell_layout: dict[str, Any] | None = None) -> dict[str, Any]:
    """The hand-written log as a timeline, with the fixed V1 layout or the one given."""
    cell_layout = cell_layout or layout()
    banner, rows = read_rows(FIXTURE_LOG)
    return timeline_from_log(cell_layout, FIXTURE_LOG.stem, banner, rows, arm_from_layout(cell_layout))


def preview_timeline(cell_layout: dict[str, Any] | None = None, **box: Any) -> dict[str, Any]:
    """One box of the V2 cycle model as a timeline (SIMULATION, assumed parameters); box: the arguments of run_box."""
    return timeline_from_v2(cell_layout or layout("v2_draft"), run_box(load_v2_config(), **box))


def write_fixtures() -> None:
    """Both fixture files, with the layouts as they resolve from the files of the repo today."""
    config = load_live_config()
    for path, timeline in ((TIMELINE_FIXTURE, fixture_timeline(load_layout("v1", config))),
                           (PREVIEW_FIXTURE, preview_timeline(load_layout("v2_draft", config)))):
        path.write_text(json.dumps(timeline, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
        print(f"{path.name}: {path.stat().st_size} bytes, {timeline['label']}")


if __name__ == "__main__":
    write_fixtures()
