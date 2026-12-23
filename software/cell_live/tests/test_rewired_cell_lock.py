"""The cell was rewired for V2 from 1 Dec 2026: the V1 run must not start on it until its belt levels are tested again."""

from cell_live.control.idle_stop import off_levels
from cell_live.live_config import load_live_config
from cell_live.tests.baseline import v1_cell_config

LOCKED = ("belt_on_value", "belt_dir_forward_value", "belt_enable_on_value")


def test_the_three_belt_levels_wait_for_a_lab_test_on_the_new_wiring():
    config = load_live_config()
    for key in LOCKED:
        entry = config.entry("dobot", key)
        assert entry["status"] == "CONFIRM" and entry["value"] is None, key
        assert "rewired for V2" in entry["source"] and "on the cell as wired on 17 Nov" in entry["source"], key  # old level kept as text
    assert {f"dobot.{key}" for key in LOCKED} <= set(config.unknowns())


def test_the_gate_refuses_a_run_while_they_are_locked():
    from cell_live.control.gate import confirmed

    config, problems = load_live_config(), []
    for key in LOCKED:
        assert confirmed(config, "dobot", key, problems) is None
    assert len(problems) == 3 and all("is not set (CONFIRM)" in problem for problem in problems)


def test_the_idle_stop_leaves_the_v1_belt_outputs_alone_while_they_are_locked():
    v1 = v1_cell_config()  # the V1 cell's outputs DO3 and DO16: they may mean something else on the new wiring
    pairs, left_out = off_levels(v1, belt_only=True)
    assert pairs == [] and len(left_out) == 2
    gripper_pairs, _ = off_levels(v1, belt_only=False)
    assert [channel for channel, _level, _words in gripper_pairs] == [1, 2]  # suction and blow-off still go off
    # on the V2 cell, which the file names now, the stop uses the v2 settings instead (test_v2_belts.py); never DO16
    assert 16 not in [channel for channel, _level, _words in off_levels(load_live_config(), belt_only=False)[0]]


def test_on_the_v2_cell_the_settings_screen_does_not_ask_for_them():
    """3 Dec 2026: the screen counted them as "still CONFIRM", and they were filled in at the V2 cell, twice."""
    from cell_live.config_store import V1_RUN_LOCK, V1_RUN_LOCK_WHY, ConfigStore, unknowns

    assert V1_RUN_LOCK == tuple(f"dobot.{key}" for key in LOCKED)
    v2 = load_live_config()  # the file names the V2 cell
    described = ConfigStore(lambda: v2).describe()
    entries = {f"{entry['section']}.{entry['key']}": entry for entry in described["entries"]}
    for name in V1_RUN_LOCK:
        assert entries[name]["editable"] is False and name not in described["unconfirmed"] and name not in unknowns(v2)
    reply = ConfigStore(lambda: v2).save({"section": "dobot", "key": "belt_on_value", "value": 0, "status": "VERIFIED", "source": "lab"})
    assert reply == {"saved": False, "problems": [f"dobot.belt_on_value is not changed on the V2 cell: {V1_RUN_LOCK_WHY}"]}
    assert "keeps the V1 cycle from being armed on the rebuilt cell" in V1_RUN_LOCK_WHY
    assert load_live_config().value("dobot", "belt_on_value") is None  # nothing was written
    v1 = v1_cell_config()  # on the V1 cell they are lab fields as before: a lab test there fills them in
    v1_entries = {f"{entry['section']}.{entry['key']}": entry for entry in ConfigStore(lambda: v1).describe()["entries"]}
    assert all(v1_entries[name]["editable"] for name in V1_RUN_LOCK) and set(V1_RUN_LOCK) <= set(unknowns(v1))
