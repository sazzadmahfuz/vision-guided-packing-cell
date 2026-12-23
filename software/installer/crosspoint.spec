# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec of CrossPoint.exe. Run through build.py (it writes build/freeze_inputs.json and
# build/version_info.txt first):   python installer/build.py      from software/
#
# One folder (CrossPoint.exe + _internal), windowed. The frozen script is crosspoint_entry.py alone; the program ships
# as loose files beside the exe (app_tree.py). What those files may import is named in freeze_modules.py.

import json
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

HERE = Path(SPECPATH).resolve()
sys.path.insert(0, str(HERE))
import freeze_modules  # noqa: E402  (installer/freeze_modules.py)

inputs_file = HERE / "build" / "freeze_inputs.json"
if not inputs_file.is_file():
    raise SystemExit(f"{inputs_file} is missing: run  python installer/build.py  from software/")
inputs = json.loads(inputs_file.read_text(encoding="utf-8"))

hiddenimports = list(freeze_modules.standard_library())
hiddenimports += list(freeze_modules.PLAIN)
hiddenimports += [module for module in inputs["loose_modules"] if freeze_modules.keep(module)]
datas, binaries = [], []
for package in freeze_modules.COLLECTED_WHOLE:
    package_datas, package_binaries, package_modules = collect_all(package, filter_submodules=freeze_modules.keep)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += [package, *package_modules]
for package in freeze_modules.ALL_SUBMODULES:
    hiddenimports += [package, *collect_submodules(package, filter=freeze_modules.keep)]
for distribution in freeze_modules.METADATA_OF:
    try:
        datas += copy_metadata(distribution)
    except Exception as error:  # not installed under this name: the self-test then shows no version for it
        print(f"crosspoint.spec: no metadata for {distribution} ({error})")
hiddenimports = sorted(set(hiddenimports))
print(f"crosspoint.spec: {len(hiddenimports)} modules named, {len(datas)} data files, {len(binaries)} native libraries")

analysis = Analysis(
    [str(HERE / "crosspoint_entry.py")],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[*freeze_modules.EXCLUDED, *freeze_modules.LOOSE_PACKAGES],
    noarchive=False,
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name=inputs["name"],
    console=False,  # a window program: no terminal
    icon=inputs["icon"],
    version=inputs["version_file"],
    upx=False,
    disable_windowed_traceback=False,
)
collection = COLLECT(exe, analysis.binaries, analysis.datas, upx=False, name=inputs["name"])
