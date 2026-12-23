"""What an arm step of a V2 run would find on a saved camera picture: the box, its top, its colour and the lid.

    python -m tools.box_cases                      every picture in testing/depth_snapshots and testing/pause_pictures
    python -m tools.box_cases FOLDER [FOLDER ...]  these snapshots (color.jpg, depth_u16le.bin, meta.json)
    python -m tools.box_cases --saved-labels       use the labels saved with each picture; do not run the model again
    python -m tools.box_cases --model FILE         detect with this model file instead of vision.model_path
    python -m tools.box_cases --pictures DIR       also write each picture with what was found drawn on it
    python -m tools.box_cases --box-long MM        the box's length along the conveyor, as a run keeps it from the Nova 2's stop

It reads files only: no camera, no robot, nothing is sent anywhere. The decisions are made by the code a run uses
(control/v2_find.py, v2_clear.py, vision_v2.py and the adapters), with the settings and calibrations of
live_config.json as they are now. A snapshot is saved by the console (Vision screen, or by a run when it pauses).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from cell_live.live_config import REPO_ROOT, load_live_config


class Snapshot:
    """One saved picture with its depth; it stands in for the camera (the parts vision_v2 asks a source for)."""

    def __init__(self, folder: Path) -> None:
        import cv2
        import numpy as np

        self.folder, self.np, self.cv2 = folder, np, cv2
        self.meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        self.frame = cv2.imread(str(folder / "color.jpg"))
        size = self.meta["depth"]
        self.depth = np.frombuffer((folder / "depth_u16le.bin").read_bytes(), dtype="<u2").reshape(int(size["height_px"]), int(size["width_px"]))
        self.depth_unit_m = float(size["unit_m"])

    def depth_for(self, frame: Any) -> Any:
        return self.depth

    def color_intrinsics(self) -> dict[str, Any]:
        return self.meta["intrinsics"]

    def saved_labels(self) -> list[dict[str, Any]]:
        return [{**found, "box": tuple(found["box"]), "u": (found["box"][0] + found["box"][2]) / 2, "v": (found["box"][1] + found["box"][3]) / 2}
                for found in self.meta.get("detections", []) if found.get("box")]


def detector(config: Any, model_file: Path | None = None) -> Any:
    """frame -> the labels, made as the console's vision session makes them: Choton's code of choton.folder, his
    settings, and the model and score limit of the console's settings (adapters/choton.py, with_console_model)."""
    from cell_live.adapters.choton import load_choton_modules, with_console_model

    choton = load_choton_modules(config.path_value("choton", "folder"), names=("vision_lib", "yolo_lib"), with_script=False)
    settings = with_console_model(choton.vision_lib.load_settings(), model_file or config.path_value("vision", "model_path"), config.value("vision", "conf_limit"))
    model = choton.yolo_lib.load_model(settings)
    print(f"model: {settings['yolo']['model']} (score limit {settings['yolo'].get('conf')})")
    return lambda frame: choton.yolo_lib.detect(frame, model, settings, None)


_LOADED: dict[str, Any] = {}


def _choton(config: Any) -> Any:
    """Choton's code, loaded once: the outline he measures round a thing (yolo_lib.object_angle)."""
    if "lib" not in _LOADED:
        from cell_live.adapters.choton import load_choton_modules

        _LOADED["lib"] = load_choton_modules(config.path_value("choton", "folder"), names=("vision_lib", "yolo_lib"), with_script=False)
    return _LOADED["lib"]


class Words:
    """Collects what a run would write into its log."""

    def __init__(self) -> None:
        self.events: list[str] = []

    def event(self, text: str, **_more: Any) -> None:
        self.events.append(text)


def step_view(config: Any, snapshot: Snapshot, labels: list[dict[str, Any]], spec: Any, box_long_mm: float | None = None) -> dict[str, Any]:
    """What this robot's step finds on the picture: the same calls, in the same order, as control/v2_pick_steps.py."""
    from cell_live.adapters.box_colour import colour_reader
    from cell_live.adapters.box_middle import with_length
    from cell_live.control.run_context import BoxState
    from cell_live.control.v2_arms import lid_heights
    from cell_live.control.v2_clear import box_top, taught_rims
    from cell_live.control.v2_find import box_place, by_opening, lid_place, not_seen, thing_at
    from cell_live.control.v2_flat import by_wall, flat_place, lid_level
    from cell_live.control.vision_v2 import camera_place, depth_things, highest, one_frame_per_box, picture_direction, robot_points
    from cell_live.v2_cell import pick_zones

    vision = SimpleNamespace(config=config, source=lambda: snapshot, choton=_choton(config))
    vision.session = vision
    log = Words()
    ctx = SimpleNamespace(limits=SimpleNamespace(zones=pick_zones(config)), log=log, depth_things=depth_things(vision, config),
                          box_top=highest(vision, config), box_colour=colour_reader(config.path_value("vision", "box_colour_lib")),
                          box_rims=taught_rims(config), lid_heights=lid_heights(config), direction=picture_direction(vision),
                          locate=lambda robot, frame, things: robot_points(vision, config, frame, things, robot)[0], eye=lambda robot: camera_place(config, robot))
    objects = one_frame_per_box([dict(found) for found in labels])
    objects += ctx.depth_things(snapshot.frame, objects)
    box = BoxState(1)
    if box_long_mm:
        box.box_at["long mm"] = box_long_mm
    points, why = robot_points(vision, config, snapshot.frame, with_length(objects, box_long_mm), spec.robot)
    centre = box_place(ctx, spec, objects, points, box)
    view = {"robot": spec.name, "objects": objects, "points": points, "centre": centre, "log": log.events, "note": why}
    if centre is None:
        view["pause"] = not_seen(ctx, spec, objects)
        return view
    own = thing_at(objects, points, centre)
    view.update(own=own, top=box_top(ctx, spec, snapshot.frame, objects, points, box, centre),
                colour=ctx.box_colour(snapshot.frame, own) if own is not None else "unknown", lid=lid_place(ctx, spec, objects, points, centre))
    if spec.robot == "m1pro":  # the card and lid steps (control/v2_flat.py): lid and card by their own face, the box by its opening where it has one
        cover, size, deg = next((one for one, point in zip(objects, points) if point is view["lid"]), None), None, None
        colour = ctx.box_colour(snapshot.frame, cover) if cover is not None else "unknown"
        if cover is not None:
            view["lid"], deg, size = flat_place(ctx, spec, snapshot.frame, cover, view["lid"], lid_level(ctx, spec, colour), "lid")
        view["centre"] = by_opening(ctx, spec, objects, points, box, centre, colour, snapshot.frame, size)
        if view["centre"] is centre:  # a tall box cut by the picture's border: by its wall toward the lid (control/v2_flat.by_wall)
            view["centre"] = by_wall(ctx, spec, objects, points, box, centre, cover, size, deg)
        for one, point in zip(objects, points):
            if one.get("type") == "card" and point is not None and not one.get("edge") and spec.in_reach(point):
                flat_place(ctx, spec, snapshot.frame, one, point, spec.heights.get("card_pick"), "card")
    return view


