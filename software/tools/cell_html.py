"""Stand-alone HTML files of the Cell view: the V2 cycle preview and a replay of one HARDWARE RUN log.

    python -m tools.cell_html v2-preview --out DIR [--fault NAME] [--operator retry] [--shots 14,24,45]
    python -m tools.cell_html replay --log PATH --out DIR [--shots 12,30,50] [--theme dark] [--window 1280,720]

One file holds everything: the console's own style sheets and the Cell view's three drawing files (inlined
unchanged, only the word "export" removed) plus one timeline. Open it in a browser; #t=30&play=1 starts at 30 s.
The preview is SIMULATION, assumed parameters: it comes from the model cell_sim/v2_cycle.py and says so in a
fixed banner, in its title and in its file name. It is never part of the hardware console.
A replay shows a recorded run: positions between logged rows are drawn, not measured.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
from pathlib import Path

from cell_live.analysis.run_times import read_rows
from cell_live.cellview.arm import arm_from_layout
from cell_live.cellview.layout import load_layout
from cell_live.cellview.preview import timeline_from_v2
from cell_live.cellview.replay import timeline_from_log
from cell_live.live_config import load_live_config
from cell_sim.v2_cycle import load_v2_config, run_box

from .console_screens import find_browser

WEB = Path(__file__).resolve().parents[1] / "cell_live" / "web"
STYLE_FILES = ("theme.css", "type.css", "status.css", "controls.css", "layout.css", "cell.css")
LEAF_FILES = ("cell_scene.js", "cell_draw.js", "cell_player.js")
PAGE_STYLE = """
html, body { margin: 0; padding: 0; }
body { display: block; height: auto; }
.own-banner { position: sticky; top: 0; z-index: 5; padding: 8px 18px; background: var(--badge); color: var(--badge-text); font-weight: 800; }
.own-banner small { display: block; font-weight: 600; }
.own-page { padding: 10px 18px 14px; }
.own-page .cell { height: calc(100vh - 86px); }
.own-page .cell-source:empty { display: none; }
"""
GLUE = """
const params = new URLSearchParams(location.hash.slice(1));
document.documentElement.dataset.theme = params.get("theme") || "light";
const host = document.getElementById("stage");
host.dataset.kind = TIMELINE.kind;
const stage = mountStage(host, { geo: { toScreen, heading, textDeg, scaraPoints, corners } });
stage.setLayout(TIMELINE.layout);
stage.setBanner(TIMELINE.label);
const parts = TIMELINE.layout.robots.map((p) => ["robots", p]).concat(TIMELINE.layout.conveyors.map((p) => ["conveyors", p]),
  TIMELINE.layout.sensors.map((p) => ["sensors", p]));
function line(kind, now) {
  if (!now) return "";
  if (kind === "robots") return (now.action || "parked") + (now.holding ? "; holds the " + now.holding : "");
  if (kind === "conveyors") return now.words || (now.running === true ? "running" : now.running === false ? "stopped" : "not known");
  return now.words || (now.active === true ? "ON" : now.active === false ? "OFF" : "not known");
}
const esc = (words) => String(words).replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
const player = mountPlayer(document.getElementById("player"), { onTime: (t) => {
  const scene = travelAt(TIMELINE, t);
  stage.draw(scene);
  const run = scene.run || {};
  document.getElementById("word").textContent = run.words || run.state || "";
  document.getElementById("boxes").textContent = run.boxes ? "Box " + run.box + " of " + run.boxes : "";
  document.getElementById("reason").textContent = run.fault || run.pause_reason || "";
  document.getElementById("devices").innerHTML = parts.map(([kind, part]) =>
    '<li class="cell-dev"><div class="cell-dev-head"><strong>' + esc(part.name) + "</strong></div><p>" + esc(line(kind, (scene[kind] || {})[part.id])) + "</p></li>").join("");
} });
player.load(TIMELINE);
player.seek(Number(params.get("t")) || 0);
if (params.get("play") === "1") player.play();
"""


def styles() -> str:
    """The console's style sheets, with the local font files inlined so the one file needs nothing else."""
    def inline(match: re.Match) -> str:
        data = (WEB / "assets" / "fonts" / match.group(1)).read_bytes()
        return f'url("data:font/woff2;base64,{base64.b64encode(data).decode()}")'

    sheets = [(WEB / "css" / name).read_text(encoding="utf-8") for name in STYLE_FILES]
    return "\n".join(re.sub(r'url\("/web/assets/fonts/([^"]+)"\)', inline, sheet) for sheet in sheets)


def leaf_code() -> str:
    """The Cell view's drawing files as plain scripts: the same text, without the word "export"."""
    code = "\n".join(re.sub(r"^export ", "", (WEB / "js" / name).read_text(encoding="utf-8"), flags=re.MULTILINE) for name in LEAF_FILES)
    if re.search(r"^\s*import\s", code, flags=re.MULTILINE):
        raise ValueError("a Cell view drawing file imports something: it can no longer be inlined")
    return code


