"""Build the Windows installer of CrossPoint. From software/:

    python installer/build.py                  all five stages
    python installer/build.py --skip-freeze    only loose files changed: keep CrossPoint.exe and _internal as they are
    python installer/build.py --only tree      one stage (venv, freeze, tree, check or installer)

Stages:
  venv       installer/.venv (made with --system-site-packages) gets pyinstaller and pywebview. They are installed
             into that environment only, never into the Python that runs this script.
  freeze     PyInstaller: dist/CrossPoint/CrossPoint.exe + _internal, a windowed Python runtime with every package
             the loose files may import (crosspoint.spec, freeze_modules.py). The slow stage: 10 minutes and more.
  tree       dist/CrossPoint/cell: the program as loose files that mirror the repo (app_tree.py).
  check      the built program's own self-test (packages, model, one prediction): no window, nothing to the cell.
  installer  Inno Setup 6 compiles crosspoint.iss into dist/CrossPoint-Setup-<version>.exe.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOFTWARE = HERE.parent
sys.path.insert(0, str(SOFTWARE))
sys.path.insert(0, str(HERE))
import app_tree  # noqa: E402
import brand  # noqa: E402
import freeze_modules  # noqa: E402
from cell_desktop import paths  # noqa: E402
from cell_desktop.version import APP_NAME, VERSION  # noqa: E402

VENV = HERE / ".venv"
VENV_PYTHON = VENV / "Scripts" / "python.exe"
BUILD = HERE / "build"
DIST = HERE / "dist"
APP_DIR = DIST / APP_NAME
STAGES = ("venv", "freeze", "tree", "check", "installer")
VENV_PACKAGES = ("pyinstaller", "pywebview")
ISCC_PLACES = (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
               Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6" / "ISCC.exe",
               Path(os.environ.get("ProgramFiles", "")) / "Inno Setup 6" / "ISCC.exe")
INNO_HINT = ('winget install -e --id JRSoftware.InnoSetup --accept-package-agreements --accept-source-agreements '
             '--override "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER"')


# PyInstaller imports ultralytics to list its parts. Its tracker package then misses the package lap and, left
# alone, installs it with pip into the Python that runs the build (seen on 13 Dec 2026). Nothing is installed here
# but VENV_PACKAGES, so that a build from a new venv gives the same program.
QUIET_ULTRALYTICS = {"YOLO_AUTOINSTALL": "false", "YOLO_OFFLINE": "true"}


class BuildError(RuntimeError):
    pass


def tcl_tk_folders() -> dict[str, str]:
    """TCL_LIBRARY and TK_LIBRARY for the freeze. Inside a venv of Python 3.13.0 on Windows tkinter does not find
    its Tcl files (mended in 3.13.1); PyInstaller then leaves tkinter out with only a warning, and Dobot's
    dobot_api.py imports it. The folders are those of the Python the venv was made from."""
    base = subprocess.run([str(VENV_PYTHON), "-c", "import sys; print(sys.base_prefix)"],
                          capture_output=True, text=True).stdout.strip()
    found: dict[str, str] = {}
    for variable, marker in (("TCL_LIBRARY", "init.tcl"), ("TK_LIBRARY", "tk.tcl")):
        folders = sorted(path.parent for path in (Path(base) / "tcl").glob(f"*/{marker}")) if base else []
        if folders:
            found[variable] = str(folders[-1])
    return found


def run(command: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> None:
    print(f"\n> {' '.join(str(part) for part in command)}", flush=True)
    done = subprocess.run([str(part) for part in command], cwd=str(cwd) if cwd else None,
                          env={**os.environ, **env} if env else None)
    if done.returncode != 0:
        raise BuildError(f"exit code {done.returncode}: {command[0]}")


def folder_bytes(folder: Path) -> int:
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


def megabytes(count: int) -> str:
    return f"{count / 1_048_576:.1f} MB"


def stage_venv() -> dict:
    if not VENV_PYTHON.is_file():
        run([sys.executable, "-m", "venv", "--system-site-packages", VENV])
    inside = subprocess.run([str(VENV_PYTHON), "-c", "import sys; print(sys.prefix != sys.base_prefix)"],
                            capture_output=True, text=True).stdout.strip()
    if inside != "True":  # then pip would install into the Python the venv was made from
        raise BuildError(f"{VENV_PYTHON} is not a virtual environment: nothing was installed")
    run([VENV_PYTHON, "-m", "pip", "install", "--disable-pip-version-check", *VENV_PACKAGES])
    listed = subprocess.run([str(VENV_PYTHON), "-m", "pip", "list", "--local", "--format=json", "--disable-pip-version-check"],
                            capture_output=True, text=True).stdout
    versions = {entry["name"]: entry["version"] for entry in json.loads(listed or "[]")}
    return {"python": str(VENV_PYTHON), "installed_in_the_venv": versions}


def stage_freeze() -> dict:
    if not VENV_PYTHON.is_file():
        raise BuildError("installer/.venv is missing: run the venv stage first")
    BUILD.mkdir(parents=True, exist_ok=True)
    modules = app_tree.loose_modules()
    unknown = freeze_modules.not_covered(modules)
    if unknown:
        raise BuildError(f"the loose files import {unknown}, which installer/freeze_modules.py does not name: "
                         "add the package there (COLLECTED_WHOLE or ALL_SUBMODULES)")
    version_file = brand.write_version_info(BUILD / "version_info.txt", APP_NAME, VERSION)
    inputs = {"name": APP_NAME, "version": VERSION, "icon": str(paths.icon_file()), "version_file": str(version_file),
              "loose_modules": modules}
    (BUILD / "freeze_inputs.json").write_text(json.dumps(inputs, indent=2), encoding="utf-8")
    # From installer/build, so that the software folder is not on PyInstaller's own search path.
    run([VENV_PYTHON, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN", "--distpath", DIST,
         "--workpath", BUILD / "work", HERE / "crosspoint.spec"], cwd=BUILD,
        env={**QUIET_ULTRALYTICS, **tcl_tk_folders()})
    exe = APP_DIR / f"{APP_NAME}.exe"
    subsystem = brand.pe_subsystem(exe)
    if subsystem != 2:
        raise BuildError(f"{exe} has subsystem {subsystem}: it is not a window program")
    return {"exe": str(exe), "pe_subsystem": subsystem, "modules_of_the_loose_files": len(modules),
            "frozen_bytes": folder_bytes(APP_DIR / "_internal") + exe.stat().st_size}


def stage_tree() -> dict:
    if not (APP_DIR / f"{APP_NAME}.exe").is_file():
        raise BuildError(f"{APP_DIR} holds no {APP_NAME}.exe: run the freeze stage first")
    return {"folder": str(APP_DIR / paths.CELL_FOLDER), **app_tree.assemble(APP_DIR / paths.CELL_FOLDER)}


def stage_check() -> dict:
    """The built program tests itself (cell_desktop/selftest.py): every package the loose files import, the
    model loaded and one prediction. No window, no console, nothing to the cell. PyInstaller leaves a package out
    with only a warning, so no Setup file is made from a program that fails this."""
    out = BUILD / "selftest_built.json"
    out.unlink(missing_ok=True)
    done = subprocess.run([str(APP_DIR / f"{APP_NAME}.exe"), "--root", str(APP_DIR / paths.CELL_FOLDER),
                           "--self-test", str(out)], timeout=600)
    report = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {}
    if done.returncode != 0 or not report.get("passed"):
        raise BuildError(f"the built program failed its self-test (exit code {done.returncode}): "
                         f"{report.get('failed', 'no report was written')}. See {out}")
    return {"report": str(out), "checks": sorted(report.get("checks", {}))}


def find_iscc() -> Path:
    on_path = shutil.which("ISCC.exe")
    for place in (*ISCC_PLACES, Path(on_path) if on_path else None):
        if place is not None and place.is_file():
            return place
    raise BuildError(f"Inno Setup 6 (ISCC.exe) was not found. Install it for this user with:\n  {INNO_HINT}")


def stage_installer() -> dict:
    if not (APP_DIR / paths.CELL_FOLDER / "software" / "cell_desktop" / "__main__.py").is_file():
        raise BuildError(f"{APP_DIR / paths.CELL_FOLDER} is not assembled: run the tree stage first")
    small, large = brand.write_wizard_pictures(paths.icon_file(), BUILD / "wizard")
    setup = DIST / f"{APP_NAME}-Setup-{VERSION}.exe"
    run([find_iscc(), "/Qp", f"/DAppName={APP_NAME}", f"/DAppVersion={VERSION}", f"/DAppDir={APP_DIR}",
         f"/DOutputDir={DIST}", f"/DAppIcon={paths.icon_file()}", f"/DSmallPictures={','.join(map(str, small))}",
         f"/DLargePictures={','.join(map(str, large))}", HERE / "crosspoint.iss"])
    return {"setup": str(setup), "setup_bytes": setup.stat().st_size}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"Build the {APP_NAME} installer.")
    for stage in STAGES:
        parser.add_argument(f"--skip-{stage}", action="store_true", help=f"leave the {stage} stage out")
    parser.add_argument("--only", choices=STAGES, help="run this one stage")
    args = parser.parse_args(argv)
    chosen = [stage for stage in STAGES if (args.only == stage if args.only else not getattr(args, f"skip_{stage}"))]
    report_file = DIST / "build_report.json"
    try:  # a stage that is left out now keeps the numbers of its last run
        earlier = json.loads(report_file.read_text(encoding="utf-8")).get("stages", {})
    except (OSError, ValueError):
        earlier = {}
    report: dict = {"app": APP_NAME, "version": VERSION, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "stages": earlier}
    functions = {"venv": stage_venv, "freeze": stage_freeze, "tree": stage_tree, "check": stage_check,
                 "installer": stage_installer}
    try:
        for stage in chosen:
            print(f"\n=== {stage} ===", flush=True)
            began_s = time.perf_counter()
            result = functions[stage]()
            result.update(seconds=round(time.perf_counter() - began_s, 1), ended=time.strftime("%Y-%m-%d %H:%M:%S"))
            report["stages"][stage] = result
            print(f"=== {stage} done in {result['seconds']} s ===", flush=True)
    except (BuildError, app_tree.TreeError, OSError, subprocess.SubprocessError) as error:
        report["stages"].pop(stage, None)  # its earlier numbers are not this build's
        print(f"\nBUILD FAILED in stage {stage}: {error}", file=sys.stderr)
        return 1
    finally:
        if APP_DIR.is_dir():
            report["app_folder_bytes"] = folder_bytes(APP_DIR)
        DIST.mkdir(parents=True, exist_ok=True)
        report_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("\n" + "\n".join(f"{stage:10s} {report['stages'][stage]['seconds']:8.1f} s" for stage in chosen))
    if "app_folder_bytes" in report:
        print(f"{APP_DIR}: {megabytes(report['app_folder_bytes'])}")
    if "installer" in chosen:
        print(f"{report['stages']['installer']['setup']}: {megabytes(report['stages']['installer']['setup_bytes'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
