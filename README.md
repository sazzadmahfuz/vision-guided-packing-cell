# Vision-Guided Robotic Packing Cell

A two-robot cell that packs gift boxes. A Dobot Nova 2 puts two candies into each box, a Dobot M1 Pro adds a
greeting card and closes the box with its lid. An Intel RealSense D435 depth camera above the conveyors finds the
box, the items and the lid, and a Windows laptop runs the whole cycle from one operator console.

![The cell: M1 Pro on the left, Nova 2 on the right, the long conveyor in front and the two feed belts between the robots](docs/images/cell_front.jpg)

## Overview

We developed this cell as a team of three in the Applied Robotics Project II course at HAMK Häme University of
Applied Sciences, autumn 2026, in Robotics Laboratory B118. The project is complete; this repository holds the
final system as it ran at the demonstration on 16 December 2026.

The cell combines:

- two different robots on one Ethernet network, each driven over Dobot's TCP/IP interface;
- three conveyors switched by the robots' digital and analog outputs, and two box sensors on their inputs;
- a YOLO11n detector for cards, candies, boxes and lids, and the depth picture for positions and heights;
- a camera-to-robot calibration for each robot, made on the console by touching tape crosses with the tool;
- an operator console with device checks, a safety gate before every run, and a CSV log of every run.

