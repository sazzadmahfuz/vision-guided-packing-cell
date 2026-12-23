"""Run times read from a run log (analysis/run_times.py). The rows below are written like a real log; no hardware."""

from cell_live.analysis.run_times import STEPS, as_row, read_run, run_times, summary

BANNER = "# HARDWARE RUN; speed 80 %; boxes requested 1; teacher approval: Test Teacher, 2026-11-17.; sha256 live_config=0"
ROWS = [  # (time_s, state, event)
    (3.3, "IDLE", "outputs at the start: DO3 = 1"), (3.4, "WAIT_BOX", "enter WAIT_BOX"),
    (6.4, "WAIT_BOX", "box is here and standing still"), (6.4, "FEED_OBJECTS", "enter FEED_OBJECTS"),
    (9.4, "FEED_OBJECTS", "object belt running: card 0/1, candy 0/2 in the pick area"),
    (10.4, "FEED_OBJECTS", "object belt running: card 0/1, candy 1/2 in the pick area"),
    (11.9, "FEED_OBJECTS", "object belt commanded off: candy at y = -30 mm reached the stop line (-15 mm)"),
    (11.9, "LOOK", "enter LOOK"), (13.4, "LOOK", "pictures taken"), (13.4, "PICK_PLACE", "enter PICK_PLACE"),
    (13.4, "PICK_PLACE", "pick candy 1/2: red candy, turn +0 deg"), (23.4, "PICK_PLACE", "pick card 1/1: red card, turn +89 deg"),
    (33.0, "PICK_PLACE", "the box still needs objects: need 1 more candy(s); the object belt runs again"),
    (33.0, "FEED_OBJECTS", "enter FEED_OBJECTS"), (36.0, "FEED_OBJECTS", "object belt running: candy 0/1 in the pick area"),
    (37.5, "FEED_OBJECTS", "object belt commanded off: the full set is in the pick area"),
    (37.5, "LOOK", "enter LOOK"), (39.0, "LOOK", "pictures taken"), (39.0, "PICK_PLACE", "enter PICK_PLACE"),
    (39.0, "PICK_PLACE", "pick candy 2/2: red candy, turn -1 deg"), (48.5, "CLOSE_LID", "enter CLOSE_LID"),
    (48.6, "PAUSED", "PAUSED (lid not found or out of reach: no lid) in CLOSE_LID; outputs: DO3 = 1"),
    (60.6, "PAUSED", "operator: retry"), (60.6, "LOOK", "enter LOOK"), (62.1, "LOOK", "pictures taken"),
    (62.1, "PICK_PLACE", "enter PICK_PLACE"), (62.1, "CLOSE_LID", "enter CLOSE_LID"),
    (62.1, "CLOSE_LID", "lid at (340.0, 140.0), turn +0 deg, put down at (349.6, 38.7)"),
    (69.1, "RELEASE_BOX", "enter RELEASE_BOX"), (72.7, "RELEASE_BOX", "take the closed box away (the camera watches)"),
    (77.0, "RELEASE_BOX", "the closed box has left"), (77.0, "BOX_DONE", "enter BOX_DONE"),
    (77.0, "BOX_DONE", "box 1: done; placed ['red candy', 'red card', 'red candy']; lid on"), (78.1, "IDLE", "run finished; outputs: DO3 = 1"),
]


def _rows(rows=ROWS):
    return [{"time_s": f"{t:.3f}", "state": state, "event": event} for t, state, event in rows]


def test_the_time_of_each_step_each_pick_the_lid_and_the_belt_is_added_up():
    run = run_times("20261117_000000", BANNER, _rows())
    assert run.speed_percent == 80 and run.done and run.total_s == 78.1
    assert run.step_s == {"WAIT_BOX": 3.0, "FEED_OBJECTS": 10.0, "LOOK": 4.5, "PICK_PLACE": 29.1, "CLOSE_LID": 7.1, "RELEASE_BOX": 7.9}
    assert run.picks_s == [10.0, 9.6, 9.5] and run.lid_s == 7.0 and run.looks == 3
    assert run.belt_runs_s == [2.0, 1.0]  # from the first "running" row to the stop command (0.5 s before the "off" row)


def test_the_wait_for_the_operator_is_counted_apart_from_the_step_it_paused_in():
    run = run_times("20261117_000000", BANNER, _rows())
    assert run.pauses == 1 and run.paused_s == 12.0 and run.working_s == 78.1 - 12.0
    assert abs(sum(run.step_s.values()) + run.paused_s - (77.0 - 3.4)) < 0.01  # every second between the first and last step is counted once


def test_an_aborted_run_and_a_fault_are_not_finished_boxes():
    aborted = _rows(ROWS[:21] + [(48.6, "PAUSED", "PAUSED (lid not found) in CLOSE_LID"), (70.0, "PAUSED", "operator: abort"),
                                 (70.0, "CLOSE_LID", "box 1: aborted; placed ['red candy']; lid not done")])
    run = run_times("aborted", BANNER, aborted)
    assert not run.done and run.result == "aborted" and run.paused_s == 21.4
    fault = run_times("fault", BANNER, _rows(ROWS[:11] + [(20.0, "FAULT", "FAULT: robot alarm: controller 23")]))
    assert fault.result == "fault" and not fault.done


def test_the_baseline_is_the_mean_of_the_finished_boxes_and_can_leave_one_out():
    good = run_times("good", BANNER, _rows())
    faster = run_times("faster", BANNER.replace("80 %", "100 %"), _rows([(t * 0.5, state, event) for t, state, event in ROWS]))
    both = summary([good, faster])
    assert both["boxes"] == 2 and both["picks"] == 6 and abs(both["pick_mean_s"] - (10.0 + 9.6 + 9.5) * 1.5 / 6) < 0.02
    assert set(both["step_mean_s"]) == set(STEPS)
    assert summary([good, faster], leave_out=("faster",))["boxes"] == 1
    assert as_row(good)["picks_s"] == "10.0 9.6 9.5" and as_row(good)["speed_percent"] == 80


def test_a_log_file_is_read_with_its_banner(tmp_path):
    path = tmp_path / "20261118_100236.csv"
    lines = [BANNER, "time_s,box,state,event,command,reply,detections,fault"]
    lines += [f'{t:.3f},1,{state},"{event}",,,,' for t, state, event in ROWS]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    run = read_run(path)
    assert run.name == "20261118_100236" and run.done and run.picks_s == [10.0, 9.6, 9.5]