def page(timeline: dict, banner: str, note: str) -> str:
    title = f"{banner} (Cell view, stand-alone file)"
    data = json.dumps(timeline).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang="en" data-theme="light">
<head><meta charset="utf-8"><title>{title}</title>
<style>{styles()}</style><style>{PAGE_STYLE}</style></head>
<body data-screen="cell">
<div class="own-banner">{banner}<small>{note}</small></div>
<div class="own-page"><div class="cell">
  <div class="cell-head"><div class="cell-state"><div class="cell-word display" id="word"></div></div>
    <span class="cell-boxes num" id="boxes"></span><span class="cell-source" id="reason"></span></div>
  <div class="cell-main"><div class="cell-view"><div id="stage"></div></div><aside class="cell-side"><ul class="cell-devices" id="devices"></ul></aside></div>
  <div id="player"></div>
</div></div>
<script>
const TIMELINE = {data};
{leaf_code()}
{GLUE}
</script>
</body></html>
"""


def preview(fault: str | None, operator: tuple[str, ...]) -> tuple[str, str]:
    """(file stem, html) of the V2 cycle preview."""
    run = run_box(load_v2_config(), fault=fault, operator=operator)
    timeline = timeline_from_v2(load_layout("v2_draft", load_live_config()), run)
    case = "one box, nothing goes wrong" if fault is None else f"failure '{fault}'" + (f", then {', '.join(operator)}" if operator else "")
    note = (f"V2 cycle model of cell_sim, {case}: result \"{run.result}\" after {run.total_s:.1f} s. DRAFT layout, not measured. "
            "Not the cell and not a hardware result.")
    stem = "cell_v2_preview" + (f"_{fault}" if fault else "") + "_SIMULATION"
    return stem, page(timeline, timeline["label"], note)


def replay(log: Path) -> tuple[str, str]:
    """(file stem, html) of one HARDWARE RUN log."""
    banner, rows = read_rows(log)
    layout = load_layout("v1", load_live_config())
    timeline = timeline_from_log(layout, log.stem, banner, rows, arm_from_layout(layout))
    note = (f"Recorded run {log.name}: {timeline['rows_used']} of {timeline['rows_read']} log rows are shown. "
            "The arm is drawn along the commanded points; positions between logged rows are drawn, not measured.")
    return f"cell_replay_{log.stem}", page(timeline, timeline["label"], note)


def take_pictures(html: Path, times_s: list[float], window_px: tuple[int, int], theme: str) -> list[Path]:
    """One PNG per time with a headless browser; the file name carries the time."""
    browser = find_browser()
    if browser is None:
        print("no browser found for the pictures (Edge or Chrome)", file=sys.stderr)
        return []
    made = []
    for time_s in times_s:
        out = html.with_name(f"{html.stem}_t{time_s:g}s_{theme}.png")
        subprocess.run([str(browser), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                        f"--user-data-dir={html.parent / '_browser_profile'}", f"--window-size={window_px[0]},{window_px[1]}",
                        "--timeout=6000", "--virtual-time-budget=2500", f"--screenshot={out}",
                        f"{html.resolve().as_uri()}#t={time_s:g}&play=0&theme={theme}"], capture_output=True, timeout=90)
        if out.is_file():
            made.append(out)
    return made


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stand-alone Cell view files: the V2 preview (SIMULATION) or a replay of a run log.")
    parser.add_argument("what", choices=("v2-preview", "replay"))
    parser.add_argument("--out", required=True, help="folder for the file")
    parser.add_argument("--log", help="replay: path of a HARDWARE RUN log (.csv)")
    parser.add_argument("--fault", help="v2-preview: a failure name of cell_sim/v2_faults.py")
    parser.add_argument("--operator", default="", help="v2-preview: operator actions after the failure, e.g. retry")
    parser.add_argument("--shots", default="", help="also take pictures at these times in s, e.g. 12,30,50")
    parser.add_argument("--window", default="1280,720", help="picture size in px")
    parser.add_argument("--theme", default="light", choices=("light", "dark"))
    args = parser.parse_args(argv)
    if args.what == "replay":
        if not args.log or not Path(args.log).is_file():
            print("replay needs --log with an existing run log", file=sys.stderr)
            return 1
        stem, html = replay(Path(args.log))
    else:
        try:
            stem, html = preview(args.fault, tuple(part for part in args.operator.split(",") if part))
        except (KeyError, ValueError) as error:
            print(f"v2-preview: {error}", file=sys.stderr)
            return 1
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{stem}.html"
    target.write_text(html, encoding="utf-8")
    print(f"wrote {target} ({len(html) // 1024} kB)")
    if args.shots:
        width, height = (int(part) for part in args.window.split(","))
        for picture in take_pictures(target, [float(part) for part in args.shots.split(",")], (width, height), args.theme):
            print(f"wrote {picture}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
