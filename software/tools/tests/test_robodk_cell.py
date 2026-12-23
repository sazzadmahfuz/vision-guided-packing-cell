"""The command line of the RoboDK cell mirror (tools/robodk_cell.py) against a stand-in for RoboDK: no RoboDK needed."""

import pytest

from cell_live.adapters.robodk_mirror import CUT_WORDS
from cell_live.adapters.robodk_station import STATION_NAME
from cell_live.tests import cellview_fakes
from cell_live.tests.robodk_fakes import Clock, FakeRoboDK, fake_mirror, robot_library
from tools import robodk_cell


@pytest.fixture
def cell(tmp_path, monkeypatch):
    """Runs the tool with the fixed layouts and timelines of the cellview tests and a stand-in RoboDK."""
    monkeypatch.setattr(robodk_cell, "replay_timeline", lambda log, name: cellview_fakes.fixture_timeline(cellview_fakes.layout(name)))
    monkeypatch.setattr(robodk_cell, "preview_timeline", lambda name, fault, operator: cellview_fakes.preview_timeline(
        cellview_fakes.layout(name), fault=fault, operator=operator))
    library = robot_library(tmp_path / "library")

    class Cell:
        rdk, clock, lines, pushed, mirrors, answers = FakeRoboDK(), Clock(), [], [], [], True

        def make(self, host, port, library_dir, call_gap_s):
            mirror = fake_mirror(self.rdk, library_dir, answers=self.answers, clock=self.clock, host=host, port=port, call_gap_s=call_gap_s)
            push = mirror.push

            def recording(scene):
                self.pushed.append(scene["t_s"])
                return push(scene)

            mirror.push = recording
            self.mirrors.append(mirror)
            return mirror

        def run(self, *arguments):
            return robodk_cell.main([*arguments, "--library", str(library)], make_mirror=self.make, say=self.lines.append,
                                    clock=self.clock, sleep=self.clock.sleep)

    return Cell()


def test_without_robodk_on_the_port_it_says_open_robodk_first_and_ends_with_3(cell):
    cell.answers = False
    assert cell.run("replay", "--log", "20261118_100236.csv", "--port", "20560") == 3
    assert cell.lines == ["not connected: RoboDK does not answer on 127.0.0.1:20560: open RoboDK first (it is never started from here)"]
    assert cell.rdk.links == [] and cell.rdk.calls == [] and cell.pushed == []


def test_pictures_are_taken_at_exactly_the_times_asked_for(cell, tmp_path):
    pictures = tmp_path / "pictures"
    assert cell.run("v2-preview", "--snapshot", str(pictures), "--at", "14,24,45") == 0
    assert cell.pushed == [14.0, 24.0, 45.0] and cell.rdk.count("Command") == 3
    names = sorted(path.name for path in pictures.iterdir())
    assert names == [f"ROBODK_SIMULATION_assumed_parameters_v2_cycle_t{t_s}s.png" for t_s in ("0014.0", "0024.0", "0045.0")]
    connected, built, *times, pushes, done = cell.lines
    assert connected.startswith("connected: RoboDK answers on 127.0.0.1:20500; simulate mode is set")
    station_calls = cell.mirrors[0].status()["calls"] and int(built.split(" API calls")[0].split()[-1])
    assert built.startswith("station built: layout v2_draft, ") and 100 < station_calls < 160 and "ASSUMED" in built
    assert [line.split(":")[0] for line in times] == ["t = 14 s", "t = 24 s", "t = 45 s"]
    for line in times:  # the model's own kinematics of the joints that were set gives the tool point of the scene
        m1_error_mm = float(line.split("m1pro tool ")[1].split(" mm")[0])  # between two keys of a timeline the joints
        assert m1_error_mm < 0.5  # are drawn straight from key to key (cellview/arm.py), so a little off the tool point
        assert "nova2 tool 0.00 mm from the scene's" in line and line.endswith(".png (1280 x 800 px)")
    assert pushes.startswith("pushes: 3 scenes of ROBODK SIMULATION, assumed parameters: V2 cycle preview; ")
    assert done == 'done: the station "cell mirror (not saved)" stays open in RoboDK; it is not saved'
    assert [one.name for one in cell.rdk.stations] == [STATION_NAME] and cell.rdk.count("MoveJ", "MoveL", "CloseStation") == 0
    assert cell.rdk.disconnected and cell.rdk.links == [("127.0.0.1", 20500)]
    cell.rdk.view_px = (81, 81)  # a hidden RoboDK window: its 3D view has no size, and the tool says so
    assert cell.run("v2-preview", "--snapshot", str(pictures), "--at", "14") == 0
    assert cell.lines[-3].endswith("(81 x 81 px): TOO SMALL to show the cell, RoboDK's 3D view has no size (a hidden RoboDK window?)")


