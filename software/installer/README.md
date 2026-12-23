# CrossPoint installer

CrossPoint is the operator console of the cell (`software/cell_live`) as a Windows desktop program: its own window,
the console's backend inside the same process, a Setup file that installs it for one Windows user without
administrator rights. The window is `software/cell_desktop`; this folder builds the program and the Setup file.

The console itself is unchanged. `python -m cell_live` in a browser works as before. From the repo the same
window opens with the build's own Python, which has the window library pywebview (from `software/`):

    installer\.venv\Scripts\python.exe -m cell_desktop [--config PATH] [--port N]

`python -m cell_desktop` with a Python that has no pywebview says so in a message and ends (exit code 5).

Logo and icon files: `python -m tools.brand`.

## Install and use (for the operator)

1. **Install:** double-click `software\installer\dist\CrossPoint-Setup-<version>.exe`. No administrator rights are
   asked. The wizard offers the folder (`%LOCALAPPDATA%\Programs\CrossPoint`) and a desktop shortcut.
2. **Open:** double-click **CrossPoint** on the desktop or in the Start menu. A window opens with the start screen
   and then the console; no terminal and no browser. The backend starts with the window and stops with it.
3. **Screens:** the side bar on the left holds the nine screens (Overview, Live, Cell, Run, Vision, Calibration,
   Logs, Settings, Help). The button at its foot makes it narrow or wide. The lamps on the right edge are the
   devices and checks; a click opens the details. The SOFTWARE STOP is at the top right of every screen; the
   physical emergency stop comes first.
4. **Projector:** "Projector window" in the side bar opens a second window in Viewer mode on the Live screen
   (Run, Calibration and Settings are locked there). F11 switches a window to full screen and back.
5. **Light or dark:** the "Light" / "Dark" button in the side bar; the choice is remembered.
6. **Close:** the window's close button. While a run is active or starting, or while the Calibration screen holds
   a robot, CrossPoint stays open and says what to do first (Abort on the Run screen, Let go on the Calibration
   screen).
7. **Only one console:** never CrossPoint and `python -m cell_live` at the same time. CrossPoint does not start when
   another console answers on the port.
8. **Update:** run the newer Setup file over the installed one; settings, calibrations and logs are kept.
9. **Remove:** Windows Settings, Apps, CrossPoint, Uninstall. Settings, calibrations and logs stay in the folder.

