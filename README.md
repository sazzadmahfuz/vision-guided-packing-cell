# Vision-Guided Robotic Packing Cell

A two-robot cell that packs gift boxes. A Dobot Nova 2 puts two candies into each box. A Dobot M1 Pro adds a
greeting card and closes the box with its lid. An Intel RealSense D435 camera above the conveyors finds the box,
the items and the lid, and one operator console on a laptop runs the cell.

![The cell: M1 Pro on the left, Nova 2 on the right, the long conveyor in front and the two feed belts between the robots](docs/images/cell_front.jpg)

## Overview

We developed this cell in the Applied Robotics Project II course at HAMK Häme University of Applied Sciences,
autumn 2026.

## Team

| Name | GitHub |
|---|---|
| Rashmika Ruwanpathirana | [@Rashmika-Dineth](https://github.com/Rashmika-Dineth) |
| Enamul Choton | [@enamulhqdk](https://github.com/enamulhqdk) |
| Sazzad Ibna Mahfuz | [@sazzadmahfuz](https://github.com/sazzadmahfuz) |

Supervisor: Leo Li, HAMK.

## System Architecture

![System architecture](docs/architecture.svg)

The laptop connects to both robots through a Cisco switch and to the camera over USB 3. The conveyors, sensors and
suction cups are wired to the robots' I/O.

## Main Components

| | Component | Function |
|---|---|---|
| <img src="hardware/images/nova2_picking_candy.jpg" width="110" alt="Nova 2"> | **Dobot Nova 2**, 6-axis cobot | Puts two candies in the box. Runs the long conveyor and reads the box sensors |
| <img src="hardware/images/m1pro_placing_card.jpg" width="110" alt="M1 Pro"> | **Dobot M1 Pro**, SCARA | Puts the card in the box and closes it with the lid. Runs belts A and B |
| <img src="hardware/images/long_conveyor_interface_test.jpg" width="110" alt="Long conveyor"> | **Long conveyor** | Carries the box and its lid past both robots |
| <img src="hardware/images/small_belts.jpg" width="110" alt="Belts A and B"> | **Belts A and B**, stepper units | Bring candies and cards to the robots |
| <img src="hardware/images/calibration_nova2.jpg" width="110" alt="Box sensor"> | **Two box sensors** | Stop the box at each robot |
| <img src="hardware/images/camera_stand.jpg" width="110" alt="Camera"> | **Intel RealSense D435** | Colour and depth picture of all three conveyors |

Photos, wiring and details of each part: [hardware/](hardware/README.md).

The console, CrossPoint, is in [software/](software/), and the detection model is in [vision/](vision/).

## System Operation

1. The long conveyor brings the box to the Nova 2.
2. Belt A brings candies, and the Nova 2 puts two in the box.
3. The long conveyor brings the box to the M1 Pro.
4. Belt B brings a card, and the M1 Pro puts it in the box.
5. The M1 Pro lifts the lid onto the box.
6. The long conveyor carries the closed box out.

One box takes about a minute. Step by step, with the signals: [hardware/how-it-works.md](hardware/how-it-works.md).

## Demonstration

![One box: the Nova 2 picks a candy, the M1 Pro picks the card, the M1 Pro sets the lid](docs/images/packing_sequence.jpg)

Video of one box: [docs/video/one_box_cycle.mp4](docs/video/one_box_cycle.mp4)

---

The code in `software/` is MIT licensed ([LICENSE](LICENSE)); `software/third_party/dobot_api` keeps Dobot's own MIT
licence. The files in `vision/`, the photos and the video belong to their authors.
