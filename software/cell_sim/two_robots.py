"""Picks and lid time per box with the M1 Pro alone and with the M1 Pro and a Nova 2 at one box.
SIMULATION, assumed parameters: timing only. No robot code; nothing here connects to a robot.
Looks, object belt runs, box wait and release are not counted (report_lines says how long they took in V1).

    python -m cell_sim.two_robots                          (from software/; prints the times)
    python -m cell_sim.two_robots --out DIR              (also writes two_robots_SIMULATION.csv and .svg)

The M1 Pro pick and lid times are means of the V1 HARDWARE RUN logs (software/cell_sim/measured_step_times.csv);
every other input is ASSUMED in two_robots.json and swept in the CSV.
"""

from __future__ import annotations

import argparse
import csv
import io
import itertools
import json
import math
import sys
from dataclasses import dataclass, replace
from pathlib import Path

from .two_robots_svg import render_svg

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
DEFAULT_INPUTS_PATH = HERE / "two_robots.json"
CSV_BANNER = "# SIMULATION, assumed parameters"
OUT_NAME = "two_robots_SIMULATION"
M1, NOVA, ZONE = "M1 Pro", "Nova 2", "box zone"
STRATEGIES = ("m1_alone", "take_turns", "lock_over_box", "both_at_once_not_allowed")
PARKS = ("over_box_slot", "clear_of_box")
SWEPT = ("nova_pick_s", "over_box_share", "handover_s", "park_move_s")
LOCK_ORDER = ("candy", "card", "candy")
NOTES = {
    "m1_alone": "the V1 way: card, candy, candy and lid by the M1 Pro; built from the V1 means",
    "take_turns": "whole pick calls; needs the clear_of_box park pose (not chosen)",
    "lock_over_box": "needs split pick calls (a code change in the pick call) and the clear_of_box park pose (not chosen)",
    "both_at_once_not_allowed": "lower bound only: both robots over the box at once is NOT ALLOWED",
}
NOT_POSSIBLE = ("no time: every M1 Pro pick call begins and ends with a move above the box slot without asking whether "
                "the box zone is free (there is no lock), so the Nova 2 cannot be let in safely")


@dataclass(frozen=True)
class Inputs:
    m1_pick_s: float
    lid_s: float
    nova_pick_s: float
    over_box_share: float  # 0 to 1 of one pick and place
    handover_s: float
    park_move_s: float


@dataclass(frozen=True)
class Segment:
    lane: str  # M1, NOVA or ZONE
    start_s: float
    end_s: float
    text: str
    kind: str  # M1, NOVA, "away M1 Pro", "away Nova 2", "move", "wait", "handover", "not allowed"


def mean_2(values: list[float]) -> float:
    """Mean rounded to 0.01 s, like cell_live.analysis.run_times.mean."""
    return round(sum(values) / len(values), 2)


def measured_means(csv_path: Path, runs: list[str]) -> tuple[float, float, int, list[float]]:
    """(mean pick s, mean lid s, number of picks, rest_s) of the named runs in the run-times CSV. rest_s: each box's
    working time outside its picks and lid (looks, object belt runs, box wait, release) in s, 0.1 s, smallest first."""
    with open(csv_path, encoding="utf-8", newline="") as file:
        rows = [row for row in csv.DictReader(file) if row["run"] in runs]
    if sorted(row["run"] for row in rows) != sorted(runs):
        raise ValueError(f"{csv_path} does not hold every run of {runs}")
    box_picks_s = [[float(value) for value in row["picks_s"].split()] for row in rows]
    lids_s = [float(row["lid_s"]) for row in rows]
    rest_s = sorted(round(float(row["working_s"]) - sum(picks) - lid_s, 1)
                    for row, picks, lid_s in zip(rows, box_picks_s, lids_s))
    picks_s = [value for picks in box_picks_s for value in picks]
    return mean_2(picks_s), mean_2(lids_s), len(picks_s), rest_s


