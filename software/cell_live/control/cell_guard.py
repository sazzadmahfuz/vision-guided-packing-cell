"""The V1 gate, shut while the V2 cell is in use. Standard library only.

The V1 cycle (one robot, the wiring of 17 Nov) must never be armed on the V2 cell: its outputs have other jobs
on the new wiring. So for the V1 run service every gate report on the V2 cell is one problem, whatever the other
values say, and the items of the V1 gate are left out: they are about the V1 run and its settings, and on
3 Dec 2026 they were read as things to fix on the new cell. The V2 cell is run by its own service and gate
(v2_service.py, v2_gate.py), which app.py chooses; this is the lock behind that choice.
"""

from __future__ import annotations

from ..v2_cell import NO_RUN_YET, is_v2
from . import gate


def check(facts: gate.GateFacts) -> gate.GateReport:
    if is_v2(facts.config):
        item = {"number": 0, "title": "The V1 cycle is not for this cell", "ok": False, "problems": [NO_RUN_YET]}
        return gate.GateReport(problems=[NO_RUN_YET], notes=[], items=[item])
    return gate.check(facts)
