"""Stand-alone Cell view files (tools/cell_html.py): one file, clearly labelled, nothing loaded from outside."""

import re
from pathlib import Path

import pytest

from tools import cell_html

FIXTURE_LOG = Path(cell_html.WEB).parent / "tests" / "data" / "run_log_fixture.csv"


@pytest.fixture(scope="module")
def preview():
    return cell_html.preview(None, ())


def test_the_preview_says_simulation_in_its_name_title_and_banner(preview):
    stem, html = preview
    assert stem == "cell_v2_preview_SIMULATION"
    assert "<title>SIMULATION, assumed parameters: V2 cycle preview" in html
    assert 'class="own-banner">SIMULATION, assumed parameters' in html
    assert "Not the cell and not a hardware result." in html and "DRAFT layout, not measured" in html


def test_the_file_needs_nothing_from_outside_and_holds_the_drawing_files_unchanged(preview):
    _stem, html = preview
    assert not re.findall(r"https?://", html)  # no CDN, no web font, no link
    assert "/web/assets/fonts/" not in html and "data:font/woff2;base64," in html
    script = html[html.index("<script>"):]
    assert not re.search(r"^\s*(import|export)\s", script, flags=re.MULTILINE)
    for name in cell_html.LEAF_FILES:
        first_function = re.search(r"^export (function \w+)", (cell_html.WEB / "js" / name).read_text(encoding="utf-8"), flags=re.MULTILINE).group(1)
        assert first_function in script, name
    assert "const TIMELINE = {" in script and '"kind": "preview"' in script


def test_a_failure_goes_into_the_name_and_the_note():
    stem, html = cell_html.preview("candy_missing", ("retry",))
    assert stem == "cell_v2_preview_candy_missing_SIMULATION"
    assert "failure 'candy_missing', then retry" in html and "SIMULATION, assumed parameters" in html


def test_a_replay_names_its_log_and_says_what_is_drawn():
    stem, html = cell_html.replay(FIXTURE_LOG)
    assert stem == "cell_replay_run_log_fixture"
    assert "positions between logged rows are drawn, not measured" in html
    assert "SIMULATION" not in html[:html.index("<script>")]  # a replay is never labelled as the preview
    assert '"kind": "replay"' in html
    shown, read = (int(number) for number in re.search(r"(\d+) of (\d+) log rows are shown", html).groups())
    assert read > 40 and shown > 20  # the fixture log really is in the file, not an empty timeline
    assert float(re.search(r'"duration_s": ([\d.]+)', html).group(1)) > 10


def test_the_command_writes_one_file_and_refuses_bad_input(tmp_path, capsys):
    assert cell_html.main(["v2-preview", "--out", str(tmp_path)]) == 0
    assert [path.name for path in tmp_path.iterdir()] == ["cell_v2_preview_SIMULATION.html"]
    assert cell_html.main(["replay", "--out", str(tmp_path)]) == 1  # no log given
    assert cell_html.main(["replay", "--out", str(tmp_path), "--log", str(tmp_path / "missing.csv")]) == 1
    assert cell_html.main(["v2-preview", "--out", str(tmp_path), "--fault", "no_such_failure"]) == 1
    assert "replay needs --log" in capsys.readouterr().err


def test_the_tool_is_under_300_lines():
    assert Path(cell_html.__file__).read_text(encoding="utf-8").count("\n") < 300