Which files it reads is shown at the foot of the side bar: "project folder" (the repo on this PC, see "One set
of settings on the development laptop") or "own copy" (the files the Setup file brought).

## Build

From `software/`:

    python installer/build.py

It runs five stages and writes everything into `installer/build` and `installer/dist` (both git-ignored):

| Stage | What it does |
|---|---|
| `venv` | Makes `installer/.venv` (with `--system-site-packages`) and installs PyInstaller and pywebview into that environment only. The Python that runs the console gets nothing new. |
| `freeze` | PyInstaller, one folder, windowed: `dist/CrossPoint/CrossPoint.exe` and `dist/CrossPoint/_internal`, a Python runtime with the whole standard library and every package the console's files import (`crosspoint.spec`, `freeze_modules.py`). The slow stage. |
| `tree` | `dist/CrossPoint/cell`: the program as loose files that mirror the repo (`app_tree.py`). |
| `check` | The built program tests itself: `CrossPoint.exe --self-test`. No window, no backend, nothing to the cell. A failed check stops the build before a Setup file is made. |
| `installer` | Inno Setup 6 compiles `crosspoint.iss` into `dist/CrossPoint-Setup-<version>.exe`. |

    python installer/build.py --skip-freeze     only loose files changed (cell_live, cell_desktop, web, settings)
    python installer/build.py --only tree       one stage: venv, freeze, tree, check or installer
    python installer/build.py --skip-installer  everything but the Setup file

Needed on the build PC: the Python that runs the console, with its packages (torch, ultralytics, opencv,
pyrealsense2, numpy, pyserial, robodk, Pillow), and Inno Setup 6. Inno Setup installs for one user with

    winget install -e --id JRSoftware.InnoSetup --accept-package-agreements --accept-source-agreements --override "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER"

The version and the name come from `software/cell_desktop/version.py`. `dist/build_report.json` holds the seconds
of every stage and the sizes.

A new freeze is needed when a package changes or when a shipped file imports a module that
`freeze_modules.py` does not name (the build stops and says which). For every other change `--skip-freeze` is
enough, because the console's own code is not inside `CrossPoint.exe`. The Setup file holds the console's files as
they were when the `tree` stage ran: after a change to `cell_live`, its web files or the settings, build again.

Measured on this PC on 14 Dec 2026 (Python 3.13.0, torch 2.15.0 for the CPU): freeze 303 s, tree 0.5 s, check
17 s, installer 43 to 60 s. The program folder is 684.5 MB (671 MB runtime, 13 MB loose files), the Setup file
192.3 MB. A silent install took 31 s, an install over an installed copy 23 s, the uninstall 2 s.

Two things the build does for reasons that are not plain to see:

- It tells ultralytics not to install anything (`YOLO_AUTOINSTALL=false`). Left alone, ultralytics installed the
  package `lap` with pip into the build's Python while PyInstaller was listing its parts (13 Dec 2026).
- It names the Tcl and Tk folders for the freeze (`TCL_LIBRARY`, `TK_LIBRARY`). Inside a venv of Python 3.13.0 on
  Windows tkinter does not find them, PyInstaller then leaves tkinter out with only a warning, and Dobot's
  `dobot_api.py` imports tkinter. The `check` stage is there for faults of this kind.

## What is installed

    {app}\CrossPoint.exe            the Python runtime with a window (no terminal)
    {app}\_internal\              its packages
    {app}\cell\                   for the program what the repo root is in development
        software\cell_live\       the console, without its tests
        software\cell_sim\        needed by cell_live (it imports hardware_config, drivers, v2_events)
        software\cell_desktop\    the window
        software\third_party\dobot_api\
        vision\...                every file and folder live_config.json names (model, colour library,
                                  the vision code folder, calibrations), the settings.json the console
                                  reads beside them, and the modules a named .py file imports from its own
                                  folder; copied and never changed
        testing\                  run logs, pictures, the program's own log

`{app}` is `%LOCALAPPDATA%\Programs\CrossPoint` unless another folder is chosen on the Setup's folder page. Setup
asks for no administrator rights, puts CrossPoint into the Start Menu and, when ticked, on the desktop, and
registers an uninstaller (Settings, Apps). Setup warns when the Microsoft Edge WebView2 Runtime is missing, which
the window needs (part of Windows 11).

Silent install: `CrossPoint-Setup-<version>.exe /VERYSILENT /SUPPRESSMSGBOXES /DIR="C:\some\folder" /MERGETASKS="!desktopicon"`.

## Where the data lives

| Data | Place | Update | Uninstall |
|---|---|---|---|
| Settings | `{app}\cell\software\cell_live\live_config.json` (and the `.bak` the Settings screen writes) | kept | kept |
| Calibrations of the Calibration screen | `{app}\cell\software\cell_live\calibration\*.json` | kept | kept |
| The teammate's calibration files named by the settings | `calib3d_*.json` anywhere under `{app}\cell` | kept | kept |
| Run logs, pause pictures, depth snapshots | `{app}\cell\testing\` | kept | kept |
| The program's log, one file per start, the newest 30 | `{app}\cell\testing\desktop_logs\crosspoint_*.log` | kept | kept |
| Link to the project folder | `%LOCALAPPDATA%\CrossPoint\project_folder.txt` | kept | kept |
| The window's own storage (the chosen theme) | `%LOCALAPPDATA%\CrossPoint\webview\` | kept | kept |

Setup writes the settings and calibration files only where no such file exists yet, and the uninstaller never
removes them. Everything else under `{app}` is replaced by an update and removed by the uninstaller. When the
program folder cannot be written, the log goes to `%LOCALAPPDATA%\CrossPoint\desktop_logs`. Every line of the log
begins with its time of day; its first lines name the version, the root and where the code was loaded from.

The Setup file carries `live_config.json` as it was in the repo when it was built, with the values entered at
the cell. On another PC these are another cell's values until they are checked there.

## One set of settings on the development laptop

On the laptop that is both the development PC and the cell's control PC the settings must exist once. The teach
tools and the calibration script write into the project folder; an installed copy with its own
`live_config.json` and calibration files would drift from them without a word, and a wrong taught height can
crash an arm. So the installed program can be linked to the project folder:

    CrossPoint.exe --link-project "C:\path\to\applied-robotics-project-2"
    CrossPoint.exe --unlink-project

`--link-project` checks that the folder holds `software\cell_live\live_config.json` and
`software\cell_live\__main__.py`, writes the folder into `%LOCALAPPDATA%\CrossPoint\project_folder.txt` and says so
in a message. A folder that is no project folder changes nothing (exit code 2). Both start no window and no
backend.

| | Linked (project folder) | Not linked (own copy) |
|---|---|---|
| Settings, calibrations, models, teammates' files | the project folder | `{app}\cell` |
| Run logs and the program's log | the project folder's `testing\` | `{app}\cell\testing` |
| The console's code (`cell_live`, `cell_sim`, and `cell_desktop` when that branch has it) | the project folder's `software\` | `{app}\cell\software` |
| Python and the packages | `{app}\_internal` | `{app}\_internal` |

Which folder a start uses, in this order: `--root PATH` on the command line (for that start only), the linked
folder, the program's own copy. A link that names a folder which is gone or incomplete is never passed over
silently: CrossPoint then uses its own copy and says so in a message before the window opens and in the log
("The linked project folder ... was not found: CrossPoint uses its own copy of the settings."). The first lines of
every log name the root and where the code was loaded from, and the page can ask for it (`app_info()` gives
`root` and `root_kind`: `project folder` or `own copy`).

Linked, the program runs the project folder's code with the installed packages. When that code imports a package
the installed runtime does not hold, the start fails with the import error in the window: build and install a new
version. The uninstaller removes neither the link file nor anything in the project folder.

## Update

Run the new `CrossPoint-Setup-<version>.exe` over the installed one. It finds the installed copy by its fixed
AppId and proposes the same folder. Program files are replaced; the settings, the calibrations and everything
under `testing\` stay as they are. Setup and the uninstaller do not go on while CrossPoint is running (they look
for the program's mutex; started silently they end with exit code 1 and change nothing): close CrossPoint first,
which it refuses while a run is active.

Because the kept `live_config.json` is not replaced, an update brings no new settings entries by itself. The new
version's own settings lie beside it as `live_config.shipped.json` for comparison. On a linked laptop this does
not arise: the settings are the project folder's.

## One console, and the port

Only one console may talk to the cell: two of them take each other's robot connections away (10 Dec 2026).

- CrossPoint runs once per Windows user. A second start shows "CrossPoint is already running", brings the first
  window to the front and ends (exit code 3).
- The port is `server.port` of the settings (or `--port N`). When it is taken, CrossPoint asks the program on it
  with one request, `GET /api/run`, and there are three outcomes:
  1. It answers JSON with a `state`: it is a console of the cell. CrossPoint does not start (exit code 4).
  2. It gives a definite other answer (another HTTP reply, an HTTP error such as 404, no HTTP at all, the
     connection reset or refused right away): it is not a console. CrossPoint takes a free port and says so in its
     log.
  3. It gives nothing definite within 3 s, asked twice: it may be a console that is busy or hangs. CrossPoint does
     not start (exit code 6) and says: "Port N is held by a program that does not answer. If it is a console of
     the cell (CrossPoint or python -m cell_live), stop it first. ..."
- With a moved port (outcome 2) the configured port is still not CrossPoint's. A `python -m cell_live` started
  later can bind it as soon as the other program lets it go, and then two consoles run. So: one console, started
  one way.
- The console's server does not share its port, as in `python -m cell_live`.

## Closing

The window does not close while a run is active or starting, or while the Calibration screen holds a robot. It
says why; there is no way to force it. End the run on the Run screen (Abort), or press Let go on the Calibration
screen, then close. When the state cannot be read, the window also stays open.

Closing stops the console's parts and closes the port first (the log says so, with the seconds it took). The
process itself ends at most 2 s later: Python's own end took 5 to 8 s with nothing left to do, so the program
ends it.

## Starting it by hand

    CrossPoint.exe [--config PATH] [--port N] [--root PATH] [--debug]
    CrossPoint.exe --self-test OUT.json
    CrossPoint.exe --link-project PATH | --unlink-project

`--self-test` opens no window and starts no backend. It imports every package the shipped files need, checks
that every file the settings name is there, loads the model `vision.model_path` and runs one prediction on a
made-up picture, writes the report to `OUT.json` and ends with 0 only when every check passed.

Exit codes: 0 closed normally, 1 the console's parts did not start (or a self-test check failed), 2 wrong
arguments or a folder that is no project folder, 3 CrossPoint is already running, 4 another console holds the
port, 5 the WebView2 runtime or the window library is missing, 6 the port is held by a program that does not
answer.

When the backend cannot start (for example a settings file that does not load), the window stays on its first
page and shows the message and the path of the log file.

## Limits

- Windows 10 (1809) or 11, 64 bit, with the WebView2 Runtime. Built and tried on one PC, Windows 11.
- The runtime holds the packages a prediction and the console use. Left out to keep it small: polars, pandas,
  onnxruntime, onnx, tensorflow, tensorboard, IPython, pytest. Training a model or exporting one is not possible
  with the installed program. ultralytics' tracker (`model.track`) is not in it either, because its package
  `lap` is not installed on the build PC; the console does not use it.
- The command line tools of `software/tools` (teach_heights, nova_free, box_cases, model_check, print_marks) are
  not shipped: the installed program has no `python`. They run from the project folder.
- The teammate's calibration script is not run by the installed program either. On the laptop at the cell, link
  the project folder (above) so that what those tools write is what CrossPoint reads.
- Torch is the build PC's own (CPU or CUDA as installed there); the Setup file is as large as that makes it.
- The longest path inside the program folder has 136 characters (a licence file of torch). Windows' limit of 260
  leaves about 120 for the install folder; the proposed folder has 44.
- The Setup file is not signed: Windows SmartScreen may ask before it runs.
- The window and the console are threads of one process. A library call that lets no other thread run holds
  the window too: Windows then writes "not responding" on it and the page says "connection lost". Found on
  14 Dec 2026: without a camera the RealSense library waited 15 s inside its start. Since 1.0.1 the cameras
  are counted first (`cell_live/adapters/realsense_source.py`). How long the start holds the program with the
  camera connected is not measured.
- The uninstaller leaves the data files and so the folders that hold them. Delete `{app}` by hand to remove
  them, and `%LOCALAPPDATA%\CrossPoint` for the link and the window's storage.
