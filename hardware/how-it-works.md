# How it works

One run packs one box. The box rides on the long conveyor with its lid beside it. It stops first at the Nova 2,
which puts in two candies, and then at the M1 Pro, which adds the card and closes the box with the lid.

![One box: the Nova 2 picks a candy, the M1 Pro picks the card, the M1 Pro sets the lid](../docs/images/packing_sequence.jpg)

## Before the run

1. **Safety gate.** The console's Run screen checks, item by item:
   - the teacher's approval for each robot;
   - every I/O channel and level the run uses;
   - that both robots answer and are not held by another program;
   - the vision model, and a fresh camera frame;
   - the pick areas, the taught heights and limits of each arm, and the times of the cycle;
   - the operator's confirmation of a hand on the emergency stop.
2. **Arm and Start.** When every item passes, Arm gives a one-time token and Start uses it up.
3. **Robots and outputs.** Each robot receives `ClearError()`, `EnableRobot()` and `SpeedFactor(60)`. Then every
   output the run uses is switched off: all three conveyors stopped and both suction cups off.

## One box, step by step

The step names are the states written in every run log. The times are from the 12 boxes packed on the
demonstration day, 16 Dec 2026.

| # | Step | Done by | Signals | Ends when | Mean time (range) |
|---|---|---|---|---|---|
| 1 | `BOX_TO_NOVA` | long conveyor | Nova 2 DO3 = 1, DO4 = 1, AO1 = 1 V | the box sensor at the Nova 2 (DI2) sees the box | 0.9 s (0.8–1.1) |
| 2 | `FEED_CANDY` | belt A, camera | M1 Pro DO3 = 0, DO5 = 0 | the camera sees 2 candies in the pick area in 3 pictures in a row | 2.8 s (0.8–4.0) |
| 3 | `NOVA_PLACE_CANDY` | Nova 2, camera | tool DO1 suction, tool DO2 release | both candies are in the box and the camera has confirmed each pick | 21.2 s (17.8–28.5) |
| 4 | `BOX_TO_M1` | long conveyor | Nova 2 DO3 = 1, DO4 = 1, AO1 = 1 V | the box sensor at the M1 Pro (DI8) sees the box | 1.9 s (1.8–2.0) |
| 5 | `FEED_CARD` | belt B, camera | M1 Pro DO4 = 0, DO6 = 0 | the camera sees a card at the end of its pick area in 3 pictures in a row | 2.9 s (2.1–4.5) |
| 6 | `M1_PLACE_CARD` | M1 Pro, camera | DO1 vacuum, DO2 blow-off | the card is in the box | 16.6 s (16.3–17.8) |
| 7 | `M1_CLOSE_LID` | M1 Pro, camera | DO1 vacuum, DO2 blow-off | the lid is on the box, at the lid height for the box colour | 12.4 s (11.9–14.0) |
| 8 | `BOX_OUT` | long conveyor | Nova 2 DO3 = 1, DO4 = 1 | DI8 no longer sees the box, plus 0.2 s | 0.4 s (0.2–0.5) |
| | **Box cycle** | | | | **59.1 s (56.7–63.4)** |

With the robot start-up and shut-down added, each run took 63.4 to 70.1 s from Start to the end of the run.

The three robot steps take 50 of the 59 s. Conveyor travel and feeding take the rest, about 9 s.

### What happens inside the robot steps

- **Candies (Nova 2).** The camera gives each candy's middle and the direction of its long side, and the middle of
  the box opening. The depth picture measures how high the box stands. If the box stands too high for the 245 mm
  travel height to clear it, the step pauses before the arm moves. For each candy the Nova 2 goes above it, down, suction
  on, up, above the box, down, release, up. It then returns to its park place, out of the camera's view.
- **Card (M1 Pro).** The same sequence, from the end of belt B into the box, with vacuum on DO1 and a 0.2 s
  blow-off on DO2 to let go.
- **Lid (M1 Pro).** The lid rides beside the box on the long conveyor. The camera finds the lid and reads the box
  colour: green, blue, pink or red. The M1 Pro lifts the lid by its top face and sets it on the box, at the height
  taught for that colour.
- **Every pick is checked.** After each carry the camera must show that the item has left its place. Otherwise
  the item is not counted and the run pauses.

## When something goes wrong

| Event | What the cell does |
|---|---|
| A box sensor does not see the box within 3.0 s | the conveyor stops and the run pauses with a message saying what to check |
| A belt brings nothing within 15 s, twice | the belt stops and the run pauses |
| An item or the box is not found, or is outside a robot's reach | the run pauses before the arm moves, and the camera picture is saved beside the log |
| An item is still in its place after a pick | the run pauses. Resume repeats the step |
| No camera frame for 2 s, a robot connection lost, or a robot alarm | fault: the run stops |
| SOFTWARE STOP | both arms stop, then all conveyors |
| Emergency stop | the robot's own hardware stop |

From a pause the operator can resume, skip the step, or abort. Pause and Abort act only before a pick starts or
after the item is let go, never while an item is being carried.

**At the end of every run, a fault included,** the console stops all conveyors, switches off both suction cups and
disables both robots.

## Results on the demonstration day

20 runs, each requesting one box, on 16 Dec 2026:

| Result | Runs | Cause |
|---|---|---|
| Packed and closed | 12 | 7 green, 4 blue, 1 pink box |
| Paused before the first candy: box not seen | 4 | the camera found no box with a place inside the Nova 2's reach |
| Paused before the first candy: box at the picture edge | 1 | the box stood at the edge of the camera's picture |
| Paused before the first candy: travel height | 1 | the box measured up to z = 244 mm and needed a travel height of 261 mm, above the 245 mm set |
| Fault: camera lost | 1 | no frame for 2 s while the M1 Pro was placing the card |
| Paused: lid not lifted | 1 | the M1 Pro did not lift the lid, also on a retry; the operator aborted |

Every one of the 20 logs ends with all conveyors stopped, both suction cups off and both robots disabled. The logs
are in [testing/demo_runs](../testing/demo_runs).
