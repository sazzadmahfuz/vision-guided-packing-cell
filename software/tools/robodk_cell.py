"""The whole cell in RoboDK from the command line: a HARDWARE RUN log played again, or the V2 cycle preview.

    python -m tools.robodk_cell replay --log ../testing/live_runs/20261118_100236.csv [--speed 2] [--fps 2]
    python -m tools.robodk_cell v2-preview [--fault NAME] [--operator retry]
    both:  --port 20500  --host 127.0.0.1  --library DIR  --layout v1|v2_draft  --call-gap 0.12  --keep | --close-station
           --snapshot DIR --at 12,30,50     one picture at each of those times of the run, no real-time play

Run it from software/. RoboDK must be open already: this tool never starts it, never opens or saves a station file,
and builds its own station "cell mirror (not saved)" from the layout of the Cell view. A replay is labelled
ROBODK MIRROR (real data played again); the preview is labelled ROBODK SIMULATION, assumed parameters. Nothing is sent
to a real robot: joints are only set on RoboDK's models, in simulate mode.

RoboDK's Free licence limits API calls and then closes the connection. The tool therefore leaves a gap between two
calls (--call-gap), sends only what changed, and stops when the connection is cut; it does not connect again.
Exit codes: 0 done, 2 a wrong argument or a missing part, 3 RoboDK does not answer on the port, 4 RoboDK cut the connection.
"""

from __future__ import annotations

import argparse
import csv
import math
import struct
import sys
import time
from pathlib import Path
from typing import Any, Callable

from cell_live.adapters.robodk_mirror import LIBRARY_DIR, REAL_KINDS, RoboDKMirror
from cell_live.analysis.run_times import read_rows
from cell_live.cellview.arm import arm_from_layout
from cell_live.cellview.layout import LAYOUT_NAMES, LayoutError, load_layout
from cell_live.cellview.preview import timeline_from_v2
from cell_live.cellview.replay import timeline_from_log
from cell_live.cellview.timeline import scene_at
from cell_live.control.arm_reach import arm_reach_from
from cell_live.live_config import LiveConfigError, load_live_config
from cell_sim.v2_cycle import load_v2_config, run_box

EXIT_OK, EXIT_INPUT, EXIT_NO_ROBODK, EXIT_CUT = 0, 2, 3, 4
MIN_PICTURE_PX = 200  # a hidden RoboDK window gives its 3D view 81 x 81 px (seen 2 Dec 2026): no picture of the cell
MAX_FPS = 2.0  # pushes per second: more would only use up the API calls the Free licence allows
INPUT_PROBLEMS = (OSError, ValueError, KeyError, LayoutError, LiveConfigError, csv.Error)


def replay_timeline(log: Path, layout_name: str) -> dict[str, Any]:
    """One run log of testing/live_runs as a timeline (cellview/replay.py), on the layout it is drawn on."""
    config = load_live_config()
    layout = load_layout(layout_name, config)
    banner, rows = read_rows(log)
    return timeline_from_log(layout, log.stem, banner, rows, arm_reach_from(config) or arm_from_layout(layout))


def preview_timeline(layout_name: str, fault: str | None, operator: tuple[str, ...]) -> dict[str, Any]:
    """One box of the V2 cycle model as a timeline (SIMULATION, assumed parameters)."""
    return timeline_from_v2(load_layout(layout_name, load_live_config()), run_box(load_v2_config(), fault, operator))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m tools.robodk_cell", description="Show the whole cell in a RoboDK that is "
                                     "already open. Nothing is sent to a real robot; RoboDK is never started from here.")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--host", default="127.0.0.1", help="where RoboDK's API listens (default: this PC)")
    common.add_argument("--port", type=int, default=20500, help="RoboDK's API port (default 20500)")
    common.add_argument("--library", type=Path, default=LIBRARY_DIR, help="folder with Dobot-M1.robot and Dobot-Nova-2.robot")
    common.add_argument("--layout", choices=LAYOUT_NAMES, help="default: v1 for a replay, v2_draft for the preview")
    common.add_argument("--snapshot", type=Path, metavar="DIR", help="save one picture per time of --at there, then stop")
    common.add_argument("--at", default="", metavar="T,T,T", help="times of the run in seconds for --snapshot, e.g. 12,30,50")
    common.add_argument("--call-gap", type=float, default=0.12, help="seconds between two API calls (default 0.12)")
    common.add_argument("--speed", type=float, default=2.0, help="seconds of the run per second of play (default 2)")
    common.add_argument("--fps", type=float, default=MAX_FPS, help=f"pushes per second (default and most: {MAX_FPS:g})")
    station = common.add_mutually_exclusive_group()
    station.add_argument("--keep", action="store_true", help="leave the station open in RoboDK at the end (the default)")
    station.add_argument("--close-station", action="store_true", help="close the mirror's own station at the end, unsaved")
    commands = parser.add_subparsers(dest="command", required=True)
    replay = commands.add_parser("replay", parents=[common], help="play a HARDWARE RUN log again (ROBODK MIRROR)")
    replay.add_argument("--log", type=Path, required=True, help="a run log, e.g. ../testing/live_runs/20261118_100236.csv")
    preview = commands.add_parser("v2-preview", parents=[common], help="one box of the V2 cycle model (ROBODK SIMULATION)")
    preview.add_argument("--fault", help="a failure to inject (python -m cell_sim.v2_cycle --list-faults)")
    preview.add_argument("--operator", default="", help="the operator's choices at the stops, in order, e.g. retry")
    return parser


