"""cellview: one picture of the whole cell, for every view. Standard library only.

A layout says where the robots, conveyors, sensors and zones are, each with a status and a source;
a scene says what the cell does at one instant. A scene comes from the live checks, from a
HARDWARE RUN log played again, or from the V2 cycle model of cell_sim (always labelled as such).
The shapes are in README.md. Nothing here opens a socket or sends anything to a robot.
"""
