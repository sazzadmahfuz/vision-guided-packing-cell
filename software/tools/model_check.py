"""Does the camera's model find every labelled thing on the training pictures of the D435?

    python -m tools.model_check                       the model vision.model_path names, on the D435 pictures beside it
    python -m tools.model_check --model FILE          another model file
    python -m tools.model_check --data DIR [DIR ...]  these folders of labelled pictures (NAME.jpg with NAME.txt)
    python -m tools.model_check --misses DIR          write every picture with a miss, the miss drawn on it

It reads files only: no camera, no robot, nothing is sent anywhere. The labels are made as the console's vision
session makes them (tools.box_cases.detector: Choton's code, the console's model and score limit) and held against
the labels Choton saved with each picture (YOLO form: class, middle, size, as shares of the picture). A labelled
thing is FOUND when a frame of its own class overlaps it, OTHER NAME when only a frame of another class does (on the
long conveyor a run still takes a box-sized thing as a box or a lid, control/v2_find.py) and MISSED when none does.

Choton's 12_train.py keeps every 5th picture of a D435 folder out of the training (--val-every NAME=5): these check
pictures are counted apart, because a model that finds what it was trained on shows only that it learned it.
Exit code 1 when a box or a lid is missed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Callable

from cell_live.live_config import load_live_config

OVERLAP_LIMIT = 0.5  # SETTING: a frame answers a labelled thing from this share of overlap (intersection over union)
CHECK_EVERY = 5  # notebooks/week-07/Choton/code/12_train.py: picture k of a folder, sorted by name, is a check picture when k % 5 == 4
LONG_ONES = ("box", "lid")  # the things of the long conveyor: a miss of one of these stops a run
FOUND, OTHER, MISSED = "found", "other name", "missed"


def read_labels(text: str, width_px: int, height_px: int, classes: list[str]) -> list[dict[str, Any]]:
    """Choton's label file -> the labelled things with their frames in picture pixels."""
    things = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        middle_x, middle_y, wide, high = (float(value) for value in parts[1:5])
        things.append({"type": classes[int(float(parts[0]))],
                       "box": ((middle_x - wide / 2) * width_px, (middle_y - high / 2) * height_px,
                               (middle_x + wide / 2) * width_px, (middle_y + high / 2) * height_px)})
    return things


def overlap(one: Any, other: Any) -> float:
    """Intersection over union of two frames (x1, y1, x2, y2)."""
    wide = min(one[2], other[2]) - max(one[0], other[0])
    high = min(one[3], other[3]) - max(one[1], other[1])
    if wide <= 0 or high <= 0:
        return 0.0
    both = wide * high
    return both / ((one[2] - one[0]) * (one[3] - one[1]) + (other[2] - other[0]) * (other[3] - other[1]) - both)


