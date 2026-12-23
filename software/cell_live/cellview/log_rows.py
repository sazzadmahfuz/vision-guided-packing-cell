"""What the rows of a HARDWARE RUN log say about the cell, one row at a time. Standard library only.

A run log (control/runlog.py) has one row per event: the robot commands with their replies, the
detections that were used, the steps, the pauses and the faults. LogReader takes the rows in order
and keeps what they say: where the arm was sent and when it arrived, the vacuum, what the cup
holds, the object belt, the box and the objects. The replay feeds it a whole log; the live scene
feeds it the rows of the run that is active. Robot commands are only READ here, as text.

The object belt follows the rows "object belt running" and "object belt commanded off", never the
level of its output: the first logs of 17 Nov used the other level.
"""

from __future__ import annotations

import math
import re
from typing import Any

from ..control.robot_client import DASHBOARD_COMMANDS, MOVE_COMMANDS, split_command
from .objects import detections, follow
from .timeline import BOX_NONE, run_value

ARRIVAL = "Sync"  # its reply comes when every queued move has ended
STRAIGHT_MOVES = MOVE_COMMANDS - {ARRIVAL}  # the name of the straight tool move, as robot_client allows it
OUTPUT_COMMANDS = frozenset(name for name in DASHBOARD_COMMANDS if name.startswith("DO"))  # both ways to set an output
PICK = re.compile(r"^pick (\w+) \d+/\d+: (.*?)(?:, turn .*)?$")
LID = re.compile(r"^lid at \((-?[\d.]+), (-?[\d.]+)\)")
PAUSED = re.compile(r"^PAUSED \((.*)\) in ([A-Z_]+)")
RESULT = re.compile(r"^box (\d+): ([^;]+); placed \[(.*?)\]; lid (.*)$")
BOX_IS_THERE = ("FEED_OBJECTS", "LOOK", "PICK_PLACE", "CLOSE_LID")  # the cycle enters these only with a box at the slot
ITEMS = ("card", "candy")


def _io(layout: dict[str, Any], row_id: str) -> dict[str, Any]:
    return next((row for row in layout.get("io", []) if row.get("id") == row_id), {})


