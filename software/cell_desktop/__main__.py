"""python -m cell_desktop [--config PATH] [--port N]     the console in its own window (from software/)
python -m cell_desktop --self-test OUT.json           no window, no backend: can this Python run the console?
CrossPoint.exe --link-project PATH | --unlink-project   which folder the installed program reads (project_link.py)
CrossPoint.exe --root PATH                              for this start only: that folder instead

Exit codes: 0 closed normally (self-test: every check passed), 1 the console's parts did not start (self-test:
a check failed), 2 wrong arguments or a folder that is no project folder, 3 CrossPoint is already running,
4 another console of the cell holds the port, 5 the WebView2 runtime or the window library is missing,
6 the port is held by a program that does not answer.
"""

from __future__ import annotations

import argparse
import os
import platform
import sys
import threading
import traceback
from pathlib import Path

from . import logs, native, paths, ports, project_link, single_instance, window
from .backend import Backend, StartError, configured_address
from .shell import Shell, StartPlan
from .version import APP_NAME, VERSION

EXIT_OK, EXIT_START_FAILED, EXIT_USAGE, EXIT_ALREADY_RUNNING, EXIT_OTHER_CONSOLE, EXIT_NO_WINDOW, EXIT_PORT_SILENT = range(7)
# After everything is stopped and the port is closed: how long the libraries get to close by themselves. Measured
# on 14 Dec 2026: Python's own end took 5 to 8 s (the window library and torch closing), with nothing left to do.
EXIT_GRACE_S = 2.0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=APP_NAME, description="The operator console of the cell as a desktop program.")
    parser.add_argument("--config", help="path to live_config.json (default: the root's software/cell_live/live_config.json)")
    parser.add_argument("--port", type=int, help="server port (default: server.port in live_config.json)")
    parser.add_argument("--root", metavar="PATH", help="for this start: the folder whose settings, files and code are used")
    parser.add_argument("--self-test", metavar="OUT.json", help="check this Python and the model, write a report, exit")
    parser.add_argument("--link-project", metavar="PATH", help="from now on use this project folder; no window")
    parser.add_argument("--unlink-project", action="store_true", help="use the program's own copy again; no window")
    parser.add_argument("--debug", action="store_true", help="the window's developer tools")
    args = parser.parse_args(argv)
    for name in ("config", "self_test"):  # before the working folder changes
        if getattr(args, name):
            setattr(args, name, str(Path(getattr(args, name)).resolve()))
    return args


def start_plan(args: argparse.Namespace, log_path: Path | None, choice: paths.RootChoice) -> tuple[StartPlan, ports.PortChoice | None]:
    """Where the console will listen. A settings file that cannot be read, or a cell_live from another place
    than the chosen root, is no reason to show nothing: the window opens and says so, and nothing starts."""
    shown_config = Path(args.config) if args.config else paths.default_config_path(choice.root)
    plan = StartPlan(shown_config, log_path=log_path, root=choice.root, root_kind=choice.kind)
    try:
        from cell_live.live_config import REPO_ROOT

        plan.error = paths.layout_problem(choice.root, REPO_ROOT)
        if not plan.error:
            plan.host, configured_port = configured_address(args.config)
    except StartError as error:
        plan.error = str(error)
    except Exception as error:  # the console's own code does not load (a linked project in a broken state)
        traceback.print_exc()
        plan.error = f"cell_live could not be loaded from {paths.software_dir(choice.root)}: {type(error).__name__}: {error}"
    if plan.error:
        return plan, None
    port_choice = ports.choose_port(plan.host, args.port or configured_port)
    plan.port = port_choice.port
    return plan, port_choice


