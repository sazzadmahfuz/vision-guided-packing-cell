# cellview: one picture of the whole cell

The backend describes the cell (a **layout**) and what it is doing at one instant (a **scene**).
Views only show a scene: the console's Cell view (2D), the RoboDK mirror (3D) and the stand-alone
HTML files. Nothing in a view decides anything about the hardware.

Sources of a scene:

| kind | what it is | label shown |
|---|---|---|
| `live` | the real cell, from the checks, the run and the camera | `LIVE: the real cell` |
| `replay` | a recorded HARDWARE RUN log played again | `REPLAY of HARDWARE RUN <name>` |
| `preview` | the box cycle model of `cell_sim` (`v2_cycle.py`) | `SIMULATION, assumed parameters: ...` |

## Frame

The cell frame is the **M1 Pro base frame**, in mm: origin at the M1 Pro base axis, x away from
the robot towards the belts, y to the robot's left, z up. Every `x_robot, y_robot` of the vision
and every taught point is already in it. Angles are degrees, counter-clockwise from +x.
In the 2D view the screen's right is +y and the screen's down is +x (as in the camera picture).

## Layout (resolved form: `load_layout(name, config)`, also in `GET /api/cell`)

```json
{"name": "v2_draft", "title": "...", "frame": "M1 Pro base, mm",
 "view_mm": {"x": [-420, 1320], "y": [-620, 520]},
 "robots": [{"id": "m1pro", "name": "Dobot M1 Pro", "kind": "scara", "base_mm": [0, 0], "base_deg": 0,
             "links_mm": [200, 200], "reach_mm": [175, 375], "status": "VERIFIED", "source": "..."},
            {"id": "nova2", "name": "Dobot Nova 2", "kind": "six_axis", "base_mm": [900, 0], "base_deg": 0,
             "reach_mm": [0, 625], "status": "ASSUMED", "source": "..."}],
 "conveyors": [{"id": "long_conveyor", "name": "Long conveyor", "rect_mm": {"x": [-300, 1200], "y": [-470, -190]},
                "flow_deg": 180, "carries": "box and lid", "status": "ASSUMED", "source": "..."}, "..."],
 "sensors": [{"id": "s1_nova", "name": "Box sensor at the Nova 2", "at_mm": [800, -490], "status": "ASSUMED", "source": "..."}, "..."],
 "zones": [{"id": "candy_pick", "name": "Candy pick area", "rect_mm": {"x": [545, 655], "y": [-150, -40]}, "status": "ASSUMED", "source": "..."}, "..."],
 "stations": {"nova2": {"park": [1100, 120, 300], "candy_pick": [600, -95, 80], "box_at_nova": [800, -330, 140]}, "m1pro": {"...": "..."}},
 "camera": {"id": "camera", "name": "RealSense D435", "view_mm": [[x, y], [x, y], [x, y], [x, y]], "height_mm": 760, "height_status": "CONFIRM"},
 "items": {"box": {"size_mm": [155, 120, 43], "status": "ASSUMED", "source": "..."}, "...": "..."},
 "io": [{"id": "m1pro.vacuum", "device": "m1pro", "robot": "m1pro", "kind": "DO", "channel": 1, "on_level": null, "status": "CONFIRM", "source": "..."}, "..."],
 "status_counts": {"VERIFIED": 3, "FROM PHOTO": 1, "ASSUMED": 12, "CONFIRM": 12},
 "notes": ["..."]}
```

The layout `v2_draft` (`cell.layout`) is a drawing of the cell: its distances were read from photos, not measured,
so most parts are `ASSUMED`, and its `io` rows stay `CONFIRM` (the I/O values the runs use are in
`live_config.json`).

- `rect_mm` is axis-aligned in the cell frame; `flow_deg` is the direction objects travel.
- Every robot, conveyor, sensor, zone, camera, item size and io row has `status` and `source`.
  `VERIFIED` and `FROM PHOTO` are drawn solid; `ASSUMED` and `CONFIRM` are drawn as unmeasured.
- A robot of kind `six_axis` has no `links_mm`; `reach_mm` is `[0, reach]`.
- `stations` are named tool positions `[x, y, z]` per robot (used by the preview and the mirror).

