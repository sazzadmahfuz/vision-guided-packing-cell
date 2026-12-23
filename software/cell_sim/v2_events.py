"""The time-stamped record of one V2 box (V2Run), the helper that writes it while the model's clock runs (Timeline),
and what is read from it afterwards (timing_summary, report_lines).
SIMULATION, assumed parameters: a model of the team's DRAFT plan; nothing here is sent to a robot, conveyor or camera.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .two_robots import Segment

LABEL = "SIMULATION, assumed parameters"
CONVEYORS = {"long": "long conveyor", "candy": "candy belt", "card": "card belt"}  # conveyor.<name> -> lane
ROBOTS = {"nova2": "Nova 2", "m1pro": "M1 Pro"}  # robot name in moves and gripper.<name> -> lane
LANES = (*CONVEYORS.values(), *ROBOTS.values(), "camera", "box")
SEGMENT_KINDS = ("run", "work", "move", "wait", "look", "paused", "fault")
STATIONS = ("park", "candy_pick", "box_at_nova", "card_pick", "box_at_m1", "lid_pick")
STOP_SIGNALS = ("sensor.s1_nova", "sensor.s2_m1", "vision.box_at_nova", "vision.box_at_m1")
SIGNALS = ("conveyor.long", "conveyor.candy", "conveyor.card", "sensor.s1_nova", "sensor.s2_m1", "vision.candy_ready",
           "vision.card_ready", "vision.box_at_nova", "vision.box_at_m1", "gripper.nova2", "gripper.m1pro")
BOX_PLACES = {"infeed": "at the infeed", "to_nova": "on the way to the Nova 2", "at_nova": "at the Nova 2",
              "to_m1": "on the way to the M1 Pro", "at_m1": "at the M1 Pro", "out": "on the way out", "gone": "gone"}
BOX_PLACES_MOVING = ("to_nova", "to_m1", "out")
OBJECT_PLACES = ("candy_belt", "candy_pick", "nova2", "card_belt", "card_pick", "m1pro", "box")
STOPPED_STATES = ("PAUSED", "FAULT")


@dataclass
class V2Run:
    """One box. Every time is in s from the start of the run; every list is in time order (segments: by lane, then time)."""

    transitions: list[tuple[float, str, str]] = field(default_factory=list)  # (time_s, from_state, to_state), names
    signals: list[tuple[float, str, bool]] = field(default_factory=list)  # (time_s, name in SIGNALS, value)
    moves: list[tuple[str, float, float, str, str, str | None]] = field(default_factory=list)
    # moves: (robot, start_s, end_s, from_station, to_station, carrying); carrying None, "candy", "card" or "lid"
    box: list[tuple[float, str, tuple[str, ...], str]] = field(default_factory=list)  # (time_s, place, contents, lid)
    objects: list[tuple[float, str, str]] = field(default_factory=list)  # (time_s, object_id, place)
    pauses: list[tuple[float, str, str]] = field(default_factory=list)  # (time_s, state, reason): PAUSED and FAULT
    operator_actions: list[tuple[float, str]] = field(default_factory=list)  # (time_s, action); "pause" = the request
    segments: list[Segment] = field(default_factory=list)  # lanes in LANES, kinds in SEGMENT_KINDS
    result: str = ""
    total_s: float = 0.0
    label: str = LABEL


def box_state(contents: tuple[str, ...], lid: str) -> str:
    """The box as the camera names it: empty, has candies, has candies + card, closed."""
    if lid == "on":
        return "closed"
    if "card" in contents:
        return "has candies + card"
    return "has candies" if contents else "empty"


class Timeline:
    """Writes a V2Run. now_s is the model's clock; every recorded time is rounded to 0.001 s."""

    def __init__(self) -> None:
        self.run = V2Run()
        self.now_s = 0.0
        self.state = "IDLE"
        self.values: dict[str, bool] = {}
        self.station = dict.fromkeys(ROBOTS, "park")
        self.running_since: dict[str, tuple[float, str]] = {}  # conveyor -> (start_s, text)
        for name in SIGNALS:
            self.signal(name, False)
        self.run.box.append((0.0, "infeed", (), "beside"))

    def at(self) -> float:
        return round(self.now_s, 3)

    def advance(self, duration_s: float) -> None:
        self.now_s += duration_s

    def signal(self, name: str, value: bool) -> None:
        """Recorded only when the value changes."""
        if self.values.get(name) is not value:
            self.values[name] = value
            self.run.signals.append((self.at(), name, value))

    def transition(self, to_state: str) -> None:
        self.run.transitions.append((self.at(), self.state, to_state))
        self.state = to_state

    def segment(self, lane: str, start_s: float, text: str, kind: str) -> None:
        """From start_s to now; nothing is recorded for a span of 0 s."""
        if self.at() > start_s:
            self.run.segments.append(Segment(lane, start_s, self.at(), text, kind))

    def conveyor(self, name: str, running: bool, text: str = "") -> None:
        if running and name not in self.running_since:
            self.running_since[name] = (self.at(), text)
        elif not running and name in self.running_since:
            self.segment(CONVEYORS[name], *self.running_since.pop(name), "run")
        self.signal(f"conveyor.{name}", running)

    def conveyors_off(self) -> None:
        for name in CONVEYORS:
            self.conveyor(name, False)

    def clear_stops(self) -> None:
        """The box is at neither stop: both sensors off, the camera sees no box at a robot."""
        for name in STOP_SIGNALS:
            self.signal(name, False)

    def look(self, text: str, duration_s: float) -> None:
        start_s = self.at()
        self.advance(duration_s)
        self.segment("camera", start_s, text, "look")

    def move(self, robot: str, to_station: str, duration_s: float, carrying: str | None, text: str) -> None:
        start_s = self.at()
        self.advance(duration_s)
        self.run.moves.append((robot, start_s, self.at(), self.station[robot], to_station, carrying))
        self.segment(ROBOTS[robot], start_s, text, "work" if carrying else "move")
        self.station[robot] = to_station

    def box(self, place: str | None = None, add: str | None = None, lid: str | None = None) -> None:
        """A new box record when its place, its contents or its lid changes."""
        _, old_place, contents, old_lid = self.run.box[-1]
        new = (place or old_place, contents + ((add,) if add else ()), lid or old_lid)
        if new != self.run.box[-1][1:]:
            self.run.box.append((self.at(), *new))

    def put(self, object_id: str, place: str) -> None:
        self.run.objects.append((self.at(), object_id, place))

    def finish(self, result: str) -> V2Run:
        """Closes the run: the box lane, 'parked' for every gap in a robot lane, segments sorted by lane and time."""
        run = self.run
        run.result, run.total_s = result, self.at()
        ends_s = [entry[0] for entry in run.box[1:]] + [run.total_s]
        for (start_s, place, contents, lid), end_s in zip(run.box, ends_s):
            if end_s > start_s:
                text = f"{BOX_PLACES[place]}: {', '.join(contents) or 'empty'}{' + lid' if lid == 'on' else ''}"
                run.segments.append(Segment("box", start_s, end_s, text, "move" if place in BOX_PLACES_MOVING else "wait"))
        for lane in ROBOTS.values():
            free_from_s = 0.0
            busy = sorted((s.start_s, s.end_s) for s in run.segments if s.lane == lane)
            for start_s, end_s in [*busy, (run.total_s, run.total_s)]:
                if start_s > free_from_s:
                    run.segments.append(Segment(lane, free_from_s, start_s, "parked", "wait"))
                free_from_s = end_s
        run.segments.sort(key=lambda s: (LANES.index(s.lane), s.start_s))
        return run


