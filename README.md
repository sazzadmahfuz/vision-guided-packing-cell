# Vision-Guided Robotic Packing Cell

A two-robot cell that packs gift boxes. A Dobot Nova 2 puts two candies into each box. A Dobot M1 Pro adds a
greeting card and closes the box with its lid. An Intel RealSense D435 depth camera above the conveyors finds the
box, the items and the lid. One operator console on a laptop runs the whole cycle.

![The cell: M1 Pro on the left, Nova 2 on the right, the long conveyor in front and the two feed belts between the robots](docs/images/cell_front.jpg)

## Overview

We developed this cell as a team of three in the Applied Robotics Project II course at HAMK Häme University of
Applied Sciences, autumn 2026, in Robotics Laboratory B118. The project is complete. This repository holds the
final system as it ran at the demonstration on 16 December 2026.

The cell combines:

- two different robots on one Ethernet network, each driven over Dobot's TCP/IP interface;
- three conveyors switched by the robots' digital and analog outputs, and two box sensors on their inputs;
- stepper-driven feed belts built as standalone units, and a signal interface for the long conveyor;
- a YOLO11n detector for cards, candies, boxes and lids, and the depth picture for positions and heights;
- a camera-to-robot calibration for each robot, made by touching tape crosses with the tool;
- an operator console with device checks, a safety gate before every run, and a log of every run.

Team: Rashmika Ruwanpathirana ([@Rashmika-Dineth](https://github.com/Rashmika-Dineth)),
Enamul Choton ([@enamulhqdk](https://github.com/enamulhqdk)) and
Sazzad Ibna Mahfuz ([@sazzadmahfuz](https://github.com/sazzadmahfuz)).
Supervisor: Leo Li, HAMK.

## System Architecture

![System architecture](docs/architecture.svg)

The laptop is the only computer in the cell. It reaches both robot controllers through a Cisco switch and reads
the camera over USB 3. Everything else is wired to the robots' I/O, so the laptop switches a conveyor or reads a
sensor through a robot command. The I/O wiring diagram, with every channel and level, is in
[hardware/](hardware/README.md#io-wiring).

## Main Components

| | Component | Function | Connections |
|---|---|---|---|
| <img src="hardware/images/nova2_picking_candy.jpg" width="110" alt="Nova 2"> | **Dobot Nova 2**, 6-axis cobot with a suction cup | Picks two candies from belt A into the box | 192.168.1.5. Tool DO1/DO2 suction cup. DO3, DO4, AO1 long conveyor. DI2, DI8 box sensors |
| <img src="hardware/images/m1pro_placing_card.jpg" width="110" alt="M1 Pro"> | **Dobot M1 Pro**, SCARA with a suction cup | Puts the card from belt B in the box, then sets the lid on it | 192.168.1.6. DO1 vacuum, DO2 blow-off. DO3 to DO6 belts A and B |
| <img src="hardware/images/long_conveyor_interface_test.jpg" width="110" alt="Long conveyor"> | **Long conveyor** with a signal interface | Carries the box and its lid to each robot and out | Nova 2 DO3, DO4, AO1 through a signal interface (10 kΩ resistors, 24 V → 5 V converter) to the conveyor's PC817 inputs |
| <img src="hardware/images/small_belts.jpg" width="110" alt="Belts A and B"> | **Belts A and B**, stepper units | Feed candies (A) and cards (B) to the pick areas | 12 V supply, Arduino UNO step pulses, stepper driver. Enable and direction from the M1 Pro |
| <img src="hardware/images/calibration_nova2.jpg" width="110" alt="Box sensor"> | **Two box sensors** | Stop the long conveyor at each robot | Nova 2 DI2 and DI8, 1 = box |
| <img src="hardware/images/camera_stand.jpg" width="110" alt="Camera"> | **Intel RealSense D435** on a boom stand | Colour and depth, 1280 × 720 at 30 fps, of all three conveyors | USB 3 to the laptop |

Each component, with its photos, wiring and measured values, is described in [hardware/](hardware/README.md):
[robots](hardware/robots.md), [conveyors](hardware/conveyors.md),
[camera and sensors](hardware/camera-and-sensors.md) and [calibration](hardware/calibration.md).

**Software.** CrossPoint, the operator console, runs the cell from the laptop. It provides device checks, the
safety gate, the box cycle, the calibration screen, a 2D view of the cell and a CSV log of every run. It runs as a
Windows desktop program, and its code is in [software/](software/). The detection library and the trained model
are in [vision/](vision/).

## System Operation

![One box: the Nova 2 picks a candy, the M1 Pro picks the card, the M1 Pro sets the lid](docs/images/packing_sequence.jpg)

| Step | What happens | Mean time |
|---|---|---|
| `BOX_TO_NOVA` | the long conveyor runs until the box sensor at the Nova 2 sees the box | 0.9 s |
| `FEED_CANDY` | belt A runs until the camera sees two candies in the pick area | 2.8 s |
| `NOVA_PLACE_CANDY` | the Nova 2 places both candies in the box, and the camera confirms each pick | 21.2 s |
| `BOX_TO_M1` | the long conveyor runs until the box sensor at the M1 Pro sees the box | 1.9 s |
| `FEED_CARD` | belt B runs until a card reaches the end of its pick area | 2.9 s |
| `M1_PLACE_CARD` | the M1 Pro places the card in the box | 16.6 s |
| `M1_CLOSE_LID` | the M1 Pro lifts the lid from beside the box onto it, at the height for the box colour | 12.4 s |
| `BOX_OUT` | the long conveyor carries the closed box away | 0.4 s |
| | **one box** | **59.1 s** |

The times are means over the 12 boxes packed on the demonstration day. Before a run, a safety gate checks the
robots, the I/O, the camera and the operator's hand on the emergency stop. At the end of every run, a fault
included, all conveyors stop, both suction cups switch off and both robots are disabled. The signals of each
step, the stop conditions and the fault handling are in [hardware/how-it-works.md](hardware/how-it-works.md).

## Demonstration

Video of one box cycle: [docs/video/one_box_cycle.mp4](docs/video/one_box_cycle.mp4) (58 s).

On the demonstration day, 16 December 2026, the cell ran 20 one-box runs. **12 boxes were packed and closed**
(7 green, 4 blue, 1 pink), each in 63 to 70 s from Start to the end of the run. The other eight runs stopped
safely:

- 5 paused before the first candy because the camera found no box with a place in the Nova 2's reach (in one of
  them the box stood at the edge of the picture);
- 1 paused before the first candy because the box, measured up to z = 244 mm, needed a higher travel height than
  the 245 mm set for the Nova 2;
- 1 stopped with a fault when no camera frame came for 2 s;
- 1 paused because the M1 Pro did not lift the lid.

All 20 logs are in [testing/](testing/). The calibrations in use had a mean error of 2.43 mm (M1 Pro) and 2.90 mm
(Nova 2) over 8 crosses each.

---

The code in `software/` is MIT licensed ([LICENSE](LICENSE)); `software/third_party/dobot_api` keeps Dobot's own MIT
licence. The files in `vision/`, the photos and the video belong to their authors.