def test_a_replay_is_a_mirror_and_plays_in_real_time_to_the_end(cell):
    assert cell.run("replay", "--log", "run_log_fixture.csv", "--speed", "4", "--fps", "2", "--close-station") == 0
    end_s = cellview_fakes.fixture_timeline()["duration_s"]
    assert cell.pushed[0] == 0.0 and cell.pushed[-1] == end_s and cell.pushed == sorted(cell.pushed) and len(cell.pushed) > 10
    gaps = [later - earlier for earlier, later in zip(cell.pushed, cell.pushed[1:])]
    assert min(gaps[:-1]) >= 4 * 0.5 - 1e-6  # at most two pushes per second: 4 s of the log per second, so 2 s or more apart
    assert "station built: layout v1, " in cell.lines[1] and "pushes: " in cell.lines[-2]
    assert "ROBODK MIRROR: REPLAY of run_log_fixture (not a HARDWARE RUN log)" in cell.lines[-2]
    assert cell.rdk.messages[-1].startswith("ROBODK MIRROR: ")
    assert cell.lines[-1] == "done: the station was closed, not saved" and cell.rdk.stations == [] and cell.rdk.count("CloseStation") == 1
    fast = cell.pushed[:]
    cell.pushed.clear()
    assert cell.run("replay", "--log", "run_log_fixture.csv", "--speed", "4", "--fps", "50") == 0  # never more than two a second
    assert len(cell.pushed) <= len(fast) + 1 and cell.rdk.count("MoveJ", "MoveL") == 0


def test_when_robodk_cuts_the_connection_the_tool_stops_with_4_and_does_not_connect_again(cell, tmp_path):
    cell.rdk.cut_after = 150  # after the station is built, in the first pushes
    assert cell.run("v2-preview", "--snapshot", str(tmp_path / "pictures"), "--at", "14,24,45") == 4
    assert cell.lines[-1].startswith(f"cut: {CUT_WORDS}") and "at API call 151" in cell.lines[-1] and len(cell.rdk.calls) == 150
    assert cell.pushed[0] == 14.0 and len(cell.pushed) < 3 and len(cell.rdk.links) == 1 and not any(line.startswith("done") for line in cell.lines)
    early = FakeRoboDK(cut_after=30)  # cut while the station is built
    cell.rdk, cell.lines, cell.pushed = early, [], []
    assert cell.run("replay", "--log", "run_log_fixture.csv") == 4
    assert cell.lines[-1].startswith(f"station not built: {CUT_WORDS}") and cell.pushed == [] and len(early.links) == 1
    first = FakeRoboDK(cut_after=0)  # refused at the very first call
    cell.rdk, cell.lines = first, []
    assert cell.run("replay", "--log", "run_log_fixture.csv") == 4 and cell.lines[-1].startswith(f"not connected: {CUT_WORDS}")


def test_a_wrong_argument_or_a_missing_part_ends_with_2_before_anything_is_sent(cell, tmp_path, monkeypatch, capsys):
    assert cell.run("replay", "--log", "x.csv", "--snapshot", str(tmp_path)) == 2  # --snapshot without --at
    assert cell.run("replay", "--log", "x.csv", "--at", "12,soon", "--snapshot", str(tmp_path)) == 2
    assert cell.run("v2-preview", "--keep", "--close-station") == 2 and cell.run("somewhere") == 2
    assert "--snapshot DIR and --at T,T,T go together" in capsys.readouterr().err and "--at takes times in seconds" in cell.lines[0]
    monkeypatch.undo()  # the real readers: a log that is not there
    cell.lines.clear()
    assert cell.run("replay", "--log", str(tmp_path / "20261118_100236.csv")) == 2 and cell.lines[0].startswith("no scenes: ")
    assert cell.run("v2-preview", "--fault", "no such fault") == 2 and "unknown fault" in cell.lines[1]
    assert cell.rdk.links == [] and cell.rdk.calls == [] and cell.mirrors == []
    monkeypatch.setattr(robodk_cell, "preview_timeline", lambda name, fault, operator: cellview_fakes.preview_timeline())
    empty = tmp_path / "no robot files"
    empty.mkdir()
    code = robodk_cell.main(["v2-preview", "--library", str(empty)], make_mirror=cell.make, say=cell.lines.append)
    assert code == 2 and "station not built: the robot file" in cell.lines[-1] and "online robot library" in cell.lines[-1]
    assert cell.rdk.count("AddStation", "AddFile") == 0 and cell.rdk.disconnected
