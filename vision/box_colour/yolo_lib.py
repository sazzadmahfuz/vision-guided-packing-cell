"""
yolo_lib.py - week 3: the trained YOLO model finds cards and candies.

Used by 13_yolo_detect.py and 14_pick_and_place.py (you do not run it directly).

Pipeline:  camera picture -> YOLO (class + box + score) -> centre of the box
           -> calibration (pixels -> robot X/Y) -> choose what goes in the box.

Each detected object is a dict:
    type   "card" / "candy"         (class name from the model)
    conf   0..1                      (model confidence)
    box    (x1, y1, x2, y2) pixels
    u, v   centre in pixels
    color  main colour of the object (e.g. "red") - used for "different colours"
    edge   True if the box touches the picture border (maybe cut off -> not picked)
    x_robot, y_robot, reachable      (only when calibrated)
"""

import os

import cv2
import numpy as np

import vision_lib as vl

CODE_DIR = vl.VISION_DIR
DATASET_DIR = os.path.abspath(os.path.join(CODE_DIR, "..", "dataset"))
MODELS_DIR = os.path.abspath(os.path.join(CODE_DIR, "..", "models"))

# colours used to draw each class (BGR)
CLASS_COLORS = [(0, 200, 255), (255, 120, 0), (0, 220, 0), (200, 0, 200), (0, 0, 255), (255, 255, 0)]


def class_names(settings=None):
    settings = settings or vl.load_settings()
    return settings.get("yolo", {}).get("classes", ["card", "candy"])


def model_path(settings=None):
    settings = settings or vl.load_settings()
    p = settings.get("yolo", {}).get("model", "models/best.pt")
    if not os.path.isabs(p):
        p = os.path.abspath(os.path.join(CODE_DIR, "..", p))
    return p


def load_model(settings=None):
    """Load the trained model (models/best.pt). Needs:  pip install ultralytics"""
    try:
        from ultralytics import YOLO
    except ImportError:
        raise SystemExit("YOLO is not installed. Run:  pip install ultralytics")
    p = model_path(settings)
    if not os.path.exists(p):
        raise SystemExit(f"No trained model at {p}\nTrain one first:  python 12_train.py")
    return YOLO(p)


# ---------------------------------------------------------------------------
# Main colour of an object (for the "different colours in one box" rule)
# ---------------------------------------------------------------------------
HUE_NAMES = [(8, "red"), (22, "orange"), (35, "yellow"), (85, "green"),
             (100, "cyan"), (130, "blue"), (150, "purple"), (172, "pink"), (180, "red")]


def dominant_color(frame, box):
    """Name of the most common colour inside the middle of the box.
    Dark pixels (the black belt) are ignored."""
    x1, y1, x2, y2 = [int(round(c)) for c in box]
    w, h = x2 - x1, y2 - y1
    # middle 60 % of the box: less belt, less shadow
    crop = frame[max(0, y1 + int(0.2 * h)):max(0, y2 - int(0.2 * h)),
                 max(0, x1 + int(0.2 * w)):max(0, x2 - int(0.2 * w))]
    if crop.size == 0:
        return "unknown"
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    bright = hsv[hsv[:, 2] > 60]
    if len(bright) < 20:
        return "black"
    colourful = bright[bright[:, 1] > 50]
    if len(colourful) < 0.25 * len(bright):
        return "white"
    hist = np.bincount(colourful[:, 0], minlength=180)
    hue = int(np.argmax(np.convolve(hist, np.ones(7), mode="same")))
    for limit, name in HUE_NAMES:
        if hue < limit:
            return name
    return "red"


# Boxes and lids: colour from the EDGE RING (walls / lid rim), not the middle: the inside
# of an open box is white or full of candies, the middle of a lid is its picture (Santa = red
# on the green lid). Hue ranges measured on the 4 box types of 10 Dec (59 of 59 right).
BOX_HUES = [("red", 0, 10), ("green", 45, 95), ("blue", 96, 125), ("pink", 126, 170), ("red", 171, 180)]
BOX_COLOURS = ("green", "blue", "pink", "red")


