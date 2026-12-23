"""Which folder the installed program reads: --root, the linked project folder, or its own copy. Temp folders
only; the real link file of this PC is never read or written here."""

from pathlib import Path

import pytest

from cell_desktop import paths, project_link
from cell_desktop.paths import FROM_ARGUMENT, FROM_LINK, FROM_OWN_COPY, FROM_REPO, OWN_COPY, PROJECT


def project(folder: Path, leave_out: str = "") -> Path:
    """A folder with what makes it a project folder of the cell, except leave_out."""
    for needed in paths.NEEDED_IN_A_PROJECT:
        if needed != leave_out:
            (folder / needed).parent.mkdir(parents=True, exist_ok=True)
            (folder / needed).write_text("", encoding="utf-8")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@pytest.fixture
def own(tmp_path):
    return project(tmp_path / "Programs" / "CrossPoint" / "cell")


def test_without_a_link_the_installed_program_reads_its_own_copy(own):
    assert paths.choose_root(own, frozen=True) == paths.RootChoice(own.resolve(), OWN_COPY, FROM_OWN_COPY)


def test_a_linked_project_folder_is_the_root(own, tmp_path):
    linked = project(tmp_path / "GitHub" / "project")
    choice = paths.choose_root(own, frozen=True, linked=str(linked))
    assert choice == paths.RootChoice(linked.resolve(), PROJECT, FROM_LINK)
    assert not choice.notice and not choice.error


def test_a_link_to_a_folder_that_is_gone_uses_the_own_copy_and_says_so(own, tmp_path):
    gone = tmp_path / "GitHub" / "moved_away"
    choice = paths.choose_root(own, frozen=True, linked=str(gone))
    assert (choice.root, choice.kind, choice.source, choice.error) == (own.resolve(), OWN_COPY, FROM_OWN_COPY, "")
    assert choice.notice == f"The linked project folder {gone} was not found: CrossPoint uses its own copy of the settings."


@pytest.mark.parametrize("leave_out", paths.NEEDED_IN_A_PROJECT)
def test_a_link_to_an_incomplete_folder_uses_the_own_copy_and_names_what_is_missing(own, tmp_path, leave_out):
    half = project(tmp_path / "GitHub" / "half", leave_out=leave_out)
    choice = paths.choose_root(own, frozen=True, linked=str(half))
    assert (choice.root, choice.kind) == (own.resolve(), OWN_COPY)
    assert str(half) in choice.notice and "is incomplete" in choice.notice
    assert leave_out.replace("/", "\\") in choice.notice
    assert choice.notice.endswith("CrossPoint uses its own copy of the settings.")


def test_root_on_the_command_line_comes_before_the_link(own, tmp_path):
    linked, asked = project(tmp_path / "linked"), project(tmp_path / "asked")
    choice = paths.choose_root(own, frozen=True, argument=str(asked), linked=str(linked))
    assert choice == paths.RootChoice(asked.resolve(), PROJECT, FROM_ARGUMENT)


def test_root_naming_the_own_copy_is_the_own_copy(own, tmp_path):
    choice = paths.choose_root(own, frozen=True, argument=str(own), linked=str(project(tmp_path / "linked")))
    assert choice == paths.RootChoice(own.resolve(), OWN_COPY, FROM_ARGUMENT)


@pytest.mark.parametrize("argument", ["", "   ", "no_such_folder_anywhere"])
def test_a_root_that_cannot_be_used_is_an_error_and_never_passed_over(own, tmp_path, argument):
    choice = paths.choose_root(own, frozen=True, argument=argument, linked=str(project(tmp_path / "linked")))
    assert choice.error.startswith("--root") and "Nothing was started" in choice.error
    assert choice.root == own.resolve()  # where the log of that refused start goes


def test_an_incomplete_root_on_the_command_line_is_an_error(own, tmp_path):
    half = project(tmp_path / "half", leave_out=paths.NEEDED_IN_A_PROJECT[0])
    choice = paths.choose_root(own, frozen=True, argument=str(half))
    assert paths.NEEDED_IN_A_PROJECT[0] in choice.error


def test_from_the_repo_the_root_is_the_repo_and_the_link_is_not_read(tmp_path):
    repo, linked = project(tmp_path / "repo"), project(tmp_path / "linked")
    assert paths.choose_root(repo, frozen=False, linked=str(linked)) == paths.RootChoice(repo.resolve(), PROJECT, FROM_REPO)
    assert paths.choose_root(repo, frozen=False, argument=str(repo)).error == ""
    assert "the root is the repo itself" in paths.choose_root(repo, frozen=False, argument=str(linked)).error


