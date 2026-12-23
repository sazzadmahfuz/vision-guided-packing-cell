"""What the installed program ships beside its runtime, and what those loose files import. Temp files and the
repo's own settings (read only); no window, no hardware."""

import json
from pathlib import Path
from types import SimpleNamespace

from cell_desktop import loose_imports, paths, selftest, shipped
from cell_live.live_config import DEFAULT_LIVE_CONFIG_PATH, REPO_ROOT

SETTINGS = {
    "_note": "text",
    "server": {"port": {"value": 8765}},
    "nova": {"laptop_subnet": {"value": "192.168.1.0/24"}, "ip": {"value": "192.168.1.5"}},
    "vision": {"model_path": {"value": "vision/week-07/Choton/models/best.pt"},
               "box_colour_lib": {"value": "vision\\week-07\\Choton\\code\\yolo_lib.py"}},
    "v2": {"calib3d_nova_file": {"value": "vision/week-06/Choton/code/config/calib3d_nova.json"}, "run_stage": {"value": "box"}},
    "dobot": {"api_path": {"value": "software/third_party/dobot_api/dobot_api.py"}, "escape": {"value": "vision/../../x"}},
}


def test_only_relative_paths_under_the_cells_folders_count_as_paths():
    assert shipped.is_path_value("vision/week-07/Choton/models/best.pt")
    assert shipped.is_path_value("software\\third_party\\dobot_api\\dobot_api.py")
    for value in ("192.168.1.0/24", "box", "", None, 8765, "vision", "C:/Users/x/best.pt", "vision/../../secret", "other/place.json"):
        assert not shipped.is_path_value(value), value


def test_the_named_paths_are_the_settings_entries_that_are_paths(tmp_path):
    named = shipped.named_paths(SETTINGS, tmp_path)
    assert [entry.key for entry in named] == ["vision.model_path", "vision.box_colour_lib", "v2.calib3d_nova_file", "dobot.api_path"]
    assert named[1].value == "vision/week-07/Choton/code/yolo_lib.py"
    assert named[1].path == tmp_path / "vision" / "week-07" / "Choton" / "code" / "yolo_lib.py"


def test_the_files_read_beside_a_named_one_are_listed_too(tmp_path):
    values = shipped.companion_values(shipped.named_paths(SETTINGS, tmp_path))
    assert values == ["vision/week-07/Choton/code/config/settings.json", "vision/week-06/Choton/code/config/settings.json"]


def test_a_named_python_file_brings_the_modules_beside_it_that_it_imports(tmp_path):
    """His yolo_lib.py imports his vision_lib.py; a function of it imports realsense_lib, which imports a package
    beside it. A script that nothing imports stays, and so does a file inside a tree that is shipped whole."""
    code = tmp_path / "vision" / "week-07" / "Choton" / "code"
    (code / "helpers").mkdir(parents=True)
    (code / "yolo_lib.py").write_text("import cv2\nimport vision_lib as vl\ndef f():\n    import realsense_lib\n", encoding="utf-8")
    (code / "vision_lib.py").write_text("import numpy\nimport yolo_lib\n", encoding="utf-8")
    (code / "realsense_lib.py").write_text("from helpers.maths import mean\nimport pyrealsense2\n", encoding="utf-8")
    (code / "helpers" / "maths.py").write_text("import statistics\n", encoding="utf-8")
    (code / "12_train.py").write_text("import pandas\n", encoding="utf-8")
    api = tmp_path / "software" / "third_party" / "dobot_api"
    api.mkdir(parents=True)
    (api / "dobot_api.py").write_text("import files\n", encoding="utf-8")
    (api / "files.py").write_text("", encoding="utf-8")
    beside = shipped.beside_modules(shipped.named_paths(SETTINGS, tmp_path), tmp_path)
    assert beside == [f"vision/week-07/Choton/code/{name}" for name in ("helpers", "realsense_lib.py", "vision_lib.py")]
    files = loose_imports.python_files([code / "yolo_lib.py", *(tmp_path / value for value in beside)])
    wanted, unread = loose_imports.foreign_imports(files, tmp_path / "software")
    assert sorted(wanted) == ["cv2", "numpy", "pyrealsense2", "statistics"] and unread == {}


def test_without_its_own_modules_a_named_file_would_ask_for_them_as_packages(tmp_path):
    code = tmp_path / "vision" / "week-07" / "Choton" / "code"
    code.mkdir(parents=True)
    (code / "yolo_lib.py").write_text("import vision_lib\n", encoding="utf-8")
    assert shipped.beside_modules(shipped.named_paths(SETTINGS, tmp_path), tmp_path) == []
    wanted, _ = loose_imports.foreign_imports([code / "yolo_lib.py"], tmp_path / "software")
    assert sorted(wanted) == ["vision_lib"]  # the self-test then fails and names it


