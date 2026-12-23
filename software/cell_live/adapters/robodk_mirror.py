"""The whole cell in RoboDK, in 3D: a mirror that shows scenes of cellview (README.md there) in a station built from code.

One scene format, three sources: a HARDWARE RUN log played again and the live cell are labelled ROBODK MIRROR, the V2
cycle model is labelled ROBODK SIMULATION, assumed parameters. The label stands in RoboDK's status bar and as the name
of a frame in the 3D view. Nothing here moves a real robot: joints are only set on RoboDK's models, simulate mode is set
before anything else, RoboDK is never started from here and no station file is opened or saved.

RoboDK's Free licence limits API calls and then closes the API connection. So every call goes through Pace (one gap
between two calls), a push sends only what changed, at most about two pushes go out per second, and when the connection
is cut the mirror stops and says so. It does not connect again: that happens only when the tool is started again.
"""

from __future__ import annotations

import math
import struct
import time
from functools import partial
from pathlib import Path
from typing import Any, Callable

from cell_sim.drivers.robodk_robot import load_robodk_modules, robodk_api_listening

from ..cellview.arm import scara_joints
from ..status import NOT_OBSERVABLE, OK, WARN
from .robodk_station import NO_SCENE_LABEL, NOT_KNOWN, POOL, STATION_NAME, WALL_MM, RobotPart, Station, StationError, build_station, view_pose

CUT_WORDS = "RoboDK closed the API connection: its licence limits API calls (Free licence)"
LIBRARY_DIR = Path(__file__).resolve().parents[3] / "simulation" / "robodk_library"  # git-ignored: RoboDK's own robot files
REAL_KINDS = ("live", "replay")  # scenes of real data; every other kind is a model
MIRROR_START, SIMULATION_START = "ROBODK MIRROR: ", "ROBODK SIMULATION, assumed parameters: "
SIGNAL = {True: [0.15, 0.70, 0.30, 1.0], False: [0.75, 0.75, 0.76, 1.0], None: NOT_KNOWN}  # runs or sees; does not; not known


class MirrorCut(RuntimeError):
    """RoboDK closed the API connection. Nothing more is sent and no new connection is made."""


