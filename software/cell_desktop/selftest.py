"""--self-test OUT.json: can this Python (frozen or not) run the console? No window, no backend, nothing connects.

layout     cell_live is loaded from this program's root
settings   live_config.json loads, and every file and folder it names is there
packages   the packages the loose files need import here; their versions
loose      every module the loose files import can be imported here (loose_imports.py)
teammate   Choton's modules, his colour library and Dobot's API file load (definitions only)
model      the model vision.model_path names loads with ultralytics and predicts on a made-up picture

The report says what loaded and what failed; the exit code is 0 only when every check passed.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import importlib.util
import json
import os
import platform
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Callable

from . import loose_imports, paths, shipped
from .version import APP_NAME, VERSION

# module -> the name of its package on PyPI, where the version is asked when the module does not tell it
PACKAGES = {"numpy": "numpy", "cv2": "opencv-python", "torch": "torch", "torchvision": "torchvision",
            "ultralytics": "ultralytics", "pyrealsense2": "pyrealsense2", "serial": "pyserial",
            "serial.tools.list_ports": "pyserial", "PIL": "pillow", "yaml": "PyYAML", "matplotlib": "matplotlib",
            "robodk.robolink": "robodk", "tkinter": "", "webview": "pywebview", "clr": "pythonnet"}
PICTURE_SIZE_PX = (640, 480)  # width, height of the made-up picture


def version_of(module: Any, package: str) -> str:
    for name in ("__version__", "TkVersion"):
        value = getattr(module, name, None)
        if isinstance(value, (str, int, float)):
            return str(value)
    try:
        return importlib.metadata.version(package) if package else ""
    except importlib.metadata.PackageNotFoundError:
        return ""  # a frozen runtime does not always carry the package's metadata


def check_layout(root: Path) -> dict[str, Any]:
    import cell_live
    from cell_live.live_config import REPO_ROOT

    problem = paths.layout_problem(root, REPO_ROOT)
    return {"ok": not problem, "root": str(root), "cell_live": str(Path(cell_live.__file__).resolve().parent),
            **({"error": problem} if problem else {})}


def check_settings(config: Any, root: Path) -> dict[str, Any]:
    named = shipped.named_paths(config.raw, root)
    beside = [value for value in shipped.companion_values(named) if not (root / value).exists()]
    missing = [f"{entry.key} = {entry.value}" for entry in named if not entry.path.exists()]
    return {"ok": not missing, "file": str(config.path), "named": {entry.key: entry.value for entry in named},
            "missing": missing, "not_there_and_optional": beside}


def check_packages() -> dict[str, Any]:
    modules: dict[str, Any] = {}
    for name, package in PACKAGES.items():
        try:
            modules[name] = {"ok": True, "version": version_of(importlib.import_module(name), package)}
        except Exception as error:
            modules[name] = {"ok": False, "error": f"{type(error).__name__}: {error}"}
    import cv2
    import numpy
    import torch

    encoded, jpeg = cv2.imencode(".jpg", made_up_picture(numpy))  # what the console's camera stream does
    total = float(torch.ones(2, 3).sum())
    works = {"cv2_jpeg_bytes": int(len(jpeg)) if encoded else 0, "torch_sum": total, "torch_threads": torch.get_num_threads()}
    failed = [name for name, entry in modules.items() if not entry["ok"]]
    return {"ok": not failed and bool(encoded) and total == 6.0, "modules": modules, "works": works, "failed": failed}


def check_loose_imports(config: Any, root: Path) -> dict[str, Any]:
    software = paths.software_dir(root)
    places = [software / tree for tree in shipped.SOFTWARE_TREES]
    named = shipped.named_paths(config.raw, root)
    places += [entry.path for entry in named] + [root / value for value in shipped.beside_modules(named, root)]
    files = loose_imports.python_files(places)
    wanted, unread = loose_imports.foreign_imports(files, software)
    failed = {module: problem for module in sorted(wanted)
              if (problem := loose_imports.import_problem(module, wanted[module]))}
    return {"ok": not failed and not unread and bool(files), "files": len(files), "modules": len(wanted),
            "failed": failed, "unread": unread, "left_out": list(loose_imports.NOT_FOR_A_PC)}


def check_teammate_code(config: Any) -> dict[str, Any]:
    from cell_live.adapters.choton import load_choton_modules
    from cell_sim.drivers.dobot_tcp_robot import load_dobot_api

    loaded = {}
    choton = load_choton_modules(config.path_value("choton", "folder"))  # definitions only: his main() never runs
    loaded["choton"] = sorted(name for name in ("robot_lib", "vision_lib", "yolo_lib", "pick") if hasattr(choton, name))
    api = load_dobot_api(config.path_value("dobot", "api_path"))
    loaded["dobot_api"] = [name for name in ("DobotApiDashboard", "DobotApiMove") if hasattr(api, name)]
    colour_path = config.path_value("vision", "box_colour_lib")
    if colour_path is not None:
        spec = importlib.util.spec_from_file_location("crosspoint_selftest_colour_lib", str(colour_path))
        colour_lib = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(colour_lib)
        loaded["box_colour_lib"] = hasattr(colour_lib, "box_color")
    ok = len(loaded["choton"]) == 4 and len(loaded["dobot_api"]) == 2 and loaded.get("box_colour_lib", True)
    return {"ok": bool(ok), "loaded": loaded}


def made_up_picture(numpy: Any) -> Any:
    """Noise with three plain rectangles: no camera, no file."""
    width_px, height_px = PICTURE_SIZE_PX
    picture = numpy.random.default_rng(1).integers(0, 70, (height_px, width_px, 3), dtype=numpy.uint8)
    picture[100:260, 80:260] = (40, 160, 60)
    picture[300:400, 330:560] = (200, 200, 210)
    picture[60:140, 420:520] = (30, 40, 200)
    return picture


def check_model(config: Any) -> dict[str, Any]:
    result: dict[str, Any] = {"ok": False, "loaded": False, "predicted": False}
    path = config.path_value("vision", "model_path")
    result["path"] = str(path)
    if path is None or not path.is_file():
        return {**result, "error": "the model file vision.model_path names is not there"}
    result["bytes"] = path.stat().st_size
    result["sha256_12"] = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    import numpy
    from ultralytics import YOLO

    began_s = time.perf_counter()
    model = YOLO(str(path))
    result.update(loaded=True, load_s=round(time.perf_counter() - began_s, 2),
                  classes={str(key): str(name) for key, name in dict(model.names).items()})
    began_s = time.perf_counter()
    found = model.predict(made_up_picture(numpy), verbose=False)
    result.update(predicted=True, predict_s=round(time.perf_counter() - began_s, 2), picture_px=list(PICTURE_SIZE_PX),
                  boxes_on_the_made_up_picture=int(len(found[0].boxes)), device=str(found[0].boxes.data.device))
    result["ok"] = True
    return result


def _checked(function: Callable[..., dict[str, Any]], *args: Any) -> dict[str, Any]:
    began_s = time.perf_counter()
    try:
        result = function(*args)
    except Exception as error:
        result = {"ok": False, "error": f"{type(error).__name__}: {error}", "trace": traceback.format_exc().splitlines()[-12:]}
    result["seconds"] = round(time.perf_counter() - began_s, 2)
    return result


def build_report(config_path: str | Path | None, choice: paths.RootChoice) -> dict[str, Any]:
    os.environ.setdefault("YOLO_OFFLINE", "true")  # ultralytics: no look at the network for this test,
    os.environ.setdefault("YOLO_AUTOINSTALL", "false")  # and never a pip install of something it misses
    root = choice.root
    report: dict[str, Any] = {
        "app": APP_NAME, "version": VERSION, "frozen": paths.is_frozen(), "python": platform.python_version(),
        "platform": platform.platform(), "executable": sys.executable, "root": str(root), "root_kind": choice.kind,
        "root_from": choice.source, "root_notice": choice.notice, "code": str(paths.PACKAGE_DIR),
        "started": time.strftime("%Y-%m-%d %H:%M:%S"), "checks": {}}
    checks = report["checks"]
    checks["layout"] = _checked(check_layout, root)
    try:
        from cell_live.live_config import load_live_config

        config = load_live_config(config_path)
    except Exception as error:
        checks["settings"] = {"ok": False, "error": f"{type(error).__name__}: {error}"}
        config = None
    if config is not None:
        checks["settings"] = _checked(check_settings, config, root)
    checks["packages"] = _checked(check_packages)
    for name, function, arguments in (("loose", check_loose_imports, (config, root)),
                                      ("teammate", check_teammate_code, (config,)), ("model", check_model, (config,))):
        checks[name] = (_checked(function, *arguments) if config is not None
                        else {"ok": False, "error": "not tried: the settings could not be read"})
    report["failed"] = [name for name, result in checks.items() if not result.get("ok")]
    report["passed"] = not report["failed"]
    return report


def run(out_path: Path, config_path: str | Path | None, choice: paths.RootChoice) -> int:
    report = build_report(config_path, choice)
    out_path = Path(out_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"[{APP_NAME}] self-test {'passed' if report['passed'] else 'FAILED: ' + ', '.join(report['failed'])}; "
          f"report: {out_path}", flush=True)
    return 0 if report["passed"] else 1
