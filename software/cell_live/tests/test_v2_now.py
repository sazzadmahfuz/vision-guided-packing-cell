"""What the gate list says the V2 cell reads right now (control/v2_now.py): each box sensor with the level entered
in Settings, and the items inside each pick area. No hardware: input bits and detections are given.

On 3 Dec 2026 the M1 Pro sensor's level was entered the wrong way round; with these lines that shows before Arm."""

from pathlib import Path
from types import SimpleNamespace

from cell_live.control.v2_now import TAKE_AWAY, WRONG_WAY, area_lines, sensor_lines
from cell_live.control.v2_service import V2RunService
from cell_live.tests.v2_fakes import AT_M1, AT_NOVA, Camera, Poller, VisionService, ready_config, robots, thing

WEB = Path(__file__).resolve().parents[1] / "web"


def said(lines):
    return [(line["title"], line["ok"], line["words"]) for line in lines]


def test_each_sensor_says_what_its_input_means_with_the_level_from_settings():
    assert said(sensor_lines(ready_config(), 0)) == [
        ("Box sensor at the Nova 2 now", True, "input 7 of the Nova 2 is OFF: it sees nothing"),
        ("Box sensor at the M1 Pro now", True, "input 8 of the Nova 2 is OFF: it sees nothing")]
    both = said(sensor_lines(ready_config(), AT_NOVA | AT_M1))
    assert both[0] == ("Box sensor at the Nova 2 now", True, f"input 7 of the Nova 2 is ON: it sees a box ({WRONG_WAY})")
    assert both[1] == ("Box sensor at the M1 Pro now", False, f"input 8 of the Nova 2 is ON: it sees a box ({WRONG_WAY}; {TAKE_AWAY})")


def test_a_level_entered_the_wrong_way_round_shows_as_a_box_that_is_not_there():
    """The cell on 3 Dec: nothing at the M1 Pro sensor, input 8 OFF, and 0 entered as 'sees a box'."""
    lines = said(sensor_lines(ready_config(v2__sensor_m1_active_value=0), 0))
    assert lines[1][1] is False and lines[1][2].startswith("input 8 of the Nova 2 is OFF: it sees a box (if nothing stands there")


def test_a_sensor_that_cannot_be_read_says_why():
    assert said(sensor_lines(ready_config(), None))[0] == ("Box sensor at the Nova 2 now", False, "not known: the Nova 2's inputs were not read yet")
    unset = said(sensor_lines(ready_config(v2__sensor_m1_di=None, v2__sensor_nova_active_value=None), 0))
    assert unset[0][2] == "input 7 of the Nova 2 is OFF; what that means is not entered (v2.sensor_nova_active_value)"
    assert unset[1] == ("Box sensor at the M1 Pro now", False, "not known: v2.sensor_m1_di is not set")


def test_each_pick_area_counts_its_own_items():
    seen = [thing("candy", 750), thing("candy", 650), thing("card", 400), thing("box", 800)]
    assert said(area_lines(ready_config(), seen, 2)) == [
        ("Candy area in the camera picture now", True, "1 of the 2 candy in the picture inside the area (u 700 to 900, v 100 to 300); the run waits for 2"),
        ("Card area in the camera picture now", True, "1 of the 1 card in the picture inside the area (u 300 to 500, v 100 to 300); the run waits for 1")]
    assert said(area_lines(ready_config(), None, 2))[0][1:] == (False, "no detections yet")
    assert said(area_lines(ready_config(v2__card_zone_u_min_px=None), seen, 2))[1][1:] == (False, "not entered yet (v2.card_zone_*_px)")


def test_the_gate_reply_carries_these_lines_and_they_never_block_arm(tmp_path):
    m1, _m1_net, nova, _nova_net = robots()
    poller = Poller(nova)
    poller.checks["nova_feedback"].last = (0.0, {"digital_inputs": AT_M1, "digital_outputs": 0})
    camera = Camera()
    camera.latest = ("frame", [thing("candy", 750)], 0.0)
    service = V2RunService(ready_config(), m1, poller, out_dir=tmp_path, vision_service=VisionService(camera))
    gate = service.gate({"hand_on_estop": True, "boxes": 1})
    assert gate["ok"] and [line["title"] for line in gate["cell"]] == [
        "Box sensor at the Nova 2 now", "Box sensor at the M1 Pro now", "Candy area in the camera picture now", "Card area in the camera picture now"]
    assert gate["cell"][1]["ok"] is False and "it sees a box" in gate["cell"][1]["words"]  # a line to read, not a refusal
    assert service.arm({"hand_on_estop": True, "boxes": 1})["armed"]
    poller.checks["nova_feedback"] = SimpleNamespace(link=nova, last=(0.0, "no route to host"))  # the check failed: no bits
    assert "not known" in service.gate({"hand_on_estop": True, "boxes": 1})["cell"][0]["words"]


def test_the_run_screen_uses_the_title_the_backend_sends():
    run_js = (WEB / "js" / "run.js").read_text(encoding="utf-8")
    assert "part.title || `${part.name} in the camera picture now`" in run_js  # the V1 cell's lines keep their words
