"""Enable the Nova 2 so that its drag button works, for guiding it by hand (the 3D calibration). It sends NO move.

    python -m tools.nova_hold [minutes]        (from software/, with no run active)

Asked for by Sazzad at the cell on 10 Dec 2026 ("connect the nova 2 so that arm can be moved"), while Choton's
calibration script was open: that script only listens to the Nova 2, and the arm's drag button does nothing while
the robot is disabled (found the same afternoon, tools/nova_free.py).

What this sends, on the dashboard port: ClearError, Stop (drops a paused move), EnableRobot. After that only
RobotMode, a question, every 15 s. No StartDrag: the arm is free only while a person holds its drag button, and it
holds its place when the button is let go. It ends with DisableRobot when the time is over, when the file STOP_FILE
appears, or on Ctrl+C. Hand on the emergency stop while the arm is enabled.
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

from cell_live.dobot_link import DobotLink
from cell_live.live_config import load_live_config

STOP_FILE = Path(tempfile.gettempdir()) / "nova_hold.stop"  # create this file to end early (the arm is disabled first)
MODES = {4: "disabled", 5: "enabled, standing still", 6: "hand-guiding (drag button held)", 7: "moving", 9: "ALARM", 10: "paused"}


def reply_of(connection) -> str:
    data = b""
    while not data.rstrip().endswith(b";"):
        chunk = connection.recv(1024)
        if not chunk:
            raise ConnectionError("the robot closed the dashboard port")
        data += chunk
    return data.decode("utf-8", "replace").strip()


def main() -> int:
    minutes = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0
    STOP_FILE.unlink(missing_ok=True)
    link = DobotLink(load_live_config().value("nova", "ip"), 29999, 30004, 2.0)
    connection = link.open_control_socket(link.dashboard_port, 5.0)

    def send(command: str, show: bool = True) -> str:
        connection.sendall(command.encode("utf-8"))
        answer = reply_of(connection)
        if show:
            print(f"  {command} -> {answer}", flush=True)
        return answer

    try:
        send("ClearError()")
        send("Stop()")
        send("EnableRobot()")
        time.sleep(1.5)
        send("GetErrorID()")
        print(f"  The Nova 2 is enabled for {minutes:g} min: hold its drag button to move it. To end: create {STOP_FILE} or press Ctrl+C", flush=True)
        ends_s, last = time.monotonic() + minutes * 60.0, None
        while time.monotonic() < ends_s and not STOP_FILE.exists():
            answer = send("RobotMode()", show=False)
            number = answer.split("{")[1].split("}")[0] if "{" in answer else "?"
            if number != last:
                print(f"  robot mode {number}: {MODES.get(int(number), 'see the Dobot manual') if number.isdigit() else answer}", flush=True)
                last = number
            for _ in range(30):  # 15 s, looking for the stop file every half second
                if STOP_FILE.exists() or time.monotonic() >= ends_s:
                    break
                time.sleep(0.5)
    except KeyboardInterrupt:
        print("  Ctrl+C", flush=True)
    finally:
        try:
            send("DisableRobot()")
        finally:
            connection.close()
            STOP_FILE.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
