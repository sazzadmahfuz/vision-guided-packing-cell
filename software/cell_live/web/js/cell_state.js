// The Live screen's words: one lamp per device of the cell, and one state for the whole cell (NO CONNECTION,
// FAULT, PAUSED, RUNNING, READY or NOT READY) with lines that say why and what the operator does next.
// Pure functions of what the backend sent (components, GET /api/run, /api/vision, /api/config): no page, no
// requests, no actions. The safety gate on the Run screen still decides before Arm; nothing here replaces it.

// Copied from WORST in js/patchbay.js (first = needs attention most); tests/test_web_live.py keeps the two equal.
export const WORST = ["FAIL", "WARN", "UNKNOWN", "NOT_OBSERVABLE", "OK"];
export const WORDS = { OK: "OK", WARN: "WARN", FAIL: "FAIL", UNKNOWN: "UNKNOWN", NOT_OBSERVABLE: "NOT OBSERVABLE" };
const GATE = "the safety gate on the Run screen decides before Arm";

// checks: the components whose worst state is the lamp. sub: components shown as a line only, never the lamp.
// needed: the cell is NOT READY while the lamp is not OK. seenOnly: the lamp is the worst of the checks that
// observe something; when none does it is NOT OBSERVABLE with the unseen line, and it does not block READY.
export const DEVICES = [
  { id: "m1pro", name: "M1 Pro", checks: ["dobot_dashboard", "dobot_feedback"], needed: true },
  { id: "nova2", name: "Nova 2", checks: ["nova_feedback"], sub: ["nova_readiness"], needed: false },
  { id: "camera", name: "Camera", checks: ["camera", "vision_model", "calibration"], needed: true },
  { id: "object_belt", name: "Object belt", checks: ["object_belt_do3", "object_belt_dir", "object_belt_power"], needed: true },
  { id: "box_belt", name: "Box belt", checks: ["box_belt_nano", "box_belt_do"], needed: true, seenOnly: true,
    unseen: ["the UNO is not connected to this laptop", "the camera confirms the box"] },
  { id: "vacuum", name: "Vacuum", checks: [], needed: false }, // dobot.vacuum_do and the dobot_feedback output bits
];

// Checks left off the strip on purpose, each with the reason.
export const LEFT_OFF = {
  robodk: "RoboDK is a program on this laptop for planning moves, not a device of the cell; the Overview shows it",
};

// The next thing the operator does for each pause reason of control/states.py (the words of the Help screen).
export const PAUSE_NEXT = {
  "no box": "put an open, empty box on the box belt at the box slot (red mark on Vision)",
  "box not under the box slot": "move the open box until the red mark on Vision is in its middle; keep it at the sensor",
  "not enough objects": "put 1 card and 2 candies on the object belt, apart; the belt starts again on Resume",
  "object missing": "put the item back in the pick area (Resume takes new pictures first), or Skip box",
  "lid not found or out of reach": "lay the lid flat against the box, on its left on Vision, the same way round; or Skip box",
  "box did not leave": "take the closed box off the box belt by hand; the belt brings the next box",
  "move refused": "read the alarm text on the Overview; Abort if the move cannot work",
  "paused by the operator": "make the cell ready again; Skip box and Abort are on the Run screen too",
};
const NEXT_KEYS = Object.keys(PAUSE_NEXT).sort((a, b) => b.length - a.length);

// The reason is "reason" or "reason: detail" (cycle.py); the longest matching reason wins.
export function pauseNext(reason) {
  const said = String(reason || "");
  const key = NEXT_KEYS.find((text) => said === text || said.startsWith(`${text}:`));
  return key ? PAUSE_NEXT[key] : "see Help: PAUSED, for this reason";
}

const known = (state) => (WORST.includes(state) ? state : "UNKNOWN");
const result = (state, lines, old = false) => ({ state, word: WORDS[state], lines, old });
const worstOf = (items) => items.reduce((worst, item) => (WORST.indexOf(item.state) < WORST.indexOf(worst.state) ? item : worst));
const fixed = (value) => Number(value).toFixed(1);

// An old (stale) answer counts as UNKNOWN and keeps its dashed ring.
function seen(component, isStale) {
  const old = isStale(component);
  return { component, old, state: old ? "UNKNOWN" : known(component.state) };
}

// The camera picture against the gate's age limit (control.camera_frame_max_age_s), from GET /api/vision.
// It decides the lamp only when both ages are known, or when the camera stopped with an error; a live view
// that is not started is normal while idle (Arm starts the camera), so then it is a line only (state null).
function pictureAge(vision) {
  if (!vision) return { state: null, line: "picture age unknown: no answer from GET /api/vision" };
  if (vision.state === "FAIL") return { state: "FAIL", line: `camera stopped: ${vision.reason || "no reason given"}` };
  // An empty reason with NOT_OBSERVABLE is "not started yet" (vision_service); any other reason is said as it is.
  const notStarted = vision.state === "NOT_OBSERVABLE" && !vision.reason;
  if (notStarted) return { state: null, line: "no live picture: camera not started (Arm starts it)" };
  if (vision.state !== "OK") return { state: null, line: `no live picture: ${vision.reason || WORDS[known(vision.state)]}` };
  const age = (vision.camera || {}).frame_age_s;
  const limit = vision.frame_max_age_s;
  if (typeof age !== "number") return { state: null, line: "no camera frame yet" };
  if (typeof limit !== "number") return { state: null, line: `picture ${fixed(age)} s old (age limit not known)` };
  return { state: age <= limit ? "OK" : "WARN", line: `picture ${fixed(age)} s old (the gate allows ${fixed(limit)} s)` };
}

