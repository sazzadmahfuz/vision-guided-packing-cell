// Calibration screen, the step "By itself: the arm carries its printed mark". It is the one part of this screen that
// makes a robot go, and only as on the Run screen: the run's own gate, Arm with a hand on the emergency stop, then
// Start. The backend keeps the arm token and says what is checked, armed, running and read (state.drive); this file
// shows it and sends four presses: arm, drive, resume, halt.
import { badge, confirmDialog, h } from "./ui.js";

const HAND = "My hand is on the physical emergency stop and the teacher is present";
const CLEAR = "Nothing stands where the arm goes: I looked, no box and no lid is on the long conveyor or the small belt there";
const ticks = { robot: null, hand: false, clear: false }; // for one robot and one drive: a redraw keeps them, a Start or another robot does not

const note = (words, bad = false) => h("p", { class: `small ${bad ? "result-fail" : "muted"}` }, words);
const line = (state, words) => h("div", { class: "cal-line" }, badge(state), h("span", {}, words));

function running(d, act) {
  const report = d.report || { places: 0, done: 0, taken: 0 };
  const words = d.state === "FAULT" ? `Stopped with a fault: ${d.fault}`
    : d.state === "PAUSED" ? `Paused: ${d.pause_reason}`
      : `The arm is on its way: place ${Math.min(report.done + 1, report.places)} of ${report.places}, the mark read at ${report.taken} so far`;
  return [line(d.state === "FAULT" ? "FAIL" : d.state === "PAUSED" ? "WARN" : "OK", words),
    h("div", { class: "choice-row" },
      d.state === "PAUSED" ? h("button", { type: "button", onclick: () => act("resume") }, "Go on") : null,
      h("button", { type: "button", class: "danger", onclick: endDrive(d, act) },
        d.after_fault === "stop" ? "End the drive (nothing moves)"
          : d.after_fault === "alarm" ? "End the drive (the arm is switched on again and parks)" : "Stop the drive (the arm goes to its park place)")),
    note("Keep clear of the arm. To stop at once: the SOFTWARE STOP at the top, or the physical emergency stop.")];
}

// After an alarm the run's Abort clears it, switches the arm on again and parks it: a person says yes to that first.
const endDrive = (d, act) => async () => {
  const sure = d.after_fault !== "alarm" || await confirmDialog({ title: "End the drive?", ok: "End the drive",
    body: "The alarm is cleared, the arm is switched on again and goes to its park place at its travel height. Keep clear of the arm." });
  if (sure) act("halt");
};

function gateList(gate) {
  return [h("ul", { class: "cal-gate" }, ...gate.items.map((item) => h("li", {}, line(item.ok ? "OK" : "FAIL", item.title),
    ...item.problems.map((words) => note(words, true))))), ...gate.notes.map((words) => note(words))];
}

function ended(report) {
  const enough = report.taken >= 4;
  return [line(enough && report.ended ? "OK" : "WARN", `${report.ended ? "" : "The drive was stopped before its end. "}The mark was read at ${report.taken} of ${report.places} places.`
    + (enough ? " Look at the result below and press Save and use." : " That is not enough for a calibration: see why below, then drive again.")),
  ...report.missed.map((words) => note(`No reading at ${words}`, true))];
}

export function driveStep(s, act) {
  const d = s.drive;
  if (!d.possible) return [note(d.why_not, true)];
  const about = note(`The ${s.robot_name} goes to its park place, carries its printed mark (code ${s.mark.id}) from place to place at its travel height, stands still at each for the camera and goes back. It never goes down, never switches its gripper on, and no conveyor runs. It goes to the places of the calibration in use, so one calibration by hand comes first.`);
  if (d.running) return [about, ...running(d, act)];
  if (ticks.robot !== s.robot) Object.assign(ticks, { robot: s.robot, hand: false, clear: false });
  const ready = () => ticks.hand && ticks.clear && !s.run_active;
  const arm = h("button", { type: "button", class: d.armed ? "" : "primary", disabled: !ready(),
    onclick: () => act("arm", { hand_on_estop: ticks.hand, clear: ticks.clear }) }, d.gate ? "Check and arm again" : "Check and arm");
  const start = h("button", { type: "button", class: d.armed ? "primary" : "", disabled: !d.armed || !ready(),
    onclick: () => { Object.assign(ticks, { hand: false, clear: false }); act("drive"); } }, "Start the drive");
  const tick = (name, words) => {
    const box = h("input", { type: "checkbox", checked: ticks[name] });
    box.addEventListener("change", () => { ticks[name] = box.checked; arm.disabled = !ready(); start.disabled = !d.armed || !ready(); });
    return h("label", { class: "switch" }, box, h("span", {}, words));
  };
  return [about,
    note("Before: fix the printed mark on the tool, facing up; take every box and lid off the long conveyor where this arm works; nobody within the arm's reach."),
    tick("clear", CLEAR), tick("hand", HAND),
    h("div", { class: "choice-row" }, arm, start),
    d.armed ? note(`Armed: Start must follow within ${Math.round(d.armed_for_s)} s of the check.`) : null,
    s.run_active ? note("A run is active: the drive is armed when it has ended.", true) : null,
    ...(d.gate ? gateList(d.gate) : []),
    ...(d.report ? ended(d.report) : [])];
}
