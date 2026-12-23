# Vision

The vision files the console loads at run time. They are the team's own Python library and model, kept as they
were used on the cell; the console finds them through the settings in
[software/cell_live/live_config.json](../software/cell_live/live_config.json).

| Folder | Contents | Setting |
|---|---|---|
| `detection/` | `yolo_lib.py` (YOLO detection), `vision_lib.py` (pictures, settings), `robot_lib.py`, `14_pick_and_place.py` (its `straighten_turn` is used), `dobot_api.py` (Dobot's API, imported by `robot_lib.py`) | `choton.folder` |
| `detection/config/` | `settings.json`, `colors.json`, and `homography.json` (the 2D pixel-to-robot calibration checked by the console) | `calibration.file` |
| `detection/files/` | Dobot alarm texts, `alarm_controller.json` and `alarm_servo.json` | `dobot.alarm_files_dir` |
| `box_colour/` | `yolo_lib.py` with `box_color`, which reads the colour of a box or lid from the edge ring of its outline, and the `vision_lib.py` and `realsense_lib.py` it imports | `vision.box_colour_lib` |
| `box_colour/config/` | `settings.json` with the taught box rims (`box_types`) | read beside `vision.box_colour_lib` |
| `models/` | `best.pt`, the YOLO11n model | `vision.model_path` |
| `models/training/` | training curves, confusion matrix, `results.csv` and `training_log.txt` | |

`software/cell_live/adapters/choton.py` puts `detection/` on the import path, loads the three libraries and
hands `robot_lib` the console's own robot connection classes. `software/cell_live/adapters/box_colour.py` loads only
`box_color` from `box_colour/yolo_lib.py`, under a module name of its own. The 3D camera-to-robot calibrations are
not here: the console makes and keeps them in `software/cell_live/calibration/`.

## Model

YOLO11n, image size 640, four classes: card, candy, box, lid. Trained on 248 labelled pictures and validated on 57
(`models/training/training_log.txt`):

| Precision | Recall | mAP50 | mAP50-95 |
|---|---|---|---|
| 0.94 | 0.90 | 0.98 | 0.81 |

The console uses a confidence threshold of 0.45 (`vision.conf_limit`). The labelled training pictures are not
in this repository.
