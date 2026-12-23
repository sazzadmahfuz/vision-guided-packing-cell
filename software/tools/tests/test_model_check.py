"""tools/model_check.py: the model's frames held against the labels saved with each picture.

The first tests use hand-written labels and a stand-in for the model (fixed test data). The last two read the real
files of the repo: the settings must name Choton's newest model, and that model must find every labelled box and lid
on every D435 picture he labelled (skipped where the vision packages or the pictures are not on this computer).
"""

import importlib.util
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from cell_live.live_config import REPO_ROOT, load_live_config
from tools import model_check
from tools.model_check import FOUND, MISSED, OTHER

CLASSES = ["card", "candy", "box", "lid"]
PICTURE = SimpleNamespace(shape=(720, 1280, 3))  # stands in for a camera picture: only its size is asked


def test_a_label_file_gives_frames_in_picture_pixels():
    things = model_check.read_labels("2 0.5 0.5 0.25 0.5\n\n3 0.1 0.2 0.1 0.1 extra\nnot a label\n", 1280, 720, CLASSES)
    assert [thing["type"] for thing in things] == ["box", "lid"]
    assert things[0]["box"] == pytest.approx((480.0, 180.0, 800.0, 540.0))
    assert things[1]["box"] == pytest.approx((64.0, 108.0, 192.0, 180.0))


def test_frames_of_the_own_class_are_given_out_first_and_each_frame_answers_one_thing():
    labelled = [{"type": "box", "box": (100, 100, 300, 300)}, {"type": "lid", "box": (400, 100, 600, 300)}, {"type": "candy", "box": (700, 100, 760, 200)}]
    found = [{"type": "card", "box": (102, 98, 301, 302), "conf": 0.9},  # lies best on the box, but is a card
             {"type": "box", "box": (120, 110, 310, 300), "conf": 0.6},
             {"type": "candy", "box": (405, 105, 598, 296), "conf": 0.5},  # the lid under another name
             {"type": "candy", "box": (900, 500, 960, 600), "conf": 0.7}]  # on nothing labelled
    rows, extra = model_check.judge(labelled, found)
    assert [(row["type"], row["result"], row["as"]) for row in rows] == [("box", FOUND, "box"), ("lid", OTHER, "candy"), ("candy", MISSED, "")]
    assert [one["type"] for one in extra] == ["card", "candy"] and rows[0]["conf"] == 0.6
    assert model_check.overlap((0, 0, 10, 10), (5, 0, 15, 10)) == pytest.approx(1 / 3) and model_check.overlap((0, 0, 10, 10), (10, 0, 20, 10)) == 0.0


def test_every_fifth_picture_of_a_folder_is_a_check_picture_as_in_the_training(tmp_path):
    for number in range(11):
        (tmp_path / f"img_{number:02}.jpg").write_bytes(b"")
        if number != 2:  # one picture without labels: it is left out but still counts for the fifth
            (tmp_path / f"img_{number:02}.txt").write_text("2 0.5 0.5 0.2 0.2\n", encoding="utf-8")
    pictures = model_check.labelled_pictures(tmp_path)
    assert len(pictures) == 10 and [picture.name for picture, _labels, check in pictures if check] == ["img_04.jpg", "img_09.jpg"]


def test_a_folder_is_counted_by_class_and_colour_and_a_missed_box_is_named(tmp_path):
    for name, labels in (("a", "2 0.25 0.5 0.2 0.4\n3 0.75 0.5 0.2 0.4\n1 0.5 0.1 0.05 0.1\n"), ("b", "2 0.25 0.5 0.2 0.4\n")):
        (tmp_path / f"{name}.jpg").write_bytes(b"")
        (tmp_path / f"{name}.txt").write_text(labels, encoding="utf-8")
    seen = {"a.jpg": [{"type": "box", "box": (130, 215, 380, 500), "conf": 0.8}, {"type": "lid", "box": (835, 220, 1085, 505), "conf": 0.7}], "b.jpg": []}
    current = []

    def read(path):
        current.append(path.name)
        return PICTURE

    rows = model_check.check_folder(tmp_path, read, lambda _frame: seen[current[-1]], CLASSES, lambda _frame, row: "pink" if row["type"] == "lid" else "green")
    assert model_check.tally(rows) == {"box": {"labelled": 2, FOUND: 1, OTHER: 0, MISSED: 1}, "lid": {"labelled": 1, FOUND: 1, OTHER: 0, MISSED: 0},
                                       "candy": {"labelled": 1, FOUND: 0, OTHER: 0, MISSED: 1}}
    missed = model_check.long_misses(rows)
    assert [(row["picture"].name, row["type"], row["colour"]) for row in missed] == [("b.jpg", "box", "green")]  # the candy is not a miss of the long conveyor
    words = "\n".join(model_check.report(rows, "two pictures"))
    assert "box       1 of    2 found, 1 MISSED" in words and "boxes and lids, pink" in words


def test_the_settings_name_the_model_and_the_colour_library_in_vision():
    config = load_live_config()
    assert config.path_value("vision", "model_path").resolve() == (REPO_ROOT / "vision" / "models" / "best.pt").resolve()
    assert config.path_value("vision", "model_path").is_file()
    assert config.path_value("vision", "box_colour_lib").is_file()


@pytest.mark.skipif(importlib.util.find_spec("ultralytics") is None or importlib.util.find_spec("cv2") is None, reason="the vision packages are not installed here")
def test_the_consoles_model_finds_every_labelled_box_and_lid_on_all_d435_pictures():
    import cv2

    from cell_live.adapters.box_colour import colour_reader
    from tools.box_cases import detector

    config = load_live_config()
    model_file = config.path_value("vision", "model_path")
    folders = model_check.default_folders(model_file)
    if not model_file.is_file() or not folders:
        pytest.skip("the model or its pictures are not on this computer")
    detect, colour = detector(config, model_file), colour_reader(config.path_value("vision", "box_colour_lib"))
    rows = [row for folder in folders for row in model_check.check_folder(folder, lambda path: cv2.imread(str(path)), detect, list(config.value("vision", "classes")), colour)]
    table = model_check.tally(rows)
    assert table["box"]["labelled"] >= 120 and table["lid"]["labelled"] >= 120  # 13 Dec 2026: 120 boxes and 123 lids on 136 pictures
    wrong = [f"{row['type']} {row['result']} in {row['picture'].name}" for row in rows if row["type"] in model_check.LONG_ONES and row["result"] in (MISSED, OTHER)]
    assert not wrong, wrong  # a box or a lid the camera does not name stops a run with 'box not seen'
    for name in ("candy", "card"):
        assert table[name][FOUND] >= 0.97 * table[name]["labelled"], (name, table[name])
    check = model_check.tally([row for row in rows if row["check"]])  # the pictures the training never saw
    assert check["box"][MISSED] == 0 and check["lid"][MISSED] == 0 and check["box"]["labelled"] >= 20
    first_day = [row for row in rows if row["type"] == "lid" and "2026-12-01" in row["picture"].parent.name]
    assert first_day and {row["colour"] for row in first_day} == {"green"}  # only the green box existed on 1 Dec: the lid's colour picks the M1 Pro's heights
