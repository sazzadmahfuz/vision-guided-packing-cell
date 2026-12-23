"""The whole cell as a RoboDK station, built from the resolved layout of cellview (README.md there).

Every part is made through the RoboDK API from the layout the 2D Cell view draws: one frame for the cell (the M1 Pro
base frame), the robot files, each conveyor as a flat box with a pointed band along its flow, sensors as posts, zones
as thin plates, the view of the camera as a thin frame, and the box, its lid and a pool of cards and candies that stay
hidden until a scene uses them. A part whose layout status is ASSUMED or CONFIRM gets a lighter, half-clear tone and
a name that says so. Building again finds every item by its name and makes nothing twice.

Nothing here moves a real robot: joints are only set on RoboDK's models, RoboDK stays in its simulate mode (the mirror
sets it before the first build), and no station file is opened or saved. Every API call goes through the pace of the
mirror (robodk_mirror.Pace): one gap between two calls, one count.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..cellview.arm import arm_from_layout

STATION_NAME = "cell mirror (not saved)"  # always a station of its own, never software/robodk/cell_station.rdk
CELL_FRAME = "cell (M1 Pro base)"
LABEL_START = "ROBODK "  # the label frame's name begins so; RoboDK writes the first 18 characters of it in the 3D view
NO_SCENE_LABEL = "ROBODK cell mirror: no scene yet"
ROBOT_FILES = {"scara": "Dobot-M1.robot", "six_axis": "Dobot-Nova-2.robot"}
STAND_IN = {"scara": " (RoboDK's Dobot M1 model stands in)"}  # RoboDK has no M1 Pro model
LIBRARY_HINT = "get it from RoboDK's online robot library (in RoboDK: File > Open online library; or robodk.com/library)"
UNMEASURED = ("ASSUMED", "CONFIRM")
ROBOT_COLOURS = {"scara": [0.145, 0.490, 0.878], "six_axis": [0.957, 0.447, 0.188]}
GREY, ZONE, MARK, CAMERA = [0.23, 0.24, 0.26], [0.25, 0.65, 0.85, 0.45], [0.9, 0.2, 0.6], [0.55, 0.3, 0.75]
NOT_KNOWN = [0.95, 0.75, 0.2, 0.6]  # a band or a sensor before a scene says something, and when it cannot be known
ITEM_COLOURS = {"box": [0.72, 0.52, 0.32], "lid": [0.80, 0.62, 0.40], "candy": [0.82, 0.12, 0.16], "card": [0.96, 0.96, 0.92]}
POOL = {"candy": 6, "card": 3}  # shapes kept ready for the objects of a scene
BELT_MM, RAIL_MM, RAIL_UP_MM, HEAD_MM, POST_MM, LINE_MM, WALL_MM = 20.0, 12.0, 8.0, 40.0, 45.0, 3.0, 3.0
VIEW_TILT_DEG, VIEW_HEIGHT_MM = 50.0, 650.0  # the picture: tilt from straight down; the room the robots take above z = 0


class StationError(RuntimeError):
    """The station cannot be built; the message says what is missing and where to get it."""


@dataclass
class Shape:
    key: str  # how the mirror finds it: "conveyor:<id>", "band:<id>", "sensor:<id>", "zone:<id>", "box", "candy:0", ...
    name: str  # the item's name in RoboDK
    triangles: list[list[float]]
    colour: list[float]
    hidden: bool = False


@dataclass
class RobotPart:
    id: str
    kind: str
    name: str
    item: Any
    base_mm: tuple[float, float, float]  # where its base frame stands in the cell frame
    base_deg: float
    lower: list[float]  # joint limits of the RoboDK model
    upper: list[float]

    def _turn(self, x_mm: float, y_mm: float, sign: float) -> tuple[float, float]:
        cos_b, sin_b = math.cos(math.radians(self.base_deg)), sign * math.sin(math.radians(self.base_deg))
        return x_mm * cos_b - y_mm * sin_b, x_mm * sin_b + y_mm * cos_b

    def in_base(self, point_mm: list[float]) -> list[float]:
        """A point of the cell frame in this robot's own base frame."""
        x_mm, y_mm = self._turn(point_mm[0] - self.base_mm[0], point_mm[1] - self.base_mm[1], -1.0)
        return [x_mm, y_mm, point_mm[2] - self.base_mm[2]]

    def in_cell(self, point_mm: list[float]) -> list[float]:
        x_mm, y_mm = self._turn(point_mm[0], point_mm[1], 1.0)
        return [x_mm + self.base_mm[0], y_mm + self.base_mm[1], point_mm[2] + self.base_mm[2]]

    def scara_joints(self, joints_deg: list[float], tool_mm: list[float], r_deg: float | None) -> list[float]:
        """RoboDK's Dobot M1 takes [lift mm, shoulder, elbow, wrist]. The M1 Pro gives J1, J2, its tool z and R: the base
        frame stands so that the lift is the tool z, and the model's tool turn is shoulder + elbow - wrist."""
        shoulder, elbow = float(joints_deg[0]), float(joints_deg[1])
        return [float(tool_mm[2]), shoulder, elbow, (shoulder + elbow - (r_deg or 0.0) + 180.0) % 360.0 - 180.0]

    def within(self, joints: list[float]) -> tuple[list[float], dict[str, str]]:
        """The joints inside the limits of the RoboDK model, and one note for every joint that had to be clamped."""
        kept, notes = [], {}
        for number, (value, low, high) in enumerate(zip(joints, self.lower, self.upper), 1):
            kept.append(min(max(value, low), high))
            if kept[-1] != value:
                notes[f"{self.id}.{number}"] = (f"{self.name}, joint {number}: {value:.1f} is outside the RoboDK model's "
                                                f"{low:g} to {high:g}; drawn at {kept[-1]:g}")
        return kept, notes


