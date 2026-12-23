"""One box through the planned V2 cycle: the Nova 2 places two candies, the M1 Pro the card and the lid; three conveyors.
SIMULATION, assumed parameters: a model of the team's DRAFT plan. It sends nothing to any robot, conveyor or camera.

    python -m cell_sim.v2_cycle                                        (from software/; the normal box)
    python -m cell_sim.v2_cycle --fault candy_missing --operator retry (--list-faults prints the failures)

Times are in v2_cycle.json: the M1 Pro pick and lid are the V1 means (planning/v1_baseline_run_times.csv); every other
number is ASSUMED with its reason. The failures are in v2_faults.py; an injected failure strikes once.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from .two_robots import REPO_ROOT, load_inputs, measured_means
from .v2_events import Timeline, V2Run, report_lines, timing_summary
from .v2_faults import ACTIONS, ACTOR_LANE, FAULTS, V2Fault, V2State, faults_in

__all__ = ["FAULTS", "V2Fault", "V2Run", "V2State", "faults_in", "load_v2_config", "main", "run_box", "timing_summary"]
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "v2_cycle.json"
MEASURED_SET = "four_full_boxes"  # the set in two_robots.json that gives the M1 Pro pick and lid
ENTRY_KEYS, STATUSES = ("value", "unit", "source", "status"), ("ASSUMED", "VERIFIED")
LEGS = ("long_conveyor_infeed_to_nova_s", "long_conveyor_nova_to_m1_s", "long_conveyor_m1_to_out_s")
TIME_NAMES = ("m1_pick_place_s", "m1_lid_s", "nova_pick_place_s", *LEGS, "candy_feed_s", "card_feed_s", "camera_confirm_s",
              "operator_response_s", "box_to_nova_timeout_s", "feed_candy_timeout_s", "box_to_m1_timeout_s",
              "feed_card_timeout_s", "box_out_timeout_s")
S = V2State
CANDY_IDS, BOX_STATION = ("candy_1", "candy_2"), {"nova2": "box_at_nova", "m1pro": "box_at_m1"}
STOPS = {"nova": ("s1_nova", "Nova 2", LEGS[0], S.FEED_CANDY), "m1": ("s2_m1", "M1 Pro", LEGS[1], S.FEED_CARD)}
LEGS_TO_THE_OUTFEED = {"infeed": 3, "to_nova": 3, "at_nova": 2, "to_m1": 2, "at_m1": 1}  # from where the box is
EXIT_OK, EXIT_BAD_ARGUMENT, EXIT_STOPPED = 0, 1, 2


def _is_number_from_0(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def load_v2_config(path: Path | None = None) -> dict:
    """v2_cycle.json as a dict of entries. A null M1 Pro pick or lid is filled with the V1 mean, a null Nova 2 pick
    with the M1 Pro pick. ValueError when an entry lacks value, unit, source or status, or a time is not usable."""
    config = json.loads(Path(path or DEFAULT_CONFIG_PATH).read_text(encoding="utf-8"))
    entries = {name: entry for name, entry in config.items() if not name.startswith("_")}
    for name, entry in entries.items():
        complete = isinstance(entry, dict) and all(key in entry for key in ENTRY_KEYS)
        if not complete or entry["status"] not in STATUSES or not entry["unit"] or not entry["source"]:
            raise ValueError(f"{name} needs value, unit, source and status ({' or '.join(STATUSES)})")
    missing = [name for name in (*TIME_NAMES, "pick_place_leg_shares", "fault_strike_share") if name not in entries]
    if missing:
        raise ValueError(f"entries missing: {', '.join(missing)}")
    if entries["m1_pick_place_s"]["value"] is None or entries["m1_lid_s"]["value"] is None:
        measured = load_inputs()["measured"]
        pick_s, lid_s, _, _ = measured_means(REPO_ROOT / measured["csv"], measured["sets"][MEASURED_SET]["runs"])
        for name, mean_s in (("m1_pick_place_s", pick_s), ("m1_lid_s", lid_s)):
            if entries[name]["value"] is None:
                entries[name]["value"] = mean_s
    if entries["nova_pick_place_s"]["value"] is None:
        entries["nova_pick_place_s"]["value"] = entries["m1_pick_place_s"]["value"]
    bad = [name for name in TIME_NAMES if not _is_number_from_0(entries[name]["value"])]
    shares, strike_share = entries["pick_place_leg_shares"]["value"], entries["fault_strike_share"]["value"]
    shares_fit = (isinstance(shares, list) and len(shares) == 3 and all(_is_number_from_0(share) and share > 0 for share in shares)
                  and math.isclose(sum(shares), 1.0))
    if bad or not shares_fit or not (_is_number_from_0(strike_share) and 0 < strike_share < 1):
        raise ValueError(f"times must be 0 s or more ({', '.join(bad) or 'all are'}), the three leg shares above 0 with "
                         "sum 1, and fault_strike_share above 0 and below 1")
    return config


class _Cell:
    """What the model knows about one box: the record, the times, where the objects are, the failure still to strike."""

    def __init__(self, config: dict, fault: str | None, candies_first_feed: int) -> None:
        self.tl = Timeline()
        self.s = {name: entry["value"] for name, entry in config.items() if not name.startswith("_")}
        self.pending = fault
        self.pause_requested = False
        self.on_belt = {"candy": list(CANDY_IDS), "card": ["card_1"]}
        self.at_pick: dict[str, list[str]] = {"candy": [], "card": []}
        self.per_feed = {"candy": 1 if fault == "one_candy_only" else candies_first_feed, "card": 1}
        for item, object_ids in self.on_belt.items():
            for object_id in object_ids:
                self.tl.put(object_id, f"{item}_belt")

    def strikes(self, name: str) -> V2Fault | None:
        """The row of the injected failure when this is its moment; it strikes once."""
        if self.pending != name:
            return None
        self.pending = None
        return FAULTS[name]


def _box_to(cell: _Cell, stop: str) -> V2State | V2Fault:
    tl, s = cell.tl, cell.s
    sensor, robot_text, leg, next_state = STOPS[stop]
    if row := cell.strikes(f"sensor_{sensor[:2]}_stuck_on"):
        tl.signal(f"sensor.{sensor}", True)
        return row
    tl.clear_stops()
    tl.box(place=f"to_{stop}")
    tl.conveyor("long", True, f"box to the {robot_text}")
    if row := cell.strikes(f"box_not_arriving_{stop}"):
        tl.advance(s[f"box_to_{stop}_timeout_s"])
        return row
    if stop == "m1" and (row := cell.strikes("connection_lost")):
        tl.advance(s["fault_strike_share"] * s[leg])
        return row
    tl.advance(s[leg])
    tl.signal(f"sensor.{sensor}", True)
    tl.conveyor("long", False)
    row = cell.strikes(f"box_not_seen_at_{stop}")
    if row is None:
        tl.box(place=f"at_{stop}")
    tl.look(f"box at the {robot_text}?", s["camera_confirm_s"])
    if row:
        return row
    tl.signal(f"vision.box_at_{stop}", True)
    return next_state


def _feed(cell: _Cell, item: str) -> V2State | V2Fault:
    """The candy belt or the card belt runs until the camera has confirmed the item in the pick area."""
    tl, s = cell.tl, cell.s
    tl.conveyor(item, True, f"feed {item}")
    if row := cell.strikes(f"{item}_missing"):
        tl.advance(s[f"feed_{item}_timeout_s"])
        return row
    if item == "candy" and (row := cell.strikes("camera_lost")):
        tl.advance(s["fault_strike_share"] * s["candy_feed_s"])
        return row
    tl.advance(s[f"{item}_feed_s"])
    arriving = cell.on_belt[item][:cell.per_feed[item]]
    cell.on_belt[item] = cell.on_belt[item][len(arriving):]
    cell.per_feed[item] = len(cell.on_belt[item])  # a later feed brings what is still missing
    for object_id in arriving:
        tl.put(object_id, f"{item}_pick")
    cell.at_pick[item] += arriving
    tl.look(f"{item} ready?", s["camera_confirm_s"])
    tl.conveyor(item, False)
    tl.signal(f"vision.{item}_ready", True)
    return S.NOVA_PLACE_CANDY if item == "candy" else S.M1_PLACE_CARD


def _pick_place(cell: _Cell, robot: str, item: str, duration_s: float, stops_with: str, slips: bool = False) -> V2Fault | None:
    """park -> pick point -> box -> park. stops_with: the whole-cell fault that can strike while the arm holds the item.
    slips: the gripper closes on nothing, so the item stays in the pick area."""
    tl = cell.tl
    to_pick_s, carry_s, back_s = (share * duration_s for share in cell.s["pick_place_leg_shares"])
    object_id = None if item == "lid" or slips else cell.at_pick[item].pop(0)
    tl.move(robot, f"{item}_pick", to_pick_s, None, f"to the {item}")
    tl.signal(f"gripper.{robot}", True)
    if object_id:
        tl.put(object_id, robot)
        tl.signal(f"vision.{item}_ready", bool(cell.at_pick[item]))
    if cell.pending == "operator_pause":  # asked for while an arm holds an object: it waits for the end of the state
        cell.pending, cell.pause_requested = None, True
        tl.run.operator_actions.append((tl.at(), "pause"))
    if row := cell.strikes(stops_with):
        return row
    tl.move(robot, BOX_STATION[robot], carry_s, None if slips else item, "to the box, empty" if slips else f"{item} to the box")
    tl.signal(f"gripper.{robot}", False)
    if object_id:
        tl.put(object_id, "box")
    if not slips:
        tl.box(add=None if item == "lid" else item, lid="on" if item == "lid" else None)
    tl.move(robot, "park", back_s, None, "to park")
    return None


def _nova_place_candy(cell: _Cell) -> V2State | V2Fault:
    tl, s = cell.tl, cell.s
    while cell.at_pick["candy"]:
        slipped = cell.strikes("candy_pick_failed")
        if row := _pick_place(cell, "nova2", "candy", s["nova_pick_place_s"], "robot_alarm_nova", slips=bool(slipped)):
            return row
        tl.look("candy in the box?", s["camera_confirm_s"])
        if slipped:
            return slipped  # the camera still sees the candy in the pick area
    return S.BOX_TO_M1 if tl.run.box[-1][2].count("candy") == len(CANDY_IDS) else S.FEED_CANDY


def _m1_place_card(cell: _Cell) -> V2State | V2Fault:
    if row := cell.strikes("card_move_refused") or _pick_place(cell, "m1pro", "card", cell.s["m1_pick_place_s"], "robot_alarm_m1"):
        return row
    cell.tl.look("card in the box?", cell.s["camera_confirm_s"])
    return S.M1_CLOSE_LID


def _m1_close_lid(cell: _Cell) -> V2State | V2Fault:
    cell.tl.look("where is the lid?", cell.s["camera_confirm_s"])
    if row := cell.strikes("lid_not_found") or _pick_place(cell, "m1pro", "lid", cell.s["m1_lid_s"], "emergency_stop"):
        return row
    cell.tl.look("box closed?", cell.s["camera_confirm_s"])
    return S.BOX_OUT


def _box_out(cell: _Cell) -> V2State | V2Fault:
    tl, s = cell.tl, cell.s
    tl.conveyor("long", True, "box out")
    if row := cell.strikes("box_did_not_leave"):
        tl.advance(s["box_out_timeout_s"])
        return row
    legs_left = LEGS_TO_THE_OUTFEED[tl.run.box[-1][1]]
    tl.box(place="out")
    tl.advance(sum(s[leg] for leg in LEGS[-legs_left:]))
    tl.clear_stops()
    tl.conveyor("long", False)
    tl.box(place="gone")
    return S.BOX_DONE


STEPS = {S.BOX_TO_NOVA: lambda cell: _box_to(cell, "nova"), S.FEED_CANDY: lambda cell: _feed(cell, "candy"),
         S.NOVA_PLACE_CANDY: _nova_place_candy, S.BOX_TO_M1: lambda cell: _box_to(cell, "m1"),
         S.FEED_CARD: lambda cell: _feed(cell, "card"), S.M1_PLACE_CARD: _m1_place_card,
         S.M1_CLOSE_LID: _m1_close_lid, S.BOX_OUT: _box_out}


def run_box(config: dict, fault: str | None = None, operator: tuple[str, ...] = (), candies_first_feed: int = 2) -> V2Run:
    """One box from the infeed to the outfeed. fault: a name in FAULTS. operator: the choices at the stops, in order;
    with none left the run ends where it stopped. candies_first_feed: candies the first FEED_CANDY brings (1 or 2)."""
    if fault is not None and fault not in FAULTS:
        raise ValueError(f"unknown fault {fault}; known: {', '.join(FAULTS)}")
    if any(action not in ACTIONS for action in operator) or candies_first_feed not in range(1, len(CANDY_IDS) + 1):
        raise ValueError(f"operator actions are {', '.join(ACTIONS)}; candies_first_feed is 1 or {len(CANDY_IDS)}")
    cell = _Cell(config, fault, candies_first_feed)
    tl, choices, skipped, state = cell.tl, list(operator), False, S.BOX_TO_NOVA
    tl.transition(state.name)
    while state is not S.BOX_DONE:
        outcome, resume = STEPS[state](cell), state
        if isinstance(outcome, V2State) and cell.pause_requested:  # the safe point: the state is over, no arm holds anything
            cell.pause_requested, outcome, resume = False, FAULTS["operator_pause"], outcome
        if isinstance(outcome, V2State):
            state = outcome
            tl.transition(state.name)
            continue
        held = S.FAULT if outcome.kind == "fault" else S.PAUSED
        tl.conveyors_off()
        tl.transition(held.name)
        tl.run.pauses.append((tl.at(), state.name, outcome.reason))
        if not choices:
            return tl.finish(f"{held.name.lower()}: {outcome.reason}")
        action, stopped_s = choices.pop(0), tl.at()
        if action not in outcome.recovery:
            raise ValueError(f"{action} is not possible after {outcome.name}; possible: {', '.join(outcome.recovery)}")
        tl.advance(cell.s["operator_response_s"])
        tl.segment(ACTOR_LANE[state], stopped_s, outcome.reason, held.name.lower())
        tl.run.operator_actions.append((tl.at(), action))
        if action == "abort":
            tl.transition(S.IDLE.name)
            return tl.finish("aborted")
        skipped = skipped or action == "skip_box"
        state = S.BOX_OUT if action == "skip_box" else resume
        tl.transition(state.name)
    return tl.finish("skipped by the operator" if skipped else "done")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m cell_sim.v2_cycle", description="One box through the planned V2 "
                                     "cycle (SIMULATION, assumed parameters; a model, it sends nothing to the cell).")
    parser.add_argument("--fault", help="name of one failure to inject (see --list-faults)")
    parser.add_argument("--operator", default="", help="the operator's choices at the stops, in order: " + ",".join(ACTIONS))
    parser.add_argument("--list-faults", action="store_true", help="print the table of failures and stop")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as stop:  # argparse leaves with 2, which here means a stopped cell: a bad argument is 1
        return EXIT_OK if stop.code == 0 else EXIT_BAD_ARGUMENT
    print("[SIMULATION] assumed parameters, not hardware results")
    if args.list_faults:
        for row in (row for state in V2State for row in faults_in(state)):
            print(f"  {row.state.name:<17} {row.name:<22} {row.kind:<7} {row.reason} ({', '.join(row.recovery) or 'no action'})")
        return EXIT_OK
    try:
        run = run_box(load_v2_config(), args.fault, tuple(action for action in args.operator.split(",") if action))
    except ValueError as error:
        print(f"[SIMULATION] {error}", file=sys.stderr)
        return EXIT_BAD_ARGUMENT
    print("\n".join(report_lines(run)))
    return EXIT_OK if run.result in ("done", "skipped by the operator") else EXIT_STOPPED


if __name__ == "__main__":
    sys.exit(main())