def box_color(frame, box, s_min=15, v_min=18, ring=0.18):
    """Colour name of a box or lid ("green", "blue", "pink", "red" or "unknown") and the share
    of the ring pixels that voted for it. Low limits on saturation / brightness, because the
    green walls are dull and the blue box is dark navy."""
    x1, y1, x2, y2 = [int(round(c)) for c in box]
    H, W = frame.shape[:2]
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(W, x2), min(H, y2)
    reg = frame[y1:y2, x1:x2]
    if reg.size == 0 or min(reg.shape[:2]) < 8:
        return "unknown", 0.0
    hsv = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)
    t = max(3, int(ring * min(reg.shape[:2])))
    m = np.ones(reg.shape[:2], bool)
    m[t:-t, t:-t] = False
    px = hsv[m]
    px = px[(px[:, 1] >= s_min) & (px[:, 2] >= v_min)]
    if len(px) < 30:
        return "unknown", 0.0
    votes = {}
    for name, lo, hi in BOX_HUES:
        votes[name] = votes.get(name, 0) + int(((px[:, 0] >= lo) & (px[:, 0] <= hi)).sum())
    best = max(votes, key=votes.get)
    return best, round(votes[best] / max(1, sum(votes.values())), 2)


# ---------------------------------------------------------------------------
# Angle of an object (how crooked it lies)
# ---------------------------------------------------------------------------
def object_angle(frame, box, pad=12):
    """Angle of the object's LONG side in the picture, degrees (-90..90], 0 = along the
    picture's x axis. YOLO only gives a straight box, so inside that box GrabCut separates
    the object from the belt, and cv2.minAreaRect fits a turned rectangle around it.
    Returns (angle_deg, corner_points) or None. About 70 ms per object."""
    H, W = frame.shape[:2]
    x1, y1, x2, y2 = [int(round(c)) for c in box]
    X1, Y1, X2, Y2 = max(0, x1 - pad), max(0, y1 - pad), min(W, x2 + pad), min(H, y2 + pad)
    crop = frame[Y1:Y2, X1:X2]
    if crop.size == 0:
        return None
    s = min(1.0, 200.0 / max(crop.shape[:2]))          # small picture = fast
    small = cv2.resize(crop, None, fx=s, fy=s) if s < 1 else crop.copy()
    rect = (int((x1 - X1) * s), int((y1 - Y1) * s),
            max(2, int((x2 - x1) * s)), max(2, int((y2 - y1) * s)))
    mask = np.zeros(small.shape[:2], np.uint8)
    bgm, fgm = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(small, mask, rect, bgm, fgm, 4, cv2.GC_INIT_WITH_RECT)
    except cv2.error:
        return None
    m = ((mask == 1) | (mask == 3)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None
    (cx, cy), (w, h), a = cv2.minAreaRect(max(cnts, key=cv2.contourArea))
    pts = cv2.boxPoints(((cx, cy), (w, h), a)) / s + [X1, Y1]
    e1, e2 = pts[1] - pts[0], pts[2] - pts[1]
    long_side = e1 if np.hypot(*e1) >= np.hypot(*e2) else e2
    ang = float(np.degrees(np.arctan2(long_side[1], long_side[0])))
    return wrap90(ang), pts


def wrap90(a):
    """Angle of a LINE: a and a+180 are the same, so keep it in (-90, 90]."""
    while a <= -90:
        a += 180
    while a > 90:
        a -= 180
    return a


def add_angle(frame, o, H=None):
    """Adds o["angle_img"] (picture) and, when calibrated, o["angle_robot"]
    (direction of the long side in robot X/Y, degrees)."""
    r = object_angle(frame, o["box"])
    if r is None:
        return
    o["angle_img"], o["corners"] = round(r[0], 1), r[1]
    if H is not None:
        a = np.radians(r[0])
        x0, y0 = vl.pixel_to_robot(H, o["u"], o["v"])
        x1, y1 = vl.pixel_to_robot(H, o["u"] + 50 * np.cos(a), o["v"] + 50 * np.sin(a))
        o["angle_robot"] = round(wrap90(float(np.degrees(np.arctan2(y1 - y0, x1 - x0)))), 1)


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------
def detect(frame, model, settings, H=None, conf=None, src=None):
    """Run YOLO on one picture and return a list of object dicts.
    src = the camera (D435): then the 3D position comes from the depth picture."""
    y = settings.get("yolo", {})
    conf = y.get("conf", 0.5) if conf is None else conf
    res = model.predict(frame, conf=conf, imgsz=y.get("imgsz", 640), verbose=False)[0]
    names = res.names
    hgt, wid = frame.shape[:2]
    margin = 3
    objects = []
    for b in res.boxes:
        x1, y1, x2, y2 = [float(v) for v in b.xyxy[0].tolist()]
        o = {
            "type": names[int(b.cls)],
            "conf": round(float(b.conf), 2),
            "box": (x1, y1, x2, y2),
            "u": round((x1 + x2) / 2, 1),
            "v": round((y1 + y2) / 2, 1),
            "edge": x1 < margin or y1 < margin or x2 > wid - margin or y2 > hgt - margin,
        }
        if o["type"] in ("box", "lid"):
            o["color"], o["color_share"] = box_color(frame, o["box"])   # "green box", "red lid", ...
        else:
            o["color"] = dominant_color(frame, o["box"])
        add_robot_xy(o, settings, H)
        if src is not None and src.has_depth():
            add_robot_xyz(o, src, settings)
        objects.append(o)
    return objects


def add_robot_xy(o, settings, H):
    if H is None:
        return
    x, y = vl.pixel_to_robot(H, o["u"], o["v"])
    o["x_mm"], o["y_mm"] = round(x, 1), round(y, 1)
    if settings.get("robot"):
        xr, yr = vl.table_to_robot(x, y, settings)
        o["x_robot"], o["y_robot"] = round(xr, 1), round(yr, 1)
        o["reachable"] = vl.in_reach(xr, yr, settings)
        zone = _belt_zone()
        if zone and not (zone[0] <= xr <= zone[1] and zone[2] <= yr <= zone[3]):
            o["reachable"] = False       # not on the belt (e.g. the box on the other conveyor)
            o["off_belt"] = True


_ZONE = {}
_CAL3D = {}


# ---------------------------------------------------------------------------
# RealSense D435: 3D position and height of each object (from the depth picture)
# ---------------------------------------------------------------------------
ROBOTS = ("m1", "nova")


def calib3d(path=None, robot="m1"):
    """Camera -> robot transform made by 21_realsense_calibrate.py --robot <robot>
    (config/calib3d_<robot>.json; for the M1 Pro also the older calib3d.json). None if not done yet."""
    import realsense_lib as rsl
    paths = [path] if path else [os.path.join(vl.CONFIG_DIR, f"calib3d_{robot}.json")] + \
        ([os.path.join(vl.CONFIG_DIR, "calib3d.json")] if robot == "m1" else [])
    for p in paths:
        if p not in _CAL3D:
            _CAL3D[p] = rsl.load_calib(p)
        if _CAL3D[p] is not None:
            return _CAL3D[p]
    return None


def top_depth(depth, box, keep=0.5, pct=20):
    """Distance (mm) from the camera to the TOP of the object in box.
    Uses the middle part of the box (the edges see the belt) and the 20th percentile
    of the valid pixels (closest part = top surface, but not a single noisy pixel)."""
    x1, y1, x2, y2 = box
    cx, cy, w, h = (x1 + x2) / 2, (y1 + y2) / 2, (x2 - x1) * keep / 2, (y2 - y1) * keep / 2
    H, W = depth.shape[:2]
    a, b = max(0, int(cy - h)), min(H, int(cy + h) + 1)
    c, d = max(0, int(cx - w)), min(W, int(cx + w) + 1)
    patch = depth[a:b, c:d]
    vals = patch[patch > 0]
    if vals.size < 10:
        return None
    return float(np.percentile(vals, pct))


def add_robot_xyz(o, src, settings, cal=None):
    """With the D435: robot X, Y AND the height of the top of the object (z_top).
    Replaces the X/Y from the homography, because it is right at every height."""
    import realsense_lib as rsl
    cal = cal or calib3d()
    if cal is None or not src.has_depth():
        return False
    intr = src.intrinsics()
    z = top_depth(src.depth, o["box"])
    if z is None:
        o["no_depth"] = True
        return False
    cam = rsl.deproject(intr, o["u"], o["v"], z)
    o["cam_top"] = [round(float(c), 1) for c in cam]          # camera mm, the same for every robot
    o["xyz"] = {}                                              # the top point for each calibrated robot
    for name in ROBOTS:
        c = calib3d(robot=name)
        if c is not None:
            o["xyz"][name] = [round(float(v), 1) for v in rsl.cam_to_robot(c, cam)]
    p = rsl.cam_to_robot(cal, cam)
    o["depth_mm"] = round(z, 1)
    o["x_robot"], o["y_robot"], o["z_top"] = round(float(p[0]), 1), round(float(p[1]), 1), round(float(p[2]), 1)
    o["reachable"] = vl.in_reach(o["x_robot"], o["y_robot"], settings)
    o.pop("off_belt", None)
    zone = pick_zone_3d(settings, cal)
    if zone and not (zone[0] <= o["x_robot"] <= zone[1] and zone[2] <= o["y_robot"] <= zone[3]):
        o["reachable"] = False
        o["off_belt"] = True
    if "angle_img" in o:      # direction of the long side, measured at the same height
        a = np.radians(o["angle_img"])
        q = rsl.cam_to_robot(cal, rsl.deproject(intr, o["u"] + 50 * np.cos(a), o["v"] + 50 * np.sin(a), z))
        o["angle_robot"] = round(wrap90(float(np.degrees(np.arctan2(q[1] - p[1], q[0] - p[0])))), 1)
    return True


def robot_xyz(o, robot):
    """Top point of a detected object for one robot ("m1" or "nova"), or None."""
    return (o.get("xyz") or {}).get(robot)


# ---------------------------------------------------------------------------
# The box at a stop: where exactly it is, how it is turned, how high, what is inside
# ---------------------------------------------------------------------------
def box_geometry(box_o, src, robot="m1", cal=None, pad=0.15):
    """Box found by YOLO + the depth picture -> where to place things, for one robot.

    The sensor only stops the box roughly; this finds it exactly:
      - outline from the DEPTH (everything standing 10 mm or more above the belt around it),
        so the centre and angle are right even when the box is turned,
      - rim height (top of the box walls) and inside height (floor or what lies on it).
    Returns None when there is no calibration, no depth, or the outline is unclear
    (then the cell should PAUSE, not guess)."""
    import realsense_lib as rsl
    cal = cal or calib3d(robot=robot)
    if cal is None or not src.has_depth():
        return None
    d, intr = src.depth, src.intrinsics()
    H, W = d.shape[:2]
    x1, y1, x2, y2 = box_o["box"]
    pw, ph = (x2 - x1) * pad, (y2 - y1) * pad
    a, b = max(0, int(y1 - ph)), min(H, int(y2 + ph) + 1)
    c, e = max(0, int(x1 - pw)), min(W, int(x2 + pw) + 1)
    roi = d[a:b, c:e]
    valid = roi[roi > 0]
    if valid.size < 100:
        return None
    belt = float(np.percentile(valid, 95))                      # belt around the box = farthest
    mask = ((roi > 0) & (roi < belt - 10)).astype(np.uint8)
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None
    cnt = max(cnts, key=cv2.contourArea)
    if cv2.contourArea(cnt) < 0.3 * (x2 - x1) * (y2 - y1):
        return None
    (cu, cv_), (rw, rh), ang = cv2.minAreaRect(cnt)
    cu, cv_ = cu + c, cv_ + a
    if rw < rh:                                                  # direction of the LONG side
        ang, rw, rh = ang + 90, rh, rw
    # rim = the walls: ring just inside the outline; inside = the middle half
    full = np.zeros_like(mask)
    cv2.drawContours(full, [cnt], -1, 1, -1)
    inner = cv2.erode(full, np.ones((max(3, int(rh * 0.15)),) * 2, np.uint8))
    ring = (full > 0) & (inner == 0) & (roi > 0)
    if ring.sum() < 20:
        return None
    z_rim = float(np.percentile(roi[ring], 10))                 # top of the walls (closest)
    z_in = top_depth(d, (cu - rw / 4, cv_ - rh / 4, cu + rw / 4, cv_ + rh / 4), keep=1.0)
    if z_in is None:
        return None
    t = np.radians(ang)
    cam_c = rsl.deproject(intr, cu, cv_, z_rim)
    cam_a = rsl.deproject(intr, cu + 50 * np.cos(t), cv_ + 50 * np.sin(t), z_rim)
    pc, pa = rsl.cam_to_robot(cal, cam_c), rsl.cam_to_robot(cal, cam_a)
    p_in = rsl.cam_to_robot(cal, rsl.deproject(intr, cu, cv_, z_in))
    mm_per_px = float(np.linalg.norm(rsl.deproject(intr, cu + 1, cv_, z_rim) - cam_c))
    return {"robot": robot, "x": round(float(pc[0]), 1), "y": round(float(pc[1]), 1),
            "angle": round(wrap90(float(np.degrees(np.arctan2(pa[1] - pc[1], pa[0] - pc[0])))), 1),
            "z_rim": round(float(pc[2]), 1), "z_inside": round(float(p_in[2]), 1),
            "size_mm": [round(rw * mm_per_px, 1), round(rh * mm_per_px, 1)],
            "pixel": [round(cu, 1), round(cv_, 1)], "angle_img": round(float(ang), 1)}


def box_place_points(geo, settings, what):
    """Where the robot puts each thing into the box found by box_geometry().
    what: "candy1", "candy2" (side by side along the long side), "card" (middle, on top),
          "lid" (middle, on the rim). Returns (x, y, z, angle) in that robot's coordinates,
    or None for the lid when the box is overfull (what is inside sticks out above the rim).

    Works for boxes of DIFFERENT SIZES AND HEIGHTS, because everything comes from the box
    as the camera measures it now:
      - candy gap = candy_gap_mm, but at most candy_gap_frac x the box length (small box),
      - card / candy height = what is inside now + place_clear_mm,
      - lid height = the measured rim + lid_top_mm.
    Safety limits: never lower than 2 mm above what is inside, never higher than the robot's
    travel height - 5 mm (settings robot.travel_z for the M1 Pro, nova.travel_z for the Nova 2)."""
    r = settings.get("robot", {})
    clear, lid_top = r.get("place_clear_mm", 15.0), r.get("lid_top_mm", 3.0)
    gap = r.get("candy_gap_mm", 50.0)
    length = (geo.get("size_mm") or [None])[0]
    if length:                                        # small box: candies closer together
        gap = min(gap, r.get("candy_gap_frac", 0.4) * length)
    block = settings.get("nova", {}) if geo.get("robot") == "nova" else r
    travel = block.get("travel_z")
    if what == "lid":
        if geo["z_inside"] > geo["z_rim"] + 3:          # overfull: the lid would not close
            return None
        z = geo["z_rim"] + lid_top
    else:
        z = max(geo["z_inside"] + clear, geo["z_inside"] + 2)
        if geo.get("source") == "taught" and what == "card":
            z += r.get("candies_in_box_mm", 15.0)     # taught inside = empty floor; the candies are already in
    if travel is not None:
        z = min(z, travel - 5)
    t = np.radians(geo["angle"])
    ux, uy = np.cos(t), np.sin(t)                                   # along the long side
    off = {"candy1": -gap / 2, "candy2": gap / 2, "card": 0.0, "lid": 0.0}[what]
    return (round(float(geo["x"] + off * ux), 1), round(float(geo["y"] + off * uy), 1), round(float(z), 1), geo["angle"])


def pixel_to_robot_at_z(cal, intr, u, v, z_robot):
    """Without depth: where the camera ray through pixel (u, v) meets the robot height z_robot.
    Camera point = s * (x_n, y_n, 1); robot = R @ cam + t; solve robot z = z_robot for s."""
    R, t = np.asarray(cal["R"], float), np.asarray(cal["t"], float)
    d = np.array([(u - intr["cx"]) / intr["fx"], (v - intr["cy"]) / intr["fy"], 1.0])
    rd = R @ d
    if abs(rd[2]) < 1e-9:
        return None
    s = (z_robot - t[2]) / rd[2]
    if s <= 0:
        return None
    return R @ (s * d) + t


def taught_box_heights(settings, colour, robot):
    """Plan B heights for a box colour, taught with keys b / i in 21_realsense_calibrate.py:
    settings box_types.<colour>.<robot> = {"rim_z": .., "inside_z": ..}. None if not taught."""
    t = ((settings.get("box_types") or {}).get(colour) or {}).get(robot) or {}
    if t.get("rim_z") is None or t.get("inside_z") is None:
        return None
    return float(t["rim_z"]), float(t["inside_z"])


def box_geometry_any(box_o, src, settings, robot="m1", frame=None, cal=None, intr=None):
    """The box for placing, with PLAN B:
      1. depth works -> box_geometry() (measured rim / inside, real outline and angle);
      2. depth fails -> the TAUGHT heights of this box colour, X/Y from the camera ray at the
         taught rim height, angle from the picture (angle_img) or 0. geo["source"] says which.
    Returns None when neither works (the cell pauses)."""
    cal = cal or calib3d(robot=robot)
    if cal is None:
        return None
    geo = box_geometry(box_o, src, robot=robot, cal=cal) if src is not None and src.has_depth() else None
    if geo is not None:
        geo["source"] = "depth"
        geo["color"] = box_o.get("color")
        return geo
    colour = box_o.get("color")
    if colour in (None, "unknown") and frame is not None:
        colour = box_color(frame, box_o["box"])[0]
    th = taught_box_heights(settings, colour, robot)
    if th is None:
        return None
    rim, inside = th
    intr = intr or (src.intrinsics() if src is not None else None) or cal.get("intrinsics")
    if intr is None:
        return None
    u, v = box_o.get("u"), box_o.get("v")
    if u is None:
        x1, y1, x2, y2 = box_o["box"]
        u, v = (x1 + x2) / 2, (y1 + y2) / 2
    pc = pixel_to_robot_at_z(cal, intr, u, v, rim)
    if pc is None:
        return None
    ang = 0.0
    if "angle_img" in box_o:
        a = np.radians(box_o["angle_img"])
        pa = pixel_to_robot_at_z(cal, intr, u + 50 * np.cos(a), v + 50 * np.sin(a), rim)
        if pa is not None:
            ang = wrap90(float(np.degrees(np.arctan2(pa[1] - pc[1], pa[0] - pc[0]))))
    x1, y1, x2, y2 = box_o["box"]
    p1 = pixel_to_robot_at_z(cal, intr, x1, v, rim)
    p2 = pixel_to_robot_at_z(cal, intr, x2, v, rim)
    length = float(np.linalg.norm(np.subtract(p1, p2))) if p1 is not None and p2 is not None else None
    return {"robot": robot, "x": round(float(pc[0]), 1), "y": round(float(pc[1]), 1), "angle": round(ang, 1),
            "z_rim": rim, "z_inside": inside, "size_mm": [round(length, 1) if length else None, None],
            "source": "taught", "color": colour}


def pick_zone_3d(settings, cal, margin=20):
    """Pick area in robot X/Y: settings robot.pick_area [xmin, xmax, ymin, ymax],
    otherwise the area of the crosses used for the 3D calibration + margin."""
    pa = (settings.get("robot") or {}).get("pick_area")
    if pa:
        return tuple(pa)
    pts = cal.get("robot_points_mm") or []
    if len(pts) < 4:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs) - margin, max(xs) + margin, min(ys) - margin, max(ys) + margin)