@dataclass
class Station:
    layout: str
    items: dict[str, Any]  # Shape.key -> the RoboDK item
    hidden: list[str]  # the keys of the shapes a scene places: the box, the lid, the pool; hidden after a build
    label: Any  # the frame whose name is the label of what is shown
    robots: dict[str, RobotPart]
    sizes: dict[str, list[float]]  # box, lid, card, candy: [long side, short side, height] in mm
    surface_mm: float  # the height every conveyor surface is drawn at
    arm: Any  # the two-link M1 Pro of cellview, for a scene that gives a tool point without joints
    names: list[str]
    notes: list[str]
    calls: int = 0  # API calls this build took


def rect(x0: float, x1: float, y0: float, y1: float) -> list[tuple[float, float]]:
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def around(x: float, y: float, along_x: float, along_y: float) -> list[tuple[float, float]]:
    return rect(x - along_x / 2, x + along_x / 2, y - along_y / 2, y + along_y / 2)


def prism(outline: list[tuple[float, float]], z0: float, z1: float) -> list[list[float]]:
    """The triangles of an upright solid over an outline given counter-clockwise: 12 for a rectangle (a box)."""
    points: list[list[float]] = []
    for a, b in zip(outline[1:], outline[2:]):
        points += [[*outline[0], z1], [*a, z1], [*b, z1], [*outline[0], z0], [*b, z0], [*a, z0]]
    for a, b in zip(outline, outline[1:] + outline[:1]):
        points += [[*a, z0], [*b, z0], [*b, z1], [*a, z0], [*b, z1], [*a, z1]]
    return points


def band(a: list[float], b: list[float], width_mm: float) -> list[tuple[float, float]]:
    """The outline of a straight band from a to b."""
    length = math.dist(a, b) or 1.0
    nx, ny = -(b[1] - a[1]) / length * width_mm / 2, (b[0] - a[0]) / length * width_mm / 2
    return [(a[0] - nx, a[1] - ny), (b[0] - nx, b[1] - ny), (b[0] + nx, b[1] + ny), (a[0] + nx, a[1] + ny)]


def flow_band(rect_mm: dict[str, list[float]], flow_deg: float) -> list[tuple[float, float]]:
    """A rail along the left edge of a conveyor (seen along its flow) that ends in a point at the downstream end."""
    (x0, x1), (y0, y1) = rect_mm["x"], rect_mm["y"]
    cos_f, sin_f = math.cos(math.radians(flow_deg)), math.sin(math.radians(flow_deg))
    half_long, half_wide = ((x1 - x0) / 2, (y1 - y0) / 2) if abs(cos_f) >= abs(sin_f) else ((y1 - y0) / 2, (x1 - x0) / 2)
    local = [(-half_long, half_wide), (half_long - HEAD_MM, half_wide), (half_long, half_wide + RAIL_MM / 2),
             (half_long - HEAD_MM, half_wide + RAIL_MM), (-half_long, half_wide + RAIL_MM)]
    return [((x0 + x1) / 2 + u * cos_f - v * sin_f, (y0 + y1) / 2 + u * sin_f + v * cos_f) for u, v in local]


