# Calibration

<p>
<img src="images/calibration_m1pro.jpg" width="400" alt="The M1 Pro's suction cup on a tape cross">
<img src="images/calibration_nova2.jpg" width="400" alt="The Nova 2's tool on a tape cross">
</p>

The camera measures in its own coordinates. Each robot has a calibration that converts a camera point into that
robot's x, y, z.

1. Tape crosses where the robot works.
2. Click each cross in a frozen camera picture. The depth picture gives its 3D point.
3. Guide the robot by hand until the tool touches each cross, and record the robot position.
4. The console fits a rotation and a shift between the two sets of points and saves the calibration.

This is done on the console's Calibration screen, one robot at a time.
