"""Where the time of a real run went, read from its log (testing/live_runs/<stamp>.csv). Standard library only.

The log has one row per event with the time in s since the run began. This module adds up:
- the time in each step of the box cycle (from "enter <STEP>" to the next "enter");
- the time the run stood PAUSED waiting for the operator (taken out of the step it paused in);
- each pick (from the "pick ..." row to the end of that pick and place) and the lid;
- how long the object belt ran each time (first "object belt running" row to the stop command).

Nothing here is measured again: every number comes from the time stamps the run wrote itself.

    python -m cell_live.analysis.run_times ../testing/live_runs            (table of every run)
    python -m cell_live.analysis.run_times ../testing/live_runs --csv out.csv --leave-out 20261117_195652
"""

from __future__ import annotations

import csv
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

STEPS = ("WAIT_BOX", "FEED_OBJECTS", "LOOK", "PICK_PLACE", "CLOSE_LID", "RELEASE_BOX")
SETTLE_S = 0.5  # control.belt_settle_s: the "commanded off" row is written this long after the stop command


@dataclass
class RunTimes:
    name: str
    speed_percent: int | None = None
    result: str = "no result row"
    total_s: float = 0.0
    step_s: dict[str, float] = field(default_factory=lambda: {step: 0.0 for step in STEPS})
    paused_s: float = 0.0
    pauses: int = 0
    picks_s: list[float] = field(default_factory=list)  # one per pick and place, in the order they were made
    lid_s: float | None = None
    belt_runs_s: list[float] = field(default_factory=list)  # how long the object belt ran, per feed
    looks: int = 0

    @property
    def done(self) -> bool:
        return self.result.startswith("done")

    @property
    def working_s(self) -> float:
        """The run without the time it stood PAUSED."""
        return self.total_s - self.paused_s


def read_rows(path: Path) -> tuple[str, list[dict[str, str]]]:
    """(banner line, event rows) of one run log."""
    lines = path.read_text(encoding="utf-8").splitlines()
    banner = lines[0] if lines and lines[0].startswith("#") else ""
    return banner, list(csv.DictReader(lines[1:] if banner else lines))


def run_times(name: str, banner: str, rows: list[dict[str, str]]) -> RunTimes:
    times = RunTimes(name)
    speed = re.search(r"speed (\d+) %", banner)
    times.speed_percent = int(speed.group(1)) if speed else None
    step, step_began_s, paused_since_s = None, 0.0, None
    pick_began_s, lid_began_s, belt_began_s = None, None, None

    def close_pick(now_s: float) -> None:
        nonlocal pick_began_s
        if pick_began_s is not None:
            times.picks_s.append(round(now_s - pick_began_s, 3))
            pick_began_s = None

    for row in rows:
        now_s, event = float(row["time_s"]), row["event"]
        times.total_s = max(times.total_s, now_s)
        if event.startswith("enter "):
            close_pick(now_s)
            if lid_began_s is not None:
                times.lid_s, lid_began_s = round(now_s - lid_began_s, 3), None
            if step in times.step_s:
                times.step_s[step] += now_s - step_began_s
            step, step_began_s = event[6:], now_s
            times.looks += step == "LOOK"
        elif event.startswith("PAUSED ("):
            close_pick(now_s)
            paused_since_s, times.pauses = now_s, times.pauses + 1
        elif event.startswith("operator: ") and paused_since_s is not None:
            times.paused_s += now_s - paused_since_s
            if step in times.step_s:
                step_began_s += now_s - paused_since_s  # the step's own time does not include the wait
            paused_since_s = None
        elif event.startswith("pick "):
            close_pick(now_s)
            pick_began_s = now_s
        elif event.startswith("the box still needs objects"):
            close_pick(now_s)
        elif event.startswith("lid at "):
            lid_began_s = now_s
        elif event.startswith("object belt running") and belt_began_s is None:
            belt_began_s = now_s
        elif event.startswith("object belt commanded off") and belt_began_s is not None:
            times.belt_runs_s.append(round(max(0.0, now_s - SETTLE_S - belt_began_s), 3))
            belt_began_s = None
        elif re.match(r"box \d+: ", event):
            times.result = event.split(": ", 1)[1].split(";")[0]
        elif event.startswith("FAULT"):
            times.result = "fault"
    times.step_s = {name: round(seconds, 3) for name, seconds in times.step_s.items()}
    times.paused_s = round(times.paused_s, 3)
    return times


def read_run(path: Path) -> RunTimes:
    banner, rows = read_rows(path)
    return run_times(path.stem, banner, rows)


def read_folder(folder: Path) -> list[RunTimes]:
    return [read_run(path) for path in sorted(folder.glob("*.csv"))]


def mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def summary(runs: list[RunTimes], leave_out: tuple[str, ...] = ()) -> dict[str, object]:
    """The baseline of the runs that finished a box: mean time per step, per pick, for the lid, per belt run.
    leave_out: run names whose log says "done" although the box was not right (decided by a person from the pictures)."""
    done = [run for run in runs if run.done and run.name not in leave_out]
    return {
        "boxes": len(done),
        "working_s_min_mean_max": (min((r.working_s for r in done), default=None), mean([r.working_s for r in done]),
                                   max((r.working_s for r in done), default=None)),
        "step_mean_s": {step: mean([r.step_s[step] for r in done]) for step in STEPS},
        "pick_mean_s": mean([seconds for r in done for seconds in r.picks_s]),
        "picks": sum(len(r.picks_s) for r in done),
        "lid_mean_s": mean([r.lid_s for r in done if r.lid_s is not None]),
        "belt_run_mean_s": mean([seconds for r in done for seconds in r.belt_runs_s]),
        "looks_per_box_mean": mean([float(r.looks) for r in done]),
        "paused_s_total": round(sum(r.paused_s for r in done), 1),
    }


COLUMNS = ("run", "speed_percent", "result", "total_s", "paused_s", "working_s", *STEPS, "picks_s", "lid_s", "belt_runs_s", "looks")


def as_row(run: RunTimes) -> dict[str, object]:
    return {"run": run.name, "speed_percent": run.speed_percent, "result": run.result, "total_s": round(run.total_s, 1),
            "paused_s": run.paused_s, "working_s": round(run.working_s, 1), **run.step_s,
            "picks_s": " ".join(f"{s:.1f}" for s in run.picks_s), "lid_s": run.lid_s,
            "belt_runs_s": " ".join(f"{s:.1f}" for s in run.belt_runs_s), "looks": run.looks}


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    runs = read_folder(Path(argv[0]))
    leave_out = tuple(argv[argv.index("--leave-out") + 1].split(",")) if "--leave-out" in argv else ()
    if "--csv" in argv:
        with open(argv[argv.index("--csv") + 1], "w", encoding="utf-8", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(as_row(run) for run in runs)
    print("HARDWARE RUN logs, times in s from the logs' own time stamps")
    for run in runs:
        row = as_row(run)
        steps = " ".join(f"{step[:4]} {row[step]:5.1f}" for step in STEPS)
        print(f"{row['run']} {str(row['speed_percent']):>3}% {row['result'][:22]:22s} total {row['total_s']:6.1f} "
              f"paused {row['paused_s']:6.1f} | {steps} | picks {row['picks_s']} | lid {row['lid_s']}")
    print(f"summary of the finished boxes (left out: {', '.join(leave_out) or 'none'}):")
    for key, value in summary(runs, leave_out).items():
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
