# Hardware

![The cell from above: M1 Pro on the left, Nova 2 on the right, the two small belts between them, the long conveyor in front](images/cell_top.jpg)

## Components

| | Component | Function | Connected to |
|---|---|---|---|
| <img src="images/nova2_picking_candy.jpg" width="120" alt="Nova 2"> | **[Dobot Nova 2](robots.md#dobot-nova-2)**, 6-axis cobot | Puts two candies in the box | Ethernet 192.168.1.5 |
| <img src="images/m1pro_placing_card.jpg" width="120" alt="M1 Pro"> | **[Dobot M1 Pro](robots.md#dobot-m1-pro)**, SCARA | Puts the card in the box and closes it with the lid | Ethernet 192.168.1.6 |
| <img src="images/long_conveyor_interface_test.jpg" width="120" alt="Long conveyor"> | **[Long conveyor](conveyors.md#long-conveyor)** | Carries the box and its lid past both robots | Nova 2 DO3, DO4, AO1 |
| <img src="images/small_belts.jpg" width="120" alt="Belts A and B"> | **[Belts A and B](conveyors.md#belts-a-and-b)** | Bring candies (A) and cards (B) to the robots | M1 Pro DO3 to DO6 |
| <img src="images/calibration_nova2.jpg" width="120" alt="Box sensor"> | **[Box sensors](camera-and-sensors.md#box-sensors)** | Stop the box at each robot | Nova 2 DI2, DI8 |
| <img src="images/camera_stand.jpg" width="120" alt="Camera"> | **[Intel RealSense D435](camera-and-sensors.md#intel-realsense-d435)** | Finds the items, the box and the lid | USB 3 to the laptop |
| | **Cisco switch** | Connects the laptop and both robots | Ethernet |
| | **Laptop** | Runs CrossPoint, the operator console | Switch, camera |

## Connections

![System architecture](../docs/architecture.svg)

![I/O wiring](io_wiring.svg)

| Robot | Channel | Device | Level |
|---|---|---|---|
| Nova 2 | tool DO1 | Suction cup, suction | 1 = on |
| Nova 2 | tool DO2 | Suction cup, release | pulse |
| Nova 2 | DO3 | Long conveyor, run | 1 = runs |
| Nova 2 | DO4 | Long conveyor, direction | 1 = forward |
| Nova 2 | AO1 | Long conveyor, speed | 1 V |
| Nova 2 | DI2 | Box sensor at the Nova 2 | 1 = box |
| Nova 2 | DI8 | Box sensor at the M1 Pro | 1 = box |
| M1 Pro | DO1 | Suction cup, vacuum | 1 = on |
| M1 Pro | DO2 | Suction cup, blow-off | 1 = on |
| M1 Pro | DO3 | Belt A, enable | 0 = runs |
| M1 Pro | DO5 | Belt A, direction | 0 = forward |
| M1 Pro | DO4 | Belt B, enable | 0 = runs |
| M1 Pro | DO6 | Belt B, direction | 0 = forward |

## More

- [Robots](robots.md)
- [Conveyors](conveyors.md)
- [Camera and sensors](camera-and-sensors.md)
- [Calibration](calibration.md)
- [How it works](how-it-works.md)
