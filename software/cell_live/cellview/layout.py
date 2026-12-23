"""The cell layouts of the Cell view, resolved for the views. Standard library only.

layout_v1.json and layout_v2_draft.json are the raw layouts. A number that already lives elsewhere
is not copied there; the raw entry points at it and this module reads it:

    {"from_config": "control.pick_area_mm.0"}    live_config.json (a last number picks one list item)
    {"from_choton": "robot.home", "take": 3}     Choton's config/settings.json, read only
    {"from_calibration": "picture_corners"}      the calibration file: the corners of the camera picture in mm
    {"from_calibration": "robot_points"}         the calibration marks

Each carries its status and source over, and an element gets the weakest status of all it uses.
A SETTING of live_config.json is a choice of ours that the software itself follows, so it is exact
and counts as VERIFIED. Every element must end up with a status and a source, or LayoutError.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..adapters.choton import read_json
from ..control.camera_view import view_correction
from ..live_config import LiveConfigError

FOLDER = Path(__file__).resolve().parent
LAYOUT_FILES = {"v1": "layout_v1.json", "v2_draft": "layout_v2_draft.json"}
LAYOUT_NAMES = tuple(LAYOUT_FILES)
DEFAULT_LAYOUT = "v1"
STATUSES = ("VERIFIED", "FROM PHOTO", "ASSUMED", "CONFIRM")  # strongest first; an element takes its weakest
ELEMENT_LISTS = ("robots", "conveyors", "sensors", "zones", "io")
GEOMETRY_KEYS = ("base_mm", "links_mm", "reach_mm", "rect_mm", "line_mm", "at_mm", "view_mm")
SOURCE_LENGTH = 200  # characters of a carried-over source; the entry's name is always given in full


class LayoutError(ValueError):
    pass


def layout_name(config: Any) -> str:
    """The setting cell.layout of live_config.json; v1 while it is not there."""
    entry = (config.raw.get("cell") or {}).get("layout") or {}
    return entry.get("value") or DEFAULT_LAYOUT


def _cut(text: str) -> str:
    return text if len(text) <= SOURCE_LENGTH else text[:SOURCE_LENGTH].rstrip() + " ..."


def _status(entry: dict[str, Any]) -> str:
    """The status of a live_config.json entry as a layout status: a SETTING is exact, so VERIFIED."""
    return "VERIFIED" if entry["status"] == "SETTING" else entry["status"]


def _walk(value: Any, steps: list[str]) -> Any:
    for step in steps:
        if value is None:
            return None
        value = value[int(step)] if isinstance(value, list) else value[step]
    return value


class _Sources:
    """Reads what the from_... entries point at; each answer is (value, status, source)."""

    def __init__(self, config: Any, choton_robot: dict[str, Any] | None) -> None:
        self.config = config
        self._robot = choton_robot
        self._calibration: dict[str, Any] | None = None

    def read(self, kind: str, entry: dict[str, Any]) -> tuple[Any, str, str]:
        value, status, source = getattr(self, kind)(entry[kind])
        return (value[:entry["take"]] if "take" in entry else value), status, source

    def from_config(self, path: str) -> tuple[Any, str, str]:
        section, key, *steps = path.split(".")
        entry = self.config.entry(section, key)
        value = _walk(entry["value"], steps)
        return value, "CONFIRM" if value is None else _status(entry), f"live_config.json {section}.{key} ({entry['status']}): {_cut(entry['source'])}"

    def from_choton(self, path: str) -> tuple[Any, str, str]:
        folder = self.config.value("choton", "folder")
        if self._robot is None:
            self._robot = read_json(self.config.path_value("choton", "folder") / "config" / "settings.json")["robot"]
        practice = bool(self._robot.get("_practice"))
        words = "practice values, not taught on the real robot" if practice else "taught on the real robot, see its _note"
        return (_walk({"robot": self._robot}, path.split(".")), "ASSUMED" if practice else "VERIFIED",
                f"{folder}/config/settings.json {path} ({words})")

    def from_calibration(self, what: str) -> tuple[Any, str, str]:
        if self._calibration is None:
            self._calibration = read_json(self.config.path_value("calibration", "file"))
        file, name = self._calibration, self.config.value("calibration", "file")
        status = "ASSUMED" if file.get("practice") else "VERIFIED"
        made = f"{name} (created {file.get('created')}, mean error {float(file['mean_error_mm']):.2f} mm at its marks)"
        if what == "robot_points":
            return [[round(x, 2), round(y, 2)] for x, y in file["robot_points"]], status, f"{made}: robot_points"
        if what != "picture_corners":
            raise LayoutError(f"from_calibration knows robot_points and picture_corners, not {what!r}")
        width_px, height_px = self.config.value("camera", "width_px"), self.config.value("camera", "height_px")
        entry = self.config.raw.get("calibration", {}).get("view_correction") or {}
        turned = view_correction(entry.get("value"), file.get("created"))
        corners = [_through(file["H"], _through(turned, corner) if turned else corner)
                   for corner in ([0, 0], [width_px, 0], [width_px, height_px], [0, height_px])]
        source = f"{made}: the corners of the {width_px} x {height_px} px picture through its matrix H"
        if turned:
            status = max(status, _status(entry), key=STATUSES.index)
            source += f", after the camera view correction of live_config.json calibration.view_correction ({entry['status']})"
        return corners, status, source + "; outside the marks the matrix is extended, not measured"


def _through(matrix: list[list[float]], point: list[float]) -> list[float]:
    """A point through a 3 x 3 matrix (pixel -> pixel, or pixel -> robot mm), rounded to 0.1."""
    x, y, w = (row[0] * point[0] + row[1] * point[1] + row[2] for row in matrix)
    return [round(x / w, 1), round(y / w, 1)]


def _resolve(node: Any, sources: _Sources, found: list[tuple[str, str]]) -> Any:
    if isinstance(node, dict):
        for kind in ("from_config", "from_choton", "from_calibration"):
            if kind in node:
                value, status, source = sources.read(kind, node)
                found.append((status, source))
                return value
        return {key: _resolve(value, sources, found) for key, value in node.items()}
    return [_resolve(item, sources, found) for item in node] if isinstance(node, list) else node


def _element(raw: dict[str, Any], sources: _Sources, where: str) -> dict[str, Any]:
    """One element with everything read, the weakest status of what it uses, and all its sources."""
    found: list[tuple[str, str]] = []
    element = _resolve(raw, sources, found)
    statuses = [status for status in (element.get("status"), *(status for status, _ in found)) if status]
    texts = list(dict.fromkeys(text for text in (element.get("source"), *(text for _, text in found)) if text))
    if not statuses or not texts or any(status not in STATUSES for status in statuses):
        raise LayoutError(f"{where} needs a status ({', '.join(STATUSES)}) and a source")
    element["status"], element["source"] = max(statuses, key=STATUSES.index), "; ".join(texts)
    return element


def _has_none(value: Any) -> bool:
    if isinstance(value, dict):
        return any(_has_none(item) for item in value.values())
    return any(_has_none(item) for item in value) if isinstance(value, list) else value is None


def _elements(raw_list: list[dict[str, Any]], sources: _Sources, kind: str, notes: list[str]) -> list[dict[str, Any]]:
    elements = []
    for raw in raw_list:
        where = f"{kind} {raw.get('id', '(no id)')}"
        if "id" not in raw:
            raise LayoutError(f"{where}: every element needs an id")
        element = _element(raw, sources, where)
        if "each_at_mm" in element:  # one element per point (the calibration marks)
            for number, point in enumerate(element.pop("each_at_mm"), 1):
                elements.append({**element, "id": f"{raw['id']}_{number}", "name": f"{raw.get('name', raw['id'])} {number}",
                                 "at_mm": point})
        elif any(key in element and _has_none(element[key]) for key in GEOMETRY_KEYS):
            notes.append(f"{element['id']} is not drawn: a value it needs is not set ({element['source']})")
        else:
            elements.append(element)
    return elements


def _split(element: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """(the element without status and source, its status and source)."""
    rest = {key: value for key, value in element.items() if key not in ("status", "source")}
    return rest, {"status": element["status"], "source": element["source"]}


def _raw(name: str) -> dict[str, Any]:
    if name not in LAYOUT_FILES:
        raise LayoutError(f"unknown layout {name!r}; known: {', '.join(LAYOUT_NAMES)}")
    try:
        return json.loads((FOLDER / LAYOUT_FILES[name]).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise LayoutError(f"cannot read {LAYOUT_FILES[name]}: {error}") from error


def load_layout(name: str, config: Any, choton_robot: dict[str, Any] | None = None) -> dict[str, Any]:
    """The resolved layout of cellview/README.md. choton_robot: the "robot" block of Choton's settings.json when
    the caller has read it already; else it is read here."""
    raw = _raw(name)
    sources, notes = _Sources(config, choton_robot), list(raw.get("notes", []))
    try:
        layout: dict[str, Any] = {key: raw[key] for key in ("name", "title", "frame", "view_mm")}
        for kind in ELEMENT_LISTS[:-1]:
            layout[kind] = _elements(raw.get(kind, []), sources, kind, notes)
        layout["stations"], layout["stations_status"] = {}, {}
        for robot, stations in raw.get("stations", {}).items():
            layout["stations"][robot], layout["stations_status"][robot] = _split(_element(stations, sources, f"stations {robot}"))
        if "places" in raw:  # where the preview puts the box, the lid beside it and the objects
            places, layout["places_status"] = _split(_element(raw["places"], sources, "places"))
            layout.update(box_places=places["box"], object_places=places["objects"],
                          lid_beside_box_mm=places["lid_beside_box_mm"], object_gap_mm=places["object_gap_mm"])
        layout["camera"] = _element(raw["camera"], sources, "camera")
        items = _raw(raw["items"])["items"] if isinstance(raw["items"], str) else raw["items"]
        layout["items"] = {item: _element(entry, sources, f"item {item}") for item, entry in items.items()}
        layout["io"] = _elements(raw.get("io", []), sources, "io", notes)
    except (LiveConfigError, OSError, KeyError, IndexError, TypeError, ValueError) as error:
        if isinstance(error, LayoutError):
            raise
        raise LayoutError(f"layout {name}: {type(error).__name__}: {error}") from error
    counted = [element for kind in ELEMENT_LISTS for element in layout[kind]] + [layout["camera"], *layout["items"].values()]
    layout["status_counts"] = {status: sum(1 for element in counted if element["status"] == status) for status in STATUSES}
    layout["notes"] = notes
    return layout