def open_box(long_mm: float, wide_mm: float, high_mm: float) -> list[list[float]]:
    half_l, half_w, wall = long_mm / 2, wide_mm / 2, WALL_MM
    walls = [rect(-half_l, half_l, -half_w, wall - half_w), rect(-half_l, half_l, half_w - wall, half_w),
             rect(-half_l, wall - half_l, wall - half_w, half_w - wall), rect(half_l - wall, half_l, wall - half_w, half_w - wall)]
    return prism(rect(-half_l, half_l, -half_w, half_w), 0, wall) + [point for one in walls for point in prism(one, wall, high_mm)]


def _title(layout: dict[str, Any], element: dict[str, Any], name: str) -> str:
    unmeasured = "DRAFT" if "draft" in layout.get("name", "") else "not measured"
    return f"{name} ({unmeasured})" if element.get("status") in UNMEASURED else name


def _tone(colour: list[float], status: str | None) -> list[float]:
    """Solid for a measured part; lighter and half-clear (the 3D way to draw "dashed") for an unmeasured one."""
    return [round(part + (1.0 - part) * 0.45, 3) for part in colour[:3]] + [0.55] if status in UNMEASURED else (colour + [1.0])[:4]


def plan_shapes(layout: dict[str, Any]) -> tuple[list[Shape], float, list[str]]:
    """(every shape of the station, the height of the conveyor surfaces, notes) from the resolved layout. No API call."""
    sizes = {name: entry["size_mm"] for name, entry in layout["items"].items()}
    picks = [places["card_pick"][2] for places in layout.get("stations", {}).values() if "card_pick" in places]
    top = picks[0] - sizes["card"][2] if picks else 60.0
    notes = [f"every conveyor surface is drawn at z = {top:g} mm: " + ("the card pick height of the layout's stations less the card"
             if picks else "ASSUMED, the layout has no card pick height") + "; the layout gives no height of a conveyor"]
    shapes: list[Shape] = []

    def add(key: str, element: dict[str, Any], name: str, triangles: list[list[float]], colour: list[float], hidden: bool = False) -> None:
        name = _title(layout, element, name)
        shapes.append(Shape(key, f"{name} [{key}]" if any(shape.name == name for shape in shapes) else name, triangles,
                            _tone(colour, element.get("status")), hidden))

    for belt in layout.get("conveyors", []):
        add(f"conveyor:{belt['id']}", belt, belt["name"], prism(rect(*belt["rect_mm"]["x"], *belt["rect_mm"]["y"]), top - BELT_MM, top), GREY)
        add(f"band:{belt['id']}", {}, f"{belt['name']}: flow, and whether it runs",
            prism(flow_band(belt["rect_mm"], belt.get("flow_deg", 0)), top - BELT_MM, top + RAIL_UP_MM), NOT_KNOWN)
    for sensor in layout.get("sensors", []):
        add(f"sensor:{sensor['id']}", {}, _title(layout, sensor, sensor["name"]),
            prism(around(*sensor["at_mm"], 12, 12), top - BELT_MM, top + POST_MM), NOT_KNOWN)
    plates, marks = 0, []
    for zone in layout.get("zones", []):
        outline = (rect(*zone["rect_mm"]["x"], *zone["rect_mm"]["y"]) if "rect_mm" in zone else band(*zone["line_mm"], LINE_MM)
                   if "line_mm" in zone else around(*zone["at_mm"], *zone["size_mm"]) if "size_mm" in zone else None)
        if outline is None:  # a point without a size: a calibration mark
            marks.append(zone)
            continue
        plates += 1  # each plate a little higher than the one before, so that two plates never share a face
        add(f"zone:{zone['id']}", zone, zone["name"], prism(outline, top + 0.3 * plates, top + 0.3 * plates + 0.2), ZONE)
    if marks:  # the calibration marks: one item for all of them
        add("marks", marks[0], f"{marks[0]['name'].rstrip('0123456789 ')}s ({len(marks)})",
            [point for mark in marks for point in prism(around(*mark["at_mm"], 8, 8), top, top + 2.0)], MARK)
    camera = layout.get("camera") or {}
    if camera.get("view_mm"):
        corners = camera["view_mm"]
        triangles = [point for a, b in zip(corners, corners[1:] + corners[:1]) for point in prism(band(a, b, 4.0), top + 0.5, top + 3.0)]
        if camera.get("height_mm") is None:
            notes.append("the camera body is not drawn: camera.height_mm is not set in the layout")
        else:
            x, y = (sum(corner[axis] for corner in corners) / len(corners) for axis in (0, 1))
            triangles += prism(around(x, y, 26, 90), top + camera["height_mm"], top + camera["height_mm"] + 25)
        add("camera", camera, f"{camera['name']}: its view on the belt plane", triangles, CAMERA)
    add("box", layout["items"]["box"], "Box", open_box(*sizes["box"]), ITEM_COLOURS["box"], True)
    add("lid", layout["items"]["lid"], "Lid", prism(around(0, 0, sizes["lid"][0] + 4, sizes["lid"][1] + 4), 0, sizes["lid"][2]),
        ITEM_COLOURS["lid"], True)  # 2 mm wider on every side: the lid fits over the box
    for kind, count in POOL.items():
        for number in range(count if kind in sizes else 0):
            add(f"{kind}:{number}", layout["items"][kind], f"{kind} {number + 1}",
                prism(around(0, 0, *sizes[kind][:2]), 0, max(sizes[kind][2], 1.0)), ITEM_COLOURS[kind], True)
    return shapes, top, notes


