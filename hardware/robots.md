# Robots

![Both robots: M1 Pro in front, Nova 2 behind, the small belts between them](images/two_robots.jpg)

## Dobot Nova 2

<img src="images/nova2_picking_candy.jpg" width="300" alt="The Nova 2 lifts a candy from the end of belt A">

Picks two candies from the end of belt A and puts them in the open box.

- 6-axis collaborative robot, V4 controller, 192.168.1.5
- Commands and moves as text on TCP port 29999, state feedback on port 30004
- Suction cup on the flange: tool DO1 suction, tool DO2 release
- Its I/O also runs the long conveyor and reads both box sensors

## Dobot M1 Pro

<img src="images/m1pro_placing_card.jpg" width="300" alt="The M1 Pro carries the card to the box">

Picks the card from the end of belt B and puts it in the box. It then lifts the lid, which rides beside the box,
and sets it on the box.

- 4-axis SCARA robot, 192.168.1.6
- Dashboard on TCP port 29999, moves on 30003, feedback on 30004
- Suction cup: DO1 vacuum, DO2 blow-off
- Its I/O also runs belts A and B
- The lid height is taught for each box colour

## Pick and place

Both robots get every position from the camera, through their own [calibration](calibration.md). For each item a
robot:

1. moves above the item,
2. goes down and switches the suction on,
3. lifts the item and moves above the box,
4. goes down and releases the item,
5. lifts and returns to its park place, out of the camera's view.
