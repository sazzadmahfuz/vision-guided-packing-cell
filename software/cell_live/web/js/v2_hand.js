// The arms of the V2 cell by hand, on the Run screen: Home for each arm, and a round jog pad (X and Y on the ring,
// Z and the tool's turn beside it). A press only asks the backend (control/hand_presses.py, v2_hand.py). Home and
// Jog go through the run's own gate and its one-time arm token, with the switch "My hand is on the physical
// emergency stop" of the Run settings; a pad key is ONE step, checked by the backend with the limits of a run, and
// the next one is taken when the arm has done it. Nothing is decided here.
import { getJSON, loadRun, postJSON, store } from "./api.js";
import { ACTIVE } from "./cycle.js";
import { h, say } from "./ui.js";

const ARMS = [{ key: "m1", name: "M1 Pro", step: "M1" }, { key: "nova", name: "Nova 2", step: "NOVA" }];
const NOTE = "An arm moves only on your press, slowly and inside the limits of a run, with the switch above on. Home: up if it "
  + "stands low, then to its park place. Jog: one step per pad key; End jog switches the arm off where it stands. "
  + "Nothing looks at what stands under or beside the tool: look before each press.";
const PAD = [["Y+", "up", "y", 1], ["X+", "right", "x", 1], ["Y−", "down", "y", -1], ["X−", "left", "x", -1]];
const number = (value) => (Math.round(value * 10) / 10).toFixed(1);