def measured_pick_z(o, settings, kind=None):
    """Pick height for the robot from the measured top of the object.
    Returns None when there is no measurement (then the taught height is used).
    Safety: never lower than the belt (taught heights - 5 mm) and never above travel."""
    if o.get("z_top") is None:
        return None
    r = settings["robot"]
    z = o["z_top"] - r.get("pick_press_mm", 2.0)
    if kind == "lid":
        floor = r.get("lid_pick_z", r["travel_z"]) - 15     # the box belt is not calibrated as "belt"
    else:
        taught = [t for t in list((r.get("pick_z_by_type") or {}).values()) + [r.get("pick_z")] if t is not None]
        floor = r.get("belt_z", min(taught) - 5 if taught else None)
    if floor is not None:
        z = max(z, floor)
    z = min(z, r["travel_z"] - 5)
    return round(z, 1)


def _belt_zone(margin=20):
    """Pick area = the area of the calibration crosses + margin (mm), in robot X/Y.
    Objects outside it (the box, things on the other conveyor) are never picked."""
    if "z" not in _ZONE:
        cal = vl.load_json(vl.homography_file(), {})
        pts = cal.get("robot_points") if cal.get("frame") == "robot" else None
        if pts and len(pts) >= 4:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            _ZONE["z"] = (min(xs) - margin, max(xs) + margin, min(ys) - margin, max(ys) + margin)
        else:
            _ZONE["z"] = None
    return _ZONE["z"]