def tool_errors_mm(mirror: RoboDKMirror, scene: dict[str, Any]) -> dict[str, float]:
    """A check of the picture: how far the tool of each RoboDK robot (RoboDK's forward kinematics of the joints that
    were set, one API call per robot) is from the tool point of the scene, in mm."""
    errors: dict[str, float] = {}
    for robot_id, part in mirror.station.robots.items():
        tool, joints = (scene.get("robots", {}).get(robot_id) or {}).get("tool_mm"), mirror.joints.get(robot_id)
        if tool and joints and not mirror.pace.cut:
            try:
                reached = mirror.pace.call(part.item.SolveFK, joints).Pos()
            except Exception:  # the connection was cut, or RoboDK did not take the call: no check for this robot
                continue
            errors[robot_id] = math.dist(part.in_cell(reached), tool)
    return errors


def take_pictures(mirror: RoboDKMirror, timeline: dict[str, Any], times_s: list[float], folder: Path, say: Callable[[str], None]) -> None:
    """The scene at each time, one picture each. The file name begins with the label of what it shows."""
    start = "ROBODK_MIRROR" if timeline.get("kind") in REAL_KINDS else "ROBODK_SIMULATION_assumed_parameters"
    for t_s in times_s:
        scene = scene_at(timeline, t_s)
        result = mirror.push(scene)
        if result["cut"]:
            return
        path = folder / f"{start}_{timeline.get('name', 'cell')}_t{t_s:06.1f}s.png"
        picture = "NO picture (RoboDK did not write the file)"
        if mirror.snapshot(path):
            head = path.read_bytes()[:24]  # a PNG file says its size in bytes 16 to 23
            width_px, height_px = struct.unpack(">II", head[16:24]) if head[1:4] == b"PNG" and len(head) == 24 else (0, 0)
            picture = f"picture {path} ({width_px} x {height_px} px)" + (
                ": TOO SMALL to show the cell, RoboDK's 3D view has no size (a hidden RoboDK window?)" if width_px < MIN_PICTURE_PX else "")
        errors = ", ".join(f"{robot} tool {error:.2f} mm from the scene's" for robot, error in tool_errors_mm(mirror, scene).items())
        say(f"t = {t_s:g} s: pushed with {result['sent']} API calls; {errors or 'no tool check'}; {picture}")


def play(mirror: RoboDKMirror, timeline: dict[str, Any], speed: float, fps: float, clock: Callable[[], float],
         sleep: Callable[[float], None]) -> None:
    """Real-time play: the scene at the time that has passed, at most MAX_FPS pushes per second, until the end or a cut."""
    period_s, began_s, end_s = 1.0 / min(max(fps, 0.05), MAX_FPS), clock(), float(timeline.get("duration_s", 0.0))
    while True:
        tick_s = clock()
        t_s = min((tick_s - began_s) * max(speed, 0.01), end_s)
        if mirror.push(scene_at(timeline, t_s))["cut"] or t_s >= end_s:
            return
        if period_s - (clock() - tick_s) > 0:
            sleep(period_s - (clock() - tick_s))


def main(argv: list[str] | None = None, make_mirror: Callable[..., RoboDKMirror] = RoboDKMirror, say: Callable[[str], None] = print,
         clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(sys.argv[1:] if argv is None else argv)
        times_s = [float(part) for part in args.at.split(",") if part.strip()]
        if bool(args.snapshot) != bool(times_s):
            parser.error("--snapshot DIR and --at T,T,T go together")
    except SystemExit as stop:  # argparse has printed what is wrong
        return EXIT_OK if stop.code == 0 else EXIT_INPUT
    except ValueError:
        say(f"--at takes times in seconds with commas between them, e.g. 12,30,50; got {args.at!r}")
        return EXIT_INPUT
    try:
        if args.command == "replay":
            timeline = replay_timeline(args.log, args.layout or "v1")
        else:
            timeline = preview_timeline(args.layout or "v2_draft", args.fault, tuple(part for part in args.operator.split(",") if part))
    except INPUT_PROBLEMS as error:
        say(f"no scenes: {type(error).__name__}: {error}")
        return EXIT_INPUT
    mirror = make_mirror(host=args.host, port=args.port, library_dir=args.library, call_gap_s=args.call_gap)
    began_s = clock()
    if not mirror.connect():
        say(f"not connected: {mirror.status()['words']}")
        return EXIT_CUT if mirror.status()["cut"] else EXIT_NO_ROBODK
    say(f"connected: RoboDK answers on {mirror.host}:{mirror.port}; simulate mode is set; RoboDK was not started from here")
    if not mirror.show_layout(timeline["layout"]):
        status = mirror.status()
        say(f"station not built: {status['words']}")
        mirror.close()
        return EXIT_CUT if status["cut"] else EXIT_INPUT
    say(f"station built: layout {timeline['layout'].get('name')}, {mirror.station.calls} API calls, {clock() - began_s:.0f} s; "
        + "; ".join(mirror.station.notes))
    if times_s:
        take_pictures(mirror, timeline, times_s, args.snapshot, say)
    else:
        play(mirror, timeline, args.speed, args.fps, clock, sleep)
    status = mirror.status()
    say(f"pushes: {status['pushes']} scenes of {status['label'] or timeline.get('label')}; {status['calls']} API calls in all, "
        f"{clock() - began_s:.0f} s" + "".join(f"; {note}" for note in status["clamped"] + status["problems"]))
    if status["cut"]:
        say(f"cut: {status['words']}")
        mirror.close()
        return EXIT_CUT
    mirror.close(keep_station=not args.close_station)
    say("done: the station " + ("was closed, not saved" if args.close_station else '"cell mirror (not saved)" stays open in RoboDK; it is not saved'))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
