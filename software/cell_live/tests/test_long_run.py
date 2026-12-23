"""The long conveyor's Run on the Run screen (the user, 16 Dec 2026: "add run button for it"): direction, speed and run
level to the Nova 2, no run active, and its stop level again by itself after idle_stop.LONG_RUN_MAX_S."""

import time

from cell_live import api_routes
from cell_live.control import idle_stop
from cell_live.tests.test_v2_outputs import DASHBOARD, service, v2
from cell_live.tests.web_fakes import context


def test_run_sends_direction_then_run_level_to_the_nova_2_and_stops_by_itself(monkeypatch):
    monkeypatch.setattr(idle_stop, "LONG_RUN_MAX_S", 0.05)
    run, m1_net, nova_net = service(v2(v2__long_run_on_value=1, v2__long_dir_forward_value=1, v2__long_speed_ao_v=0))
    code, reply = api_routes.handle_post(context(run=run), "/api/run/long-run", {})
    assert code == 200 and reply["ok"], reply["message"]
    assert nova_net.commands(DASHBOARD) == ["DOInstant(4,1)", "DOInstant(3,1)"] and m1_net.connections == []
    assert "stops by itself after 0.05 s" in reply["message"]
    deadline = time.monotonic() + 2.0
    while nova_net.commands(DASHBOARD)[-1] != "DOInstant(3,0)" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert nova_net.commands(DASHBOARD) == ["DOInstant(4,1)", "DOInstant(3,1)", "DOInstant(3,0)"]


def test_run_refused_during_a_run_and_without_a_confirmed_run_level():
    run, _m1_net, nova_net = service(v2(v2__long_run_on_value=1), active=True)
    reply = idle_stop.long_run(run)
    assert not reply["ok"] and "a run is active" in reply["message"] and nova_net.connections == []
    run, _m1_net, nova_net = service(v2(v2__long_run_on_value=None))
    reply = idle_stop.long_run(run)
    assert not reply["ok"] and nova_net.connections == []