def load_inputs(path: Path = DEFAULT_INPUTS_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def default_inputs(spec: dict, set_name: str) -> Inputs:
    pick_s, lid_s, _, _ = measured_means(REPO_ROOT / spec["measured"]["csv"], spec["measured"]["sets"][set_name]["runs"])
    nova_s = spec["nova_pick_s"]["value"]
    return Inputs(pick_s, lid_s, pick_s if nova_s is None else nova_s, spec["over_box_share"]["value"],
                  spec["handover_s"]["value"], spec["park_move_s"]["value"])


def m1_alone(i: Inputs) -> tuple[float, list[Segment]]:
    segments = [Segment(M1, n * i.m1_pick_s, (n + 1) * i.m1_pick_s, item, M1) for n, item in enumerate(("card", "candy", "candy"))]
    total_s = 3 * i.m1_pick_s + i.lid_s
    segments.append(Segment(M1, 3 * i.m1_pick_s, total_s, "lid", M1))
    segments.append(Segment(ZONE, 0.0, total_s, "M1 Pro: each pick starts and ends above the box slot", M1))
    return total_s, segments


def take_turns(i: Inputs) -> tuple[float, list[Segment]]:
    pick_s, nova_s, park_s, hand_s = i.m1_pick_s, i.nova_pick_s, i.park_move_s, i.handover_s
    nova_in_s = pick_s + park_s + hand_s
    nova_out_s = nova_in_s + 2 * nova_s + park_s
    lid_in_s = nova_out_s + hand_s
    total_s = lid_in_s + i.lid_s
    return total_s, [
        Segment(M1, 0.0, pick_s, "card", M1), Segment(M1, pick_s, pick_s + park_s, "park", "move"),
        Segment(M1, pick_s + park_s, lid_in_s, "parked", "wait"), Segment(M1, lid_in_s, total_s, "lid", M1),
        Segment(NOVA, 0.0, nova_in_s, "parked", "wait"), Segment(NOVA, nova_in_s, nova_in_s + nova_s, "candy", NOVA),
        Segment(NOVA, nova_in_s + nova_s, nova_in_s + 2 * nova_s, "candy", NOVA),
        Segment(NOVA, nova_in_s + 2 * nova_s, nova_out_s, "park", "move"), Segment(NOVA, nova_out_s, total_s, "parked", "wait"),
        Segment(ZONE, 0.0, pick_s + park_s, "M1 Pro", M1), Segment(ZONE, pick_s + park_s, nova_in_s, "handover", "handover"),
        Segment(ZONE, nova_in_s, nova_out_s, "Nova 2", NOVA), Segment(ZONE, nova_out_s, lid_in_s, "handover", "handover"),
        Segment(ZONE, lid_in_s, total_s, "M1 Pro lid", M1),
    ]


def lock_over_box(i: Inputs, order: tuple[str, ...] = LOCK_ORDER) -> tuple[float, list[Segment]]:
    """One robot in the box zone at a time; each pick = a part away from the box, then the over-box share."""
    free_s = {M1: 0.0, NOVA: 0.0}
    zone_free_s, holder, segments = 0.0, None, []

    def enter_zone(robot: str, ready_s: float) -> float:
        handover = holder not in (None, robot)
        enter_s = max(ready_s, zone_free_s + (i.handover_s if handover else 0.0))
        if handover and i.handover_s > 0:
            segments.append(Segment(ZONE, zone_free_s, zone_free_s + i.handover_s, "handover", "handover"))
        if enter_s > ready_s:
            segments.append(Segment(robot, ready_s, enter_s, "wait", "wait"))
        return enter_s

    for item in order:
        robot, pick_s = (NOVA, i.nova_pick_s) if item == "candy" else (M1, i.m1_pick_s)
        ready_s = free_s[robot] + (1 - i.over_box_share) * pick_s
        segments.append(Segment(robot, free_s[robot], ready_s, item, "away " + robot))
        enter_s = enter_zone(robot, ready_s)
        zone_free_s, holder = enter_s + i.over_box_share * pick_s, robot
        segments.append(Segment(robot, enter_s, zone_free_s, "in box", robot))
        segments.append(Segment(ZONE, enter_s, zone_free_s, robot, robot))
        free_s[robot] = zone_free_s
    lid_in_s = enter_zone(M1, free_s[M1])
    total_s = lid_in_s + i.lid_s
    segments += [Segment(M1, lid_in_s, total_s, "lid", M1), Segment(ZONE, lid_in_s, total_s, "M1 Pro lid", M1)]
    return total_s, segments


def both_at_once(i: Inputs) -> tuple[float, list[Segment]]:
    items_done_s = max(i.m1_pick_s, 2 * i.nova_pick_s)
    total_s = items_done_s + i.lid_s
    return total_s, [
        Segment(M1, 0.0, i.m1_pick_s, "card", M1), Segment(NOVA, 0.0, i.nova_pick_s, "candy", NOVA),
        Segment(NOVA, i.nova_pick_s, 2 * i.nova_pick_s, "candy", NOVA),
        Segment(ZONE, 0.0, items_done_s, "both robots over the box at once: NOT ALLOWED", "not allowed"),
        Segment(M1, items_done_s, total_s, "lid", M1), Segment(ZONE, items_done_s, total_s, "M1 Pro lid", M1),
    ]


MODELS = {"m1_alone": m1_alone, "take_turns": take_turns, "lock_over_box": lock_over_box,
          "both_at_once_not_allowed": both_at_once}


def box_time(strategy: str, park: str, i: Inputs) -> tuple[float | None, list[Segment]]:
    """(s of picks and lid per box, timeline); None when the park pose makes the strategy impossible."""
    if park == "over_box_slot" and strategy != "m1_alone":
        return None, []
    return MODELS[strategy](i)


def break_even_nova_pick_s(i: Inputs) -> float:
    """Nova 2 pick time at which take_turns equals m1_alone: 3p + lid = p + 2n + lid + 2 park + 2 handover."""
    return i.m1_pick_s - i.park_move_s - i.handover_s


def sweep_grid(spec: dict, base: Inputs) -> list[Inputs]:
    """Every combination of the swept values (with the measured pick and lid of base)."""
    values = [spec[name]["sweep"] for name in SWEPT]
    return [replace(base, **dict(zip(SWEPT, combo))) for combo in itertools.product(*values)]


CSV_COLUMNS = ("measured_set", "park", "strategy", "varied", "m1_pick_s", "lid_s", *SWEPT, "pick_lid_s",
               "against_m1_alone_s", "allowed", "note")


def csv_rows(spec: dict, bases: dict[str, Inputs]) -> list[dict[str, str]]:
    rows = []
    for set_name, base in bases.items():
        cases = [("default", base)]
        cases += [(name, replace(base, **{name: value})) for name in SWEPT for value in spec[name]["sweep"]]
        for park in PARKS:
            for varied, inputs in cases if park == "clear_of_box" else cases[:1]:
                alone_s = m1_alone(inputs)[0]
                for strategy in STRATEGIES:
                    pick_lid_s, _ = box_time(strategy, park, inputs)
                    rows.append({
                        "measured_set": set_name, "park": park, "strategy": strategy, "varied": varied,
                        "m1_pick_s": f"{inputs.m1_pick_s:.2f}", "lid_s": f"{inputs.lid_s:.2f}",
                        **{name: f"{getattr(inputs, name):.2f}" for name in SWEPT},
                        "pick_lid_s": "" if pick_lid_s is None else f"{pick_lid_s:.2f}",
                        "against_m1_alone_s": "" if pick_lid_s is None else f"{pick_lid_s - alone_s:+.2f}",
                        "allowed": "no" if strategy == "both_at_once_not_allowed" or pick_lid_s is None else "yes",
                        "note": NOT_POSSIBLE if pick_lid_s is None else NOTES[strategy],
                    })
    return rows


def csv_text(rows: list[dict[str, str]]) -> str:
    out = io.StringIO()
    out.write(CSV_BANNER + "\n")
    writer = csv.DictWriter(out, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def report_lines(spec: dict, set_name: str, i: Inputs) -> list[str]:
    _, _, picks, rest_s = measured_means(REPO_ROOT / spec["measured"]["csv"], spec["measured"]["sets"][set_name]["runs"])
    rest = f"{rest_s[0]:.1f} s" if rest_s[0] == rest_s[-1] else f"{rest_s[0]:.1f} to {rest_s[-1]:.1f} s"
    alone_s = m1_alone(i)[0]
    same = " (= the M1 Pro pick)" if i.nova_pick_s == i.m1_pick_s else ""
    lines = [
        "assumed parameters, timing only: no robot was moved, no Nova 2 motion was run",
        f"measured ({spec['measured']['csv']}, set {set_name}, {picks} picks): M1 Pro pick {i.m1_pick_s:.2f} s, lid {i.lid_s:.2f} s",
        f"ASSUMED: Nova 2 pick {i.nova_pick_s:.2f} s{same}, over-box share {i.over_box_share:.2f}, "
        f"handover {i.handover_s:.2f} s, park move {i.park_move_s:.2f} s",
        f"only picks and lid are counted; looks, object belt runs, box wait and release are not ({rest} of each "
        "box's working time in these runs)",
    ]
    for park in PARKS:
        lines.append("park over_box_slot (349.6, 38.7, z 174.1 mm, used in V1):" if park == "over_box_slot" else
                     "park clear_of_box (NOT CHOSEN: parking there needs the user's request and the teacher's approval):")
        for strategy in STRATEGIES:
            box_s, _ = box_time(strategy, park, i)
            text = NOT_POSSIBLE if box_s is None else f"{box_s:.2f} s of picks and lid ({box_s - alone_s:+.2f} s against m1_alone)"
            lines.append(f"  {strategy}: {text}")
    lines.append(f"take_turns is faster than m1_alone only if a Nova 2 pick takes under {break_even_nova_pick_s(i):.2f} s")
    lines.append("lock_over_box " + NOTES["lock_over_box"])
    return lines


def svg_panels(i: Inputs) -> list[tuple[str, float, list[Segment]]]:
    alone_s = m1_alone(i)[0]
    panels = []
    for strategy in STRATEGIES:
        box_s, segments = box_time(strategy, "clear_of_box", i)
        against = "" if strategy == "m1_alone" else f", {box_s - alone_s:+.2f} s against m1_alone"
        note = NOTES[strategy]
        panels.append((f"{strategy}: {box_s:.2f} s{against}. {note[0].upper()}{note[1:]}", box_s, segments))
    return panels


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m cell_sim.two_robots",
                                     description="Two-robot picks and lid time per box (SIMULATION, assumed parameters; timing only).")
    parser.add_argument("--inputs", type=Path, default=DEFAULT_INPUTS_PATH, help="path to two_robots.json")
    parser.add_argument("--out", type=Path, help="folder for two_robots_SIMULATION.csv and .svg (default: print only)")
    parser.add_argument("--set", dest="set_name", default="four_full_boxes", help="measured set in two_robots.json")
    parser.add_argument("--nova-pick-s", type=float, help="ASSUMED Nova 2 pick and place in s (default: the M1 Pro pick)")
    parser.add_argument("--share", type=float, help="ASSUMED over-box share of a pick, 0 to 1")
    parser.add_argument("--handover-s", type=float, help="ASSUMED box-zone handover in s")
    parser.add_argument("--park-move-s", type=float, help="ASSUMED move to the clear_of_box park in s")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(sys.argv[1:] if argv is None else argv)
    spec = load_inputs(args.inputs)
    if args.set_name not in spec["measured"]["sets"]:
        print(f"[SIMULATION] unknown set {args.set_name}; sets: {', '.join(spec['measured']['sets'])}", file=sys.stderr)
        return 1
    changes = {"nova_pick_s": args.nova_pick_s, "over_box_share": args.share, "handover_s": args.handover_s,
               "park_move_s": args.park_move_s}
    changes = {name: value for name, value in changes.items() if value is not None}
    bad = [value for value in changes.values() if not math.isfinite(value) or value < 0]
    if bad or not 0 < changes.get("over_box_share", 0.5) <= 1:
        print("[SIMULATION] times must be finite and 0 s or more, and --share from 0 (excluded) to 1", file=sys.stderr)
        return 1
    bases = {name: replace(default_inputs(spec, name), **changes) for name in spec["measured"]["sets"]}
    chosen = bases[args.set_name]
    for line in report_lines(spec, args.set_name, chosen):
        print(f"[SIMULATION] {line}")
    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        csv_path, svg_path = args.out / f"{OUT_NAME}.csv", args.out / f"{OUT_NAME}.svg"
        csv_path.write_text(csv_text(csv_rows(spec, bases)), encoding="utf-8", newline="")
        svg_path.write_text(render_svg(svg_panels(chosen), report_lines(spec, args.set_name, chosen)[1:4]),
                            encoding="utf-8", newline="")
        print(f"[SIMULATION] wrote {csv_path}")
        print(f"[SIMULATION] wrote {svg_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