def detect_stable(src, model, settings, H=None, frames=8, min_seen=0.6, angles=True):
    """Detect on several pictures; keep objects found in most of them and use
    the MEDIAN centre (removes flicker). Returns (last_frame, objects)."""
    n = frames if src.image is None else 1
    per_frame, frame = [], None
    for _ in range(n):
        frame = src.read()
        per_frame.append(detect(frame, model, settings, H))
    tracks = []
    max_dist = 0.05 * frame.shape[1]
    for objs in per_frame:
        for o in objs:
            best = None
            for t in tracks:
                r = t[-1]
                if r["type"] == o["type"]:
                    d = np.hypot(r["u"] - o["u"], r["v"] - o["v"])
                    if d < max_dist and (best is None or d < best[0]):
                        best = (d, t)
            if best:
                best[1].append(o)
            else:
                tracks.append([o])
    objects = []
    for t in tracks:
        seen = len(t) / float(n)
        if seen < min_seen:
            continue
        u = float(np.median([o["u"] for o in t]))
        v = float(np.median([o["v"] for o in t]))
        o = dict(min(t, key=lambda k: (k["u"] - u) ** 2 + (k["v"] - v) ** 2))
        o["u"], o["v"], o["seen"] = round(u, 1), round(v, 1), round(seen, 2)
        o["conf"] = round(float(np.median([k["conf"] for k in t])), 2)
        add_robot_xy(o, settings, H)
        if angles:
            add_angle(frame, o, H)
        if hasattr(src, "has_depth") and src.has_depth():
            add_robot_xyz(o, src, settings)    # D435: real 3D position + height
        objects.append(o)
    objects.sort(key=lambda o: (round(o["v"] / 40), o["u"]))
    return frame, objects


