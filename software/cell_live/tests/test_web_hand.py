"""The Run screen's "Arms by hand" panel (web/js/v2_hand.js, web/css/hand.css): its files against the console's rules.
The page only asks: Home and Jog go to the backend with the operator's switch, a pad key is one press of at most what
the backend allows, and every key is locked in viewer mode. No browser and no hardware."""

import re
from pathlib import Path

from cell_live.api_routes import V2_HAND, V2_HAND_PRESS, V2_HAND_START
from cell_live.control import hand_presses, v2_hand

WEB = Path(__file__).resolve().parents[1] / "web"
PANEL = (WEB / "js" / "v2_hand.js").read_text(encoding="utf-8")
STYLE = (WEB / "css" / "hand.css").read_text(encoding="utf-8")
RUN = (WEB / "js" / "run.js").read_text(encoding="utf-8")


def test_every_key_of_the_panel_is_an_operator_key_and_only_asks_the_backend():
    assert PANEL.count('"data-operator": true') == 1 and PANEL.count('h("button"') == 1  # every button is made by key()
    assert set(re.findall(r'"(/api/[a-z/-]+)"', PANEL)) == {f"/api/run/{name}" for name in (V2_HAND, V2_HAND_START, V2_HAND_PRESS)}
    assert 'hand_on_estop: Boolean(handOnEstop())' in PANEL  # Home and Jog carry the switch of the Run settings, never a fixed true
    code = "\n".join(line for line in PANEL.splitlines() if not line.lstrip().startswith("//"))
    assert not re.search(r"hand_on_estop:\s*true", code) and "token" not in code  # the arm token never reaches the page
    for name in ("MovL", "MovJ", "EnableRobot", "SpeedFactor", "DOExecute", "ToolDO"):
        assert name not in PANEL  # no robot command is written on the page


def test_the_pad_offers_what_the_backend_offers_and_never_more_than_one_press_may_ask_for():
    steps = [int(value) for value in re.search(r'choice\("mm", "mm", \[([0-9, ]+)\]\)', PANEL).group(1).split(",")]
    turns = [int(value) for value in re.search(r'choice\("deg", "deg", \[([0-9, ]+)\]\)', PANEL).group(1).split(",")]
    assert tuple(steps) == hand_presses.STEPS_MM and tuple(turns) == hand_presses.STEPS_DEG
    assert max(steps) <= v2_hand.MAX_STEP_MM and max(turns) <= v2_hand.MAX_STEP_DEG
    first = re.search(r"const chosen = \{ mm: (\d+), deg: (\d+) \}", PANEL)
    assert int(first.group(1)) in steps and int(first.group(2)) in turns
    pad = re.search(r"const PAD = \[(.*)\];", PANEL).group(1)
    assert [axis for axis in re.findall(r'"([xy])", -?1\]', pad)] == ["y", "x", "y", "x"] and pad.count("-1]") == 2  # Y+, X+, Y-, X-
    for axis, unit in (("z", "mm"), ("r", "deg")):
        assert f'"{axis}", "{unit}"' in PANEL  # Z steps in mm, the tool's turn in deg
    assert 'press(card, { do: "done" })' in PANEL and 'press(card, { do: "home" })' in PANEL
    assert "if (busy) return;" in PANEL  # one press at a time: the next key waits for the answer


def test_the_run_screen_shows_the_panel_under_its_switch_and_stops_its_timer_when_left():
    assert 'import { armsByHand } from "./v2_hand.js";' in RUN and "armsByHand(() => inputs.handOnEstop)" in RUN
    assert 'h("div", { class: "run-stack" }, settings, hands.el)' in RUN and "hands.update();" in RUN and "hands.stop();" in RUN
    assert 'store.components.has("long_run")' in PANEL  # shown on the V2 cell only
    assert '<link rel="stylesheet" href="/web/css/hand.css">' in (WEB / "index.html").read_text(encoding="utf-8")


def test_the_panels_styles_use_the_themes_colours_and_draw_a_round_pad_of_four_keys():
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", STYLE)  # colours only as variables of css/theme.css
    theme = (WEB / "css" / "theme.css").read_text(encoding="utf-8")
    for name in set(re.findall(r"var\((--[a-z0-9-]+)\)", STYLE)):
        assert f"{name}:" in theme, name
    assert re.search(r"\.jog-pad \{[^}]*border-radius: 50%", STYLE) and STYLE.count("clip-path: polygon(50% 50%") == 4
    assert "animation" not in STYLE  # no idle motion