Team: Rashmika Ruwanpathirana ([@Rashmika-Dineth](https://github.com/Rashmika-Dineth)),
Enamul Choton ([@enamulhqdk](https://github.com/enamulhqdk)) and
Sazzad Ibna Mahfuz ([@sazzadmahfuz](https://github.com/sazzadmahfuz)).
Supervisor: Leo Li, HAMK.

## System Architecture

![System architecture](docs/architecture.svg)

The laptop is the only computer in the cell. It talks to both robot controllers over Ethernet and reads the
camera over USB 3. Everything else (conveyors, sensors, suction cups) is wired to the robots' I/O, so the laptop
switches a conveyor or reads a sensor through a robot command. Addresses, ports and channels are listed in
[docs/hardware.md](docs/hardware.md).

## Main Components

**Hardware**

| Part | Use in the cell |
|---|---|
| Dobot Nova 2, 6-axis cobot, suction cup | Picks the candies from belt A and places them in the box |
| Dobot M1 Pro, SCARA, suction cup | Places the card from belt B in the box, then picks the lid and closes the box |
| Long conveyor with two box sensors | Carries the open box and its lid past the Nova 2 to the M1 Pro and out |
| Belt A and belt B, stepper-driven | Feed candies (A) and cards (B) to the pick areas between the robots |
| Intel RealSense D435 on a stand | Colour and depth pictures, 1280 × 720, of all three conveyors |
| Windows 11 laptop | Runs the console; Ethernet to the robots, USB 3 to the camera |

**Software** (Python 3.11+, in [software/](software/))

- `cell_live`: the backend and the web console at `http://127.0.0.1:8765/`. Device checks, the box cycle, the
  safety gate, the Calibration screen, run logs and a 2D view of the cell.
- `cell_desktop` and `installer`: **CrossPoint**, the console as a Windows desktop program (pywebview window,
  PyInstaller, Inno Setup).
- `cell_sim`: the Dobot drivers and settings loader used by `cell_live`, a timing model of the box cycle, and an
  offline simulator.
- `tools`: command-line helpers, for example the printable calibration marks, teaching heights by hand and a model
  check on labelled pictures.
- `third_party/dobot_api`: Dobot's TCP/IP API (MIT licence, Dobot).

**Vision** (in [vision/](vision/))

- YOLO11n model with four classes (card, candy, box, lid), trained on 248 and validated on 57 labelled pictures:
  precision 0.94, recall 0.90, mAP50 0.98, mAP50-95 0.81 on the validation set.
- The team's detection library, which the console loads at start, and the box colour reader (green, blue, pink
  or red), which picks the taught lid height for the box.

## System Operation

The operator starts a run on the Run screen. One box goes through these steps; the state names are the ones in the
run logs.

1. `BOX_TO_NOVA`: the long conveyor runs until the box sensor at the Nova 2 sees the box.
2. `FEED_CANDY`: belt A runs until the camera sees candies in its pick area.
3. `NOVA_PLACE_CANDY`: for each of the two candies the Nova 2 picks it and places it in the box. The camera gives
   the middle and the long side of the candy and of the box opening; the depth picture gives the box height.
4. `BOX_TO_M1`: the long conveyor runs until the box sensor at the M1 Pro sees the box.
5. `FEED_CARD`, `M1_PLACE_CARD`: belt B brings a card, and the M1 Pro places it in the box.
6. `M1_CLOSE_LID`: the M1 Pro picks the lid next to the box and sets it on the box at the lid height of that box
   colour.
7. `BOX_OUT`, `BOX_DONE`: the long conveyor carries the closed box away from the M1 Pro.

At the end of a run, and on every fault, the console stops all conveyors, switches off both suction cups and
disables both robots. When the camera does not find what a step needs, the run pauses with the camera picture saved
beside the log, and the operator can resume, skip or abort.

Safety: no robot moves outside a run. Before each run the console's safety gate checks the teacher's approval for
each robot, every I/O value the run uses, that both robots answer and are not held by another program, the vision
model and a fresh camera frame, the pick areas, and that the operator has a hand on the emergency stop. Only then
does it give a one-time arm token for the Start button. The SOFTWARE STOP is on every screen; the physical emergency
stops come first.

## Getting Started

**Prerequisites**

- Windows 11, Python 3.11 or newer (64-bit). The tests and the console without hardware run on any such PC.
- For the cell: both robots and the laptop on the network `192.168.1.0/24` (Nova 2 at `.5`, M1 Pro at `.6`), the
  D435 on a USB 3 port, the conveyors and sensors wired as in [docs/hardware.md](docs/hardware.md).
- For the CrossPoint Setup file: Inno Setup 6.

**Install**

```powershell
git clone https://github.com/sazzadmahfuz/vision-guided-packing-cell.git
cd vision-guided-packing-cell\software
python -m pip install -r requirements.txt
```

`requirements.txt` lists numpy, opencv-python, ultralytics (with torch), pyrealsense2 and pyserial, with the
versions tested on the demo laptop.

**Configuration**

All settings are in [software/cell_live/live_config.json](software/cell_live/live_config.json) and on the
console's Settings screen. Each entry holds a value, a unit, its source and a status (`VERIFIED`, `SETTING`,
`ASSUMED` or `CONFIRM`). The values in the file are those measured and entered on our cell. On another cell, every
I/O level, taught height and calibration must be checked there again; the safety gate refuses a run while a value
it needs is missing or marked `ASSUMED` or `CONFIRM`.

**Run**

```powershell
python -m pytest -q                  # all tests, no hardware needed
python -m cell_live                  # backend and console at http://127.0.0.1:8765/
python -m cell_live --once           # every device check once, printed as JSON
python -m cell_live find-realsense   # the RealSense cameras on this PC and their USB link
python installer/build.py            # CrossPoint program and Setup file
```

All commands run from `software/`. More detail: [software/cell_live/README.md](software/cell_live/README.md)
(console, settings, logs), [software/cell_live/calibration/README.md](software/cell_live/calibration/README.md)
(3D calibration) and [software/installer/README.md](software/installer/README.md) (CrossPoint).

## Repository Structure

```
docs/                 architecture diagram, hardware reference, photos and video
software/
  cell_live/          backend, web console, box cycle, safety gate, calibration, settings
  cell_desktop/       CrossPoint desktop window
  installer/          build of the CrossPoint program and Setup file
  cell_sim/           Dobot drivers, settings loader, cycle timing model, offline simulator
  tools/              command-line helpers
  third_party/        Dobot TCP/IP API
  requirements.txt
vision/
  detection/          the team's detection library and its settings, loaded by the console
  box_colour/         box colour reader and taught box data
  models/             best.pt (YOLO11n) and its training results
testing/              run logs of the demonstration day
```

The code in `software/` is MIT licensed (see [LICENSE](LICENSE)); `software/third_party/dobot_api` keeps Dobot's
own MIT licence. The files in `vision/`, the photos and the video belong to their authors.

## Demonstration

![Video stills of one box: the Nova 2 picks a candy, the M1 Pro picks the card, the M1 Pro sets the lid](docs/images/packing_sequence.jpg)

Video of one box cycle: [docs/video/one_box_cycle.mp4](docs/video/one_box_cycle.mp4) (58 s).

On the demonstration day, 16 December 2026, the cell ran 20 one-box runs from CrossPoint. **12 boxes were packed
and closed** (7 green, 4 blue, 1 pink), each in 63 to 70 s from Start to the end of the run. The other eight
runs stopped safely:

- 5 paused before the first candy because the camera found no box in the Nova 2's reach (in one of them the box
  stood at the edge of the picture);
- 1 paused before the first candy because the box, measured up to z = 244 mm, needed a higher travel height than
  the 245 mm set for the Nova 2;
- 1 stopped with a fault when no camera frame came for 2 s;
- 1 paused because the M1 Pro did not lift the lid.

All 20 logs are in [testing/](testing/). The calibrations in use had a mean error of 2.43 mm (M1 Pro) and 2.90 mm
(Nova 2) over 8 crosses each.

![Top view of the cell](docs/images/cell_top.jpg)
