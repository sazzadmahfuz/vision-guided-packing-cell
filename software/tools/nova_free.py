"""Free the Nova 2 from a joint limit by hand. It sends NO move.

    python -m tools.nova_free [seconds]        (from software/, no run active)

Asked for by Sazzad at the cell on 10 Dec 2026 ("connect the robot. i tried pressing, but it dosent move"): after
run 20261210_145632 the Nova 2 stood with Joint 3 on its negative limit (-154 deg). In that state its controller
answers every move, also the one away from the limit, with alarm 69, and its drag button does nothing while the
robot is disabled and in alarm.

What this sends, on the dashboard port: ClearError, Stop (drops the paused move), EnableRobot. Then a person holds
the arm, presses its drag button and pulls the tool away from the base. If Joint 3 has not moved after BUTTON_S,
StartDrag is sent, which makes the arm free without the button: HOLD THE ARM. When Joint 3 is CLEAR_DEG inside its
limit, or when the time is over: StopDrag (if it was started) and DisableRobot. Teacher present, hand on the
emergency stop.
"""

from __future__ import annotations

import sys
import time

from cell_live.checks.nova import decode
from cell_live.dobot_link import DobotLink
from cell_live.live_config import load_live_config

LIMIT_DEG = -154.0  # where Joint 3 stood when the controller raised alarm 69 (run 20261210_145632)
CLEAR_DEG = 12.0  # Joint 3 this far inside the limit counts as free
BUTTON_S = 20.0  # how long the drag button gets before StartDrag is sent


def reply_of(connection) -> str:
    data = b""
    while not data.rstrip().endswith(b";"):
        chunk = connection.recv(1024)
        if not chunk:
            raise ConnectionError("the robot closed the dashboard port")
        data += chunk
    return data.decode("utf-8", "replace").strip()


def main() -> int:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 75.0
    link = DobotLink(load_live_config().value("nova", "ip"), 29999, 30004, 2.0)
    connection = link.open_control_socket(link.dashboard_port, 5.0)

    def send(command: str) -> str:
        connection.sendall(command.encode("utf-8"))
        answer = reply_of(connection)
        print(f"  {command} -> {answer}", flush=True)
        return answer

    def joint_3() -> float | None:
        joints = decode(link.read_feedback_bytes()[0]).get("joints_deg") or []
        return float(joints[2]) if len(joints) >= 3 and joints[2] is not None else None

    dragging = False
    try:
        send("ClearError()")
        send("Stop()")
        send("EnableRobot()")
        time.sleep(1.5)
        send("GetErrorID()")
        start_deg, started_s, free_since_s = joint_3(), time.monotonic(), None
        print(f"  Joint 3 at {start_deg} deg: press the drag button and pull the tool away from the base", flush=True)
        while time.monotonic() - started_s < seconds:
            now_deg = joint_3()
            waited_s = time.monotonic() - started_s
            if now_deg is not None and start_deg is not None and not dragging and waited_s > BUTTON_S and abs(now_deg - start_deg) < 1.0:
                print("  Joint 3 has not moved: StartDrag, the arm is free now, HOLD IT", flush=True)
                send("StartDrag()")
                dragging = True
            if now_deg is not None and now_deg > LIMIT_DEG + CLEAR_DEG:
                free_since_s = free_since_s or time.monotonic()
                if time.monotonic() - free_since_s > 1.5:
                    print(f"  Joint 3 at {now_deg:.1f} deg: clear of its limit", flush=True)
                    break
            else:
                free_since_s = None
            time.sleep(0.4)
        print(f"  Joint 3 at {joint_3()} deg at the end", flush=True)
    finally:
        try:
            if dragging:
                send("StopDrag()")
            send("DisableRobot()")
        finally:
            connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
