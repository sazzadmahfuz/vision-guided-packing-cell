"""control/depth_snapshot.py: a save that is cut short, and a GET that must save nothing.

Synthetic depth only, no camera: nothing here is measured. Every snapshot goes to tmp_path."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from cell_live.tests.test_depth_snapshot import OTHER_PC, PATH, STAMP, make_vision, names, save
from cell_live.tests.web_fakes import context, drive


@pytest.mark.parametrize("full_at", ["color.jpg", "depth_u16le.bin"])
def test_meta_json_is_written_after_the_picture_and_the_depth(tmp_path, monkeypatch, full_at):
    write_bytes = Path.write_bytes

    def disk_full(path, data):
        if path.name == full_at:
            raise OSError(28, "No space left on device")
        return write_bytes(path, data)

    monkeypatch.setattr(Path, "write_bytes", disk_full)
    assert save(make_vision(), tmp_path)[0] == 500 and "meta.json" not in names(tmp_path / STAMP)


def test_a_camera_that_stops_during_the_save_gives_a_409_and_no_folder(tmp_path):
    vision = make_vision()
    sources = iter([vision.session.source(), None])  # the camera stops after the save has looked at it once
    vision.session.source = lambda: next(sources)
    assert save(vision, tmp_path / "new") == (
        409, {"ok": False, "error": "depth for this picture is no longer kept: press again"})
    assert not (tmp_path / "new").exists()


def test_a_get_of_the_snapshot_route_saves_nothing(tmp_path):
    ctx = context(vision=make_vision(), run=SimpleNamespace(active=False), snapshots_dir=tmp_path / "new")
    assert drive(ctx, "GET", PATH, OTHER_PC)[0] == 404 and not (tmp_path / "new").exists()
