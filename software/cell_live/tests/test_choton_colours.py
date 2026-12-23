"""No frame on the camera picture is yellow (the user, 14 Dec 2026): the console's loaded copy of the vision code's
class colours gets the console's cyan where a yellow stood. His files are not changed."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from cell_live.adapters import choton
from cell_live.live_config import REPO_ROOT, load_live_config

HIS = [(0, 200, 255), (255, 120, 0), (0, 220, 0), (200, 0, 200), (0, 0, 255), (255, 255, 0)]  # his yolo_lib.CLASS_COLORS, blue green red


def test_a_yellow_class_colour_becomes_the_consoles_cyan_and_the_others_stay():
    module = SimpleNamespace(CLASS_COLORS=[list(colour) for colour in HIS])
    choton.no_yellow_frames(module)
    assert module.CLASS_COLORS == [choton.CARD_BGR, *HIS[1:]] and not any(choton.is_yellow_bgr(colour) for colour in module.CLASS_COLORS)
    assert choton.is_yellow_bgr(HIS[0]) and choton.is_yellow_bgr((0, 255, 255)) and not choton.is_yellow_bgr(choton.CARD_BGR)
    assert not choton.is_yellow_bgr((140, 140, 140)) and not choton.is_yellow_bgr((0, 40, 40))  # grey, and too dark to be a colour
    for broken in (SimpleNamespace(), SimpleNamespace(CLASS_COLORS=None), SimpleNamespace(CLASS_COLORS=["amber"]), None):
        choton.no_yellow_frames(broken)  # the camera must not fail over a colour


def test_his_real_module_as_this_program_loads_it_has_no_yellow_class_colour_and_his_file_keeps_its_own():
    pytest.importorskip("cv2")
    pytest.importorskip("numpy")
    folder = Path(load_live_config().path_value("choton", "folder"))
    try:
        loaded = choton.load_choton_modules(folder, with_script=False)
    except choton.ChotonCodeUnavailable as missing:
        pytest.skip(str(missing))
    assert loaded.yolo_lib.CLASS_COLORS[0] == choton.CARD_BGR and not any(choton.is_yellow_bgr(colour) for colour in loaded.yolo_lib.CLASS_COLORS)
    assert "CLASS_COLORS = [(0, 200, 255)," in (folder / "yolo_lib.py").read_text(encoding="utf-8")  # nothing of his is edited
    assert folder.is_relative_to(REPO_ROOT)
