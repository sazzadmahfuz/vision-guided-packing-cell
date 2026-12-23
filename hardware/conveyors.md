# Conveyors

## Long conveyor

<p>
<img src="images/long_conveyor_interface_test.jpg" width="330" alt="Long conveyor with its control box, wired to the Nova 2">
<img src="images/nova2_controller_io.jpg" width="330" alt="Nova 2 controller with its I/O terminals wired">
</p>

The long conveyor carries the open box, with its lid beside it, to the Nova 2, then to the M1 Pro, and then out.
A box sensor stops it at each robot.

The Nova 2 runs it:

| Signal | Function |
|---|---|
| DO3 | run |
| DO4 | direction |
| AO1 | speed |

The robot's outputs are 24 V, and the conveyor's control inputs are PC817 optocouplers. A signal interface
connects the two. It has 10 kΩ resistors on a board in a 3D-printed enclosure, and a 24 V to 5 V converter for
the relay signals.

## Belts A and B

![The two small belts between the robots, each with its stepper motor, driver and Arduino on a DIN rail](images/small_belts.jpg)

Belt A brings candies to the Nova 2, and belt B brings cards to the M1 Pro. Each belt runs until the camera sees
the item in its pick area, then stops.

Each belt is a standalone unit:

| Part | Function |
|---|---|
| 12 V power supply | powers the driver, and the Arduino through a 7805 regulator |
| Arduino UNO | generates the step pulses |
| Stepper driver | drives the motor |
| Stepper motor | turns the belt |
| DIN rail | holds the driver and the Arduino on the belt frame |

The M1 Pro controls each unit through the driver's ENA (run) and DIR (direction) inputs, each through a 10 kΩ
resistor:

| Belt | Run | Direction |
|---|---|---|
| A, candies | M1 Pro DO3 | M1 Pro DO5 |
| B, cards | M1 Pro DO4 | M1 Pro DO6 |

![Wiring of one belt unit](images/belt_unit_wiring.png)

*Wiring of one belt unit. Diagram by Rashmika Dineth.*
