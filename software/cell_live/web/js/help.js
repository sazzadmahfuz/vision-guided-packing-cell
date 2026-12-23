// Help screen: wiring summary (numbers read from /api/config), start-up order, what each status
// means, and what to do if something goes wrong.
import { getJSON } from "./api.js";
import { STATES, badge, h, text } from "./ui.js";

const MEANINGS = {
  OK: "The last check saw the component working.",
  WARN: "It answers, but something needs attention (for example a robot alarm).",
  FAIL: "The last check failed. The detail says why.",
  UNKNOWN: "Not checked yet, or the answer could not be read.",
  NOT_OBSERVABLE: "This PC cannot see it (not configured, or not connected to anything this PC can read).",
};

const WHAT_IF = [
  ["Robot is held by another program", "Close DobotStudio Pro and Choton's scripts. Only one program may hold the robot ports."],
  ["Robot unreachable", "Cable in LAN1, this PC on 192.168.1.x (not .6), robot powered. Then Check."],
  ["Camera NOT OBSERVABLE", "Open Settings and press Scan cameras. Use the right index, add the source, press Save. Then open Vision and press Start camera."],
  ["Object belt does not move although DO3 is at its run level", "The step pulses come from the box belt's UNO. Check that the UNO is powered (USB-C supply) and its sketch runs: the box belt moves when no box is at the sensor."],
  ["Dobot Nova 2 NOT OBSERVABLE", "The row says which of two reasons. Its address is not set (nova.ip): read it in DobotStudio Pro. Or this laptop has no address in nova.laptop_subnet (the row lists the addresses it found): give the laptop an address on the Nova 2's network as well (192.168.5.x, ASSUMED until the lab laptop's address is read; not the Nova 2's own), on a second network port or as a second address of the same port; the team decides which. Read the controller version under View More in DobotStudio Pro, enter nova.ip and nova.controller on the Settings screen (a save reloads the backend). The check only reads the robot's state; it sends nothing."],
  ["Dobot Nova 2 FAIL", "The M1 Pro run does not use the Nova 2: this row never blocks Arm and never makes the cell NOT READY. \"gave no state packet\": nothing came from port nova.feedback_port at nova.ip; the text after the colon gives the reason. \"does not have the V4 layout\": the controller may not be V4; note the test value from the row (lab test I5) and tell Sazzad before anything else."],
  ["Dobot Nova 2 state WARN", "The robot answers, but one of these is true: its mode is 9 (ERROR) or 11 (COLLISION); another robot model answers at nova.ip; or a stop bit shows an active stop (this counts only after nova.safety_low_active_confirmed has been set to true). Click the row on the Overview and read the whole text in the drawer, then look at the robot and its pendant. This console only reads the Nova 2 and cannot change its state. The WARN does not change READY, which is about the M1 Pro cell."],
  ["Dobot Nova 2 readiness WARN", "Expected: a reminder row that is never OK. It lists which of nova.speed_cap_percent, nova.workspace_limits_mm, nova.gripper_do and nova.teacher_approval are not set. It reads only live_config.json. The Nova 2 moves only through the safety gate of a run, which checks its own values."],
  ["Depth picture: no depth", "An ordinary USB camera has no depth picture. With a RealSense D435: install the package (python -m pip install pyrealsense2), check the link with python -m cell_live find-realsense (it must say usb3), set camera.kind to realsense in software/cell_live/live_config.json with a text editor (the Settings screen shows it but cannot change it), restart the backend and press Start camera."],
  ["Depth quality WARN, or no heights", "With a D435 the Vision screen says how good the depth is over the pick area. WARN when less than camera.depth_quality_min_valid_pct % of the pick area has a depth value, or the object belt is not flat in the depth picture (plane RMS above camera.depth_quality_max_rms_mm); the line says which. While it is not OK no heights are shown. A box or a lid never gets a height: it is measured only on the object belt. The heights are display only: the robot picks at the taught heights."],
  ["Vision model FAIL", "Install the package shown in the tile (python -m pip install ultralytics), then restart the backend."],
  ["PAUSED: no box", "Put an open, empty box on the box belt at the box slot (red mark on Vision), then Resume. A box with items in it is not seen as an open box: take it away first. While a run is paused the box belt may stand still: on 17 Nov it did not bring a box during a pause (the pause switches the belt enable DO16 off; whether DO16 also holds the box belt is still to confirm), so move the box by hand."],
  ["PAUSED: box not under the box slot", "The robot drops every item at the taught box slot (red mark on Vision). Move the open box until the mark is in its middle (the text says how far), keeping the box at the sensor so the box belt stays stopped. Resume."],
  ["Placing the objects", "Lay the card and the candies on the object belt, a few centimetres apart: touching items are seen as one. Either way round is fine: the robot turns each item into the direction of the box. An item is not counted while it touches the left or right end of the picture, or lies outside the pick area (the blue rectangle on Vision)."],
  ["PAUSED: not enough objects", "Put 1 card and 2 candies on the object belt, apart (see Placing the objects). Vision shows why an item is not counted (EDGE, out of reach, outside the pick area). Resume (the belt starts again)."],
  ["PAUSED: object missing", "An item moved or fell. Place it in the pick area, Resume (new pictures first), or Skip box."],
  ["PAUSED: lid not found or out of reach", "Lay the lid flat against the box on its downstream side (left of the box on Vision), the same way round as the box. The bottom of the picture cuts the far end of the box and of the lid a little: the run works out the lid's middle from its size, and the Lid line on Run and Vision says how many millimetres are outside. On the right of the box the lid's middle is about 390 mm from the robot: out of reach. A lid seen at the box slot is the filled box itself and is never picked. Resume, or Skip box."],
  ["An item lies crosswise in the box", "The robot turns each item so its long side lies along the open box; each pick row in the log says turn N deg. The direction is measured when the EMPTY box has stopped. If the log says the direction of the box is not known, start the box empty."],
  ["PAUSED: box did not leave", "Take the closed box off the box belt by hand. The belt brings the next box and stops at the sensor. Resume."],
  ["PAUSED: move refused", "The robot refused a move (outside its work area?). Check the Overview and the alarm text. Resume or Abort."],
  ["Object belt does not stop", "It stops when the set is in the pick area or a needed item reaches the red stop line on Vision. If an item there is not counted (EDGE, outside the pick area), see Placing the objects. Press Stop object belt (Run screen) or SOFTWARE STOP. If it still runs, the DO3 level is backwards: check dobot.belt_on_value in Settings (17 Nov: 0 runs the belt) and Choton's robot.belt_on."],
  ["Arm refused: the arm cannot move straight home", "Every run begins with a straight move home. From some places (17 Nov: the middle calibration mark) that line needs J1 beyond its range of 85 degrees and the robot would stop with an alarm. Move the arm first: stop the console, run Choton's 15_robot_setup.py, press x and click on the box belt where the box stands (the cup goes above it), press q, start the console again."],
  ["Checking a run afterwards", "Logs shows every row of the run. The camera picture of each decision (box, belt, each look, the closed box) is saved in testing/live_runs, in the folder named after the run, and the log row names the file."],
  ["FAULT", "Press the physical emergency stop if anything is unsafe. Read the fault text, Clear alarm, then Abort. Before the next Arm, the rows a run needs must be OK again, as in the start-up order (the box belt controller and the Dobot Nova 2 rows do not count); the safety gate on the Run screen decides."],
  ["The cell or the camera was moved", "Open Calibration and follow its steps for each robot. By hand: choose the robot, connect it (teacher present, emergency stop in reach), freeze a picture, click 6 to 8 tape crosses, touch each with the tool tip of the arm guided by hand, then Save and use; no press of these steps makes a robot go. By itself (step 2, with the printed mark on the tool and one calibration by hand before): Check and arm with a hand on the emergency stop, then Start the drive; the arm carries its mark from place to place at its travel height and the camera reads it. The taught heights stay; teach the park place again only when the robot itself was moved."],
  ["Backend connection lost (red banner, grey tiles)", "The page shows old data. Start python -m cell_live again in the software folder, then reload the page."],
];

