// The conveyor controls of the V2 cell, on the Run screen: a switch for each small conveyor, a Stop for the long
// conveyor, and the output test (one output, one level) for finding levels on the rebuilt cell. A press only asks the backend
// (control/idle_stop.py), which sets the output on the robot that owns it, with no run active. The Nova 2 gets
// nothing before nova.teacher_approval is filled in on the Settings screen.
import { isStale, postJSON, store } from "./api.js";
import { badge, h, say } from "./ui.js";

const BELTS = [
  { path: "belt-a", name: "Belt A (candy)", run: "belt_a_run", direction: "belt_a_dir" },
  { path: "belt-b", name: "Belt B (cards)", run: "belt_b_run", direction: "belt_b_dir" },
];
const OUTPUTS = ["long_run", "long_dir", "belt_a_run", "belt_a_dir", "belt_b_run", "belt_b_dir"]; // the rows of the output test
const NOTE = "They run as soon as they have power. Stop sets the robot's stop output; Run sets the direction (when its "
  + "level is known), then takes the stop away. The long conveyor (on the Nova 2) has Stop, and Run toward "
  + "the M1 Pro, which stops by itself after 1 s; during a run Pause stops all three. If a Stop is refused: the physical emergency stop.";
const TEST_NOTE = "For finding levels: each button sets ONE output and leaves it there. Watch the conveyor, then enter "
  + "what you found on the Settings screen. The long conveyor is on the Nova 2: it needs nova.teacher_approval, and its "
  + "speed needs v2.long_speed_ao_max_v.";

// What the row of one output says now, as its robot reports it: "M1 Pro DO4 commanded ON (it should be stopped)".
function said(id) {
  const row = store.components.get(id);
  if (!row) return { state: "UNKNOWN", name: id, words: "no row from the backend" };
  return { state: isStale(row) ? "UNKNOWN" : row.state, name: row.name, words: String(row.detail || "").split(";")[0] };
}

export function beltSwitches() {
  const result = h("div", { class: "small", "aria-live": "polite" });
  async function send(path, body, button) {
    button.disabled = true;
    try {
      const reply = await postJSON(path, body);
      result.textContent = reply.message;
      say(reply.message, reply.ok ? "info" : "warn");
    } catch (error) {
      result.textContent = error.message;
      say(error.message, "fail");
    }
    button.disabled = false;
  }
  const key = (label, cls, press) => {
    const button = h("button", { type: "button", class: cls, "data-operator": true }, label);
    button.addEventListener("click", () => press(button));
    return button;
  };
  const rows = BELTS.map((belt) => {
    const state = h("span", {});
    const words = h("span", { class: "muted small" });
    const stop = key("Stop", "danger", (button) => send(`/api/run/${belt.path}-stop`, {}, button));
    const run = key("Run", "", (button) => send(`/api/run/${belt.path}-run`, {}, button));
    return { belt, state, words, shown: "", el: h("div", { class: "choice-row" }, h("strong", {}, belt.name), stop, run, state, words) };
  });
  const long = { state: h("span", {}), words: h("span", { class: "muted small" }), shown: "" };
  long.el = h("div", { class: "choice-row" }, h("strong", {}, "Long conveyor"),
    key("Stop", "danger", (button) => send("/api/run/long-stop", {}, button)),
    key("Run", "", (button) => send("/api/run/long-run", {}, button)), long.state, long.words);
  const tests = OUTPUTS.map((id) => {
    const name = h("strong", {});
    const words = h("span", { class: "muted small" });
    const set = (value) => key(value ? "ON" : "OFF", "", (button) => send("/api/run/output-test", { output: id, value }, button));
    return { id, name, words, shown: "", el: h("div", { class: "choice-row" }, set(0), set(1), name, words) };
  });
  const volts = h("input", { type: "number", min: 0, max: 10, step: 0.1, placeholder: "V", "aria-label": "Long conveyor speed in volts" });
  const speed = key("Set speed", "", (button) => send("/api/run/output-test", { output: "long_speed", value: Number(volts.value) }, button));
  const el = h("div", { class: "field hidden" }, h("h2", {}, "Conveyors"), h("p", { class: "muted small" }, NOTE),
    ...rows.map((row) => row.el), long.el,
    h("details", {}, h("summary", {}, h("strong", {}, "Output test: one output, one level")), h("p", { class: "muted small" }, TEST_NOTE),
      ...tests.map((test) => test.el), h("div", { class: "choice-row" }, volts, speed, h("strong", {}, "Long conveyor speed"))),
    result);

  // Shows itself only on the V2 cell (the backend then sends these rows). Returns whether it is shown.
  function update() {
    const v2 = store.components.has("long_run");
    el.classList.toggle("hidden", !v2);
    for (const row of rows) {
      const now = said(row.belt.run);
      const direction = said(row.belt.direction).words;
      const shown = `${now.state}|${now.words}|${direction}`;
      if (shown === row.shown) continue;
      row.shown = shown;
      row.state.replaceChildren(badge(now.state));
      row.words.textContent = `${now.words}; ${direction}`;
    }
    const run = said("long_run");
    if (`${run.state}|${run.words}` !== long.shown) {
      long.shown = `${run.state}|${run.words}`;
      long.state.replaceChildren(badge(run.state));
      long.words.textContent = `${run.words}; ${said("long_dir").words}`;
    }
    for (const test of tests) {
      const now = said(test.id);
      const shown = `${now.name}|${now.words}`;
      if (shown === test.shown) continue;
      test.shown = shown;
      test.name.textContent = now.name;
      test.words.textContent = now.words;
    }
    return v2;
  }
  update();
  return { el, update };
}
