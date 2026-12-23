# Robots

Two robots share the cell, one at each stop of the long conveyor. The Nova 2 fills the box with candies at the
first stop. The M1 Pro adds the card and closes the box at the second stop. Both work only from camera positions,
which come through each robot's own calibration ([calibration.md](calibration.md)).

![Both robots on the cell: M1 Pro in front, Nova 2 behind, the small belts between them](images/two_robots.jpg)

## Dobot Nova 2

<img src="images/nova2_picking_candy.jpg" width="300" align="right" alt="The Nova 2 lifts a candy from the end of belt A">

**Function:** picks the two candies from the end of belt A and puts them in the open box at the first stop.

| | |
|---|---|
| Type | 6-axis collaborative robot, controller V4 |
| Address | 192.168.1.5. All commands, moves included, are text on TCP port 29999. State feedback on 30004 |
| Tool | suction cup on the flange: tool DO1 suction, tool DO2 release (0.2 s pulse) |
| Other I/O | runs the long conveyor (DO3, DO4, AO1) and reads both box sensors (DI2, DI8) |
| Speed in a run | 60 % (`SpeedFactor(60)`), never above the cap in the settings |
| Travel height | 245 mm. Every carried item moves at this height between places |
| Park place | taught by joint angles, outside the camera's view of belt A and the box |
| Before every move | the whole path is checked against the Nova 2's workspace box. If it does not fit, the step pauses before anything moves |

*Photo: frame from the demonstration video, 14 Dec 2026.*

<br clear="right">

## Dobot M1 Pro

<img src="images/m1pro_placing_card.jpg" width="300" align="right" alt="The M1 Pro carries the card to the box">

**Function:** picks the card from the end of belt B and puts it in the box at the second stop. It then lifts the
lid, which rides beside the box, and sets it on the box.

| | |
|---|---|
| Type | 4-axis SCARA robot |
| Address | 192.168.1.6. Dashboard on TCP 29999, moves on 30003, feedback on 30004 |
| Tool | suction cup: DO1 vacuum, DO2 blow-off. Release is vacuum off, then 0.2 s of blow-off |
| Other I/O | runs belts A and B (DO3 to DO6) |
| Speed in a run | 60 % (`SpeedFactor(60)`) |
| Travel height | 195 mm |
| Arm posture | right-handed (`SetArmOrientation(1)`). The calibration crosses can only be reached this way, and a straight move keeps the posture |
| Lid heights | taught for each box colour (green, blue, pink, red). The camera reads the box colour and the matching heights are used |
| Before every move | the whole path is checked against the M1 Pro's reach ring and its J1 range. If it does not fit, the step pauses before anything moves |

*Photo: frame from the demonstration video, 14 Dec 2026.*

<br clear="right">

## One pick and place

Both robots use the same sequence for every item:

1. Move above the item at travel height.
2. Go down to the item's taught pick height and switch the suction on.
3. Lift to travel height and move above the box.
4. Go down to the place height and release the item.
5. Lift, then return to the park place, so that the arm is out of the camera's view.

After each pick the camera has to show that the item has left its place. Otherwise the item is not counted and
the run pauses. Pause and Abort act only before a pick starts or after the item is let go, never while an item is
being carried.

## Start and end of a run

At the start of a run each robot receives `ClearError()`, `EnableRobot()` and `SpeedFactor(60)`. Then every output
the run uses is set to off: all conveyors stopped and both suction cups off.

At the end of every run, a fault included, the console stops all conveyors, switches off both suction cups and
disables both robots.
