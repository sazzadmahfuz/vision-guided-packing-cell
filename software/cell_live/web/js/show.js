// Live screen (#/show, on the projector with ?viewer=1): the whole cell as one lamp and one word with the next
// action, one lamp per device, the box progress, the steps and the last changes of the run, and the live
// pictures. It fits 1280 x 720. Read-only: it only asks the backend (GET) through api.js. No Check, Arm, Start
// (also not of the camera) or gate here; the SOFTWARE STOP stays in the top bar. Every word about the cell or a
// device comes from cell_state.js, the changes come from run_view.js.
import { getJSON, isStale, onChange, store } from "./api.js";
import { deviceState } from "./cell_state.js";
import { cellStateFor, devicesFor } from "./cell_v2.js";
import { STATE_LABELS, STEP_LABELS, cycleStrip } from "./cycle.js";
import { depthPanel } from "./depth.js";
import { replay } from "./fx.js";
import { recentChanges } from "./run_view.js";
import { badge, h, lamp, setLamp } from "./ui.js";
import { cameraPanel } from "./vision.js";

// SETTING (display choices, not measured): how often this screen asks the backend, in ms.
const RUN_POLL_MS = 1000; // GET /api/run: the time of the current box moves once a second
const VISION_POLL_MS = 1000; // GET /api/vision: the picture, its age and the counts (as on the Vision screen)
const CONFIG_POLL_MS = 30000; // GET /api/config: dobot.vacuum_do changes after a Settings save, or a hand edit of live_config.json and a restart
const LABELS = { ...STATE_LABELS, ...STEP_LABELS };
const DEVICE_LINES_SHOWN = 2; // SETTING: lines under each device lamp; the rest is in the tooltip
const CHANGES_SHOWN = 3; // SETTING: rows of "Recent changes"

const secondsText = (value) => (typeof value === "number" ? `${value.toFixed(1)} s` : "none yet");
const errorCode = (error) => (typeof error.status === "number" ? error.status : 0);
// Why there is no run to show (runCode: the HTTP code of GET /api/run, null before the first answer)
const noRunWords = (runCode) => (runCode === 404 ? "this backend has no run (GET /api/run answers 404)"
  : runCode === null ? "asking GET /api/run" : `no answer from GET /api/run${runCode ? ` (HTTP ${runCode})` : ""}`);

// The big lamp and word of the whole cell. Rebuilt only when its words change; the lamp rings once
// when the cell word itself changes (a real event), never on a timer.
function cellBlock() {
  const light = lamp("UNKNOWN", { size: "huge" });
  const word = h("div", { class: "show-word display" }, "…");
  const lines = h("ul", { class: "show-lines" });
  const el = h("section", { class: "show-cell st-UNKNOWN", "aria-live": "polite", "aria-label": "Cell state" },
    h("div", { class: "show-cell-head" }, light, word), lines);
  let shown = "";
  let lastWord = "";
  function update(cell) {
    const key = JSON.stringify(cell);
    if (key === shown) return;
    shown = key;
    el.className = `show-cell st-${cell.state}`;
    setLamp(light, cell.state);
    word.textContent = cell.word;
    el.title = `${cell.word}\n${cell.lines.join("\n")}`; // show.css cuts the long "cut" lines; the whole text is here
    const cut = cell.cut || [];
    lines.replaceChildren(...cell.lines.map((line, index) => h("li", { class: cut.includes(index) ? "cut" : undefined }, line)));
    if (lastWord && lastWord !== cell.word) replay(light, "changed");
    lastWord = cell.word;
  }
  return { el, update };
}

// One tile per device of the cell: name, lamp shape and word, and the first lines that say why.
function deviceStrip() {
  const el = h("ul", { class: "show-devices", "aria-label": "Devices" });
  let tiles = [];
  let devices = null; // the list the tiles were built for: the V1 cell's or the V2 cell's
  function build(list) {
    devices = list;
    tiles = list.map((device) => {
      const status = h("span", { class: "show-dev-state" });
      const lines = h("div", { class: "show-dev-lines" });
      const tile = h("li", { class: "show-dev st-UNKNOWN", "data-device": device.id },
        h("strong", { class: "show-dev-name" }, device.name), status, lines);
      return { device, el: tile, status, lines, shown: "" };
    });
    el.classList.toggle("many", list.length > 6); // more tiles, longer names: a name may take two rows (show.css)
    el.replaceChildren(...tiles.map((tile) => tile.el));
  }
  build(devicesFor(new Map()));
  function update(components, extras) {
    if (devicesFor(components) !== devices) build(devicesFor(components));
    for (const tile of tiles) {
      const now = deviceState(tile.device, components, extras);
      const key = JSON.stringify(now);
      if (key === tile.shown) continue;
      tile.shown = key;
      tile.el.className = `show-dev st-${now.state}${now.old ? " stale" : ""}`;
      tile.el.title = `${tile.device.name}: ${now.word}\n${now.lines.join("\n")}`;
      tile.status.replaceChildren(badge(now.state, now.old, "big"));
      tile.lines.replaceChildren(...now.lines.slice(0, DEVICE_LINES_SHOWN).map((line) => h("span", {}, line)));
    }
  }
  return { el, update };
}