def _robot_file(robot: dict[str, Any], library: Path) -> Path:
    name = ROBOT_FILES.get(robot.get("kind"))
    if name is None:
        raise StationError(f"robot {robot.get('id')}: no RoboDK robot file is known for the kind {robot.get('kind')!r} "
                           f"(known: {', '.join(ROBOT_FILES)})")
    if not (library / name).is_file():
        raise StationError(f"the robot file {library / name} is missing ({robot['name']}): {LIBRARY_HINT} and put it in {library}")
    return library / name


def _own_station(rdk: Any, pace: Any, wanted: set[str]) -> set[str]:
    """Makes the mirror's station the active one and returns the names it holds (none for a new one). A station of
    that name which holds other parts (another layout) is closed, never saved, and a new one is made."""
    for station in pace.call(rdk.getOpenStations):
        if pace.call(station.Name) == STATION_NAME:
            pace.call(rdk.setActiveStation, station)
            names = set(pace.call(rdk.ItemList, None, True))
            if all(name in wanted or name == STATION_NAME or name.endswith(" Base") or name.startswith(LABEL_START) for name in names):
                return names
            pace.call(rdk.CloseStation)
            break
    pace.call(rdk.AddStation, STATION_NAME)
    return set()


def build_station(rdk: Any, modules: Any, layout: dict[str, Any], library_dir: Any, pace: Any) -> Station:
    """The station "cell mirror (not saved)" for this layout: made, or found again item by item."""
    robolink, robomath, call, calls_before = modules.robolink, modules.robomath, pace.call, pace.calls
    files = {robot["id"]: _robot_file(robot, Path(library_dir)) for robot in layout.get("robots", [])}  # before any API call
    shapes, top, notes = plan_shapes(layout)
    titles = {robot["id"]: _title(layout, robot, robot["name"] + STAND_IN.get(robot["kind"], "")) for robot in layout.get("robots", [])}
    found = _own_station(rdk, pace, {CELL_FRAME, *titles.values(), *(shape.name for shape in shapes)})
    call(rdk.Render, False)
    cell = call(rdk.Item, CELL_FRAME, robolink.ITEM_TYPE_FRAME) if CELL_FRAME in found else call(rdk.AddFrame, CELL_FRAME)
    old_label = next((name for name in found if name.startswith(LABEL_START)), None)
    label = call(rdk.Item, old_label, robolink.ITEM_TYPE_FRAME) if old_label else call(rdk.AddFrame, NO_SCENE_LABEL, cell)
    if not old_label:  # the label stands in front of the near edge; turned so that its axes point away from its words
        (x0, x1), (y0, y1) = layout["view_mm"]["x"], layout["view_mm"]["y"]
        call(label.setPose, robomath.transl(x1 + 30, y0 + 0.3 * (y1 - y0), 0) * robomath.rotz(-math.pi / 2))
    robots, items = {}, {}
    for robot in layout.get("robots", []):
        name, kind, (x_mm, y_mm) = titles[robot["id"]], robot["kind"], robot["base_mm"][:2]
        item = call(rdk.Item, name, robolink.ITEM_TYPE_ROBOT) if name in found else call(rdk.AddFile, str(files[robot["id"]]))
        if not item.Valid():
            raise StationError(f"RoboDK could not load the robot file {files[robot['id']]}")
        base = call(item.Parent)  # the frame "<robot> Base" that comes with the robot file
        if name not in found:
            for function, value in ((item.setName, name), (item.setColor, _tone(ROBOT_COLOURS[kind], robot.get("status"))),
                                    (base.setParent, cell), (base.setVisible, False)):  # no axes for the base: fewer arrows
                call(function, value)
        lower, upper = (limit.list() for limit in call(item.JointLimits)[:2])
        z_mm = float(robot.get("base_z_mm", 0.0))
        if kind == "scara":  # the base frame stands so that the model's lift is the tool z of a scene
            z_mm = -call(item.SolveFK, [0.0] * len(lower)).Pos()[2]
            notes.append(f"{robot['name']}: RoboDK's Dobot M1 model stands in, its base frame at z = {z_mm:g} mm so that its lift is the tool z")
        elif "base_z_mm" not in robot:
            notes.append(f"{robot['name']}: its base is drawn at z = 0 (ASSUMED: the layout gives base_mm as [x, y], no height)")
        call(base.setPose, robomath.transl(x_mm, y_mm, z_mm) * robomath.rotz(math.radians(robot.get("base_deg", 0))))
        robots[robot["id"]] = RobotPart(robot["id"], kind, name, item, (x_mm, y_mm, z_mm), robot.get("base_deg", 0), lower, upper)
    for shape in shapes:
        if shape.name in found:
            item = call(rdk.Item, shape.name, robolink.ITEM_TYPE_OBJECT)
            if shape.key.startswith(("band:", "sensor:")):  # a scene may have coloured it: back to "not known"
                call(item.setColor, shape.colour)
        else:
            item = call(rdk.AddShape, shape.triangles)
            for function, value in ((item.setName, shape.name), (item.setColor, shape.colour), (item.setParent, cell)):
                call(function, value)
        if shape.hidden:
            call(item.setVisible, False)
        items[shape.key] = item
    call(rdk.Render, True)
    return Station(layout.get("name", ""), items, [shape.key for shape in shapes if shape.hidden], label, robots,
                   {name: entry["size_mm"] for name, entry in layout["items"].items()}, top, arm_from_layout(layout),
                   [CELL_FRAME, *titles.values(), *(shape.name for shape in shapes)], notes, pace.calls - calls_before)


def view_pose(robomath: Any, layout: dict[str, Any]) -> Any:
    """Where RoboDK's camera stands for the picture: above the +x side of the layout, looking back at its middle, so
    that +y is to the right and +x comes towards the viewer, as in the 2D Cell view. RoboDK takes the pose of the
    world in the frame of the screen (x right, y up, z towards the viewer); its view is 30 deg high (seen 2 Dec 2026)."""
    (x0, x1), (y0, y1), tilt = layout["view_mm"]["x"], layout["view_mm"]["y"], math.radians(VIEW_TILT_DEG)
    tall_mm = (x1 - x0) * math.cos(tilt) + VIEW_HEIGHT_MM * math.sin(tilt)  # what the picture holds from top to bottom
    return (robomath.transl(0, 0, -max(2.1 * tall_mm, 1.5 * (y1 - y0))) * robomath.rotx(-tilt) * robomath.rotz(-math.pi / 2)
            * robomath.transl(-(x0 + x1) / 2, -(y0 + y1) / 2, -0.4 * VIEW_HEIGHT_MM))
