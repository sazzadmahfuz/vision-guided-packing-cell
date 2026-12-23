"""The Calibration tab's one session: which robot, the robot held for hand-guiding, and the work (picture, crosses,
positions, fit) with what was saved from it. Standard library only: the robot is calibration_robot.py, the work
calibration_crosses.py, files and settings calibration_files.py, and what the page reads calibration_view.py.

One session per backend. It holds at most one robot, never while a run is active, only with that robot's teacher
approval in the settings and the operator's word that the emergency stop is in reach, and it lets go by itself after
IDLE_LIMIT_S without a request from the page: a closed page must not leave a robot enabled for ever. Crosses and
recorded positions stay when the robot is let go. No move is ever sent (calibration_robot.ALLOWED).
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

from . import calibration_drive as drive, calibration_files as files, calibration_marks
from .calibration_crosses import CrossWork, Refused
from .calibration_picture import NoPicture
from .calibration_robot import KINDS, NOVA_HINT, HeldRobot, RobotProblem
from .gate import NOT_FOR_A_RUN, looks_like_approval

IDLE_LIMIT_S = 600.0  # the robot is let go after this long without a request from the page
WATCH_EVERY_S = 1.0
ESTOP_WORDS = "the teacher is present and the physical emergency stop is in reach"


class CalibrationSession:
    def __init__(self, context: Any, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 idle_limit_s: float = IDLE_LIMIT_S, watch_every_s: float = WATCH_EVERY_S) -> None:
        """context: the backend (LiveApp). Its link, poller, run, vision, config, config_store and reload are read
        when they are needed, so a Settings save can build them again under a session."""
        self.context, self.clock, self.sleep = context, clock, sleep
        self.idle_limit_s, self.watch_every_s = idle_limit_s, watch_every_s
        self.robot_key: str | None = None
        self.held: HeldRobot | None = None
        self.work = CrossWork()
        self.taught: dict[str, Any] | None = None  # what the last park place or travel height press did
        self.drive: dict[str, Any] = {}  # the calibration drive as this tab knows it (calibration_drive.py)
        self.message = ""
        self._deadline_s: float | None = None
        self._lock = threading.RLock()

    # The backend's parts, read when needed

    def links(self) -> dict[str, Any]:
        checks = getattr(getattr(self.context, "poller", None), "checks", None) or {}
        return {"m1": getattr(self.context, "link", None), "nova": getattr(checks.get("nova_feedback"), "link", None)}

    def run_active(self) -> bool:
        run = getattr(self.context, "run", None)
        return bool(run is not None and run.active)

    @property
    def config(self) -> Any:
        return getattr(self.context, "config", None)

    @property
    def holding(self) -> bool:
        return self.held is not None

    def holding_words(self) -> str:
        """'' or the sentence that refuses Arm and Start while this session holds a robot."""
        held = self.held
        return f"the Calibration tab holds the {held.name}: press Let go there first" if held is not None else ""

    def _say(self, ok: bool, message: str) -> dict[str, Any]:
        self.message = message
        return {"ok": ok, "message": message}

    def _trace(self, command: str, reply: str) -> None:
        hub = getattr(self.context, "hub", None)
        if hub is not None and self.robot_key is not None:  # the console's trace bar shows every command and its reply
            hub.publish({"source": f"calibration, {KINDS[self.robot_key].name}", "command": command, "reply": reply, "latency_ms": None}, "trace")

    def approval_problem(self, key: str) -> str:
        section = "dobot" if key == "m1" else "nova"
        found = ((getattr(self.config, "raw", None) or {}).get(section) or {}).get("teacher_approval") or {}
        if found.get("value") is None or found.get("status") in NOT_FOR_A_RUN or not looks_like_approval(found["value"]):
            return (f"{section}.teacher_approval does not hold the teacher's name and a date: nothing is sent to the "
                    f"{KINDS[key].name} without it (Settings screen)")
        return ""

    # Robot

    def choose(self, robot: Any) -> dict[str, Any]:
        with self._lock:
            if robot not in KINDS:
                return self._say(False, "choose the M1 Pro (m1) or the Nova 2 (nova)")
            if self.held is not None and robot != self.robot_key:
                return self._say(False, f"the {self.held.name} is still connected: press Let go first")
            if robot != self.robot_key and drive.is_running(self):
                return self._say(False, drive.DRIVING)
            if robot != self.robot_key:  # the crosses lie where one robot works: another robot starts with a new picture
                self.robot_key, self.taught = robot, None
                self.work.clear(picture=True)
            return self._say(True, f"{KINDS[robot].name} chosen")

    def hold(self, estop_in_reach: Any = False) -> dict[str, Any]:
        """Connect: clear an alarm, enable the robot and, on the M1 Pro, switch hand-guiding on."""
        with self._lock:
            if self.robot_key is None:
                return self._say(False, "choose the robot first")
            kind = KINDS[self.robot_key]
            if self.held is not None:
                return self._say(True, f"the {kind.name} is connected already")
            if estop_in_reach is not True:
                return self._say(False, f"tick '{ESTOP_WORDS}' first")
            if self.run_active():
                return self._say(False, "a run is active: the Calibration tab connects to no robot during a run")
            link = self.links().get(self.robot_key)
            busy = getattr(link, "control_session", None)
            problem = self.approval_problem(self.robot_key) or (
                f"the {kind.name} has no address in the settings" if link is None else
                f"the {kind.name} is in use: {busy.describe()}" if busy is not None else "")
            if problem:
                return self._say(False, problem)
            held = HeldRobot(kind, link, self.sleep, self._trace)
            try:
                held.open()
            except RobotProblem as error:
                return self._say(False, str(error))
            if self.run_active():  # a run started in the same moment: it comes first
                return self._say(False, f"a run started: {'; '.join(held.close())}")
            self.held = held
            self.touch()
            threading.Thread(target=self._watch, args=(held,), name="calibration-watchdog", daemon=True).start()
            how = "hand-guiding is on: push the arm by hand" if kind.software_drag else NOVA_HINT
            return self._say(True, f"{kind.name}: alarm cleared and robot enabled; {how}")

    def drag(self, on: Any) -> dict[str, Any]:
        with self._lock:
            if self.held is None:
                return self._say(False, "connect the robot first")
            if not isinstance(on, bool):
                return self._say(False, "hand-guiding is switched with on: true or on: false")
            try:
                self.held.drag(on)
            except RobotProblem as error:
                return self._say(False, str(error))
            return self._say(True, f"{self.held.name}: " + ("hand-guiding on: push the arm by hand" if on else "hand-guiding off: the arm holds its place"))

    def let_go(self, why: str = "Let go") -> dict[str, Any]:
        """Hand-guiding off, robot disabled, connection closed. The crosses and the recorded positions stay."""
        with self._lock:
            held, self.held, self._deadline_s = self.held, None, None
            if held is None:
                return self._say(True, "no robot is connected")
            reports = held.close()
            failed = any(" NOT " in report for report in reports)
            return self._say(not failed, f"{why}: {'; '.join(reports)}" + (
                ". CHECK THE ROBOT: it may still be enabled; the physical emergency stop disables it" if failed else ""))

    def stay(self) -> dict[str, Any]:
        """Nothing but 'a person is here': the route has counted the request already."""
        with self._lock:
            return self._say(self.held is not None, "the robot stays held" if self.held is not None else "no robot is connected")

    def touch(self) -> None:
        """A request from the page: the robot stays held for another idle_limit_s."""
        if self.held is not None:
            self._deadline_s = self.clock() + self.idle_limit_s

    def lets_go_in_s(self) -> float | None:
        deadline_s = self._deadline_s
        return None if self.held is None or deadline_s is None else max(0.0, deadline_s - self.clock())

    def watch_once(self, held: HeldRobot | None = None) -> bool:
        """One look of the watchdog. False when this robot is not held any more (also when it was let go here)."""
        with self._lock:
            if self.held is None or (held is not None and self.held is not held):
                return False
            if self._deadline_s is not None and self.clock() >= self._deadline_s:
                self.let_go(f"no request from the page for {self.idle_limit_s / 60.0:g} minutes")
                return False
            return True

    def _watch(self, held: HeldRobot) -> None:
        wait = threading.Event()
        while self.watch_once(held):
            wait.wait(self.watch_every_s)

    def rebind(self) -> None:
        """A Settings save built new link objects: the held robot's new link knows that it is held."""
        with self._lock:
            if self.held is None:
                return
            link = self.links().get(self.robot_key)
            if link is None or getattr(link, "ip", None) != getattr(self.held.link, "ip", None):
                self.let_go("the robot's address changed in the settings")
            else:
                self.held.rebind(link)

    # Picture, crosses and positions (calibration_crosses.py)

    def _work(self, action: Callable[..., str], *values: Any) -> dict[str, Any]:
        with self._lock:
            if drive.is_running(self):  # the rows are the drive's until it has ended
                return self._say(False, drive.DRIVING)
            try:
                return self._say(True, action(*values))
            except (Refused, NoPicture, RobotProblem, ValueError) as error:  # LiveConfigError is a ValueError
                return self._say(False, str(error))

    def freeze(self) -> dict[str, Any]:
        def frozen() -> str:
            age_s = self.config.value("control", "camera_frame_max_age_s") if self.config is not None else None
            return self.work.freeze(getattr(self.context, "vision", None), None if age_s is None else float(age_s))

        return self._work(frozen)

    def add_cross(self, u: Any, v: Any) -> dict[str, Any]:
        return self._work(self.work.add, u, v)

    def read_mark(self) -> dict[str, Any]:
        """One reading of the printed mark on the tool (calibration_marks.py): the camera finds it, nothing is clicked."""
        return self._work(calibration_marks.read, self)

    def remove(self, number: Any = None) -> dict[str, Any]:
        return self._work(self.work.remove, number)

    def reset(self) -> dict[str, Any]:
        return self._work(self.work.reset)

    def record(self, number: Any = None) -> dict[str, Any]:
        """The robot's position now becomes the robot point of a cross: the given one, or the first without one."""
        def recorded() -> str:
            if self.held is None:
                raise Refused("connect the robot first: its position is recorded while this tab holds it")
            index = self.work.index_to_record(number)
            return self.work.record(index, self.held.still_pose()["pose"][:3], self.held.name)

        return self._work(recorded)

    # Result, file and settings (calibration_files.py)

    def result(self) -> dict[str, Any] | None:
        """The lamp of the fit, once every cross has its position; None before."""
        if not self.work.complete():
            return None
        judged = files.judge(self.work.fit, [cross["robot_mm"] for cross in self.work.crosses], self.config)
        why_not = ("the mean error is above the limit" if judged["state"] == "FAIL" else
                   "a run is active: nothing is saved during a run" if self.run_active() else "")
        return {**judged, "can_save": not why_not, "why_not": why_not}

    def save(self) -> dict[str, Any]:
        """Save and use: write the file, then name it in the settings."""
        with self._lock:
            result, work = self.result(), self.work
            if result is None or not result["can_save"]:
                return self._say(False, result["why_not"] if result else work.fit_problem or "record the robot's position at every cross first (4 or more)")
            key, name = self.robot_key, KINDS[self.robot_key].name
            content = files.file_content(key, work.fit, work.picture.intrinsics, work.crosses)
            try:
                path = files.write_file(getattr(self.context, "calibration_dir", files.CALIBRATION_DIR), key, content)
            except (OSError, ValueError) as error:
                return self._say(False, f"the calibration file was not written: {error}")
            where = files.setting_path(path)
            numbers = f"{len(work.crosses)} crosses, mean error {content['mean_error_mm']:.2f} mm, worst {content['max_error_mm']:.2f} mm"
            done = files.save_settings(self.context, [files.entry(f"calib3d_{key}_file", where, (
                f"made on the Calibration tab on {content['created']}: the {name} guided by hand to {numbers}"))])
            if done["saved"]:
                words = f"In use now for the {name}: {where} ({numbers}). {files.STAYS}"
            else:
                words = (f"Written: {where} ({numbers}). NOT IN USE: {'; '.join(done['problems'])}. The console keeps the "
                         f"calibration it had until v2.calib3d_{key}_file names this file")
            work.saved = {"ok": bool(done["saved"]), "words": words, "file": where}
            return self._say(bool(done["saved"]), words)

    def teach(self, what: str) -> dict[str, Any]:
        """Park place or travel height: where the held robot stands now, saved as its settings."""
        with self._lock:
            if self.held is None:
                return self._say(False, "connect the robot first: the place is read while this tab holds it")
            try:
                entries, words = files.taught_entries(self.held.kind, what, self.held.still_pose())
            except (RobotProblem, ValueError) as error:
                return self._say(False, str(error))
            name, notes = self.held.name, files.taught_notes(self.config, self.robot_key, what, entries)
            done = files.save_settings(self.context, entries)  # builds the backend's parts again: self.held is not read after it
            if done["saved"]:
                message = f"Saved for the {name}: {words} ({', '.join(done['saved'])}). The next run uses it; the gate on the Run screen checks it"
            else:
                message = f"NOT saved ({words}): {'; '.join(done['problems'])}"
            self.taught = {"ok": bool(done["saved"]), "what": what, "words": message, "notes": notes if done["saved"] else []}
            return self._say(bool(done["saved"]), message)