// Box progress from the run log (GET /api/run "progress"): box n of N and the box times.
function progressPanel() {
  const head = h("div", { class: "show-box num" });
  const facts = h("dl", { class: "show-facts" });
  const note = h("p", { class: "show-note" });
  const el = h("section", { class: "show-progress", "aria-label": "Box progress" }, head, facts, note);
  let shown = "";
  function fact(name, value) {
    return h("div", {}, h("dt", {}, name), h("dd", { class: "num" }, value));
  }
  function fill(title, words, ...items) {
    head.textContent = title;
    facts.replaceChildren(...items);
    note.textContent = words;
    note.title = words; // show.css cuts a long note; the whole text is here
  }
  function update(progress, runCode) {
    const key = JSON.stringify([progress, runCode]);
    if (key === shown) return;
    shown = key;
    if (runCode !== 200) fill(runCode === 404 ? "No run here" : "Box progress unknown", noRunWords(runCode));
    else if (!progress) fill("No run log yet", "the box times appear once a run writes its log");
    else {
      fill(progress.current_box ? `Box ${progress.current_box} of ${progress.boxes}`
        : `${progress.boxes_done} of ${progress.boxes} boxes ended (run over)`, progress.definition || "",
      fact("boxes ended", String(progress.boxes_done)), fact("this box", secondsText(progress.current_box_s)),
      fact("last box", secondsText(progress.last_box_s)), fact("mean box", secondsText(progress.mean_box_s)));
    }
  }
  return { el, update };
}

// The last changes in the run log, the newest first, or one line that says why there are none.
function changesPanel() {
  const list = h("ol", { class: "show-change-rows" });
  const el = h("section", { class: "show-changes", "aria-label": "Recent changes" }, h("h2", {}, "Recent changes"), list);
  let shown = "";
  function update(run, runCode) {
    const rows = run?.events || [];
    const why = !run ? noRunWords(runCode) : rows.length ? `only robot commands in the last ${rows.length} log rows` : "no log rows yet";
    const changes = recentChanges(rows, CHANGES_SHOWN, LABELS);
    const lines = changes.length ? changes : [{ time: "", text: why }];
    const key = JSON.stringify(lines);
    if (key === shown) return;
    shown = key;
    list.replaceChildren(...lines.map(({ time, text }) => h("li", { title: `${time} ${text}`.trim() }, time ? h("span", { class: "num" }, time) : null, ` ${text}`)));
  }
  return { el, update };
}

// Runs a request now and then every intervalMs, never two at the same time.
function every(intervalMs, task) {
  let busy = false;
  const go = async () => {
    if (busy) return;
    busy = true;
    try { await task(); } finally { busy = false; }
  };
  go();
  return setInterval(go, intervalMs);
}

export function render(root) {
  const cell = cellBlock();
  const devices = deviceStrip();
  const boxes = progressPanel();
  const strip = cycleStrip({ compact: true, heading: false });
  const changes = changesPanel();
  const camera = cameraPanel({ startButton: false });
  const depth = depthPanel();
  const pictures = h("div", { class: "show-pictures" }, camera.picture, depth.el);
  root.append(h("div", { class: "show" },
    h("section", { class: "show-left" }, cell.el, devices.el, boxes.el, strip.el),
    h("section", { class: "show-right" }, pictures, h("div", { class: "show-counts" }, camera.counts, camera.ready, camera.cell), changes.el)));

  const seen = { run: null, runCode: null, progress: null, vision: null, config: null, configCode: null };

  function draw() {
    const run = store.run || seen.run; // one run for the cell block, the strip and the changes
    const extras = { isStale, vision: seen.vision, config: seen.config, configCode: seen.configCode, runCode: seen.runCode, labels: LABELS };
    cell.update(cellStateFor(run, store.components, store.connected, extras));
    devices.update(store.components, extras);
    boxes.update(seen.progress, seen.runCode);
    strip.update(run);
    changes.update(run, seen.runCode);
  }

  async function askRun() {
    try {
      seen.run = await getJSON("/api/run");
      seen.runCode = 200;
      seen.progress = seen.run.progress || null;
    } catch (error) {
      Object.assign(seen, { run: null, runCode: errorCode(error), progress: null });
    }
    draw();
  }

  async function askVision() {
    try {
      seen.vision = await getJSON("/api/vision");
      camera.update(seen.vision);
      depth.update(seen.vision.depth, seen.vision.depth_quality, seen.vision.detections);
    } catch (error) {
      seen.vision = null;
      camera.update({ state: "UNKNOWN", reason: `no answer from GET /api/vision (${error.message})` });
      depth.update(null, null, []);
    }
    pictures.classList.toggle("two", depth.available()); // two pictures side by side only when there is a depth picture
    draw();
  }

  async function askConfig() {
    try {
      seen.config = await getJSON("/api/config");
      seen.configCode = 200;
    } catch (error) {
      Object.assign(seen, { config: null, configCode: errorCode(error) });
    }
    draw();
  }

  draw();
  const stop = onChange((what) => {
    if (["components", "run", "connection", "tick"].includes(what)) draw();
    if (what === "connection" && store.connected) askConfig(); // the backend may have been restarted with other settings
  });
  const timers = [every(RUN_POLL_MS, askRun), every(VISION_POLL_MS, askVision), every(CONFIG_POLL_MS, askConfig)];
  return () => { stop(); timers.forEach(clearInterval); camera.close(); depth.close(); };
}
