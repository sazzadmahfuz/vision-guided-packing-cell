"""One box of the V2 cycle model (cell_sim.v2_cycle) as a timeline for the views. Standard library only.

SIMULATION, assumed parameters: the times come from the model of the team's draft plan and the
places from the draft layout (stations, box_places, object_places). Nothing here is a hardware
result, and nothing is sent to a robot, a conveyor or a camera.

Each arm is drawn on a straight line between two stations over the model's time for that move.
The M1 Pro gets joint angles (control/arm_reach.py); the Nova 2 only its tool position. What a
conveyor carries (the box, a candy, the card) is drawn every STEP_S between its two places.
"""

from __future__ import annotations

import math
from typing import Any

from cell_sim.v2_events import CONVEYORS, ROBOTS, STOPPED_STATES, V2Run

from .arm import arm_from_layout, line_keys
from .timeline import BOX_NONE, Timeline, run_value

LABEL = "SIMULATION, assumed parameters: V2 cycle preview"
CONVEYOR_IDS = {"long": "long_conveyor", "candy": "candy_belt", "card": "card_belt"}  # the model's name -> the layout's id
BOX_GOES_TO = {"to_nova": "at_nova", "to_m1": "at_m1", "out": "out"}  # the box place while it moves -> where it arrives
STEP_S = 0.1  # s between two drawn places of something a conveyor carries
STATE_WORDS = {
    "IDLE": "No run", "BOX_TO_NOVA": "Long conveyor brings the box to the Nova 2", "FEED_CANDY": "Candy belt brings the candies",
    "NOVA_PLACE_CANDY": "Nova 2 places the candies", "BOX_TO_M1": "Long conveyor brings the box to the M1 Pro",
    "FEED_CARD": "Card belt brings the card", "M1_PLACE_CARD": "M1 Pro places the card", "M1_CLOSE_LID": "M1 Pro puts the lid on",
    "BOX_OUT": "Long conveyor takes the box out", "BOX_DONE": "Box done", "PAUSED": "Paused: waits for the operator",
    "FAULT": "Fault: only Abort is possible",
}


def _steps(start_s: float, end_s: float) -> list[float]:
    count = int((end_s - start_s) / STEP_S)
    return [round(start_s + number * STEP_S, 3) for number in range(1, count + 1)]


def _between(a: list[float], b: list[float], share: float) -> list[float]:
    share = min(1.0, max(0.0, share))
    return [round(first + (second - first) * share, 1) for first, second in zip(a, b)]


def _run_track(timeline: Timeline, run: V2Run) -> None:
    reasons = iter(run.pauses)
    for time_s, _old, new in run.transitions:
        if new in STOPPED_STATES:
            _, stopped_in, reason = next(reasons, (time_s, None, ""))
            timeline.set("run", time_s, run_value(new, stopped_in, 1, 1, reason if new == "PAUSED" else "",
                                                  reason if new == "FAULT" else "", STATE_WORDS[new]))
        else:
            timeline.set("run", time_s, run_value(new, None if new == "IDLE" else new, 1, 1, words=STATE_WORDS.get(new, new)))


