# cell_sim

Device drivers, the settings loader and offline models of the cell. Standard library only, apart from the
optional RoboDK and Dobot APIs.

## Used by the console

- `drivers/dobot_tcp_robot.py`: loads Dobot's `dobot_api.py` and parses its replies.
- `drivers/dobot_connect_check.py`: read-only connection check of a Dobot robot (dashboard and feedback ports).
- `drivers/robodk_robot.py`: connection to a running RoboDK, for the console's optional RoboDK view.
- `hardware_config.py` and `hardware.json`: the settings format (value, unit, source, status) that
  `live_config.json` also follows.
- `v2_cycle.py`, `v2_events.py`, `v2_faults.py` with `v2_cycle.json`: a timing model of one box through the
  two-robot cycle, with the failure cases of each step. The console's Cell screen uses it for its preview. The
  M1 Pro's pick and lid times are means of measured runs (`measured_step_times.csv`); the other times are
  `ASSUMED` in `v2_cycle.json`.

## Offline models

From `software/`:

```powershell
python -m cell_sim --cycles 5 --mode sim    # discrete-event simulation of one robot's pick-and-place cycle
python -m cell_sim connect-check --ip IP    # read-only connection check of a Dobot robot
python -m cell_sim.two_robots               # pick and lid time per box with one and with two robots
```

The discrete-event simulation runs the cycle as a state machine with a belt, a box sensor, the camera and the
robot behind interfaces (`interfaces/`). `--mode` selects the devices: `sim` (simulated, the default), `robodk`
(a RoboDK station), `dobot-dry` (the Dobot command strings are printed, nothing is sent) or `dobot-real` (only its safety
gate: it moves no robot; real runs are made by `cell_live`). All times and distances in `config.json` are
`ASSUMED`. Logs go to `testing/sim_runs/`.