export function armsByHand(handOnEstop) {
  let view = null; // GET /api/run/hand: where each arm stands, the hand run that is active
  let busy = false; // a press is on its way: one at a time
  const chosen = { mm: 10, deg: 5 };
  const key = (label, cls, press, title) => {
    const button = h("button", { type: "button", class: cls, "data-operator": true, title }, label);
    button.addEventListener("click", () => press(button));
    return button;
  };

  function choice(name, unit, values) {
    const row = h("div", { class: "segments" });
    const draw = () => { for (const button of row.children) button.classList.toggle("on", Number(button.dataset.value) === chosen[name]); };
    for (const value of values) {
      const button = key(`${value} ${unit}`, "", () => { chosen[name] = value; draw(); drawHubs(); });
      button.dataset.value = value;
      row.append(button);
    }
    draw();
    return row;
  }
  const steps = h("div", { class: "choice-row" }, h("strong", {}, "Step"), choice("mm", "mm", [1, 5, 10, 25]),
    h("strong", {}, "Turn"), choice("deg", "deg", [5, 15]));

  const cards = ARMS.map((arm) => {
    const card = { arm, shown: "", keys: [] };
    card.state = h("span", { class: "muted small" });
    card.pose = h("div", { class: "num small" });
    card.reach = h("div", { class: "muted small" });
    card.said = h("div", { class: "small hand-said", "aria-live": "polite" });
    card.home = key("Home", "", () => (jogging(arm) ? press(card, { do: "home" }) : begin(card, "home")),
      "To its park place: straight up first if it stands low");
    card.jog = key("Jog", "primary", () => begin(card, "jog"), "Switches the arm on for the pad: one step per press");
    card.end = key("End jog", "", () => press(card, { do: "done" }), "Switches the arm off where it stands");
    card.hub = h("span", { class: "jog-hub num" });
    const pad = PAD.map(([label, cls, axis, sign]) => key(label, cls, () => press(card, { axis, step: sign * chosen.mm })));
    const side = (label, axis, unit) => h("div", { class: "jog-side" },
      key(`${label}+`, "", () => press(card, { axis, step: chosen[unit] })), h("span", { class: "muted small" }, label === "Z" ? "height" : "tool"),
      key(`${label}−`, "", () => press(card, { axis, step: -chosen[unit] })));
    const z = side("Z", "z", "mm");
    const r = side("R", "r", "deg");
    card.keys = [...pad, ...z.querySelectorAll("button"), ...r.querySelectorAll("button")];
    card.el = h("div", { class: "hand-arm" }, h("div", { class: "hand-head" }, h("strong", {}, arm.name), card.state),
      card.pose, h("div", { class: "choice-row" }, card.home, card.jog, card.end),
      h("div", { class: "hand-pad-row" }, h("div", { class: "jog-pad" }, ...pad, card.hub), z, r), card.reach, card.said);
    return card;
  });
  const el = h("section", { class: "panel hidden" }, h("h2", {}, "Arms by hand"), h("p", { class: "muted small" }, NOTE), steps,
    h("div", { class: "hand-grid" }, ...cards.map((card) => card.el)));

  const stepOf = (arm, what) => `${arm.step}_${what}`;
  const doing = (arm, what) => ACTIVE(store.run) && store.run.step === stepOf(arm, what);
  const jogging = (arm) => doing(arm, "JOG");
  function drawHubs() { for (const card of cards) card.hub.textContent = `${chosen.mm} mm`; }

  function tell(card, reply, loud) {
    card.said.textContent = reply.message || "";
    card.said.className = `small hand-said${reply.ok ? "" : " result-fail"}`;
    if (loud || !reply.ok) say(`${card.arm.name}: ${reply.message}`, reply.ok ? "info" : "warn");
    if (reply.pose && view && view.robots && view.robots[card.arm.key]) view.robots[card.arm.key].pose = reply.pose;
  }

  async function ask(card, path, body, loud) {
    if (busy) return;
    busy = true;
    update();
    try {
      tell(card, await postJSON(path, body), loud);
    } catch (error) {
      tell(card, { ok: false, message: error.message }, loud);
    }
    busy = false;
    loadRun();
    load();
  }
  const begin = (card, what) => ask(card, "/api/run/hand-start", { robot: card.arm.key, what, hand_on_estop: Boolean(handOnEstop()) }, true);
  const press = (card, body) => ask(card, "/api/run/hand-press", { robot: card.arm.key, ...body }, false);

  async function load() {
    if (el.classList.contains("hidden")) return;
    try { view = await getJSON("/api/run/hand"); } catch (error) { view = null; }
    update();
  }

  // Shows itself only on the V2 cell (the backend then sends the long conveyor's row). Called on every run change.
  function update() {
    const v2 = store.components.has("long_run");
    if (v2 && el.classList.contains("hidden")) { el.classList.remove("hidden"); load(); }
    el.classList.toggle("hidden", !v2);
    const run = store.run;
    const active = ACTIVE(run);
    for (const card of cards) {
      const { arm } = card;
      const jog = jogging(arm);
      const home = doing(arm, "HOME");
      const stepping = jog && run.state === stepOf(arm, "JOG");
      const robot = view && view.robots ? view.robots[arm.key] : null;
      const pose = robot && robot.pose ? robot.pose : null;
      const now = view && view.active && view.active.robot === arm.key ? view.active : null;
      const words = jog ? (stepping ? "jog on: one step per press" : `jog ${String(run.state).toLowerCase()}: see the run controls`)
        : home ? "on its way to its park place" : active ? "another run is active" : "";
      const where = pose ? `x ${number(pose[0])}  y ${number(pose[1])}  z ${number(pose[2])} mm` : "position not read yet";
      const reach = jog && now ? `tool ${number(now.turn_deg)} deg from its taught direction; z may go from ${number(now.floor_z_mm)} to ${number(now.ceiling_z_mm)} mm` : "";
      const shown = `${words}|${where}|${reach}|${busy}|${active}|${jog}|${stepping}`;
      if (shown === card.shown) continue;
      card.shown = shown;
      card.state.textContent = words;
      card.pose.textContent = where;
      card.reach.textContent = reach;
      card.el.classList.toggle("on", jog);
      card.home.disabled = busy || (active && !stepping);
      card.jog.disabled = busy || active;
      card.end.disabled = busy || !stepping;
      card.end.classList.toggle("hidden", !jog);
      card.jog.classList.toggle("hidden", jog);
      for (const button of card.keys) button.disabled = busy || !stepping;
    }
  }

  drawHubs();
  update();
  const timer = setInterval(load, 2000);
  return { el, update, stop: () => clearInterval(timer) };
}