def _robots(timeline: Timeline, layout: dict[str, Any], run: V2Run) -> None:
    arm = arm_from_layout(layout)
    scara = {robot["id"] for robot in layout.get("robots", []) if robot.get("kind") == "scara"}
    stations = {robot: places for robot, places in layout.get("stations", {}).items() if robot in ROBOTS and "park" in places}
    for robot, places in stations.items():
        park = [*places["park"], 0.0]  # the turn of the tool is not modelled
        pose_keys, joint_keys = line_keys(arm if robot in scara else None, park, park, 0.0, 0.0)
        timeline.ramp(f"robots.{robot}.pose", pose_keys)
        if joint_keys:
            timeline.ramp(f"robots.{robot}.joints", joint_keys)
        else:
            timeline.set(f"robots.{robot}.joints", 0.0, None)
        for track, value in (("target", None), ("holding", None), ("vacuum", "off"), ("action", "")):
            timeline.set(f"robots.{robot}.{track}", 0.0, value)
    for robot, start_s, end_s, origin, goal, carrying in run.moves:
        if robot not in stations or origin not in stations[robot] or goal not in stations[robot]:
            continue
        pose_keys, joint_keys = line_keys(arm if robot in scara else None, [*stations[robot][origin], 0.0],
                                          [*stations[robot][goal], 0.0], start_s, end_s)
        timeline.ramp(f"robots.{robot}.pose", pose_keys)
        if joint_keys:
            timeline.ramp(f"robots.{robot}.joints", joint_keys)
        words = f"carry the {carrying} to the box" if carrying else "back to park" if goal == "park" else f"move to {goal.replace('_', ' ')}"
        timeline.set(f"robots.{robot}.target", start_s, list(stations[robot][goal]))
        timeline.set(f"robots.{robot}.action", start_s, words)
        timeline.set(f"robots.{robot}.action", end_s, "")
    held: list[tuple[float, str, str | None]] = []  # (time, robot, what its gripper holds from then on)
    where: dict[str, str] = {}
    for time_s, object_id, place in run.objects:  # the model says in whose gripper each object is
        if place in stations:
            held.append((time_s, place, object_id.split("_")[0]))
        elif where.get(object_id) in stations:
            held.append((time_s, where[object_id], None))
        where[object_id] = place
    for robot, start_s, end_s, _origin, _goal, carrying in run.moves:  # the lid is no object of the model: its carry move
        if carrying == "lid" and robot in stations:
            held += [(start_s, robot, "lid"), (end_s, robot, None)]
    for time_s, robot, what in sorted(held, key=lambda entry: entry[0]):
        timeline.set(f"robots.{robot}.holding", time_s, what)


def _signals(timeline: Timeline, run: V2Run) -> None:
    """Conveyors, sensors and grippers: the model's signals, each at the time it changed."""
    texts = {(segment.lane, segment.start_s): segment.text for segment in run.segments if segment.kind == "run"}
    for time_s, name, value in run.signals:
        kind, _, what = name.partition(".")
        if kind == "conveyor":
            text = texts.get((CONVEYORS[what], time_s), "")
            words = (f"running: {text}" if text else "running") if value else "stopped"
            timeline.set(f"conveyors.{CONVEYOR_IDS[what]}", time_s, {"running": value, "words": words, "state": "OK"})
        elif kind == "sensor":
            timeline.set(f"sensors.{what}", time_s, {"active": value, "words": "sees the box" if value else "sees nothing"})
        elif kind == "gripper":
            timeline.set(f"robots.{what}.vacuum", time_s, "on" if value else "off")


def _box(timeline: Timeline, layout: dict[str, Any], run: V2Run) -> None:
    places, beside = layout.get("box_places", {}), layout.get("lid_beside_box_mm", [0, 0])
    records = run.box
    ends_s = [record[0] for record in records[1:]] + [run.total_s]
    lid_in_gripper = [(start_s, end_s) for _robot, start_s, end_s, _from, _to, carrying in run.moves if carrying == "lid"]
    rests: list[list[float] | None] = []  # where the box is at the start of each record
    for _time_s, place, _contents, _lid in records:
        rests.append((rests[-1] if rests else None) if place in BOX_GOES_TO else places.get(place))
    times = {record[0] for record in records} | {start_s for start_s, _ in lid_in_gripper}
    for (start_s, place, _contents, _lid), end_s in zip(records, ends_s):
        if place in BOX_GOES_TO:
            times.update(_steps(start_s, end_s))
    for t_s in sorted(times):
        index = max(number for number, record in enumerate(records) if record[0] <= t_s)
        start_s, place, contents, lid = records[index]
        at = rests[index]
        if at is not None and place in BOX_GOES_TO and places.get(BOX_GOES_TO[place]) and ends_s[index] > start_s:
            at = _between(at, places[BOX_GOES_TO[place]], (t_s - start_s) / (ends_s[index] - start_s))
        if at is None:
            timeline.set("box", t_s, dict(BOX_NONE, contents=list(contents)))  # gone: what it held stays known
            continue
        held = any(start <= t_s < end for start, end in lid_in_gripper)
        lid_now = "on" if lid == "on" else "none" if held else "beside"
        timeline.set("box", t_s, {"at_mm": list(at), "angle_deg": 0, "state": "closed" if lid == "on" else "open",
                                  "contents": list(contents), "lid": lid_now,
                                  "lid_at_mm": [at[0] + beside[0], at[1] + beside[1]] if lid_now == "beside" else None})