class LogReader:
    def __init__(self, layout: dict[str, Any], boxes: int = 0) -> None:
        slot = next((zone for zone in layout.get("zones", []) if zone.get("id") == "box_slot"), {})
        self.slot_mm: list[float] | None = slot.get("at_mm")
        self.slot_size_mm: list[float] = slot.get("size_mm") or [0.0, 0.0]  # along x, along y
        self.vacuum_row, self.belt_do = _io(layout, "m1pro.vacuum"), _io(layout, "object_belt.run").get("channel")
        belt = next((one for one in layout.get("conveyors", []) if one.get("id") == "object_belt"), {})
        self.flow_deg: float = belt.get("flow_deg", -90)  # the direction the object belt carries the objects
        self._numbers: dict[str, int] = {}  # the last id number given per kind of object
        self.boxes = boxes
        self.now_s = 0.0
        self.run = run_value("IDLE", None, 0, boxes)
        self.pose: list[float] | None = None  # x, y, z, r where the arm last arrived; None before the first arrival
        self.queued: list[tuple[float, list[float]]] = []  # (time sent, x y z r) of straight moves not arrived yet
        self.arrival: tuple[float, float, list[float] | None, list[list[float]]] | None = None
        # arrival: set by the row that ended queued moves: (first one sent at, arrived at, pose before, the targets)
        self.target: list[float] | None = None
        self.action, self.holding, self.vacuum = "", None, "unknown"
        self.pending: dict[str, Any] | None = None  # what the next vacuum-on takes: type, color, x_mm, y_mm
        self.belt = {"running": None, "words": "not in the log yet", "state": "UNKNOWN"}
        self.belt_s = 0.0  # the time the belt value holds from (a stop holds from its stop command)
        self._belt_command_s: float | None = None
        self._belt_row_s = 0.0
        self.box = dict(BOX_NONE, contents=[])
        self._box_seen = 0
        self.objects: list[dict[str, Any]] = []

    # One row

    def feed(self, row: dict[str, Any]) -> bool:
        """Take one row. True when it changed or confirmed something the views show."""
        self.arrival = None
        try:
            self.now_s = float(row.get("time_s") or "")
        except ValueError:
            return False
        event = row.get("event") or ""
        if event.startswith("port "):
            return self._command(row.get("command") or "", row.get("reply") or "")
        for prefix, handler in EVENTS:
            if event.startswith(prefix):
                box = row.get("box") or ""
                getattr(self, handler)(event, int(box) if box.isdigit() else self.run["box"], detections(row.get("detections")),
                                       row.get("fault") or "")
                return True
        return bool(RESULT.match(event)) and self._result(event)

    def _command(self, command: str, reply: str) -> bool:
        name, args = split_command(command)
        try:
            numbers = [float(arg) for arg in args]
        except ValueError:
            return False
        if name in STRAIGHT_MOVES and len(numbers) >= 4 and reply.split(",")[0].strip() in ("0", ""):
            self.queued.append((self.now_s, numbers[:4]))
            self.target = numbers[:3]
            return True
        if name == ARRIVAL and self.queued:
            self.arrival = (self.queued[0][0], self.now_s, self.pose, [pose for _, pose in self.queued])
            self.pose, self.queued = self.queued[-1][1], []
            return True
        if name in OUTPUT_COMMANDS and len(numbers) == 2:
            if numbers[0] == self.vacuum_row.get("channel") and self.vacuum_row.get("on_level") is not None:
                self._vacuum(numbers[1] == self.vacuum_row["on_level"])
                return True
            if numbers[0] == self.belt_do:
                self._belt_command_s = self.now_s  # only its time is used: when the belt was told to stop
        return False

    # The vacuum, the cup and the box

    def _over_box(self, x_mm: float, y_mm: float) -> bool:
        at = self.box["at_mm"]
        return (at is not None and abs(x_mm - at[0]) <= self.slot_size_mm[0] / 2
                and abs(y_mm - at[1]) <= self.slot_size_mm[1] / 2)

    def _vacuum(self, on: bool) -> None:
        self.vacuum = "on" if on else "off"
        if on and self.pending is not None and self.holding is None:
            self.holding = self.pending["type"]
            if self.holding == "lid":
                self.box.update(lid="none", lid_at_mm=None)
            else:  # the object the cup takes leaves the list
                taken = self._wanted_object(self.pending)
                self.objects = [one for one in self.objects if one is not taken]
        elif not on and self.holding is not None:
            self._let_go(self.pose[:2] if self.pose else None)
            self.holding, self.pending = None, None

    def _let_go(self, where: list[float] | None) -> None:
        """The cup lets go where the arm last arrived: into the box, onto the box (the lid), or beside it."""
        in_box = where is not None and self._over_box(*where)
        if self.holding == "lid" and in_box:
            self.box.update(lid="on", state="closed", lid_at_mm=None)
        elif self.holding == "lid":
            there = where is not None and self.box["at_mm"] is not None
            self.box.update(lid="beside" if there else "none", lid_at_mm=list(where) if there else None)
        elif in_box:
            self.box["contents"] = [*self.box["contents"], self.holding]
        elif where is not None:
            color = self.pending["color"] if self.pending else None
            self.objects = [*self.objects, {"id": f"{self.holding}_let_go", "type": self.holding, "color": color,
                                            "x_mm": where[0], "y_mm": where[1], "angle_deg": None, "usable": False,
                                            "note": "let go here, outside the box"}]

    def _wanted_object(self, wanted: dict[str, Any]) -> dict[str, Any] | None:
        """The object of the last picture that a pick row means: the one of that type nearest to the pick point."""
        same = [one for one in self.objects if one["type"] == wanted["type"]]
        if not same or wanted["x_mm"] is None:
            return None
        return min(same, key=lambda one: math.hypot(one["x_mm"] - wanted["x_mm"], one["y_mm"] - wanted["y_mm"]))

    def _see(self, found: list[dict[str, Any]]) -> None:
        """A whole picture: the cards and candies outside the box, and the lid lying beside the box."""
        items = [one for one in found if one["type"] in ITEMS and not self._over_box(one["x_mm"], one["y_mm"])]
        self.objects = follow(self.objects, items, self.flow_deg, self._numbers)
        lids = [one for one in found if one["type"] == "lid" and not self._over_box(one["x_mm"], one["y_mm"])]
        if lids and self.box["at_mm"] is not None and self.box["lid"] != "on" and self.holding != "lid":
            self.box.update(lid="beside", lid_at_mm=[lids[0]["x_mm"], lids[0]["y_mm"]])

    def _box_at_slot(self, found: list[dict[str, Any]], number: int) -> None:
        boxes = [one for one in found if one["type"] == "box"]
        new = number != self._box_seen or self.box["at_mm"] is None
        at = self.slot_mm or ([boxes[0]["x_mm"], boxes[0]["y_mm"]] if boxes else None)
        if at is None:
            return
        self._box_seen = number
        angle = boxes[0]["angle_deg"] if boxes and boxes[0]["angle_deg"] is not None else self.box["angle_deg"]
        if new:
            self.box = dict(BOX_NONE, at_mm=list(at), angle_deg=angle, state="open", contents=[])
        else:
            self.box.update(at_mm=list(at), angle_deg=angle)

    def _stop_belt(self, words: str, say_again: bool = False) -> None:
        """The belt is off. A stop holds from the time of its stop command, which the log has a row for."""
        if self.belt["running"] is False and not say_again:
            return
        told = self._belt_command_s
        self.belt_s = told if self.belt["running"] and told is not None and told > self._belt_row_s else self.now_s
        self.belt = {"running": False, "words": words, "state": "OK"}

    # The rows

    def _enter(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        step = event[6:].strip()
        self.run, self.action = run_value(step, step, number, self.boxes), ""
        if step == "WAIT_BOX" and number != self._box_seen and self.box["at_mm"] is None:
            self.box = dict(BOX_NONE, contents=[])  # the next box: nothing is known about it yet
        if step in BOX_IS_THERE and self.box["at_mm"] is None:
            self._box_at_slot([], number)

    def _paused(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        match = PAUSED.match(event)
        reason, step = (match.group(1), match.group(2)) if match else (event, self.run["step"])
        self.run, self.queued = run_value("PAUSED", step, number, self.boxes, pause_reason=reason), []
        self._stop_belt("stopped: the run paused")

    def _fault(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        text = fault or event[6:].split("; outputs")[0].strip()
        self.run, self.queued = run_value("FAULT", self.run["step"], number, self.boxes, fault=text), []
        self._stop_belt("stopped: fault")

    def _operator(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        self.run = {**self.run, "words": event[0].upper() + event[1:]}

    def _belt_runs(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        self.belt = {"running": True, "words": event[len("object belt "):].split(" (picture")[0], "state": "OK"}
        self.belt_s = self._belt_row_s = self.now_s
        self._see(found)

    def _belt_off(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        why = re.sub(r" \((?:card|candy) [^()]*\)$", "", event.split(": ", 1)[-1])
        self._stop_belt(f"stopped: {why}", say_again=True)  # also when no "running" row came before it

    def _belt_not_started(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        self._stop_belt("not started: the objects are already in place")

    def _outputs_at_start(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        if "object belt stopped" in event:
            self._stop_belt("stopped at the start of the run")

    def _box_here(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        self._box_at_slot(found, number)

    def _pictures(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        self._see(found)

    def _pick(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        match = PICK.match(event)
        kind, named = (match.group(1), match.group(2)) if match else ("object", "")
        color = named[:-len(kind)].strip() if named.endswith(kind) else None
        at = found[0] if found else {"x_mm": None, "y_mm": None}
        self.pending = {"type": kind, "color": color or None, "x_mm": at["x_mm"], "y_mm": at["y_mm"]}
        self.action = event.split(", turn")[0]
        meant = self._wanted_object(self.pending)
        if meant is not None:  # the row names its colour ("red candy")
            self.objects = [dict(one, color=color or None) if one is meant else one for one in self.objects]

    def _lid(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        match = LID.match(event)
        at = [float(match.group(1)), float(match.group(2))] if match else None
        self.pending = {"type": "lid", "color": None, "x_mm": at and at[0], "y_mm": at and at[1]}
        self.action = "put the lid on: " + event.split(", turn")[0]
        if at and self.box["at_mm"] is not None and self.box["lid"] != "on":
            self.box.update(lid="beside", lid_at_mm=at)

    def _needs_more(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        self.action = ""

    def _take_away(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        self.run = {**self.run, "words": "Take the closed box away"}

    def _box_left(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        self.box = dict(BOX_NONE, contents=self.box["contents"])  # gone from the cell; what it held stays known

    def _result(self, event: str) -> bool:
        match = RESULT.match(event)
        placed = [name.split()[-1] for name in re.findall(r"'([^']*)'", match.group(3)) if name.split()]
        self.box["contents"] = placed
        if match.group(4).startswith("on") and self.box["at_mm"] is not None:
            self.box.update(lid="on", state="closed", lid_at_mm=None)
        self.run = {**self.run, "words": f"Box {match.group(1)}: {match.group(2)}"}
        return True

    def _finished(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        self.run = run_value("IDLE", None, number, self.boxes, fault=self.run["fault"], words="Run finished")
        self.queued, self.action = [], ""
        self._stop_belt("stopped: the run finished")

    def _refused(self, event: str, number: int, found: list[dict[str, Any]], fault: str) -> None:
        self.run = run_value("IDLE", None, number, self.boxes, fault=fault, words="Start refused")


EVENTS = (  # how a row's event text begins -> the method that takes it
    ("enter ", "_enter"), ("PAUSED (", "_paused"), ("FAULT", "_fault"), ("operator: ", "_operator"),
    ("object belt running", "_belt_runs"), ("object belt commanded off", "_belt_off"),
    ("objects already in place", "_belt_not_started"), ("outputs at the start", "_outputs_at_start"),
    ("box is here", "_box_here"), ("pictures taken", "_pictures"), ("pick ", "_pick"), ("lid at (", "_lid"),
    ("the box still needs objects", "_needs_more"), ("take the closed box away", "_take_away"),
    ("the closed box has left", "_box_left"), ("run finished", "_finished"), ("start refused", "_refused"),
)