class Pace:
    """Every RoboDK API call goes through call(): the gap between two calls, the count, and the cut."""

    def __init__(self, call_gap_s: float = 0.12, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.call_gap_s, self._sleep, self._clock = call_gap_s, sleep, clock
        self.calls, self.cut, self.cut_detail = 0, False, ""
        self._first_s: float | None = None
        self._last_s: float | None = None

    def call(self, function: Callable[..., Any], *args: Any) -> Any:
        if self.cut:
            raise MirrorCut(CUT_WORDS)
        if self._last_s is not None and self.call_gap_s - (self._clock() - self._last_s) > 0:
            self._sleep(self.call_gap_s - (self._clock() - self._last_s))
        self._first_s = self._clock() if self._first_s is None else self._first_s
        self.calls += 1
        try:
            return function(*args)
        except Exception as error:
            if isinstance(error, (OSError, struct.error)) or type(error).__name__ == "LicenseError" or "licen" in str(error).lower():
                self.cut = True
                took_s = self._clock() - self._first_s
                self.cut_detail = f"{type(error).__name__}: {error}; at API call {self.calls}, {took_s:.0f} s after the first"
                raise MirrorCut(CUT_WORDS) from error
            raise
        finally:
            self._last_s = self._clock()


def scene_label(source: dict[str, Any]) -> str:
    """What RoboDK shows: only a scene of real data is called a mirror."""
    label = str(source.get("label") or "no label")
    if source.get("kind") in REAL_KINDS:
        return MIRROR_START + label
    return SIMULATION_START + label.removeprefix("SIMULATION, assumed parameters: ")


class RoboDKMirror:
    """One link to a RoboDK that is already open. It shows scenes; it never starts RoboDK and never links twice."""

    def __init__(self, host: str = "127.0.0.1", port: int = 20500, library_dir: Any = None, call_gap_s: float = 0.12,
                 modules: Any = None, api_listening: Callable[[str, int], bool] = robodk_api_listening,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic, push_gap_s: float = 0.5) -> None:
        self.host = "127.0.0.1" if host == "localhost" else host  # given the word localhost, robolink would start RoboDK itself
        self.port, self.library_dir, self.modules = port, library_dir or LIBRARY_DIR, modules
        self.pace = Pace(call_gap_s, sleep, clock)
        self._listening, self._sleep, self._clock, self.push_gap_s = api_listening, sleep, clock, push_gap_s
        self.rdk: Any = None
        self.station: Station | None = None
        self.label, self.pushes = "", 0
        self.joints: dict[str, list[float]] = {}  # the joints last set on each RoboDK robot
        self._sent: dict[str, Any] = {}  # what RoboDK shows now, by key: a push sends only what differs
        self._slots: dict[str, list[str | None]] = {}  # which object of the scene each shape of the pool shows
        self._clamped, self._problems = {}, {}  # by robot and joint; by what it is about: the notes of status()
        self._problem = "not connected to RoboDK yet"
        self._pushed_s: float | None = None

    def _ready(self) -> bool:
        return self.rdk is not None and not self.pace.cut

    def _guard(self, work: Callable[[], Any]) -> bool:
        """Runs work with RoboDK and never raises: a cut ends the mirror, anything else is said in the status."""
        self._problem = ""
        try:
            work()
            return True
        except MirrorCut:
            return False  # status() says it from the pace
        except Exception as error:  # a missing robot file, a call RoboDK did not take, a scene that lacks a part
            self._problem = str(error) if isinstance(error, StationError) else f"{type(error).__name__}: {error}"
        try:
            self._ready() and self.pace.call(self.rdk.Render, True)  # RoboDK draws again, whatever stopped the work
        except Exception:  # the link was cut just now, or RoboDK does not take this call either
            pass
        return False

    def connect(self) -> bool:
        """Links to RoboDK only when its API port answers, and sets simulate mode before anything else."""
        if self.rdk is not None or self.pace.cut:
            return self._ready()
        if not self._listening(self.host, self.port):
            self._problem = f"RoboDK does not answer on {self.host}:{self.port}: open RoboDK first (it is never started from here)"
            return False

        def link() -> None:
            self.modules = self.modules or load_robodk_modules()
            rdk = self.modules.robolink.Robolink(robodk_ip=self.host, port=self.port)
            self.pace.call(rdk.setRunMode, self.modules.robolink.RUNMODE_SIMULATE)
            self.pace.call(rdk.ShowMessage, NO_SCENE_LABEL, False)
            self.rdk = rdk

        return self._guard(link)

    def show_layout(self, layout: dict[str, Any]) -> bool:
        """Builds the station of this layout, or finds it again, and sets the view. False when it could not."""

        def build() -> None:
            self.station = None
            station = build_station(self.rdk, self.modules, layout, self.library_dir, self.pace)
            self.pace.call(self.rdk.setViewPose, view_pose(self.modules.robomath, layout))
            self.station, self._slots, self.joints = station, {}, {}
            self._sent = {f"visible.{key}": False for key in station.hidden}  # as build_station leaves every station
            self._sent.update({f"colour.{key}": None for key in station.items if key.startswith(("band:", "sensor:"))})

        return self._ready() and self._guard(build)

    def push(self, scene: dict[str, Any]) -> dict[str, Any]:
        """Shows one scene; sends only what changed since the last push. Never raises. The answer is status() and
        "sent", the number of API calls this push made."""
        calls_before = self.pace.calls
        if self._ready() and self.station is not None:
            self._guard(partial(self._push, scene))
        return {**self.status(), "sent": self.pace.calls - calls_before}

    def _push(self, scene: dict[str, Any]) -> None:
        changes = self._changes(scene)
        self.pushes += 1
        if not changes:
            return
        if self._pushed_s is not None and self.push_gap_s - (self._clock() - self._pushed_s) > 0:
            self._sleep(self.push_gap_s - (self._clock() - self._pushed_s))  # at most about two pushes per second
        self.pace.call(self.rdk.Render, False)
        for key, value, send in changes:
            send()
            self._sent[key] = value
        self.pace.call(self.rdk.Render, True)  # after a call that failed, _guard sends this
        self._pushed_s = self._clock()

    def _changes(self, scene: dict[str, Any]) -> list[tuple[str, Any, Callable[[], Any]]]:
        """What differs from what RoboDK shows now: (key, value, the call that sends it)."""
        station, robomath, changes = self.station, self.modules.robomath, []

        def change(key: str, value: Any, function: Callable[..., Any], *args: Any) -> None:
            if self._sent.get(key) != value:
                changes.append((key, value, partial(function, *args)))

        self.label = scene_label(scene.get("source") or {})
        change("label.bar", self.label, self.pace.call, self.rdk.ShowMessage, self.label, False)
        change("label.frame", self.label, self.pace.call, station.label.setName, self.label)
        robots = {robot_id: (scene.get("robots") or {}).get(robot_id) or {} for robot_id in station.robots}
        for robot_id, part in station.robots.items():
            tool, joints = robots[robot_id].get("tool_mm"), robots[robot_id].get("joints_deg")
            if part.kind == "scara":  # the M1 Pro: its own J1 and J2 (worked out from the tool point when they are missing)
                joints = joints or (scara_joints(station.arm, tool[0], tool[1]) if tool else None)
                joints = part.scara_joints(joints, tool, robots[robot_id].get("r_deg")) if joints and tool else None
            elif joints is None and tool:  # a six-axis robot whose scene gives only the tool point
                change(f"robot.{robot_id}", ("tool", *(round(value, 1) for value in tool)), self._solve, part, list(tool))
            if joints:  # else nothing is known, and the arm stays where it was
                joints, notes = part.within([float(value) for value in joints])
                self._clamped = {key: note for key, note in self._clamped.items() if not key.startswith(f"{robot_id}.")} | notes
                change(f"robot.{robot_id}", ("joints", *(round(value, 2) for value in joints)), self._set_joints, part, joints)
        for group, word, start in (("conveyors", "running", "band:"), ("sensors", "active", "sensor:")):
            for key, item in station.items.items():
                if key.startswith(start):
                    value = ((scene.get(group) or {}).get(key[len(start):]) or {}).get(word)
                    value = value if value in (True, False) else None
                    change(f"colour.{key}", value, self.pace.call, item.setColor, SIGNAL[value])
        for key, place in self._places(scene, robots).items():
            if key in station.items:
                change(f"visible.{key}", place is not None, self.pace.call, station.items[key].setVisible, place is not None)
                if place is not None:
                    change(f"pose.{key}", tuple(round(value, 1) for value in place), self.pace.call, station.items[key].setPose,
                           robomath.transl(*place[:3]) * robomath.rotz(math.radians(place[3])))
        return changes

    def _places(self, scene: dict[str, Any], robots: dict[str, dict[str, Any]]) -> dict[str, tuple[float, ...] | None]:
        """Where the box, the lid and every shape of the pool stand as (x, y, z of its underside, turn), or None for
        hidden. What a robot holds hangs under its tool; what the box holds lies in it, one on the other."""
        station, box = self.station, scene.get("box") or {}
        top, sizes, turn = station.surface_mm, station.sizes, float(box.get("angle_deg") or 0)
        at = box.get("at_mm") if box.get("state") != "none" else None
        held: dict[str, list[tuple[str, list[float]]]] = {}
        for robot_id, robot in robots.items():
            if robot.get("holding") and robot.get("tool_mm"):
                held.setdefault(robot["holding"], []).append((robot_id, robot["tool_mm"]))
        places: dict[str, tuple[float, ...] | None] = {"box": (at[0], at[1], top, turn) if at else None, "lid": None}
        if "lid" in held:
            tool = held["lid"][0][1]
            places["lid"] = (tool[0], tool[1], tool[2] - sizes["lid"][2], turn)
        elif at and (box.get("lid") == "on" or box.get("state") == "closed"):
            places["lid"] = (at[0], at[1], top + sizes["box"][2] + 2.0 - sizes["lid"][2], turn)
        elif box.get("lid") == "beside" and box.get("lid_at_mm"):
            places["lid"] = (box["lid_at_mm"][0], box["lid_at_mm"][1], top, turn)
        contents, level = list(box.get("contents") or []) if at else [], top + WALL_MM + 0.5
        for kind in (kind for kind in POOL if kind in sizes):
            wanted = {str(one.get("id")): (one["x_mm"], one["y_mm"], top, float(one.get("angle_deg") or 0))
                      for one in scene.get("objects") or [] if one.get("type") == kind}
            wanted.update({f"held by {robot_id}": (tool[0], tool[1], tool[2] - sizes[kind][2], 0.0) for robot_id, tool in held.get(kind, [])})
            for number, what in enumerate(contents):
                if what == kind:  # candies lie beside each other across the box, every part on what was put in before
                    aside = (22.0 if contents[:number].count(kind) % 2 else -22.0) if kind == "candy" else 0.0
                    below = sum(sizes[earlier][2] for earlier in contents[:number] if earlier in sizes)
                    wanted[f"in the box {number}"] = (at[0] - aside * math.sin(math.radians(turn)), at[1] + aside * math.cos(math.radians(turn)),
                                                      level + below, turn)
            slots = self._slots.setdefault(kind, [None] * POOL[kind])
            slots[:] = [key if key in wanted else None for key in slots]  # a shape keeps the object it shows
            for key in [key for key in wanted if key not in slots][:slots.count(None)]:
                slots[slots.index(None)] = key
            self._problems.pop(f"pool.{kind}", None)
            if len(wanted) > len(slots):
                self._problems[f"pool.{kind}"] = f"{len(wanted) - len(slots)} {kind} object(s) not drawn: only {len(slots)} shapes are kept ready"
            places.update({f"{kind}:{number}": wanted.get(key) for number, key in enumerate(slots)})
        return places

    def _set_joints(self, part: RobotPart, joints: list[float]) -> None:
        self.pace.call(part.item.setJoints, joints)
        self.joints[part.id] = joints

    def _solve(self, part: RobotPart, tool_mm: list[float]) -> None:
        """RoboDK's own inverse kinematics for a tool point in the cell frame, the tool pointing down."""
        x_mm, y_mm, z_mm = part.in_base(tool_mm)
        robomath = self.modules.robomath
        joints = self.pace.call(part.item.SolveIK, robomath.transl(x_mm, y_mm, z_mm) * robomath.rotx(math.pi)).list()
        self._problems.pop(f"reach.{part.id}", None)
        if len(joints) < len(part.lower):  # RoboDK answers with a shorter list when no pose reaches the point
            self._problems[f"reach.{part.id}"] = (f"{part.name}: no pose of the RoboDK model reaches the tool point ({x_mm:.0f}, {y_mm:.0f}, "
                                                  f"{z_mm:.0f}) mm of its base frame; the arm stays where it was")
        else:
            self._set_joints(part, joints[:len(part.lower)])

    def snapshot(self, path: Any) -> bool:
        """A picture of RoboDK's 3D view as a file (the command of RoboDK's own snapshot add-in). True when the file is
        there. The window must be shown: a hidden one has a view of 81 x 81 px, a minimized one gives a black picture."""
        if not self._ready():
            return False
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).unlink(missing_ok=True)  # so that an older picture of that name never counts as this one
        return self._guard(partial(self.pace.call, self.rdk.Command, "Snapshot", str(path))) and Path(path).is_file()

    def status(self) -> dict[str, Any]:
        problems = [*self._clamped.values(), *self._problems.values()]
        if self.pace.cut:
            state, words = WARN, f"{CUT_WORDS} ({self.pace.cut_detail}). No new connection is made: start the tool again."
        elif self.rdk is None:
            state, words = NOT_OBSERVABLE, self._problem
        elif self._problem or problems:
            state, words = WARN, self._problem or f"{self.label}: {len(problems)} thing(s) could not be shown as given"
        else:
            state, words = OK, self.label or "connected to RoboDK, no scene yet"
        return {"state": state, "words": words, "label": self.label, "pushes": self.pushes, "calls": self.pace.calls, "cut": self.pace.cut,
                "clamped": list(self._clamped.values()), "problems": list(self._problems.values()),
                "notes": list(self.station.notes) if self.station else []}

    def close(self, keep_station: bool = True) -> None:
        """Ends the link; RoboDK stays open. keep_station=False closes the mirror's own station: only when it is the
        active one, never another station, and never saved."""

        def close_own() -> None:
            if self.pace.call(self.pace.call(self.rdk.ActiveStation).Name) == STATION_NAME:
                self.pace.call(self.rdk.CloseStation)

        if self._ready() and not keep_station:
            self._guard(close_own)
        if self.rdk is not None:
            try:
                self.rdk.Disconnect()  # closes this side of the link only
            except Exception:  # a link that is already broken
                pass
        self.rdk, self.station, self._problem = None, None, "the mirror was closed"