def say(view: dict[str, Any]) -> list[str]:
    lines = []
    if view.get("note"):
        lines.append(f"    no places: {view['note']}")
    if view["centre"] is None:
        lines.append(f"    PAUSE, box not seen: {view['pause']}")
    else:
        own, centre, top = view.get("own"), view["centre"], view.get("top")
        how = "no row of its own (its contents)" if own is None else "the depth picture" if own.get("from_depth") else f"the model's '{own.get('type')}' {own.get('conf')}"
        lines.append(f"    box at ({centre[0]:.0f}, {centre[1]:.0f}) mm, colour {view.get('colour')}, its top at z = "
                     + (f"{top:.0f} mm" if top is not None else "not measured") + f", found by {how}")
        lid = view.get("lid")
        lines.append(f"    lid at ({lid[0]:.0f}, {lid[1]:.0f}) mm" if lid is not None else "    no lid found behind the box")
    lines += [f"      log: {text}" for text in view["log"]]
    return lines


def draw(snapshot: Snapshot, views: list[dict[str, Any]], path: Path) -> None:
    import cv2

    picture = snapshot.frame.copy()
    for found in views[0]["objects"]:
        x1, y1, x2, y2 = (int(value) for value in found["box"])
        colour = (0, 220, 255) if found.get("from_depth") else (255, 160, 0)
        cv2.rectangle(picture, (x1, y1), (x2, y2), colour, 2)
        name = "depth" if found.get("from_depth") else f"{found.get('type')} {found.get('conf')}"
        cv2.putText(picture, name + (" EDGE" if found.get("edge") else ""), (x1 + 3, y1 + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, colour, 1, cv2.LINE_AA)
    for row, view in enumerate(views):
        own = view.get("own")
        if own is not None:
            x1, y1, x2, y2 = (int(value) for value in own["box"])
            cv2.rectangle(picture, (x1 - 3 - 3 * row, y1 - 3 - 3 * row), (x2 + 3 + 3 * row, y2 + 3 + 3 * row), (0, 255, 0), 2)
        words = f"{view['robot']}: " + ("box not seen" if view["centre"] is None else f"box at ({view['centre'][0]:.0f}, {view['centre'][1]:.0f}) mm, {view.get('colour')}")
        cv2.putText(picture, words, (10, 24 + 22 * row), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2, cv2.LINE_AA)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), picture)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folders", nargs="*", type=Path)
    parser.add_argument("--saved-labels", action="store_true")
    parser.add_argument("--pictures", type=Path)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--box-long", type=float)
    args = parser.parse_args(argv)
    from cell_live.control.v2_arms import m1_spec, nova_spec

    config = load_live_config()
    specs = [spec for spec in (nova_spec(config), m1_spec(config)) if spec is not None]
    if not specs:
        print("the settings give no arm (heights, park places or limits are missing)")
        return 1
    kept = [REPO_ROOT / "testing" / name for name in ("depth_snapshots", "pause_pictures")]
    folders = args.folders or sorted(path for parent in kept if parent.is_dir() for path in parent.iterdir() if (path / "meta.json").exists())
    detect = None if args.saved_labels else detector(config, args.model)
    not_found = 0
    for folder in folders:
        snapshot = Snapshot(folder)
        labels = snapshot.saved_labels() if detect is None else detect(snapshot.frame)
        paused = f" (run {snapshot.meta['run']} paused in {snapshot.meta.get('step')}: {snapshot.meta.get('pause')})" if snapshot.meta.get("run") else ""
        print(f"== {folder.name}{paused}: " + ("; ".join(f"{found['type']} {found.get('conf')}" + (" EDGE" if found.get("edge") else "") for found in labels) or "no labels"))
        views = [step_view(config, snapshot, labels, spec, args.box_long) for spec in specs]
        for view in views:
            print(f"  {view['robot']}:")
            print("\n".join(say(view)))
            not_found += view["centre"] is None
        if args.pictures:
            draw(snapshot, views, args.pictures / f"{folder.name}.jpg")
    print(f"{len(folders)} picture(s), {len(specs)} arm(s) each: no box found {not_found} time(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
