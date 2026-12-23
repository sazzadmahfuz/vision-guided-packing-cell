// Calibration screen: the camera calibrated to one robot, in seven steps. The backend holds the session and says
// which step is open, what is done and what to do next (GET /api/calibration); this file shows it and sends the
// presses. In the steps of this file no press makes a robot go: the arm is guided by hand and only its own position
// is read. The one step in which the arm goes by itself is calibration_drive.js, behind the run's gate, Arm and Start.
import { getJSON, postJSON } from "./api.js";
import { driveStep } from "./calibration_drive.js";
import { crossPicture } from "./calibration_picture.js";
import { badge, confirmDialog, h, lamp, say, text } from "./ui.js";

const BASE = "/api/calibration";
const TITLES = {
  robot: "Robot", drive: "By itself: the arm carries its printed mark", connect: "By hand: connect and guide the arm", crosses: "Picture and tape crosses", touch: "Touch each cross",
  result: "Result", teach: "Park place and travel height (only after the cell was moved)",
};
const ESTOP = "The teacher is present and the physical emergency stop is in reach";
let estopTicked = false; // kept while the console is open, so a redraw does not untick it

const line = (state, words) => h("div", { class: "cal-line" }, badge(state), h("span", {}, words));
const note = (words, bad = false) => h("p", { class: `small ${bad ? "result-fail" : "muted"}` }, words);

function robotStep(s, act) {
  return [h("div", { class: "cal-robots" }, ...s.robots.map((robot) => h("button", {
    type: "button", class: `cal-robot${robot.key === s.robot ? " on" : ""}`, disabled: s.connected && robot.key !== s.robot,
    onclick: () => act("robot", { robot: robot.key }),
  }, h("strong", {}, robot.name), h("span", { class: "small" }, `hand-guiding: ${robot.hand_guiding}`),
  robot.in_use ? h("span", { class: "cal-line small" }, badge(robot.in_use.state), h("span", {}, `in use now: ${text(robot.in_use.words)}`))
    : h("span", { class: "small" }, "no calibration in use"),
  robot.approval_problem ? h("span", { class: "small result-fail" }, robot.approval_problem) : null)))];
}

function connectStep(s, act, position) {
  if (!s.connected) {
    const tick = h("input", { type: "checkbox", checked: estopTicked });
    const connect = h("button", { type: "button", class: "primary", disabled: !estopTicked || s.run_active,
      onclick: () => act("connect", { estop_in_reach: estopTicked }) }, `Connect the ${s.robot_name}`);
    tick.addEventListener("change", () => { estopTicked = tick.checked; connect.disabled = !estopTicked || s.run_active; });
    return [note("Connect clears an alarm and switches the robot on, so that its arm can be guided by hand. No move is sent."),
      h("label", { class: "switch" }, tick, h("span", {}, ESTOP)), connect,
      s.run_active ? note("A run is active: no robot is connected during a run.", true) : null];
  }
  const guide = s.hand_guiding === null ? note("Press the drag button on the arm and push the tool by hand.")
    : h("button", { type: "button", onclick: () => act("drag", { on: !s.hand_guiding }) }, s.hand_guiding ? "Hand-guiding off (the arm holds its place)" : "Hand-guiding on");
  const minutes = s.lets_go_in_s === null ? null : Math.ceil(s.lets_go_in_s / 60);
  return [line(s.robot_now.state, s.robot_now.words), position,
    h("div", { class: "choice-row" }, guide, h("button", { type: "button", class: "danger", onclick: () => act("release") }, "Let go")),
    minutes === null ? null : h("div", { class: "choice-row small muted" }, `Without a press here the robot is let go by itself in ${minutes} min.`,
      minutes <= 3 ? h("button", { type: "button", class: "ghost", onclick: () => act("stay") }, "Stay connected") : null)];
}