function wiring(values) {
  const shown = (name, words) => (["", null, undefined].includes(values[name]) ? "not set yet (CONFIRM)" : words);
  const value = (name) => shown(name, text(values[name]));
  const output = (name) => shown(name, `DO${values[name]}`);
  return h("table", { class: "data" }, h("tbody", {},
    h("tr", {}, h("th", {}, "Robot"), h("td", {}, `Dobot M1 Pro at ${value("dobot.ip")}: dashboard port ${value("dobot.dashboard_port")}, moves ${value("dobot.move_port")}, feedback ${value("dobot.feedback_port")}`)),
    h("tr", {}, h("th", {}, "Object belt"), h("td", {}, `Cards and candies, belt ${value("belts.object_belt_serial")}. Its driver gets the step pulses from the box belt's UNO. The robot sets start and stop with ${output("dobot.belt_do")} (level ${value("dobot.belt_on_value")} runs it), direction with ${output("dobot.belt_dir_do")} and enable with ${output("dobot.belt_enable_do")}.`)),
    h("tr", {}, h("th", {}, "Box belt"), h("td", {}, `Boxes and lids, belt ${value("belts.box_belt_serial")}. Run by an ${value("arduino.board")} with the E18-D80NK sensor (Rashmika's sketch): it runs while the sensor is clear, stops 50 ms after the sensor sees a box and starts again 50 ms after the box is taken away. The UNO sends the step pulses for both belts. Rashmika calls it belt A. The camera confirms the box.`)),
    h("tr", {}, h("th", {}, "Box moves on"), h("td", {}, `belts.box_restart: ${value("belts.box_restart")}. Operator: a person takes the closed box away.`)),
    h("tr", {}, h("th", {}, "Vacuum"), h("td", {}, `Suction ${output("dobot.vacuum_do")}, blow-off ${output("dobot.blow_do")}`)),
    h("tr", {}, h("th", {}, "Camera"), h("td", {}, values["camera.kind"] === "realsense"
      ? `RealSense D435 (camera.kind realsense): colour ${value("camera.width_px")} x ${value("camera.height_px")} and a depth picture`
      : `USB camera index ${value("camera.index")}, ${value("camera.width_px")} x ${value("camera.height_px")}`)),
    h("tr", {}, h("th", {}, "Second robot"), h("td", {}, `Dobot Nova 2 at ${value("nova.ip")}: its state is read from port ${value("nova.feedback_port")} only, and this software has no motion code for it. This laptop needs an address in ${value("nova.laptop_subnet")} as well.`)),
    h("tr", {}, h("th", {}, "Robot reach"), h("td", {}, `${value("control.reach_min_mm")} to ${value("control.reach_max_mm")} mm from the robot origin`))));
}

