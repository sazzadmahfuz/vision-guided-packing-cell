"""A stand-in for the robodk package (robolink, robomath) and for one RoboDK with its stations. No RoboDK, no socket.

Every API call is recorded as (call, name of the item or None, arguments), and the link can be cut after a number of
calls, as RoboDK's Free licence does. The two robot models answer as the real files did on 2 Dec 2026: "Dobot M1" has
the joints [lift mm, shoulder, elbow, wrist], 200 + 200 mm links, its tool at z = -53 + lift with rx = 180 and the tool
turn shoulder + elbow - wrist; "Dobot Nova 2" has six joints. The inverse kinematics of the Nova 2 is made up (a
fixed rule from the point), only so that a test can see which point was asked for.
"""

from __future__ import annotations

import math
import struct
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from cell_live.adapters.robodk_mirror import RoboDKMirror

ITEM_TYPE_STATION, ITEM_TYPE_ROBOT, ITEM_TYPE_FRAME, ITEM_TYPE_OBJECT = 1, 2, 3, 5
RUNMODE_SIMULATE = 1
ROBOT_MODELS = {
    "Dobot-M1.robot": ("Dobot M1", [0.0, 0.0, 0.0, 0.0], [0.0, -90.0, -135.0, -180.0], [250.0, 90.0, 135.0, 180.0]),
    "Dobot-Nova-2.robot": ("Dobot Nova 2", [0.0, 0.0, -90.0, 0.0, 90.0, 0.0], [-360.0, -180.0, -156.0, -360.0, -360.0, -360.0],
                           [360.0, 180.0, 156.0, 360.0, 360.0, 360.0]),
}
CUT = (10054, "An existing connection was forcibly closed by the remote host")


class LicenseError(Exception):
    pass


class Pose:
    """A 4 x 4 pose as robomath.Mat holds it: * joins two poses, Pos() is the place."""

    def __init__(self, rows: list[list[float]]) -> None:
        self.rows = rows

    def __mul__(self, other: Pose) -> Pose:
        return Pose([[sum(self.rows[i][k] * other.rows[k][j] for k in range(4)) for j in range(4)] for i in range(4)])

    def Pos(self) -> list[float]:
        return [self.rows[0][3], self.rows[1][3], self.rows[2][3]]

    def at(self, point: list[float]) -> list[float]:
        """A point given in this pose's frame, in the frame the pose is given in."""
        return [sum(self.rows[i][k] * value for k, value in enumerate([*point, 1.0])) for i in range(3)]

    def turn_deg(self) -> float:
        return math.degrees(math.atan2(self.rows[1][0], self.rows[0][0]))


class Values:
    """A list of numbers as robomath.Mat holds joints: list() gives them."""

    def __init__(self, values: list[float]) -> None:
        self.values = list(values)

    def list(self) -> list[float]:
        return list(self.values)


def transl(x: float = 0.0, y: float = 0.0, z: float = 0.0) -> Pose:
    return Pose([[1.0, 0.0, 0.0, x], [0.0, 1.0, 0.0, y], [0.0, 0.0, 1.0, z], [0.0, 0.0, 0.0, 1.0]])


def rotx(angle: float) -> Pose:
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    return Pose([[1.0, 0.0, 0.0, 0.0], [0.0, cos_a, -sin_a, 0.0], [0.0, sin_a, cos_a, 0.0], [0.0, 0.0, 0.0, 1.0]])


def rotz(angle: float) -> Pose:
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    return Pose([[cos_a, -sin_a, 0.0, 0.0], [sin_a, cos_a, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]])


ROBOMATH = SimpleNamespace(transl=transl, rotx=rotx, rotz=rotz)


