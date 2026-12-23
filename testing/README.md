# Testing

## Software tests

From `software/`:

```powershell
python -m pytest -q
```

The tests use stand-in robots, a stand-in camera and fixed data, so they need no hardware and no network. They
cover the device checks, the safety gates, the box cycle steps, the vision and calibration maths, the settings
loader, the web API, the CrossPoint program and the installer's file list. A few tests skip when a file they
compare with is not on the computer, for example the run logs of earlier lab days.

## Hardware runs

`demo_runs/` holds the 20 run logs of the demonstration day, 16 December 2026, as the console wrote them. Each log
is one run with one box requested.

The first line records the run, the teacher's approval for both robots and the SHA-256 of the settings file. The
columns are `time_s` (seconds since the run started), `box`, `state` (the cycle step), `event`, `command` (sent to
a robot, with its port), `reply`, `detections` and `fault`. The paths in the logs are those of the lab laptop;
the pause and step pictures they name are not in this repository. The settings hash is that of the file at the
time of the run; `live_config.json` has changed since (its file paths now point into `vision/`), so it does not
match the file in this repository.

| Run | Result |
|---|---|
| 093058, 094456, 095122, 095321, 095446, 095657, 101006, 101142, 101404, 111813, 112421, 112829 | Packed and closed, 63 to 70 s |
| 093232, 093305, 093345, 093512 | Paused before the first candy: no box found in the Nova 2's reach |
| 093739 | Paused before the first candy: the box stood at the edge of the camera picture |
| 095250 | Paused before the first candy: the box needed a higher travel height than set |
| 094650 | Fault while placing the card: no new camera frame within 2 s |
| 111944 | Paused while closing the box: the M1 Pro did not lift the lid |

Two changes in the software were made after these runs and were checked by the tests only, not on the cell: a Run
button for the long conveyor on the Run screen, for use outside a run, which stops the conveyor by itself after
1 s; and a box outline that lies inside a larger box outline is now ignored.