// The vacuum output as the robot commands it: commanded state only, not proof of suction. Never OK: this PC does
// not see the suction, and the bit order of the output bits is CONFIRM (checks/dobot.py), so it is NOT OBSERVABLE.
function vacuumState(components, extras) {
  const entries = (extras.config && extras.config.entries) || [];
  const entry = entries.find((item) => item.section === "dobot" && item.key === "vacuum_do");
  if (!entry) {
    const code = extras.configCode;
    const why = code === 403 ? "GET /api/config answered HTTP 403"
      : code === 404 ? "this backend has no settings (GET /api/config answers 404)"
        : code === 200 ? "dobot.vacuum_do is not in the settings"
          : code ? `GET /api/config failed (HTTP ${code})` : "the settings are not loaded";
    return result("NOT_OBSERVABLE", [`vacuum output not known here: ${why}`]);
  }
  if (entry.value === null || entry.value === undefined) return result("NOT_OBSERVABLE", ["dobot.vacuum_do is not set"]);
  const channel = Number(entry.value);
  const feedback = components.get("dobot_feedback");
  const outputs = feedback && (feedback.data || {}).digital_outputs_on;
  if (!feedback || (extras.isStale || (() => false))(feedback) || !Array.isArray(outputs)) {
    return result("NOT_OBSERVABLE", [`DO${channel}: no fresh robot feedback`]);
  }
  return result("NOT_OBSERVABLE", [`DO${channel} commanded ${outputs.includes(channel) ? "ON" : "OFF"}`, "bit order CONFIRM; not proof of suction"]);
}

export function deviceState(device, components, extras = {}) {
  if (device.id === "vacuum") return vacuumState(components, extras);
  const isStale = extras.isStale || (() => false);
  let found = device.checks.map((id) => components.get(id)).filter(Boolean).map((component) => seen(component, isStale));
  if (device.seenOnly) {
    const observing = found.filter((item) => item.component.state !== "NOT_OBSERVABLE");
    if (!observing.length) return result("NOT_OBSERVABLE", [...device.unseen]);
    found = observing;
  }
  const picture = device.id === "camera" ? pictureAge(extras.vision) : null;
  if (picture && picture.state) found = [...found, { component: { detail: picture.line }, old: false, state: picture.state }];
  if (!found.length) return result("NOT_OBSERVABLE", ["no check reports on it in this backend"]);
  const worst = worstOf(found);
  const lines = [`${worst.old ? "old data: " : ""}${worst.component.detail || WORDS[worst.state]}`];
  if (picture && !lines.includes(picture.line)) lines.push(picture.line);
  for (const id of device.sub || []) {
    const sub = components.get(id);
    if (sub) lines.push(`readiness: ${WORDS[seen(sub, isStale).state]}, ${sub.detail || ""}`);
  }
  return result(worst.state, lines, worst.old);
}

// cut: the indexes of the lines that come from the run or the checks and can be long (a fault text, a pause reason,
// the devices not OK); show.css cuts only these at 2 rows. The fixed lines that say what to do next are never cut.
const cell = (state, word, lines, cut = []) => ({ state, word, lines, cut });

// extras: isStale(component), vision (GET /api/vision), config (GET /api/config), configCode and runCode (HTTP codes,
// 0 = no answer), labels (step and state words, cycle.js). There is no RUNNING run state: running = not IDLE,
// PAUSED or FAULT and not finished.
export function cellState(run, components, connected, extras = {}) {
  if (!connected) {
    return cell("FAIL", "NO CONNECTION", ["no answer from the backend: the page shows old data",
      "start python -m cell_live again in the software folder, then reload the page"]);
  }
  if (!run) {
    return extras.runCode === 404
      ? cell("NOT_OBSERVABLE", "NO RUN", ["this backend has no run (GET /api/run answers 404)", "the device lamps still come from the checks"])
      : cell("UNKNOWN", "RUN UNKNOWN", ["no answer from GET /api/run yet"]);
  }
  if (run.state === "FAULT") {
    return cell("FAIL", "FAULT", [run.fault || "fault without a text", "physical stop if anything is unsafe; Run screen: Clear alarm, then Abort"], [0]);
  }
  if (run.state === "PAUSED") {
    const reason = run.pause_reason || "no reason given";
    return cell("WARN", "PAUSED", [reason, pauseNext(reason), "Resume on the Run screen"], [0]);
  }
  if (run.state && run.state !== "IDLE" && !run.finished) {
    const labels = extras.labels || {};
    const step = labels[run.step] || labels[run.state] || run.step || run.state;
    const time = typeof run.step_elapsed_s === "number" ? ` (${run.step_elapsed_s.toFixed(0)} s in this step)` : "";
    return cell("OK", "RUNNING", [`${step}${time}`, `box ${run.box ?? "?"} of ${run.boxes ?? "?"}`], [0]);
  }
  const last = run.finished && run.fault ? [`the last run ended with a fault: ${run.fault}`] : [];
  const blocking = DEVICES.filter((device) => device.needed)
    .map((device) => ({ device, state: deviceState(device, components, extras).state }))
    .filter(({ device, state }) => state !== "OK" && !(device.seenOnly && state === "NOT_OBSERVABLE"));
  const names = blocking.map(({ device, state }) => `${device.name} (${WORDS[state]})`).join(", ");
  if (blocking.length) return cell("WARN", "NOT READY", [`not OK: ${names}`, ...last, GATE], last.length ? [0, 1] : [0]);
  return cell("OK", "READY", ["every device a run needs is OK", ...last, GATE], last.length ? [1] : []);
}
