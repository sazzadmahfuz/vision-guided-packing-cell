"""Charts of the run times (run_times.py), for the plan. matplotlib is imported only here.

    python -m cell_live.analysis.plot_run_times ../testing/live_runs out_folder --leave-out 20261117_195652
"""

from __future__ import annotations

import sys
from pathlib import Path

from .run_times import STEPS, RunTimes, read_folder

LABELS = {"WAIT_BOX": "wait for the box", "FEED_OBJECTS": "feed objects (home + belt)", "LOOK": "look (pictures)",
          "PICK_PLACE": "pick and place", "CLOSE_LID": "lid", "RELEASE_BOX": "release (home + box taken away)"}


def _pyplot():
    import matplotlib

    matplotlib.use("Agg")  # files only, no window
    import matplotlib.pyplot as plt

    return plt


def steps_chart(runs: list[RunTimes], out: Path) -> Path:
    """One bar per finished box: the time in each step, and the time it stood paused."""
    plt = _pyplot()
    names = [f"{run.name[4:8]} {run.name[9:13]}\n{run.speed_percent} % speed" for run in runs]
    figure, axis = plt.subplots(figsize=(10, 1.1 + 0.75 * len(runs)))
    left = [round(run.total_s - run.paused_s - sum(run.step_s.values()), 3) for run in runs]
    axis.barh(names, left, label="start and end of the run (enable, disable)", color="silver")
    for step in STEPS:
        values = [run.step_s[step] for run in runs]
        bars = axis.barh(names, values, left=left, label=LABELS[step])
        for bar, value in zip(bars, values):
            if value >= 4:
                axis.text(bar.get_x() + bar.get_width() / 2, bar.get_y() + bar.get_height() / 2, f"{value:.0f}", ha="center", va="center", fontsize=8)
        left = [a + b for a, b in zip(left, values)]
    paused = [run.paused_s for run in runs]
    axis.barh(names, paused, left=left, label="PAUSED (waiting for the operator)", color="lightgrey", hatch="//", edgecolor="grey")
    axis.invert_yaxis()
    axis.set_xlabel("time in s (from the run logs' own time stamps)")
    axis.set_title("HARDWARE RUN logs, 17 and 18 Nov 2026: where the time of each finished box went")
    axis.legend(loc="lower right", fontsize=8)
    figure.tight_layout()
    figure.savefig(out, dpi=130)
    plt.close(figure)
    return out


def picks_chart(runs: list[RunTimes], out: Path) -> Path:
    """Every pick and place and every lid of the finished boxes, in s."""
    plt = _pyplot()
    figure, axis = plt.subplots(figsize=(10, 3.6))
    position, ticks = 0, []
    for run in runs:
        start = position
        for seconds in run.picks_s:
            axis.bar(position, seconds, color="tab:blue")
            axis.text(position, seconds + 0.15, f"{seconds:.1f}", ha="center", fontsize=8)
            position += 1
        if run.lid_s is not None:
            axis.bar(position, run.lid_s, color="tab:green")
            axis.text(position, run.lid_s + 0.15, f"{run.lid_s:.1f}", ha="center", fontsize=8)
            position += 1
        ticks.append(((start + position - 1) / 2, f"{run.name[4:8]} {run.name[9:13]}\n{run.speed_percent} %"))
        position += 1
    axis.set_xticks([tick for tick, _ in ticks], [label for _, label in ticks])
    axis.set_ylabel("s")
    axis.set_title("HARDWARE RUN logs: each pick and place (blue) and each lid (green) of the finished boxes")
    figure.tight_layout()
    figure.savefig(out, dpi=130)
    plt.close(figure)
    return out


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    leave_out = argv[argv.index("--leave-out") + 1].split(",") if "--leave-out" in argv else []
    runs = [run for run in read_folder(Path(argv[0])) if run.done and run.name not in leave_out]
    folder = Path(argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    print(steps_chart(runs, folder / "v1_baseline_time_per_step.png"))
    print(picks_chart(runs, folder / "v1_baseline_picks_and_lid.png"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
