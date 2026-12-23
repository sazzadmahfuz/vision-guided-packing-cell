# Camera and sensors

The cell senses with one depth camera and two box sensors. The camera tells the robots where every item is and how
high it stands. The box sensors tell the long conveyor where to stop.

## Intel RealSense D435

<p>
<img src="images/camera_stand.jpg" width="330" alt="The D435 on its boom stand above the middle of the cell">
<img src="images/d435.jpg" width="250" alt="The Intel RealSense D435">
</p>

*Left: the D435 on its boom stand above the middle of the cell, clamped to the long conveyor frame. A box sensor
is visible on the conveyor rail at the front right. Right: the D435 on its mount.*

**Function:** one picture covers the end of belt A, the end of belt B and the box stops on the long conveyor. From
that picture the console finds every item, reads the box colour, measures heights and checks each pick.

| | |
|---|---|
| Connection | USB 3 to the laptop |
| Stream | colour 1280 × 720 at 30 frames per second, with the depth picture aligned to the colour pixels |
| Mounting | boom stand above the middle of the cell, looking straight down |
| Detector | YOLO11n with four classes: card, candy, box, lid. A detection counts from a confidence of 0.45 |
| Box colour | green, blue, pink or red. The colour selects the taught lid heights for that box |
| Depth | the measured top of the box decides whether the travel height is high enough. Clicked crosses give the 3D points for the calibration |
| Pick areas | one rectangle in pixels for the end of each small belt, set on the console's Settings screen |
| Fault | if no frame arrives for 2 s, the run stops with a fault |

**What the camera does in a cycle:**

- It stops each small belt when the items are in their pick area.
- It gives the middle of each candy, the card, the lid and the box opening, and the direction of the long side of
  each candy and of the box.
- It confirms after every pick that the item has left its place.
- It keeps a picture of each step, with its depth, beside the run log.

**Detector.** The model was trained on 248 labelled pictures and validated on 57, at image size 640. On the
validation set it reached precision 0.94, recall 0.90, mAP50 0.98 and mAP50-95 0.81. The model and its training results are in
[vision/models](../vision/models).

**Limits seen at the cell.** The camera must see the whole box. A box at the edge of the picture, or outside the
Nova 2's reach, pauses the run before anything moves. This happened in 5 of the 20 runs on the demonstration day.

## Box sensors

<img src="images/calibration_nova2.jpg" width="330" align="right" alt="A box sensor on the long conveyor rail, in front of the Nova 2">

**Function:** two sensors on the long conveyor rail, one at each robot. The long conveyor runs until the sensor at
the next robot sees the box.

| Sensor | Input | Level |
|---|---|---|
| At the Nova 2 | Nova 2 DI2 | 1 = box present |
| At the M1 Pro | Nova 2 DI8 | 1 = box present |

Both sensors are wired to the Nova 2, which also runs the long conveyor. The conveyor and its two stop signals
therefore sit on one controller. The console reads the inputs from the Nova 2's feedback port, 30004.

The inputs and their levels were found at the cell on 3 Dec 2026. Each input came on when a box reached its sensor
and went off without a box.

- **Box to a robot:** if the box is already at the sensor, the conveyor stays off. Otherwise the conveyor runs
  until the sensor sees the box, then stops, and the box settles for 0.5 s.
- **Box out:** the conveyor runs until the sensor at the M1 Pro no longer sees the box, then 0.2 s more.
- **Time limit:** if the sensor does not change within 3.0 s, the conveyor stops and the run pauses with a message
  saying what to check.

<br clear="right">
