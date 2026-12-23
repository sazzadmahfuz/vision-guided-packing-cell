"""tools/print_marks.py: the sheets are well-formed SVG at real size and hold each robot's code."""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from cell_live.adapters.tool_mark import MARK_CELLS, MARK_IDS
from tools import print_marks

SVG = "{http://www.w3.org/2000/svg}"


@pytest.mark.parametrize("robot", sorted(MARK_IDS))
def test_a_sheet_is_in_millimetres_and_draws_the_code_cell_by_cell(robot):
    root = ET.fromstring(print_marks.sheet(robot))
    assert root.get("width").endswith("mm") and root.get("height").endswith("mm")
    assert root.get("viewBox") == f"0 0 {root.get('width')[:-2]} {root.get('height')[:-2]}"  # one unit of the drawing is 1 mm
    rects = root.findall(f"{SVG}rect")
    black = [rect for rect in rects if rect.get("fill") == "black"]
    assert len(black) == 1 and float(black[0].get("width")) == float(black[0].get("height")) == 40.0
    white_cells = [rect for rect in rects if rect.get("fill") == "white" and float(rect.get("width")) == pytest.approx(40.0 / 6, abs=1e-3)]
    assert len(white_cells) == sum(line.count("1") for line in MARK_CELLS[MARK_IDS[robot]])
    left, top = float(black[0].get("x")), float(black[0].get("y"))
    for cell in white_cells:  # every white cell lies inside the black square, off its edge cells
        assert left + 40.0 / 6 - 1e-3 <= float(cell.get("x")) <= left + 40.0 - 2 * 40.0 / 6 + 1e-3
        assert top + 40.0 / 6 - 1e-3 <= float(cell.get("y")) <= top + 40.0 - 2 * 40.0 / 6 + 1e-3
    lines = root.findall(f"{SVG}line")
    assert float(lines[0].get("x2")) - float(lines[0].get("x1")) == pytest.approx(50.0)
    words = " ".join(text.text for text in root.findall(f"{SVG}text"))
    assert f"code {MARK_IDS[robot]}, 40 mm wide" in words and "must measure 50 mm" in words and print_marks.NAMES[robot] in words


def test_the_sheets_kept_in_the_repo_are_what_the_tool_writes():
    kept = Path(print_marks.__file__).resolve().parents[1] / "cell_live" / "calibration" / "marks"
    files = sorted(kept.glob("tool_mark_*.svg"))
    assert [file.name for file in files] == ["tool_mark_m1_code11_40mm.svg", "tool_mark_nova_code22_40mm.svg"]
    for file, robot in zip(files, ("m1", "nova")):
        assert file.read_text(encoding="utf-8").replace("\r\n", "\n") == print_marks.sheet(robot)


def test_the_tool_writes_one_sheet_per_robot(tmp_path, capsys):
    assert print_marks.main(["--out", str(tmp_path / "marks")]) == 0
    assert sorted(file.name for file in (tmp_path / "marks").iterdir()) == ["tool_mark_m1_code11_40mm.svg", "tool_mark_nova_code22_40mm.svg"]
    assert "Print at 100 %" in capsys.readouterr().out