export function render(root) {
  const wiringHost = h("div", {}, h("p", { class: "muted" }, "Loading the wiring from the config…"));
  root.append(h("div", { class: "help" },
    h("div", { class: "screen-head" }, h("h1", {}, "Help")),
    h("div", { class: "split even" },
      h("section", { class: "panel" },
        h("h2", {}, "Wiring (from live_config.json)"), wiringHost,
        h("h2", {}, "Start-up order (operator: Sazzad)"),
        h("ol", {},
          h("li", {}, "Laptop Ethernet on 192.168.1.x (not .6), cable in the robot's LAN1."),
          h("li", {}, "Only to see the Dobot Nova 2: the laptop also on its network (nova.laptop_subnet, 192.168.5.x, ASSUMED until the lab laptop's address is read; not the Nova 2's own address)."),
          h("li", {}, "Close DobotStudio Pro and Choton's scripts: only one program may hold the robot."),
          h("li", {}, "Robot powered. Physical emergency stop released and in reach of the operator."),
          h("li", {}, "Open CrossPoint (desktop or Start menu): its window is the operator window, and the backend starts and stops with it. From the source instead: python -m cell_live in the software folder, then http://127.0.0.1:8765/ in a browser. Only one of the two at a time."),
          h("li", {}, "Projector window: the button of that name in CrossPoint's side bar; in a browser http://127.0.0.1:8765/?viewer=1#/show (Viewer mode: the Live screen, the cell's state and the live pictures side by side)."),
          h("li", {}, "Overview: every hardware lamp OK (the box belt controller may be NOT OBSERVABLE: it is not connected to this PC; the Dobot Nova 2 rows may be in any state, NOT OBSERVABLE, WARN or FAIL: the M1 Pro run does not use them)."),
          h("li", {}, "Settings: lab values filled in, each with its status and source."),
          h("li", {}, "Run: hand on the physical emergency stop, tick the box, Arm, then Start within 60 s."))),
      h("section", { class: "panel" },
        h("h2", {}, "What each status means"),
        h("ul", {}, ...Object.keys(STATES).map((state) => h("li", {}, badge(state), " ", MEANINGS[state]))),
        h("p", {}, badge("OK", true), " grey: the data is old (more than two check intervals) or the backend connection is lost."),
        h("p", {}, h("span", { class: "tag" }, "file"), " a file on this PC (calibration, model), not a device. ",
          h("span", { class: "tag" }, "hardware"), " a device of the cell."),
        h("h2", {}, "Stops"),
        h("p", {}, h("strong", {}, "The physical emergency stop comes first."), " The SOFTWARE STOP switches the belt, suction and blow-off off and sends EmergencyStop to the robot. It is a software stop only and stays on screen in Viewer mode."),
        h("h2", {}, "What to do if"),
        h("table", { class: "data" }, h("tbody", {}, ...WHAT_IF.map(([problem, action]) => h("tr", {}, h("th", {}, problem), h("td", {}, action)))))))));

  getJSON("/api/config").then((config) => {
    const values = Object.fromEntries(config.entries.map((entry) => [`${entry.section}.${entry.key}`, entry.value]));
    wiringHost.replaceChildren(wiring(values));
  }).catch((error) => wiringHost.replaceChildren(h("p", { class: "result-fail" }, `Config not available: ${error.message}`)));
}