class FakeItem:
    def __init__(self, rdk: FakeRoboDK, name: str, kind: int, parent: Any = None) -> None:
        self.rdk, self.name, self.type, self.parent = rdk, name, kind, parent
        self.pose, self.colour, self.visible, self.points = transl(), None, True, None
        self.joints: list[float] | None = None
        self.lower: list[float] = []
        self.upper: list[float] = []
        self.items: list[FakeItem] = []  # of a station: everything in it

    def Valid(self) -> bool:  # robolink answers this without an API call
        return True

    def Name(self) -> str:
        self.rdk.api("Name", self)
        return self.name

    def Parent(self) -> Any:
        self.rdk.api("Parent", self)
        return self.parent

    def JointLimits(self) -> tuple[Values, Values, float]:
        self.rdk.api("JointLimits", self)
        return Values(self.lower), Values(self.upper), 0.0

    def Joints(self) -> Values:
        self.rdk.api("Joints", self)
        return Values(self.joints or [])

    def SolveFK(self, joints: list[float]) -> Pose:
        self.rdk.api("SolveFK", self, list(joints))
        if len(joints) == 6:  # the Nova 2: the made-up rule of SolveIK, the other way round
            return transl(joints[0] * 10, joints[1] * 10, joints[2] * 10) * rotx(math.pi)
        lift_mm, shoulder, elbow, wrist = joints
        first, both = math.radians(shoulder), math.radians(shoulder + elbow)
        return (transl(200 * math.cos(first) + 200 * math.cos(both), 200 * math.sin(first) + 200 * math.sin(both), lift_mm - 53.0)
                * rotz(math.radians(shoulder + elbow - wrist)) * rotx(math.pi))

    def SolveIK(self, pose: Pose) -> Values:
        self.rdk.api("SolveIK", self, pose)
        x_mm, y_mm, z_mm = pose.Pos()
        return Values([x_mm / 10, y_mm / 10, z_mm / 10, 0.0, 90.0, 0.0] if self.rdk.reachable else [0])

    def _set(self, call: str, field: str, value: Any) -> FakeItem:
        self.rdk.api(call, self, value)
        setattr(self, field, value)
        return self

    def setName(self, name: str) -> FakeItem:
        return self._set("setName", "name", name)

    def setColor(self, colour: list[float]) -> FakeItem:
        return self._set("setColor", "colour", list(colour))

    def setPose(self, pose: Pose) -> FakeItem:
        return self._set("setPose", "pose", pose)

    def setParent(self, parent: Any) -> FakeItem:
        return self._set("setParent", "parent", parent)

    def setVisible(self, visible: bool, visible_frame: Any = None) -> FakeItem:
        return self._set("setVisible", "visible", bool(visible))

    def setJoints(self, joints: list[float]) -> FakeItem:
        return self._set("setJoints", "joints", list(joints))

    def MoveJ(self, target: Any) -> None:  # a mirror never asks for a move; a test counts these
        self.rdk.api("MoveJ", self, target)

    def MoveL(self, target: Any) -> None:
        self.rdk.api("MoveL", self, target)


