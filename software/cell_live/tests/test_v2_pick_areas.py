"""The pick areas of the V2 run: the part of the camera picture, at the end of each small belt, in which the run
counts that belt's items. One reader of the settings (v2_cell.pick_zones) serves the run, the camera picture and
the Vision screen, so what the operator sees is what the run uses. No camera, no robot."""

from pathlib import Path
from types import SimpleNamespace

from cell_live.config_store import LAB_FIELDS
from cell_live.control.overlay import AREA_BGR, draw_pick_zones
from cell_live.control.vision_v2 import v2_reply
from cell_live.tests.cellview_fakes import cell_config
from cell_live.tests.v2_fakes import ready_config, thing
from cell_live.v2_cell import ZONE_EDGES, ZONE_KINDS, pick_zones

WEB = Path(__file__).resolve().parents[1] / "web"


class Drawing:
    """Stand-in for cv2: what was drawn."""

    FONT_HERSHEY_SIMPLEX = 0

    def __init__(self):
        self.rectangles, self.texts = [], []

    def rectangle(self, picture, top_left, bottom_right, colour, width):
        self.rectangles.append((top_left, bottom_right, colour))

    def putText(self, picture, words, at, font, scale, colour, width):  # noqa: N802 (the name cv2 has)
        self.texts.append(words)


def test_the_areas_come_from_the_settings_and_are_missing_until_all_four_edges_are_entered():
    assert pick_zones(ready_config()) == {"candy": (700.0, 100.0, 900.0, 300.0), "card": (300.0, 100.0, 500.0, 300.0)}
    assert pick_zones(ready_config(v2__card_zone_u_max_px=None)) == {"candy": (700.0, 100.0, 900.0, 300.0), "card": None}
    assert pick_zones(cell_config(cell__layout="v1")) == {}  # the V1 cell has its own pick area, in robot mm
    for kind in ZONE_KINDS:
        for edge in ZONE_EDGES:
            assert LAB_FIELDS[f"v2.{kind}_zone_{edge}_px"][0] == "int"  # entered on the Settings screen


def test_the_camera_picture_shows_each_area_that_is_set():
    cv2 = Drawing()
    assert draw_pick_zones(cv2, "picture", pick_zones(ready_config(v2__card_zone_u_max_px=None))) == "picture"
    assert cv2.rectangles == [((700, 100), (900, 300), AREA_BGR)] and cv2.texts == ["candy area"]
    nothing = Drawing()
    draw_pick_zones(nothing, "picture", {})
    assert nothing.rectangles == []
    source = (Path(__file__).resolve().parents[1] / "control" / "vision_service.py").read_text(encoding="utf-8")
    assert "draw_pick_zones(cv2, picture, pick_zones(self.config))" in source  # on the picture every screen shows


def reply_for(config, objects):
    rows = [{"type": one["type"], "conf": one["conf"], "color": "red", "edge": one["edge"]} for one in objects]
    summary = {"state": "OK", "reason": "", "source": "live", "counts": {}, "detections": rows, "camera": {"width_px": 1280}}
    session = SimpleNamespace(latest=("frame", objects, 0.0), source=lambda: None)
    return v2_reply(SimpleNamespace(config=config, session=session), summary)


def test_the_vision_screen_says_where_each_item_is_and_whether_the_run_would_count_it():
    seen = [thing("candy", 750), thing("candy", 650), thing("candy", 760, edge=True), thing("card", 400), thing("box", 100)]
    reply = reply_for(ready_config(), seen)
    assert [(row["u"], row["v"], row["area"]) for row in reply["detections"]] == [
        (750.0, 200.0, "inside"), (650.0, 200.0, "outside"), (760.0, 200.0, "outside"), (400.0, 200.0, "inside"), (100.0, 200.0, "")]
    assert reply["zones"] == {"candy": (700.0, 100.0, 900.0, 300.0), "card": (300.0, 100.0, 500.0, 300.0)}
    unset = reply_for(ready_config(v2__candy_zone_u_min_px=None), seen)
    assert [row["area"] for row in unset["detections"]] == ["area not set"] * 3 + ["inside", ""]


def test_the_table_has_the_columns_the_gate_points_to():
    from cell_live.control.v2_gate import ZONE_HINT

    page = (WEB / "js" / "vision.js").read_text(encoding="utf-8")
    assert '"u, v (px)", "pick area"' in page and "row.area || \"\"" in page
    assert "read its u and v on the Vision screen" in ZONE_HINT
