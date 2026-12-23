# Conveyors

Three conveyors move material through the cell. The long conveyor carries the box past both robots. Two small
belts bring the items to be packed. None of them has its own controller in the cell's network: each is switched by
a robot's outputs.

## Long conveyor

**Function:** carries the open box, with its lid beside it, to the Nova 2 and then to the M1 Pro, stopping at each
box sensor. At the end it carries the closed box out.

| | |
|---|---|
| Controlled by | Dobot Nova 2: DO3 run (1 = runs), DO4 direction (1 = forward), AO1 speed (1 V in a run, at most 5 V) |
| Signal interface | an intermediate board with 10 kΩ resistors in a 3D-printed enclosure, and a 24 V → 5 V buck converter for the relay control signals. The conveyor's control inputs are PC817 optocouplers |
| Stops | box sensor at the Nova 2 (DI2), box sensor at the M1 Pro (DI8) |
| Time limit | a box must reach the next sensor within 3.0 s, or the run pauses |

The robot's I/O works at 24 V, while the conveyor's PC817 inputs take low-voltage control signals. The interface
adapts the levels. It was tested with the Nova 2 for start/stop, direction and speed on 26 and 27 Nov 2026. This
description comes from the team's lab notes; no wiring diagram of the board exists.

<p>
<img src="images/long_conveyor_interface_test.jpg" width="330" alt="Long conveyor with its control box, wired to the Nova 2 for the interface test">
<img src="images/nova2_controller_io.jpg" width="330" alt="Nova 2 controller with its I/O terminals wired and the 24 V to 5 V buck converter">
</p>

*Left: the long conveyor and its control box, wired to the Nova 2 for the interface test. Right: the Nova 2
controller's I/O terminals and the buck converter (both 26 to 27 Nov 2026).*

**Measured speed (3 Dec 2026).** A box travelled from the sensor at the Nova 2 to the sensor at the M1 Pro, about
620 mm, in 0.96 to 1.07 s for every AO1 voltage from 0 V to 1.5 V. The camera measured 520 to 570 mm/s on the same
rides. In that range the voltage made no measurable difference to the speed. A run sets 1 V. On the demonstration day the step that brings the box from the Nova 2 to the M1 Pro took 1.8 to 2.0 s,
including starting, stopping and a 0.5 s settling time.

## Belts A and B

**Function:** belt A brings candies to the Nova 2's pick area. Belt B brings cards to the M1 Pro's pick area. Each
belt runs until the camera sees what the step needs in its pick area, then stops.

![The two small belts between the robots, each with its stepper motor, driver and Arduino on a DIN rail](images/small_belts.jpg)

*The two small belts between the robots (3 Dec 2026). Each has its stepper motor at the belt end, and its driver
and Arduino on a DIN rail beside the belt.*

Each belt is a standalone unit that can be moved and connected on its own:

| Part | Role |
|---|---|
| 12 V power supply | powers the stepper driver and, through a 7805 regulator, the Arduino at 5 V |
| Arduino UNO | generates the step pulses (pin D13 to the driver's PUL input) |
| Stepper driver | drives the stepper motor coils (A±, B±) from the pulses |
| Stepper motor | turns the belt |
| DIN rail | carries the driver and the Arduino on the belt frame |

The robot controls each unit through two inputs of the driver, each with a 10 kΩ resistor. ENA starts and stops
the belt, and DIR sets its direction:

| Belt | Enable (run) | Direction |
|---|---|---|
| A, candies | M1 Pro DO3, 0 = runs | M1 Pro DO5, 0 = forward |
| B, cards | M1 Pro DO4, 0 = runs | M1 Pro DO6, 0 = forward |

A belt runs while its robot output is 0. When the unit is powered and the output is off, the belt moves, so the
console sets both enable outputs to 1 at the start of every run and again at its end.

![Wiring of one belt unit](images/belt_unit_wiring.png)

*Wiring of one belt unit: 12 V supply, 7805 regulator, Arduino UNO, stepper driver and motor, with DIR and ENA
driven by 24 V robot outputs through 10 kΩ resistors. Diagram by Rashmika Dineth.*

**Measured speed (3 Dec 2026):** 64 and 67 mm/s for the two belts, from the camera.

**How a belt is stopped.** The console runs a belt until, in 3 pictures in a row, the camera sees 2 whole candies
in the candy pick area (or one already at the end of the belt), or 1 whole card at the far end of the card pick
area. If nothing arrives within 15 s, the
belt stops and starts once more. After the second try the run pauses and the console says what to check. The belt
stops as soon as the items are seen. It starts again only after 3 pictures in a row without them, so that a single
missed picture cannot carry an item off the end. On the demonstration day the candy feed took 0.8 to 4.0 s and the
card feed 2.1 to 4.5 s.
