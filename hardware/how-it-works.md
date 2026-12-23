# How it works

![One box: the Nova 2 picks a candy, the M1 Pro picks the card, the M1 Pro sets the lid](../docs/images/packing_sequence.jpg)

The operator starts a run in CrossPoint. The console first checks the robots, the I/O and the camera, then enables
both robots. One box then goes through these steps:

| Step | What happens | Signals |
|---|---|---|
| 1 | The long conveyor brings the box to the Nova 2 | Nova 2 DO3, DO4, AO1 until DI2 = 1 |
| 2 | Belt A brings two candies into the pick area | M1 Pro DO3, DO5 until the camera sees them |
| 3 | The Nova 2 puts both candies in the box | Nova 2 tool DO1, DO2 |
| 4 | The long conveyor brings the box to the M1 Pro | Nova 2 DO3, DO4, AO1 until DI8 = 1 |
| 5 | Belt B brings a card into the pick area | M1 Pro DO4, DO6 until the camera sees it |
| 6 | The M1 Pro puts the card in the box | M1 Pro DO1, DO2 |
| 7 | The M1 Pro lifts the lid onto the box | M1 Pro DO1, DO2 |
| 8 | The long conveyor carries the closed box out | Nova 2 DO3, DO4 until DI8 = 0 |

One box takes about a minute.

At the end of a run all conveyors stop, both suction cups switch off and both robots are disabled. If something is
missing or out of reach, the run pauses and the operator can resume or stop it. The SOFTWARE STOP in the console
and the emergency stop next to each robot stop the cell.