# ---------------------------------------------------------------------------
# What goes into the box
# ---------------------------------------------------------------------------
def usable(o):
    return not o.get("edge") and o.get("reachable", True)


def next_pick(objects, placed, settings):
    """Choose the next object to pick.
    placed = list of objects already put in the box (dicts with type/color).
    Returns (object or None, message)."""
    want = settings.get("box_contents", {"card": 2, "candy": 2})
    diff = settings.get("require_different_colors", True)
    missing = []
    for kind, n in want.items():
        done = [p for p in placed if p["type"] == kind]
        if len(done) >= n:
            continue
        used_colors = {p["color"] for p in done}
        cands = [o for o in objects if o["type"] == kind and usable(o)]
        if diff:
            cands = [o for o in cands if o["color"] not in used_colors]
        if cands:
            return max(cands, key=lambda o: o["conf"]), f"{kind} {len(done) + 1}/{n}"
        missing.append(f"{n - len(done)} more {kind}(s)"
                       + (f" (colour not {sorted(used_colors)})" if diff and used_colors else ""))
    if not missing:
        return None, "box complete"
    return None, "need " + " and ".join(missing) + " - put them in the camera view, inside the robot reach"


def box_complete(placed, settings):
    want = settings.get("box_contents", {"card": 2, "candy": 2})
    return all(sum(p["type"] == k for p in placed) >= n for k, n in want.items())


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------
def summarize(objects):
    from collections import Counter
    c = Counter(o["type"] for o in objects if not o.get("edge"))
    text = "   ".join(f"{k}: {v}" for k, v in sorted(c.items())) or "nothing found"
    e = sum(1 for o in objects if o.get("edge"))
    if e:
        text += f"   at edge: {e}"
    return text