## Scene (one instant)

```json
{"source": {"kind": "replay", "label": "REPLAY of HARDWARE RUN 20261118_100236", "notes": ["positions between logged rows are drawn, not measured"]},
 "t_s": 12.3,
 "run": {"state": "PICK_PLACE", "step": "PICK_PLACE", "words": "Pick and place", "box": 1, "boxes": 1, "pause_reason": "", "fault": ""},
 "robots": {"m1pro": {"tool_mm": [198.4, -46.9, 71.8], "r_deg": -117.6, "joints_deg": [41.2, -109.3], "target_mm": [198.4, -46.9, 71.8],
                      "holding": null, "vacuum": "off", "action": "pick candy 1/2: red candy", "state": "OK", "old": false}},
 "conveyors": {"object_belt": {"running": false, "words": "stopped: the set is in the pick area", "state": "OK"}},
 "sensors": {"s1_box": {"active": null, "words": "not connected to this PC"}},
 "box": {"at_mm": [349.6, 38.7], "angle_deg": 0, "state": "open", "contents": ["candy"], "lid": "beside", "lid_at_mm": [333.3, 133.9]},
 "objects": [{"id": "candy_2", "type": "candy", "color": "red", "x_mm": 201.0, "y_mm": 20.5, "angle_deg": 89, "usable": true, "note": ""}]}
```

- `joints_deg`: a `scara` robot gives `[shoulder, elbow]` (the M1 Pro's own J1, J2); a `six_axis`
  robot gives six values, or `null` when only the tool position is known.
- `holding`: `null`, `"candy"`, `"card"` or `"lid"`. `vacuum`: `"on"`, `"off"`, `"unknown"`.
- `running`: `true`, `false`, or `null` when it cannot be known (then `words` says why).
- `state` values are the console's: `OK`, `WARN`, `FAIL`, `UNKNOWN`, `NOT_OBSERVABLE`. `old` = stale data.
- `box.state`: `"open"`, `"closed"` or `"none"`; `box.lid`: `"beside"`, `"on"` or `"none"`.

## Timeline (replay and preview)

```json
{"name": "20261118_100236", "label": "REPLAY of HARDWARE RUN 20261118_100236", "kind": "replay",
 "banner": "# HARDWARE RUN; ...", "duration_s": 65.4, "layout": {"...": "resolved layout"},
 "tracks": {"run": [[0.0, {"state": "IDLE", "...": "..."}]],
            "robots.m1pro.pose": [[0.0, [197.6, 302.4, 189.7, -117.6]]],
            "robots.m1pro.joints": [[0.0, [82.27, -50.87]]],
            "robots.m1pro.target": [[0.0, null]],
            "robots.m1pro.holding": [[0.0, null]],
            "robots.m1pro.vacuum": [[0.0, "off"]],
            "robots.m1pro.action": [[0.0, ""]],
            "conveyors.object_belt": [[0.0, {"running": false, "words": "", "state": "OK"}]],
            "sensors.s1_box": [[0.0, {"active": null, "words": ""}]],
            "box": [[0.0, {"at_mm": null, "state": "none", "contents": [], "lid": "none", "lid_at_mm": null, "angle_deg": 0}]],
            "objects": [[0.0, []]]},
 "linear": ["robots.m1pro.pose", "robots.m1pro.joints"],
 "rows_read": 181, "rows_used": 77, "notes": ["..."]}
```

- A track is a list of `[t_s, value]`, times not decreasing. Tracks named in `linear` are
  interpolated between neighbours (number lists of equal length); every other track holds its
  last value. Before a track's first key its first value applies.
- `scene_at(timeline, t_s)` (Python, `timeline.py`) and `sceneAt(timeline, t)` (JS,
  `web/js/cell_scene.js`) must give the same scene; a test compares them.
- Robot tracks are `robots.<id>.pose` (`[x, y, z, r]`), `.joints`, `.target`, `.holding`,
  `.vacuum`, `.action`, `.state`; missing tracks give the defaults of the scene example.

## Routes

- `GET /api/cell` -> `{"layout": {...}, "scene": {...}}` (live).
- `GET /api/cell/replay/<log file name>` -> a timeline of that HARDWARE RUN log.
