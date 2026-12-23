# Hardware

The cell packs a gift box with two robots, three conveyors, two box sensors and one depth camera. A laptop runs the
cycle. It reaches the robots over Ethernet and the camera over USB 3. The conveyors, sensors and suction cups are
wired to the robots' own I/O, so the laptop switches a conveyor or reads a sensor through a robot command.

![The cell from above: M1 Pro on the left, Nova 2 on the right, the two small belts between them, the long conveyor in front](images/cell_top.jpg)

## Components

| | Component | Function in the cell | Connected to |
|---|---|---|---|
| <img src="images/nova2_picking_candy.jpg" width="120" alt="Nova 2"> | **[Dobot Nova 2](robots.md#dobot-nova-2)**<br>6-axis collaborative robot | Picks two candies from belt A and puts them in the box | Ethernet 192.168.1.5. Its I/O runs the long conveyor and reads both box sensors |
| <img src="images/m1pro_placing_card.jpg" width="120" alt="M1 Pro"> | **[Dobot M1 Pro](robots.md#dobot-m1-pro)**<br>SCARA robot | Puts the card from belt B in the box, then lifts the lid onto the box | Ethernet 192.168.1.6. Its I/O runs belts A and B |
| <img src="images/long_conveyor_interface_test.jpg" width="120" alt="Long conveyor"> | **[Long conveyor](conveyors.md#long-conveyor)** | Carries the open box and its lid to the Nova 2, then to the M1 Pro, then carries the closed box out | Nova 2 DO3, DO4, AO1 through a signal interface |
| <img src="images/small_belts.jpg" width="120" alt="Belts A and B"> | **[Belts A and B](conveyors.md#belts-a-and-b)**<br>stepper-driven units | Belt A brings candies to the Nova 2, belt B brings cards to the M1 Pro | M1 Pro DO3 to DO6 |
| <img src="images/calibration_nova2.jpg" width="120" alt="Box sensor"> | **[Box sensors](camera-and-sensors.md#box-sensors)** (2) | Stop the long conveyor with the box at each robot | Nova 2 DI2 and DI8 |
| <img src="images/camera_stand.jpg" width="120" alt="Camera stand"> | **[Intel RealSense D435](camera-and-sensors.md#intel-realsense-d435)** | Finds candies, cards, the box and the lid. Measures heights. Checks every pick | USB 3 to the laptop |
| | **Cisco switch** | Puts both robot controllers and the laptop on one network | Ethernet, 192.168.1.0/24 |
| | **Laptop** | Runs CrossPoint, the operator console that controls the whole cell | Ethernet to the switch, USB 3 to the camera |

## Connections

![System architecture](../docs/architecture.svg)

### Network

| Device | Address | TCP ports the console uses |
|---|---|---|
| Dobot Nova 2 (controller V4) | 192.168.1.5 | 29999 for commands and moves, 30004 for state feedback |
| Dobot M1 Pro | 192.168.1.6 | 29999 dashboard, 30003 moves, 30004 feedback |
| Laptop | in 192.168.1.0/24 | console on 127.0.0.1:8765, local only |

The Nova 2's V4 controller takes every command as text on port 29999, moves included (`MovL(pose={…})`,
`MovJ(joint={…})`). It has no separate motion port. The M1 Pro takes its moves on port 30003. Each robot accepts
only one dashboard client at a time, so DobotStudio must be closed while the console runs.

### I/O wiring

![I/O wiring](io_wiring.svg)

| Robot | Channel | Device | Level |
|---|---|---|---|
| Nova 2 | tool DO1 | Suction cup, suction | 1 = on |
| Nova 2 | tool DO2 | Suction cup, release | 0.2 s pulse |
| Nova 2 | DO3 | Long conveyor, run | 1 = runs |
| Nova 2 | DO4 | Long conveyor, direction | 1 = forward |
| Nova 2 | AO1 | Long conveyor, speed | 1 V in a run, at most 5 V |
| Nova 2 | DI2 | Box sensor at the Nova 2 | 1 = box present |
| Nova 2 | DI8 | Box sensor at the M1 Pro | 1 = box present |
| M1 Pro | DO1 | Suction cup, vacuum | 1 = on |
| M1 Pro | DO2 | Suction cup, blow-off | 0.2 s on release |
| M1 Pro | DO3 | Belt A (candies), driver enable | 0 = runs |
| M1 Pro | DO5 | Belt A, direction | 0 = forward |
| M1 Pro | DO4 | Belt B (cards), driver enable | 0 = runs |
| M1 Pro | DO6 | Belt B, direction | 0 = forward |

"Forward" means the direction the cycle needs: towards the M1 Pro for the long conveyor, towards the pick area for
belts A and B. Every level was found at the cell with the console's output tests (3 and 14 Dec 2026) and is
stored in [live_config.json](../software/cell_live/live_config.json).

## Details

- [Robots](robots.md): the Nova 2 and the M1 Pro, their tools, motion settings and checks.
- [Conveyors](conveyors.md): the long conveyor with its signal interface, the stepper belt units, and their
  measured speeds.
- [Camera and sensors](camera-and-sensors.md): the D435, the detector and the box sensors.
- [Calibration](calibration.md): how the camera is tied to each robot, and the errors measured.
- [How it works](how-it-works.md): one box step by step, with the signals, the stop conditions and the measured
  time of each step.

## Safety

- Each robot has a physical emergency stop beside it. These are the primary stops.
- The SOFTWARE STOP on every console screen stops both arms and then all three conveyors. It does not replace the
  emergency stops.
- No robot moves outside a run. Before each run a safety gate checks the devices and settings, and the operator
  then starts the run with a one-time arm token.
- The teacher's approval for each robot is recorded in the settings and written into the header of every run log.