@pytest.mark.parametrize("argv, expected", [
    (["--config", "x.json"], None), (["--root", "C:/a b"], "C:/a b"), (["--port", "1", "--root=D:\\p"], "D:\\p"),
    (["--root"], ""), (["--rootdir=x"], None)])
def test_the_root_argument_is_read_from_the_command_line(argv, expected):
    assert paths.root_argument(argv) == expected


def test_the_link_file_is_one_line_in_the_users_own_folder(tmp_path):
    link = paths.link_file(str(tmp_path))
    assert link == tmp_path / "CrossPoint" / "project_folder.txt"
    assert paths.read_link(link) == ""  # no file: no link
    link.parent.mkdir(parents=True)
    link.write_text('\ufeff\n  "C:\\Users\\me\\project"  \nsecond line\n', encoding="utf-8")
    assert paths.read_link(link) == "C:\\Users\\me\\project"
    link.write_text("\n\n", encoding="utf-8")
    assert paths.read_link(link) == ""


def test_python_looks_in_the_roots_software_first_and_in_the_own_copy_second(own, tmp_path):
    linked = project(tmp_path / "project")
    assert paths.software_path_order(linked, own) == [linked / "software", own / "software"]
    assert paths.software_path_order(own, own) == [own / "software"]


def test_with_a_linked_root_cell_lives_own_rule_points_at_the_project(own, tmp_path):
    """cell_live is found in the first folder of software_path_order, and its REPO_ROOT is parents[2] of
    live_config.py there: the chosen root, so layout_problem has nothing to say."""
    linked = project(tmp_path / "project")
    choice = paths.choose_root(own, frozen=True, linked=str(linked))
    first = paths.software_path_order(choice.root, own)[0]
    assert (first / "cell_live" / "__main__.py").is_file()
    live_repo_root = (first / "cell_live" / "live_config.py").parents[2]
    assert paths.layout_problem(choice.root, live_repo_root) == ""
    assert paths.layout_problem(choice.root, own) != ""  # a cell_live from the own copy would be named
    assert paths.default_config_path(choice.root) == linked.resolve() / "software" / "cell_live" / "live_config.json"
    assert paths.desktop_logs_dir(choice.root) == linked.resolve() / "testing" / "desktop_logs"


def test_linking_writes_the_file_only_for_a_project_folder(tmp_path):
    link = tmp_path / "user" / "CrossPoint" / "project_folder.txt"
    linked = project(tmp_path / "project")
    done, words = project_link.link_project(str(linked), link)
    assert done and words.startswith(f"CrossPoint now uses the project folder {linked.resolve()}")
    assert paths.read_link(link) == str(linked.resolve())
    assert paths.choose_root(tmp_path / "own", frozen=True, linked=paths.read_link(link)).root == linked.resolve()


@pytest.mark.parametrize("leave_out", ["", *paths.NEEDED_IN_A_PROJECT])
def test_a_folder_that_is_no_project_is_not_linked_and_the_old_link_stays(tmp_path, leave_out):
    link = tmp_path / "CrossPoint" / "project_folder.txt"
    good = project(tmp_path / "good")
    assert project_link.link_project(str(good), link)[0]
    bad = project(tmp_path / "bad", leave_out=leave_out) if leave_out else tmp_path / "not_there"
    done, words = project_link.link_project(str(bad), link)
    assert not done and "cannot be linked" in words and "Nothing was changed" in words
    assert str(good.resolve()) in words  # which folder the link still names
    assert paths.read_link(link) == str(good.resolve())


def test_a_bad_folder_writes_no_link_file_at_all(tmp_path):
    link = tmp_path / "CrossPoint" / "project_folder.txt"
    done, words = project_link.link_project("", link)
    assert not done and "no folder was given" in words and not link.exists()


def test_unlinking_removes_only_the_link_file(tmp_path):
    link = tmp_path / "CrossPoint" / "project_folder.txt"
    linked = project(tmp_path / "project")
    project_link.link_project(str(linked), link)
    done, words = project_link.unlink_project(link)
    assert done and str(linked.resolve()) in words and "its own copy" in words
    assert not link.exists()
    assert all((linked / needed).is_file() for needed in paths.NEEDED_IN_A_PROJECT)  # the project is untouched
    done, words = project_link.unlink_project(link)
    assert done and "was not linked" in words
