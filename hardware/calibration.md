# Calibration

The camera measures positions in its own frame. Each robot needs them in its own coordinates. Each robot therefore
has its own camera-to-robot calibration: a rotation `R` and a shift `t` that take a 3D point from the camera's depth
picture to that robot's x, y, z.

<p>
<img src="images/calibration_m1pro.jpg" width="400" alt="The M1 Pro's suction cup on a tape cross on the long conveyor">
<img src="images/calibration_nova2.jpg" width="400" alt="The Nova 2's tool on a tape cross on the long conveyor">
</p>

*Calibration with tape crosses: the M1 Pro (left) and the Nova 2 (right) touch a cross with the tool tip.*

## Method

1. Tape 6 to 8 crosses where the robot works, two of them on a box so that the points lie at two heights.
2. With the arm out of the camera's view, freeze a picture on the console's Calibration screen and click the
   middle of each cross. The aligned depth gives each click its 3D point in the camera frame:
   `((u − cx) / fx · z, (v − cy) / fy · z, z)`, with the colour camera's intrinsics.
3. Guide the arm by hand (drag mode) until the tool tip touches each cross, and record the robot's own x, y, z.
4. The console fits `R` and `t` to the point pairs as a rigid transform (Kabsch method, no scaling). It then shows
   the mean error and the error at each cross.
5. The target is a mean error of 2 mm. A calibration with a mean error above 3 mm cannot be saved.

While a robot is in drag mode, the console sends no moves and no outputs to it. Only one robot is calibrated at a
time, with no run active and the teacher present.

## Calibrations in use

| Robot | Crosses | Mean error | Largest error | Made |
|---|---|---|---|---|
| M1 Pro | 8 | 2.43 mm | 3.06 mm | 14 Dec 2026 |
| Nova 2 | 8 | 2.90 mm | 4.70 mm | 14 Dec 2026 |

These were the calibrations in use on the demonstration day, 16 Dec 2026. Both mean errors are above the 2 mm
target and below the 3 mm limit. All 8 crosses of each calibration lie at about one height: the procedure
asks for two crosses on a box, which these calibrations do not have, and the console shows this as a warning.

The calibrations, the taught heights and the park places belong to this cell. If a robot, the camera or a conveyor is moved, they must be made
again.

The full procedure on the console is in
[software/cell_live/calibration/README.md](../software/cell_live/calibration/README.md).
