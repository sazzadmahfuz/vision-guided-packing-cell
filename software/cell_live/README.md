# cell_live

The backend and the operator console of the cell. It checks every device, runs the box cycle on both robots
behind a safety gate, makes the camera-to-robot calibrations and writes a log of every run. The console is a web
page served by the backend; CrossPoint (`software/cell_desktop`) shows the same page in its own window.

## Start

From `software/`:

```powershell
python -m cell_live                  # backend and console at http://127.0.0.1:8765/
python -m cell_live --once           # every check once, printed as JSON, then exit
python -m cell_live find-realsense   # the RealSense cameras on this PC and their USB link
python -m cell_live find-camera      # the OpenCV camera indexes that open on this PC
```

The server answers this computer only. `--host 0.0.0.0` also accepts other computers and prints a warning. Only
one console may run at a time: never `python -m cell_live` and CrossPoint together, because each robot accepts one
dashboard client.

## Screens

Overview, Live, Cell, Run, Vision, Calibration, Logs, Settings and Help. The lamps on the right edge are the
device checks (robots, camera, vision model, calibrations, I/O values); a click opens the details. The SOFTWARE
STOP is at the top right of every screen.

## Settings

`live_config.json` holds every value the console uses. Each entry has the form

```json
"ip": {"value": "192.168.1.5", "unit": "IPv4", "source": "where the value comes from", "status": "VERIFIED"}
```

with one of these statuses:

| Status | Meaning |
|---|---|
| `VERIFIED` | measured or tested on the cell |
| `FROM PHOTO` | read from a photo of the cell |
| `SETTING` | a choice, for example a speed, a time or a pick area |
| `ASSUMED` | not measured |
| `CONFIRM` | not confirmed on the cell |

The safety gate refuses a run while a channel, level or limit it needs is missing, `ASSUMED` or `CONFIRM`. The
Settings screen edits the lab values: a save needs a new status and source, keeps the previous file as
`live_config.json.bak` and reloads the backend. The
`source` texts and some code comments cite files of the team's course repository (`notebooks/`, `planning/`),
which is not part of this repository.

## A run

1. The Run screen shows the safety gate item by item: teacher approval for each robot, the I/O channels and levels,
   both robots answering and not held by another program, the vision model and a fresh camera frame, the pick
   areas, the taught heights and limits of each arm, the times of the cycle, and the operator's confirmation of a
   hand on the emergency stop and the number of boxes.
2. **Arm** gives a one-time token when every item passes. **Start** uses it up.
3. The cycle runs the steps listed in the main [README](../../README.md#system-operation). Pause, Resume, Skip
   and Abort are on the Run screen; the SOFTWARE STOP stops both arms and all conveyors at once.
4. At the end, and on every fault, the conveyors stop, the suction outputs go off and both robots are disabled.

## Files written

| Place | Contents |
|---|---|
| `testing/live_runs/<date>_<time>.csv` | the run log: every step, command, reply and detection |
| `testing/pause_pictures/`, `testing/step_pictures/` | the camera picture with its depth for each pause and arm step |
| `testing/depth_snapshots/` | depth pictures saved from the Vision screen |
| `software/cell_live/calibration/` | the 3D calibrations of the Calibration screen ([README](calibration/README.md)) |

These folders under `testing/` are created at run time and are not tracked by git.

## Code

| Folder | Contents |
|---|---|
| `adapters/` | camera source, vision library loader, box colour, box geometry from depth, rigid fit, tool marks |
| `checks/` | the device checks behind the lamps |
| `control/` | run service, safety gates, box cycle, arm moves, conveyor outputs, calibration screen, run log |
| `cellview/` | the to-scale view of the cell and the replay of a run log ([README](cellview/README.md)) |
| `analysis/` | command-line reports on run logs and depth pictures |
| `web/` | the console page: HTML, CSS, JavaScript and fonts ([font licences](web/assets/NOTICE.md)) |
| `tests/` | the tests; stand-in robots and camera, no hardware |