def draw(frame, objects, settings, H=None, highlight=None):
    out = frame.copy()
    names = class_names(settings)
    if H is not None and settings.get("robot"):
        try:
            vl.draw_reach(out, H, settings)
        except Exception:
            pass
    for o in objects:
        idx = names.index(o["type"]) if o["type"] in names else len(names)
        col = CLASS_COLORS[idx % len(CLASS_COLORS)]
        if o.get("edge") or not o.get("reachable", True):
            col = (140, 140, 140)
        x1, y1, x2, y2 = [int(c) for c in o["box"]]
        th = (4 if o is highlight else 2) * max(1, out.shape[0] // 700)   # thicker on big photos
        cv2.rectangle(out, (x1, y1), (x2, y2), col, th)
        cv2.drawMarker(out, (int(o["u"]), int(o["v"])), col, cv2.MARKER_CROSS, 14, 2)
        label = f'{o["type"]} {o["conf"]:.2f} {o["color"]}'
        if "corners" in o:                       # the turned rectangle and its angle
            cv2.polylines(out, [np.int32(o["corners"])], True, (0, 255, 255), max(1, th // 2))
            label += f' {o["angle_img"]:.0f}deg'
        if "x_robot" in o:
            label += f' ({o["x_robot"]:.0f},{o["y_robot"]:.0f})'
            if o.get("off_belt"):
                label += " NOT ON BELT"
            elif not o["reachable"]:
                label += " OUT OF REACH"
        if o.get("edge"):
            label += " EDGE"
        vl._put_label(out, label, (x1 + 2, max(15, y1 - 6)), col)
    vl._put_label(out, summarize(objects), (10, 22), (255, 255, 255))
    return out
