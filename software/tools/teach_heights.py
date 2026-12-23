"""Teach the arms' heights of the V2 cell with one key each: guide the cup to a place by hand, press the key, and the
height the robot reports is saved in live_config.json with its source.

    python -m tools.teach_heights          (from software/, with the console closed)

Asked for by Sazzad at the cell on 8 Dec 2026 ("make a key that will save the position after guiding the arm there").
The M1 Pro is enabled and put into hand-guiding (m switches it on and off): it holds no position and makes no move
of its own; nothing else is sent to it, and no output is switched. The Nova 2 is only read: guide it with the button
on its arm. Teacher present, hand on the emergency stop.

Keys:   m  M1 Pro hand-guiding on / off        s  show both positions again
        1  card pick     (M1 Pro: cup pressed on a card at the end of Belt B)
        2  card place    (M1 Pro: cup over the box, where the card is let go)
        3  lid pick      (M1 Pro: cup pressed on the lid where it lies)
        4  lid place     (M1 Pro: cup where it is when the lid sits on the box)
        5  candy pick    (Nova 2: cup pressed on a candy at the end of Belt A)
        6  candy place   (Nova 2: cup over the box, where a candy is let go)
        g b p r   lid height of the GREEN, BLUE, PINK, RED box   (M1 Pro: cup pressed on that box's lid where it lies)
        G B P R   closed box height of that box (Shift + the letter: cup where it is when the lid sits on the box)
        q  quit (M1 Pro hand-guiding off, robot disabled)
"""

from __future__ import annotations

import copy
import msvcrt
import time
from pathlib import Path

from cell_live.checks import build_link
from cell_live.checks.nova import decode
from cell_live.config_store import format_config
from cell_live.dobot_link import DobotLink
from cell_live.live_config import LiveConfig, load_live_config

KEYS = {"1": ("m1", "m1_card_pick_z_mm", "card pick"), "2": ("m1", "m1_card_place_z_mm", "card place"),
        "3": ("m1", "m1_lid_pick_z_mm", "lid pick"), "4": ("m1", "m1_lid_place_z_mm", "lid place"),
        "5": ("nova", "nova_candy_pick_z_mm", "candy pick"), "6": ("nova", "nova_candy_place_z_mm", "candy place"),
        **{letter: ("m1", f"m1_lid_pick_z_{colour}_mm", f"lid height of the {colour} box")
           for letter, colour in (("g", "green"), ("b", "blue"), ("p", "pink"), ("r", "red"))},
        **{letter: ("m1", f"m1_lid_place_z_{colour}_mm", f"closed box height of the {colour} box")
           for letter, colour in (("G", "green"), ("B", "blue"), ("P", "pink"), ("R", "red"))}}
ROBOTS = {"m1": "M1 Pro", "nova": "Nova 2"}


def reply_of(connection) -> str:
    data = b""
    while not data.rstrip().endswith(b";"):
        chunk = connection.recv(1024)
        if not chunk:
            raise ConnectionError("the robot closed the dashboard port")
        data += chunk
    return data.decode("utf-8", "replace").strip()


class M1:
    """The M1 Pro's dashboard port for this tool: enable and hand-guiding only."""

    def __init__(self, link: DobotLink) -> None:
        self.link, self.guiding = link, False
        self.connection = link.open_control_socket(link.dashboard_port, 5.0)

    def send(self, command: str) -> str:
        self.connection.sendall(command.encode("utf-8"))
        return reply_of(self.connection)

    def start(self) -> None:
        print("  M1 Pro:", self.send("ClearError()"), "|", self.send("EnableRobot()"))
        time.sleep(1.5)

    def guide(self, on: bool) -> None:
        print(f"  M1 Pro hand-guiding {'ON: push the arm' if on else 'OFF: the arm holds'} ->", self.send("StartDrag()" if on else "StopDrag()"))
        self.guiding = on

    def close(self) -> None:
        try:
            if self.guiding:
                self.guide(False)
            print("  M1 Pro:", self.send("DisableRobot()"))
        finally:
            self.connection.close()


def poses(m1_link: DobotLink, nova_link: DobotLink | None) -> dict[str, list[float] | None]:
    found: dict[str, list[float] | None] = {"m1": None, "nova": None}
    try:
        found["m1"] = m1_link.read_feedback().fields.get("pose_xyzr")
    except Exception as error:
        print("  M1 Pro not read:", error)
    if nova_link is not None:
        try:
            found["nova"] = decode(nova_link.read_feedback_bytes()[0]).get("pose_mm_deg")
        except Exception as error:
            print("  Nova 2 not read:", error)
    return found


def show(found: dict[str, list[float] | None]) -> None:
    for key, name in ROBOTS.items():
        pose = found[key]
        print(f"  {name}: " + ("not read" if not pose else f"x {pose[0]:.1f}  y {pose[1]:.1f}  Z {pose[2]:.1f} mm"))


def save(key: str, z_mm: float, pose: list[float], words: str, robot: str) -> None:
    live = load_live_config()
    raw = copy.deepcopy(live.raw)
    source = (f"taught at the cell on {time.strftime('%d %b %Y, %H:%M:%S')} with tools/teach_heights.py: the {robot} guided by hand to "
              f"'{words}', it reported x {pose[0]:.1f}, y {pose[1]:.1f}, z {pose[2]:.1f} mm")
    raw["v2"][key].update(value=round(z_mm, 1), status="VERIFIED", source=source)
    if raw["v2"]["heights_from"]["value"] != "taught":
        raw["v2"]["heights_from"].update(value="taught", source="taught heights since " + time.strftime("%d %b %Y, %H:%M")
                                         + " (tools/teach_heights.py); the camera's heights did not pick the card on 8 Dec", status="SETTING")
    LiveConfig(raw, live.path)  # must load
    Path(live.path).write_text(format_config(raw), encoding="utf-8")
    travel = raw["v2"][f"{'m1' if key.startswith('m1') else 'nova'}_travel_z_mm"]["value"]
    warn = "" if travel is None or z_mm < travel else f"   WARNING: not below the travel height {travel:g} mm"
    print(f"  SAVED v2.{key} = {z_mm:.1f} mm ({words}){warn}")


def main() -> int:
    config = load_live_config()
    m1_link = build_link(config)
    nova_ip = config.value("nova", "ip")
    nova_link = DobotLink(nova_ip, 29999, 30004, 2.0) if nova_ip else None
    print(__doc__.split("Keys:")[0].strip().split("\n\n")[0])
    print("\nKeys:" + __doc__.split("Keys:")[1].rstrip() + "\n")
    m1 = M1(m1_link)
    try:
        m1.start()
        show(poses(m1_link, nova_link))
        while True:
            key = msvcrt.getwch()  # the case matters: g is the green box's lid height, G its closed box height
            if key.lower() == "q":
                break
            if key.lower() == "m":
                m1.guide(not m1.guiding)
            elif key.lower() == "s":
                show(poses(m1_link, nova_link))
            elif key in KEYS:
                which, setting, words = KEYS[key]
                pose = poses(m1_link, nova_link)[which]
                if not pose:
                    print(f"  nothing saved: the {ROBOTS[which]} was not read")
                    continue
                save(setting, float(pose[2]), pose, words, ROBOTS[which])
    finally:
        m1.close()
    print("done. The values are in software/cell_live/live_config.json.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
