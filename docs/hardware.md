# Hardware and interfaces

The values below are those in [software/cell_live/live_config.json](../software/cell_live/live_config.json) for
our cell in Robotics Laboratory B118. They were measured or tested at the cell; on another cell each of them has to
be checked again before a run.

![Top view of the cell](images/cell_top.jpg)

## Network

| Device | Address | TCP ports used by the console |
|---|---|---|
| Dobot M1 Pro (SCARA) | 192.168.1.6 | 29999 dashboard, 30003 motion, 30004 feedback |
| Dobot Nova 2 (V4 controller) | 192.168.1.5 | 29999 dashboard and motion, 30004 feedback |
| Laptop | an address in 192.168.1.0/24 | console on 127.0.0.1:8765 (this computer only) |

The Nova 2's V4 controller takes every command, moves included, as text on port 29999 (`MovL(pose={…})`,
`MovJ(joint={…})`); it has no separate motion port. The M1 Pro takes moves on port 30003. Each robot accepts one
dashboard client, so DobotStudio or another script must be closed while the console runs; the console's checks
report a robot that is held by another program.

## I/O

| Robot | Channel | Device | Level |
|---|---|---|---|
| Nova 2 | DO3 | Long conveyor, run | 1 = runs |
| Nova 2 | DO4 | Long conveyor, direction | 1 = forward |
| Nova 2 | AO1 | Long conveyor, speed | 1 V in a run, at most 5 V |
| Nova 2 | DI2 | Box sensor at the Nova 2 | 1 = box present |
| Nova 2 | DI8 | Box sensor at the M1 Pro | 1 = box present |
| Nova 2 | tool DO1 | Suction cup, suction | 1 = on |
| Nova 2 | tool DO2 | Suction cup, release | 1 = release |
| M1 Pro | DO1 | Suction cup, vacuum | 1 = on |
| M1 Pro | DO2 | Suction cup, blow-off | 1 = on |
| M1 Pro | DO3 | Belt A (candies), run | 0 = runs |
| M1 Pro | DO5 | Belt A, direction | 0 = forward |
| M1 Pro | DO4 | Belt B (cards), run | 0 = runs |
| M1 Pro | DO6 | Belt B, direction | 0 = forward |

Forward is the direction the cycle needs: towards the M1 Pro for the long conveyor, towards the pick area for
belts A and B. Both box sensors are read from the Nova 2's inputs. The console's Run screen has an output test for each conveyor
output, used to find these levels at the cell.

## Camera

Intel RealSense D435 on USB 3, on a stand above the conveyors, looking down. The console reads 1280 × 720 colour at
30 frames per second with the depth picture aligned to the colour pixels (`camera.kind` = `realsense`). The pick
areas of belt A and belt B and the band of the long conveyor are set in pixels on the Settings screen.

## Calibration

Each robot has its own camera-to-robot calibration: a rotation and a shift that take a point from the camera's
depth picture to the robot's coordinates. It is made on the console's Calibration screen by clicking tape crosses
in a frozen picture and touching each cross with the tool tip
([procedure](../software/cell_live/calibration/README.md)).

| Robot | File | Crosses | Mean error | Largest error | Made |
|---|---|---|---|---|---|
| M1 Pro | `calib3d_m1.json` | 8 | 2.43 mm | 3.06 mm | 14 Dec 2026 |
| Nova 2 | `calib3d_nova.json` | 8 | 2.90 mm | 4.70 mm | 14 Dec 2026 |

The console aims for a mean error of 2 mm and does not save a calibration above 3 mm.

## Safety

- A physical emergency stop next to each robot; it is the primary stop.
- The SOFTWARE STOP on every console screen stops both arms and all three conveyors. It does not replace the
  emergency stops.
- The safety gate before every run, and a one-time arm token for its Start button.
- The teacher's approval for each robot is recorded in the settings (`dobot.teacher_approval`,
  `nova.teacher_approval`) and written into the header of every run log.

## Limitations

- The settings, taught heights and calibrations belong to this cell. Moving a robot, the camera or a conveyor
  needs a new calibration and new taught places.
- The camera must see the whole box. A box at the edge of the picture, or outside the Nova 2's reach, pauses the
  run (5 of 20 runs on the demonstration day).
- A box measured higher than the travel height allows pauses the run before the robot moves over it.
- The lid is picked by suction from its top face; one lid was not lifted on the demonstration day.