def _objects(timeline: Timeline, layout: dict[str, Any], run: V2Run) -> None:
    """The candies and the card while they lie on a belt or in a pick area; in a gripper or in the box they are not listed."""
    places, gap_mm = layout.get("object_places", {}), layout.get("object_gap_mm", 0)
    flows = {conveyor["id"]: conveyor.get("flow_deg", 0) for conveyor in layout.get("conveyors", [])}
    ids = list(dict.fromkeys(object_id for _, object_id, _ in run.objects))
    kinds = {object_id: object_id.split("_")[0] for object_id in ids}
    feeds: dict[str, list[tuple[float, float]]] = {object_id: [] for object_id in ids}  # (belt started, arrived) per ride
    times = {time_s for time_s, _, _ in run.objects}
    for time_s, object_id, place in run.objects:
        if place.endswith("_pick"):
            started = [t for t, name, value in run.signals if name == f"conveyor.{kinds[object_id]}" and value and t <= time_s]
            if started:
                feeds[object_id].append((started[-1], time_s))
                times.update(_steps(started[-1], time_s))
    for t_s in sorted(times):
        shown = []
        for object_id in ids:
            kind = kinds[object_id]
            same = [other for other in ids if kinds[other] == kind]
            aside_mm = (same.index(object_id) - (len(same) - 1) / 2) * gap_mm
            place = [where for time_s, name, where in run.objects if name == object_id and time_s <= t_s][-1:]
            ride = next(((start, end) for start, end in feeds[object_id] if start <= t_s < end), None)
            if not place or place[0] not in places:
                continue
            at = places[place[0]]
            if ride and f"{kind}_pick" in places:
                at = _between(at, places[f"{kind}_pick"], (t_s - ride[0]) / (ride[1] - ride[0]))
            flow = math.radians(flows.get(f"{kind}_belt", 0))  # objects of one kind lie side by side across their belt
            shown.append({"id": object_id, "type": kind, "color": None, "x_mm": round(at[0] + aside_mm * abs(math.sin(flow)), 1),
                          "y_mm": round(at[1] + aside_mm * abs(math.cos(flow)), 1),
                          "angle_deg": flows.get(f"{kind}_belt", 0) % 180, "usable": place[0].endswith("_pick"), "note": ""})
        timeline.set("objects", t_s, shown)


def timeline_from_v2(layout: dict[str, Any], run: V2Run) -> dict[str, Any]:
    """The timeline of README.md for one box of the model. layout: the resolved V2 draft layout."""
    timeline = Timeline()
    _run_track(timeline, run)
    _robots(timeline, layout, run)
    _signals(timeline, run)
    _box(timeline, layout, run)
    _objects(timeline, layout, run)
    notes = [f"{run.label}: a model of the team's draft plan, not a hardware result",
             f"result of the model: {run.result}, after {run.total_s:.2f} s",
             f"layout {layout.get('name')}: the stations, the places and the conveyors are a draft, not measured",
             "each arm is drawn on a straight line between two stations over the model's time for that move",
             "the Nova 2 has no joint angles here, only its tool position; the turn of both tools is not modelled"]
    return timeline.to_dict(name="v2_cycle", label=LABEL, kind="preview", banner=f"{run.label}; result: {run.result}",
                            duration_s=run.total_s, layout=layout, rows_read=0, rows_used=0, notes=notes)