def judge(labelled: list[dict[str, Any]], found: list[dict[str, Any]], limit: float = OVERLAP_LIMIT) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(one row per labelled thing, the model's frames that answer no labelled thing). A frame answers one thing at
    most; frames of the thing's own class are given out first, the best overlap first."""
    rows = [{"type": thing["type"], "box": thing["box"], "result": MISSED, "as": "", "conf": None} for thing in labelled]
    free = list(found)
    for same_class in (True, False):
        pairs = sorted(((overlap(row["box"], one["box"]), index, number) for index, row in enumerate(rows) if row["result"] == MISSED
                        for number, one in enumerate(free) if one is not None and (one["type"] == row["type"]) == same_class), reverse=True)
        for share, index, number in pairs:
            if share < limit or rows[index]["result"] != MISSED or free[number] is None:
                continue
            rows[index].update(result=FOUND if same_class else OTHER, conf=free[number].get("conf"), **{"as": free[number]["type"]})
            free[number] = None
    return rows, [one for one in free if one is not None]


def labelled_pictures(folder: Path) -> list[tuple[Path, Path, bool]]:
    """(picture, its label file, is it a check picture) for every labelled picture of a folder, sorted by name."""
    pictures = sorted(path for path in folder.glob("*.jpg"))  # every picture counts for the 5th, as in 12_train.py
    return [(path, path.with_suffix(".txt"), index % CHECK_EVERY == CHECK_EVERY - 1)
            for index, path in enumerate(pictures) if path.with_suffix(".txt").is_file()]


def check_folder(folder: Path, read: Callable[[Path], Any], detect: Callable[[Any], list[dict[str, Any]]], classes: list[str],
                 colour: Callable[[Any, dict[str, Any]], str] | None = None) -> list[dict[str, Any]]:
    """Every labelled thing of a folder with what the model made of it; 'extra' rows are frames on nothing labelled."""
    out: list[dict[str, Any]] = []
    for picture, label_file, check in labelled_pictures(folder):
        frame = read(picture)
        if frame is None:
            continue
        height_px, width_px = frame.shape[:2]
        rows, extra = judge(read_labels(label_file.read_text(encoding="utf-8"), width_px, height_px, classes), detect(frame))
        for row in rows:
            row["colour"] = colour(frame, row) if colour and row["type"] in LONG_ONES else ""
        out += [{**row, "picture": picture, "check": check} for row in rows]
        out += [{"type": one["type"], "box": one["box"], "result": "extra", "as": "", "conf": one.get("conf"), "colour": "",
                 "picture": picture, "check": check} for one in extra]
    return out


def tally(rows: list[dict[str, Any]], key: str = "type") -> dict[str, dict[str, int]]:
    """{class or colour: {labelled, found, other name, missed}} over the labelled things of these rows."""
    table: dict[str, dict[str, int]] = {}
    for row in rows:
        if row["result"] == "extra":
            continue
        cell = table.setdefault(str(row[key]), {"labelled": 0, FOUND: 0, OTHER: 0, MISSED: 0})
        cell["labelled"] += 1
        cell[row["result"]] += 1
    return table


def long_misses(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The boxes and lids no frame answers: what a run would not see."""
    return [row for row in rows if row["type"] in LONG_ONES and row["result"] == MISSED]


def report(rows: list[dict[str, Any]], title: str) -> list[str]:
    lines = [title]
    for name, cell in sorted(tally(rows).items()):
        lines.append(f"  {name:6} {cell[FOUND]:4} of {cell['labelled']:4} found" + (f", {cell[OTHER]} under another name" if cell[OTHER] else "")
                     + (f", {cell[MISSED]} MISSED" if cell[MISSED] else ""))
    long_rows = [row for row in rows if row["type"] in LONG_ONES and row["result"] != "extra"]
    for name, cell in sorted(tally(long_rows, "colour").items()):
        if name:
            lines.append(f"  boxes and lids, {name:7} {cell[FOUND]:3} of {cell['labelled']:3}" + (f", {cell[OTHER]} other name" if cell[OTHER] else "")
                         + (f", {cell[MISSED]} MISSED" if cell[MISSED] else ""))
    extra = sum(1 for row in rows if row["result"] == "extra")
    return lines + ([f"  {extra} frame(s) on nothing labelled"] if extra else [])


def draw_misses(rows: list[dict[str, Any]], folder: Path) -> int:
    """Each picture with a miss or another name, those frames drawn on it; how many pictures were written."""
    import cv2  # a tool of its own: OpenCV is loaded only here

    folder.mkdir(parents=True, exist_ok=True)
    by_picture: dict[Path, list[dict[str, Any]]] = {}
    for row in rows:
        if row["result"] in (MISSED, OTHER):
            by_picture.setdefault(row["picture"], []).append(row)
    for picture, bad in by_picture.items():
        image = cv2.imread(str(picture))
        for row in bad:
            left, top, right, bottom = (int(value) for value in row["box"])
            cv2.rectangle(image, (left, top), (right, bottom), (0, 0, 255), 2)
            cv2.putText(image, f"{row['type']}: {row['result']} {row['as']}".strip(), (left, max(14, top - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 2)
        cv2.imwrite(str(folder / f"{picture.parent.name}_{picture.name}"), image)
    return len(by_picture)


def default_folders(model_file: Path) -> list[Path]:
    """The D435 pictures Choton keeps beside a model: <his week folder>/dataset/raw/realsense_*."""
    return sorted(path for path in (model_file.parent.parent / "dataset" / "raw").glob("realsense_*") if path.is_dir())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", type=Path)
    parser.add_argument("--data", type=Path, nargs="*")
    parser.add_argument("--misses", type=Path)
    args = parser.parse_args(argv)
    import cv2  # a tool of its own: OpenCV is loaded only here

    from cell_live.adapters.box_colour import colour_reader
    from tools.box_cases import detector

    config = load_live_config()
    model_file = (args.model or config.path_value("vision", "model_path")).resolve()
    folders = args.data or default_folders(model_file)
    if not folders:
        print(f"no labelled pictures beside {model_file}: name the folders with --data")
        return 2
    detect = detector(config, model_file)
    colour = colour_reader(config.path_value("vision", "box_colour_lib"))
    classes = list(config.value("vision", "classes"))
    rows: list[dict[str, Any]] = []
    for folder in folders:
        here = check_folder(folder, lambda path: cv2.imread(str(path)), detect, classes, colour)
        rows += here
        print("\n".join(report(here, f"{folder.name}: {len(labelled_pictures(folder))} labelled pictures")))
    check = [row for row in rows if row["check"]]
    print("\n".join(report(check, f"check pictures only (every {CHECK_EVERY}th, kept out of the training): {len({row['picture'] for row in check})}")))
    for row in rows:
        if row["result"] in (MISSED, OTHER):
            print(f"  {row['result'].upper()}: {row['colour']} {row['type']} in {row['picture'].parent.name}/{row['picture'].name}"
                  + (f", called '{row['as']}' ({row['conf']})" if row["as"] else "") + ("  [check picture]" if row["check"] else ""))
    if args.misses:
        print(f"{draw_misses(rows, args.misses)} picture(s) written to {args.misses}")
    missed = long_misses(rows)
    print(f"boxes and lids missed: {len(missed)}")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