function crossesStep(s, act) {
  const count = s.crosses.length;
  const sure = (action, title, body, ok) => async () => { if (!count || await confirmDialog({ title, body, ok })) act(action); };
  const start = async () => {
    try { const reply = await postJSON("/api/vision/start"); say(reply.message, reply.ok ? "info" : "warn"); } catch (error) { say(error.message, "fail"); }
  };
  return [s.camera.ready ? null : h("div", { class: "choice-row" }, note(`No camera picture with depth: ${text(s.camera.reason)}`, true),
    h("button", { type: "button", class: "ghost", onclick: start }, "Start camera")),
  note(`Stick ${s.crosses_wanted.advised}. Guide the arm out of the camera's view and freeze. Then click the middle of each cross in the picture, in the order you will touch them.`),
  h("div", { class: "choice-row" },
    h("button", { type: "button", class: s.picture ? "" : "primary", disabled: !s.camera.ready,
      onclick: sure("freeze", "Freeze a new picture?", "The clicked crosses and their positions are taken out: a new picture needs new clicks. Readings of the mark stay.", "Freeze") },
    s.picture ? "Freeze a new picture" : "Freeze picture"),
    h("button", { type: "button", disabled: !count, onclick: () => act("undo") }, "Undo last"),
    h("button", { type: "button", disabled: !count, onclick: sure("reset", "Take all crosses out?", "Their recorded positions go with them.", "Take all out") }, "Take all out")),
  note(`${count} cross(es) and readings: ${s.crosses_wanted.least} at least; at most ${s.crosses_wanted.most} crosses and ${s.crosses_wanted.most} readings.`),
  s.mark ? h("div", { class: "cal-mark-way" },
    note(`Or with the printed mark on the tool (code ${s.mark.id}, ${s.mark.side_mm} mm wide): move the arm by hand until the camera sees the mark, let it stand still and press. Nothing is clicked and nothing is touched. Turn the tool between the readings, and touch one tape cross with the tip the first time.`),
    h("button", { type: "button", onclick: () => act("mark") }, "Read the mark on the tool")) : null];
}

function touchStep(s, act) {
  return [note("Guide the tool tip exactly onto the cross, let it stand still, then record. The robot's own position is read; nothing moves it."),
    s.current ? h("button", { type: "button", class: "primary cal-record", onclick: () => act("record") }, `Record position for cross ${s.current}`)
      : note("Every cross has its position. Record again on a row replaces one.")];
}

function resultStep(s, act) {
  const result = s.result;
  if (!result) return [note(s.fit_problem || "The result comes when every cross has its position.", Boolean(s.fit_problem))];
  return [line(result.state, result.words), ...result.notes.map((words) => note(words)),
    h("button", { type: "button", class: "primary", disabled: !result.can_save, onclick: () => act("save") }, "Save and use"),
    result.why_not ? note(result.why_not, true) : null,
    s.saved ? line(s.saved.ok ? "OK" : "FAIL", s.saved.words) : null];
}

function teachStep(s, act) {
  const ask = (what, title, body) => async () => { if (await confirmDialog({ title, body, ok: "Save" })) act(what); };
  return [note("Where the robot stands now becomes its park place, or the height it stands at its travel height. The taught pick and place heights are not changed here."),
    h("table", { class: "data" }, h("tbody", {}, ...Object.entries(s.taught_now).map(([name, value]) =>
      h("tr", {}, h("th", { class: "mono" }, `v2.${name}`), h("td", { class: "mono" }, text(value)))))),
    h("div", { class: "choice-row" },
      h("button", { type: "button", onclick: ask("park", "Save this place as the park place?", "Every run sends the arm to its park place first: it must be clear of the conveyors and of the camera's view.") }, "Save as park place"),
      h("button", { type: "button", onclick: ask("travel", "Save this height as the travel height?", "Every carry is made at this height: it must be above every box and every taught height.") }, "Save as travel height")),
    s.taught ? line(s.taught.ok ? "OK" : "FAIL", s.taught.words) : null,
    ...(s.taught ? s.taught.notes.map((words) => note(words, true)) : [])];
}

const BODIES = { robot: robotStep, drive: driveStep, connect: connectStep, crosses: crossesStep, touch: touchStep, result: resultStep, teach: teachStep };