class FakeRoboDK:
    """One RoboDK: its stations, the record of every API call, and a cut after cut_after calls."""

    def __init__(self, cut_after: int | None = None, error: type[Exception] = ConnectionResetError, stations: tuple[str, ...] = ()) -> None:
        self.calls: list[tuple[str, str | None, tuple[Any, ...]]] = []
        self.cut_after, self.error, self.reachable = cut_after, error, True
        self.stations: list[FakeItem] = [FakeItem(self, name, ITEM_TYPE_STATION) for name in stations]
        self.active: FakeItem | None = self.stations[-1] if self.stations else None
        self.links: list[tuple[str, int]] = []  # every Robolink(robodk_ip, port) that was made
        self.messages: list[str] = []
        self.run_mode, self.view, self.disconnected, self.view_px = None, None, False, (1280, 800)  # view_px: 81 x 81 when hidden

    def api(self, call: str, item: FakeItem | None = None, *args: Any) -> None:
        if self.cut_after is not None and len(self.calls) >= self.cut_after:
            raise self.error(*CUT) if issubclass(self.error, OSError) else self.error("Invalid license: API calls are limited")
        self.calls.append((call, item.name if item is not None else None, args))

    def count(self, *names: str) -> int:
        return sum(1 for call in self.calls if call[0] in names)

    def named(self, name: str) -> FakeItem:
        return next(item for item in self.active.items if item.name == name)

    def _add(self, name: str, kind: int, parent: Any = None) -> FakeItem:
        if self.active is None:
            self.stations.append(FakeItem(self, "New Station", ITEM_TYPE_STATION))
            self.active = self.stations[-1]
        self.active.items.append(FakeItem(self, name, kind, parent or None))
        return self.active.items[-1]

    def getOpenStations(self) -> list[FakeItem]:
        self.api("getOpenStations")
        return list(self.stations)

    def ActiveStation(self) -> FakeItem | None:
        self.api("ActiveStation")
        return self.active

    def setActiveStation(self, station: FakeItem) -> None:
        self.api("setActiveStation", station)
        self.active = station

    def AddStation(self, name: str = "New Station") -> FakeItem:
        self.api("AddStation", None, name)
        self.stations.append(FakeItem(self, name, ITEM_TYPE_STATION))
        self.active = self.stations[-1]
        return self.active

    def CloseStation(self) -> None:
        self.api("CloseStation", self.active)
        self.stations.remove(self.active)
        self.active = self.stations[-1] if self.stations else None

    def ItemList(self, filter: int | None = None, list_names: bool = False) -> list[Any]:
        self.api("ItemList", None, filter, list_names)
        items = [self.active, *self.active.items] if self.active else []
        return [item.name for item in items] if list_names else items

    def Item(self, name: str, itemtype: int | None = None) -> FakeItem:
        self.api("Item", None, name, itemtype)
        return next(item for item in self.active.items if item.name == name and itemtype in (None, item.type))

    def AddFile(self, filename: str, parent: Any = 0) -> FakeItem:
        self.api("AddFile", None, filename)
        name, joints, lower, upper = ROBOT_MODELS[Path(filename).name]
        robot = self._add(name, ITEM_TYPE_ROBOT, self._add(f"{name} Base", ITEM_TYPE_FRAME))
        robot.joints, robot.lower, robot.upper = list(joints), lower, upper
        return robot

    def AddShape(self, triangle_points: list[list[float]], add_to: Any = 0) -> FakeItem:
        self.api("AddShape", None, len(triangle_points))
        shape = self._add("Shape", ITEM_TYPE_OBJECT)
        shape.points = [list(point) for point in triangle_points]
        return shape

    def AddFrame(self, name: str, itemparent: Any = 0) -> FakeItem:
        self.api("AddFrame", None, name)
        return self._add(name, ITEM_TYPE_FRAME, itemparent)

    def Render(self, always_render: bool = False) -> None:
        self.api("Render", None, always_render)

    def Command(self, cmd: str, value: str = "") -> str:
        self.api("Command", None, cmd, value)
        if cmd == "Snapshot":  # the first 24 bytes of a PNG file of the size of the 3D view; no picture follows
            Path(value).write_bytes(b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", *self.view_px))
        return "OK"

    def ShowMessage(self, message: str, popup: bool = True) -> None:
        self.api("ShowMessage", None, message, popup)
        self.messages.append(message)

    def setRunMode(self, run_mode: int) -> None:
        self.api("setRunMode", None, run_mode)
        self.run_mode = run_mode

    def setViewPose(self, pose: Pose) -> None:
        self.api("setViewPose", None, pose)
        self.view = pose

    def Disconnect(self) -> None:  # closes this side only: no API call
        self.disconnected = True


class Clock:
    """Time that only passes when something sleeps."""

    def __init__(self) -> None:
        self.now_s, self.sleeps = 100.0, []

    def __call__(self) -> float:
        return self.now_s

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now_s += seconds


def fake_modules(rdk: FakeRoboDK) -> SimpleNamespace:
    """What load_robodk_modules gives: robolink (its Robolink() answers with rdk) and robomath."""

    def link(robodk_ip: str = "localhost", port: int | None = None) -> FakeRoboDK:
        rdk.links.append((robodk_ip, port))
        return rdk

    robolink = SimpleNamespace(Robolink=link, LicenseError=LicenseError, RUNMODE_SIMULATE=RUNMODE_SIMULATE, ITEM_TYPE_STATION=ITEM_TYPE_STATION,
                               ITEM_TYPE_ROBOT=ITEM_TYPE_ROBOT, ITEM_TYPE_FRAME=ITEM_TYPE_FRAME, ITEM_TYPE_OBJECT=ITEM_TYPE_OBJECT)
    return SimpleNamespace(robolink=robolink, robomath=ROBOMATH)


def robot_library(folder: Path, files: tuple[str, ...] = tuple(ROBOT_MODELS)) -> Path:
    """A folder with stand-ins for RoboDK's robot files (the real ones are RoboDK's own and not in the repo)."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in files:
        (folder / name).write_bytes(b"stand-in for a RoboDK robot file")
    return folder


def fake_mirror(rdk: FakeRoboDK, library: Path, answers: bool = True, clock: Clock | None = None, **settings: Any) -> RoboDKMirror:
    """A mirror linked to the stand-in; its time passes only in its own sleeps."""
    clock = clock or Clock()
    return RoboDKMirror(library_dir=library, modules=fake_modules(rdk), api_listening=lambda host, port: answers,
                        sleep=clock.sleep, clock=clock, **settings)
