# 3D calibration

This folder holds what the console's **Calibration** screen saves: `calib3d_m1.json` (D435 to the M1 Pro) and
`calib3d_nova.json` (D435 to the Nova 2). Saving a new calibration keeps the one before it as
`calib3d_<robot>_previous.json`. Nothing here is written by hand. `marks/` holds the printable tool marks (below).

## The maths

- camera point in mm: `((u - cx) / fx * z, (v - cy) / fy * z, z)`, with the colour camera's intrinsics and the depth
  `z` of the aligned depth picture at pixel `(u, v)`;
- robot point: `R · camera point + t`.

`R` and `t` are the rigid fit (Kabsch's method, no scaling) of the camera points to the robot points of the same
places (`adapters/rigid_fit.py`). The file format is that of the team's `realsense_lib.py`
(`vision/box_colour/realsense_lib.py`, `save_calib`): `robot`, `created`, `R`, `t`, `mean_error_mm`,
`max_error_mm`, `intrinsics`, `camera_points_mm`, `robot_points_mm` and `pixels`.

## When

After the cell, a robot or the camera was moved. One robot at a time, no run active, the teacher present.

## Steps on the screen (tape crosses)

1. **Robot**: M1 Pro or Nova 2. The card shows the calibration in use.
2. **Connect and guide the arm by hand.** This needs the robot's teacher approval in the settings and the
   operator's switch "The teacher is present and the physical emergency stop is in reach". The console sends
   `ClearError`, (`Stop` for the Nova 2,) `EnableRobot` and, for the M1 Pro, `StartDrag`; later only `StopDrag`,
   `StartDrag` and `DisableRobot`. No move and no output is sent in these steps (`control/calibration_robot.py`,
   `ALLOWED`). The Nova 2 is guided with the drag button on its arm. After 10 minutes without a press the robot
   is let go by itself.
3. **Picture and tape crosses**: 6 to 8 crosses where this robot works, 2 of them on a box (two heights). With the
   arm out of the camera's view, freeze the picture and click the middle of each cross. The depth of that picture
   gives each click its point in the camera's mm.
4. **Touch each cross** with the tool tip and press Record position: the robot's own x, y, z is read.
5. **Result**: the fit (at least 4 crosses), its mean error and the error of each cross. The goal is a mean error
   of 2 mm (`v2.calib3d_mean_error_goal_mm`); above 3 mm (`v2.calib3d_mean_error_redo_mm`) it cannot be saved.
   **Save and use** writes the file here, names it in `v2.calib3d_<robot>_file` and rebuilds the backend's parts.
6. **Park place and travel height**, only when the robot itself was moved: where the arm stands becomes
   `v2.<robot>_park_x_mm` and `_park_y_mm` (for the Nova 2 also `v2.nova_park_joints` and
   `v2.nova_tool_rxryrz_deg`), or `v2.<robot>_travel_z_mm`. Pick and place heights are taught separately
   (`python -m tools.teach_heights`).

While the screen holds a robot, the checks leave its dashboard port alone, its conveyor switches and Arm are
refused, and the SOFTWARE STOP lets the robot go first.

## Calibrations in use

| File | Crosses | Mean error | Largest error | Made |
|---|---|---|---|---|
| `calib3d_m1.json` | 8 | 2.43 mm | 3.06 mm | 14 Dec 2026, 16:15 |
| `calib3d_nova.json` | 8 | 2.90 mm | 4.70 mm | 14 Dec 2026, 15:09 |

Both were made with tape crosses, as above.

## Tool mark and drive

The screen can also take the point pairs from a printed code on the tool instead of touched crosses:
`python -m tools.print_marks --out DIR` writes the sheets (M1 Pro code 11, Nova 2 code 22, 40 mm wide; the same
files are in `marks/`). The camera finds the code (`adapters/tool_mark.py`), and `adapters/mark_fit.py` fits the
calibration together with the mark's place on the tool. In step 2 of the screen the arm can carry the mark through
up to 10 places by itself, at its travel height only, as a run behind its own safety gate (`control/v2_mark_run.py`,
`v2_mark_gate.py`). On the cell no printed mark was mounted, so this method read no mark there and was not used for
the calibrations above; its accuracy on the cell is not known.

Tests: `cell_live/tests/test_calibration_*.py`, `test_rigid_fit.py` and `test_mark_*.py` (stand-in robots and
camera).
