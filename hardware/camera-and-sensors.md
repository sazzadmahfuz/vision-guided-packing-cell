# Camera and sensors

## Intel RealSense D435

<p>
<img src="images/camera_stand.jpg" width="330" alt="The D435 on its boom stand above the middle of the cell">
<img src="images/d435.jpg" width="250" alt="The Intel RealSense D435">
</p>

The D435 hangs on a boom stand above the middle of the cell and looks straight down. One picture covers the end
of belt A, the end of belt B and the box on the long conveyor.

- USB 3 to the laptop, colour and depth at 1280 × 720
- A YOLO11n model finds cards, candies, boxes and lids
- The box colour (green, blue, pink or red) sets the lid height
- The depth picture gives the height of the box
- After each pick, the camera checks that the item has left its place

## Box sensors

<img src="images/calibration_nova2.jpg" width="330" alt="A box sensor on the long conveyor rail, in front of the Nova 2">

Two sensors sit on the long conveyor rail, one at each robot. The conveyor runs until the sensor at the next robot
sees the box. Both are wired to the Nova 2, which also runs the conveyor.

| Sensor | Input |
|---|---|
| At the Nova 2 | Nova 2 DI2 |
| At the M1 Pro | Nova 2 DI8 |