def test_a_path_inside_a_tree_that_is_shipped_whole_is_known():
    assert shipped.inside_software_tree("software/third_party/dobot_api/dobot_api.py")
    assert shipped.inside_software_tree("software/cell_live")
    assert not shipped.inside_software_tree("software/cell_live_old/x.json")
    assert not shipped.inside_software_tree("vision/week-03/Choton/code")


def test_everything_the_repos_settings_name_is_in_the_repo():
    """installer/build.py copies exactly these; a name that leads nowhere would ship an incomplete program."""
    raw = json.loads(DEFAULT_LIVE_CONFIG_PATH.read_text(encoding="utf-8"))
    named = shipped.named_paths(raw, REPO_ROOT)
    assert {"vision.model_path", "choton.folder", "dobot.api_path"} <= {entry.key for entry in named}
    assert [entry.key for entry in named if not entry.path.exists()] == []


def test_the_settings_check_of_the_self_test_names_what_is_missing(tmp_path):
    (tmp_path / "vision" / "week-07" / "Choton" / "models").mkdir(parents=True)
    (tmp_path / "vision" / "week-07" / "Choton" / "models" / "best.pt").write_bytes(b"model")
    config = SimpleNamespace(raw=SETTINGS, path=tmp_path / "live_config.json")
    result = selftest.check_settings(config, tmp_path)
    assert result["ok"] is False and len(result["named"]) == 4
    assert result["missing"] == ["vision.box_colour_lib = vision/week-07/Choton/code/yolo_lib.py",
                                 "v2.calib3d_nova_file = vision/week-06/Choton/code/config/calib3d_nova.json",
                                 "dobot.api_path = software/third_party/dobot_api/dobot_api.py"]


def test_import_lines_are_read_without_running_the_file():
    found = loose_imports.imports_of(
        "import os, json.decoder\nimport numpy as np\nfrom serial.tools import list_ports\n"
        "from . import sibling\nfrom .pkg import thing\nfrom collections import *\n"
        "def later():\n    import cv2\n    from ultralytics import YOLO\nraise SystemExit('never run')\n")
    assert found == {"os": set(), "json.decoder": set(), "numpy": set(), "serial.tools": {"list_ports"},
                     "collections": set(), "cv2": set(), "ultralytics": {"YOLO"}}


def test_the_loose_files_own_modules_and_the_camera_boards_are_left_out(tmp_path):
    software = tmp_path / "software"
    code = tmp_path / "vision" / "code"
    (software / "cell_live" / "tests").mkdir(parents=True)
    (software / "cell_desktop").mkdir()
    code.mkdir(parents=True)
    (software / "cell_live" / "app.py").write_text("import json\nfrom cell_desktop.x import y\nimport serial\n", encoding="utf-8")
    (software / "cell_live" / "tests" / "test_x.py").write_text("import pytest\n", encoding="utf-8")
    (code / "yolo_lib.py").write_text("import vision_lib as vl\nimport cv2\n", encoding="utf-8")
    (code / "vision_lib.py").write_text("import numpy\n", encoding="utf-8")
    (code / "nicla_main.py").write_text("import pyb, machine\nimport time\n", encoding="utf-8")
    (code / "broken.py").write_text("def (:\n", encoding="utf-8")
    files = loose_imports.python_files([software / "cell_live", code, code / "missing.py"])
    assert "test_x.py" not in {path.name for path in files} and len(files) == 5
    wanted, unread = loose_imports.foreign_imports(files, software)
    assert set(wanted) == {"json", "serial", "cv2", "numpy", "time"}
    assert list(unread) == [str(code / "broken.py")]


def test_a_module_that_is_there_imports_and_one_that_is_not_is_named():
    assert loose_imports.import_problem("json", {"dumps"}) == ""
    assert loose_imports.import_problem("xml.etree", {"ElementTree"}) == ""  # a submodule taken by name
    assert "ModuleNotFoundError" in loose_imports.import_problem("no_such_module_for_crosspoint")
    assert loose_imports.import_problem("json", {"no_such_name"}).startswith("json.no_such_name: ")


def test_every_module_the_repos_loose_files_import_from_the_standard_library_is_importable_here():
    """The same question the self-test asks of the frozen runtime, here for the part this Python must always hold."""
    import sys

    software = paths.software_dir(REPO_ROOT)
    files = loose_imports.python_files([software / tree for tree in shipped.SOFTWARE_TREES])
    wanted, unread = loose_imports.foreign_imports(files, software)
    assert len(files) > 100 and unread == {}
    standard = {module: names for module, names in wanted.items() if module.split(".")[0] in sys.stdlib_module_names}
    assert {module: problem for module, names in standard.items()
            if (problem := loose_imports.import_problem(module, names))} == {}


def test_a_version_is_taken_from_the_module_or_not_at_all():
    assert selftest.version_of(SimpleNamespace(__version__="2.4.1"), "numpy") == "2.4.1"
    assert selftest.version_of(SimpleNamespace(TkVersion=8.6), "") == "8.6"
    assert selftest.version_of(SimpleNamespace(), "no-such-package-for-crosspoint") == ""
    assert Path(selftest.__file__).name == "selftest.py"