function crossTable(s, act) {
  if (!s.crosses.length) return note("No cross yet.");
  const fit = s.fit ? `Fit of ${s.fit.crosses} crosses: mean error ${s.fit.mean_error_mm.toFixed(2)} mm, worst ${s.fit.max_error_mm.toFixed(2)} mm (goal ${s.limits.goal_mm} mm, limit ${s.limits.redo_mm} mm).` : "";
  return h("div", {}, h("table", { class: "data ledger cal-table" },
    h("thead", {}, h("tr", {}, ...["cross", "picture (px)", "depth (mm)", "robot x, y, z (mm)", "error (mm)", ""].map((title, index) => h("th", { class: index > 0 && index < 5 ? "num" : "" }, title)))),
    h("tbody", {}, ...s.crosses.map((cross) => h("tr", { class: cross.number === s.current ? "cal-row-now" : "" },
      h("td", {}, h("strong", {}, cross.number), cross.mark ? " mark" : ""), h("td", { class: "num mono" }, `${cross.u}, ${cross.v}`), h("td", { class: "num mono" }, cross.depth_mm),
      h("td", { class: "num mono" }, cross.robot_mm ? cross.robot_mm.map((value) => value.toFixed(1)).join(", ") : "not recorded"),
      h("td", { class: "num mono" }, cross.error_mm === null ? "" : cross.error_mm.toFixed(2)),
      h("td", {}, h("div", { class: "choice-row" },
        s.connected && !cross.mark ? h("button", { type: "button", class: "ghost", onclick: () => act("record", { number: cross.number }) }, cross.robot_mm ? "Record again" : "Record") : null,
        h("button", { type: "button", class: "ghost", onclick: () => act("undo", { number: cross.number }) }, "Take out"))))))),
  fit ? note(fit) : null, s.fit && s.fit.mark_words ? note(s.fit.mark_words) : null, s.fit_problem ? note(s.fit_problem, true) : null);
}

export function render(root) {
  const next = h("p", { class: "cal-next", "aria-live": "polite" }, "…");
  const list = h("ol", { class: "cal-steps" });
  const table = h("div");
  const position = h("p", { class: "mono cal-at" });
  let state = null;
  let busy = false;
  let drawn = "";

  async function act(name, body = {}) {
    if (busy) return;
    busy = true;
    try {
      const reply = await postJSON(`${BASE}/${name}`, body);
      say(reply.message, reply.ok ? "info" : "warn", reply.ok ? 6000 : 0);
      draw(reply.state);
    } catch (error) {
      say(error.message, "fail", 0);
    }
    busy = false;
  }
  const picture = crossPicture((u, v) => act("cross", { u, v }));

  function draw(s) {
    state = s;
    next.textContent = s.next;
    const at = s.robot_now.position;
    position.textContent = at ? `x ${at.x_mm.toFixed(1)}   y ${at.y_mm.toFixed(1)}   z ${at.z_mm.toFixed(1)} mm` : "";
    picture.update(s);
    // Rebuilt only when something a person reads or presses changed: the position (above) and the seconds left do
    // not count, so a press is never lost to a redraw while the arm is guided.
    const calm = JSON.stringify({ ...s, robot_now: [s.robot_now.state, s.robot_now.words], lets_go_in_s: s.lets_go_in_s === null ? null : Math.ceil(s.lets_go_in_s / 60), message: "", next: "" });
    if (calm === drawn) return;
    drawn = calm;
    const now = s.steps.find((step) => step.open && !step.done);
    list.replaceChildren(...s.steps.map((step, index) => h("li", { class: `cal-step${step.open ? "" : " locked"}${step === now ? " now" : ""}` },
      h("div", { class: "cal-step-head" }, h("span", { class: "cal-no" }, index + 1), h("h2", {}, step.id === "robot" && s.robot_name ? `Robot: ${s.robot_name}` : TITLES[step.id]),
        step.done ? h("span", { class: "cal-chip st-OK" }, lamp("OK"), "done") : step.open ? h("span", { class: "cal-chip" }, "open") : h("span", { class: "cal-chip muted" }, "after the step before")),
      step.open && !(step.id === "robot" && s.connected) ? h("div", { class: "cal-body" }, ...BODIES[step.id](s, act, position)) : null)));
    table.replaceChildren(crossTable(s, act));
  }

  root.append(
    h("div", { class: "screen-head" }, h("h1", {}, "Calibration"), h("span", { class: "muted" }, "the camera to one robot: the arm carries its printed mark by itself, or tape crosses are touched with the arm guided by hand")),
    next,
    h("div", { class: "cal-grid" }, list, h("section", { class: "panel" }, h("h2", {}, "Frozen picture"), picture.el, h("h2", {}, "Crosses"), table)));

  async function refresh() {
    if (busy) return;
    try { draw(await getJSON(BASE)); } catch (error) { next.textContent = `No answer from the backend (${error.message}).`; }
  }
  refresh();
  const timer = setInterval(refresh, 1000);
  return () => {
    clearInterval(timer);
    if (state && state.drive.running) say(`The ${state.robot_name} is still on its calibration drive: its Stop is on the Calibration and Run screens.`, "warn", 0);
    if (state && state.connected) say(`The ${state.robot_name} is still connected: go back to Calibration and press Let go (it is let go by itself after ${Math.round(state.idle_limit_s / 60)} minutes).`, "warn", 0);
  };
}