def timing_summary(run: V2Run) -> dict:
    """Seconds per state (in the order first entered), of robot moves per robot and of running per conveyor."""
    state_s: dict[str, float] = {}
    ends_s = [time_s for time_s, _, _ in run.transitions[1:]] + [run.total_s]
    for (start_s, _, state), end_s in zip(run.transitions, ends_s):
        state_s[state] = round(state_s.get(state, 0.0) + end_s - start_s, 3)
    robot_work_s = {robot: round(sum(end_s - start_s for name, start_s, end_s, *_ in run.moves if name == robot), 3)
                    for robot in ROBOTS}
    conveyor_s = {name: round(sum(s.end_s - s.start_s for s in run.segments if s.lane == lane and s.kind == "run"), 3)
                  for name, lane in CONVEYORS.items()}
    return {"label": run.label, "result": run.result, "total_s": run.total_s, "state_s": state_s,
            "robot_work_s": robot_work_s, "conveyor_s": conveyor_s}


def report_lines(run: V2Run) -> list[str]:
    """What the command line prints after its first line: one line per transition or operator action, then the summary."""
    reasons = iter(reason for _, _, reason in run.pauses)
    events = [(time_s, 1, f"{old} -> {new}" + (f": {next(reasons)}" if new in STOPPED_STATES else ""))
              for time_s, old, new in run.transitions]
    events += [(time_s, 0, f"operator: {action}") for time_s, action in run.operator_actions]
    lines = [f"{time_s:6.1f} s  {text}" for time_s, _, text in sorted(events, key=lambda event: event[:2])]
    summary = timing_summary(run)
    _, place, contents, lid = run.box[-1]
    lines.append("[SIMULATION] seconds per state: "
                 + ", ".join(f"{state} {seconds:.2f}" for state, seconds in summary["state_s"].items() if seconds))
    lines.append("[SIMULATION] robot moves: " + ", ".join(f"{ROBOTS[r]} {v:.2f} s" for r, v in summary["robot_work_s"].items())
                 + "; conveyors running: " + ", ".join(f"{CONVEYORS[c]} {v:.2f} s" for c, v in summary["conveyor_s"].items()))
    lines.append(f"[SIMULATION] result: {run.result}, after {run.total_s:.2f} s; box {BOX_PLACES[place]}, {box_state(contents, lid)} "
                 f"({', '.join(contents) or 'nothing in it'}); assumed parameters")
    return lines