def run_desktop(args: argparse.Namespace, log_path: Path | None, choice: paths.RootChoice) -> int:
    if sys.platform == "win32" and not native.webview2_version():
        native.message_box(native.WEBVIEW2_MISSING_TEXT, "error")
        return EXIT_NO_WINDOW
    if choice.notice:  # the link names a folder that cannot be used: said before anything is shown
        native.message_box(choice.notice, "warning")
    plan, port_choice = start_plan(args, log_path, choice)
    if port_choice is not None:
        print(f"[{APP_NAME}] {port_choice.words()}", flush=True)
        if not port_choice.may_start:  # nothing of this program has talked to a robot, and nothing will
            native.message_box(port_choice.words(), "warning")
            return EXIT_PORT_SILENT if port_choice.reason == ports.NO_ANSWER else EXIT_OTHER_CONSOLE
    shell = Shell(plan, make_backend=lambda port: Backend(args.config, port, plan.host),
                  rechoose=lambda: ports.choose_port(plan.host, plan.port))
    try:
        window.run(shell, debug=args.debug)
    except ImportError as error:
        native.message_box(window.PYWEBVIEW_MISSING_TEXT.format(error=error), "error")
        return EXIT_NO_WINDOW
    finally:
        shell.finish()
    return shell.exit_code()


def link_action(args: argparse.Namespace) -> int:
    """--link-project and --unlink-project: only the link file changes."""
    if args.link_project:
        done, words = project_link.link_project(args.link_project, paths.link_file())
    else:
        done, words = project_link.unlink_project(paths.link_file())
    native.message_box(words, "info" if done else "error")
    return EXIT_OK if done else EXIT_USAGE


def main(argv: list[str] | None = None) -> int:
    choice = paths.chosen_root()
    log_path = logs.start(paths.desktop_logs_dir(choice.root), paths.fallback_logs_dir())
    args = parse_args(sys.argv[1:] if argv is None else argv)
    print(f"[{APP_NAME}] {APP_NAME} {VERSION}, {'installed' if paths.is_frozen() else 'from the repo'}, Python "
          f"{platform.python_version()}, process {os.getpid()}\n[{APP_NAME}] root: {choice.root} ({choice.kind}, "
          f"from: {choice.source})\n[{APP_NAME}] code: {paths.PACKAGE_DIR}\n[{APP_NAME}] log: {log_path}", flush=True)
    if choice.notice:
        print(f"[{APP_NAME}] NOTICE: {choice.notice}", flush=True)
    if args.link_project or args.unlink_project:
        return link_action(args)
    if choice.error:
        native.message_box(choice.error, "error")
        return EXIT_USAGE
    if paths.is_frozen():
        os.chdir(paths.software_dir(choice.root))  # as `python -m cell_live` is started from software/
    if args.self_test:
        from . import selftest

        return selftest.run(Path(args.self_test), args.config, choice)
    native.set_app_id()
    lock = single_instance.InstanceLock()
    if not lock.acquire():
        shown = single_instance.bring_to_front()
        print(f"[{APP_NAME}] already running: this start ends", flush=True)
        native.message_box(single_instance.ALREADY_RUNNING_TEXT if shown
                           else single_instance.ALREADY_RUNNING_NO_WINDOW_TEXT, "info")
        return EXIT_ALREADY_RUNNING
    try:
        code = run_desktop(args, log_path, choice)
    finally:
        lock.release()
    print(f"[{APP_NAME}] ended with code {code}", flush=True)
    return code


def exit_for_sure(code: int, grace_s: float = EXIT_GRACE_S) -> None:
    """Everything is stopped and the port is closed. Should a library still hold the process, it ends after
    grace_s all the same: a CrossPoint that lingers keeps its files in use, and one that never ends would hold
    them for good."""
    def end() -> None:
        try:
            running = sorted(thread.name for thread in threading.enumerate()
                             if not thread.daemon and thread is not threading.main_thread())
            print(f"[{APP_NAME}] the process was ended {grace_s:g} s after everything was stopped: the libraries "
                  f"were still closing (threads of the program still running: {', '.join(running) or 'none'})", flush=True)
        finally:
            os._exit(code)

    timer = threading.Timer(grace_s, end)
    timer.daemon = True
    timer.start()


def run_and_exit() -> None:
    """What the frozen entry script (installer/crosspoint_entry.py) and `python -m cell_desktop` both call."""
    exit_code = main()
    exit_for_sure(exit_code)
    sys.exit(exit_code)


if __name__ == "__main__":
    run_and_exit()
