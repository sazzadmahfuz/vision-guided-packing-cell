// Cell screen (#/cell): one picture of the whole cell, to scale, and what it is doing. The backend builds the
// layout and the scene (cellview/README.md); this screen only draws them and only asks (GET) through api.js.
// Live: GET /api/cell once a second. Replay: a recorded run from GET /api/cell/replay/<log>, played by the
// player; the link #/cell?log=<log file>&t=<seconds>&play=0 opens that replay at that time, paused (play=1 plays).
// The label of the source (what the picture shows) is the backend's text, shown as it arrives.
// This is the one screen where the picture may move while the real thing moves: an arm goes from the place it
// had to the new one. Nothing moves when nothing in the data moves, and nothing glides for a person who asked
// their system for less motion (calm() of fx.js).
import { getJSON } from "./api.js";
import { STATE_LABELS } from "./cycle.js";
import { calm } from "./fx.js";
import { badge, h, lamp, setLamp } from "./ui.js";
import * as geo from "./cell_scene.js";
import { mountStage } from "./cell_draw.js";
import { mountPlayer } from "./cell_player.js";

// SETTING (display choices, not measured)
const LIVE_POLL_MS = 1000; // GET /api/cell
const GLIDE_S = 0.9; // a new live scene is reached in this time: a little less than the time between two scenes
const DRAFT = ["ASSUMED", "CONFIRM"];
const RUN_LAMP = { FAULT: "FAIL", PAUSED: "WARN" };

const errorWords = (error) => `${error.message}${typeof error.status === "number" && error.status ? ` (HTTP ${error.status})` : ""}`;
const place = (tool) => (Array.isArray(tool) ? `tool at x ${tool[0].toFixed(0)}, y ${tool[1].toFixed(0)}${typeof tool[2] === "number" ? `, z ${tool[2].toFixed(0)}` : ""} mm` : "tool place not known");

// One line per device of the layout: lamp shape and state word, name, and the backend's words.
function deviceList() {
  const el = h("ul", { class: "cell-devices", "aria-label": "Devices" });
  let shown = "";
  let places = {}; // robot id -> the node with the tool place (it changes while an arm moves)
  function row(part, state, old, words, extra = null) {
    const title = `${part.name}: ${part.status || "no status"}${part.source ? `; source: ${part.source}` : ""}${part.carries ? `; carries ${part.carries}` : ""}`;
    return h("li", { class: `cell-dev st-${state}${old ? " stale" : ""}${DRAFT.includes(part.status) ? " unmeasured" : ""}`, title },
      h("div", { class: "cell-dev-head" }, extra, h("strong", {}, part.name), badge(state, old)),
      ...words.filter(Boolean).map((line) => (line instanceof Node ? line : h("p", {}, line))));
  }
  function update(layout, scene) {
    const robots = layout.robots || [];
    const key = JSON.stringify([layout.name, scene.conveyors, scene.sensors, robots.map((robot) => ({ ...(scene.robots || {})[robot.id], tool_mm: 0, joints_deg: 0, r_deg: 0 }))]);
    if (key !== shown) {
      shown = key;
      places = {};
      el.replaceChildren(
        ...robots.map((robot, index) => {
          const now = (scene.robots || {})[robot.id] || {};
          places[robot.id] = h("p", { class: "num" });
          return row(robot, now.state || "UNKNOWN", Boolean(now.old), [now.action || "no action",
            `holds ${now.holding || "nothing"}; vacuum ${now.vacuum || "unknown"}`, places[robot.id]], h("i", { class: `cell-key r${index}` }));
        }),
        ...(layout.conveyors || []).map((belt) => {
          const now = (scene.conveyors || {})[belt.id] || {};
          const word = now.running === true ? "running" : now.running === false ? "stopped" : "not known if it runs";
          const said = (now.words || "").toLowerCase().startsWith(word); // the backend's words often start with it
          return row(belt, now.state || "UNKNOWN", Boolean(now.old), [said ? now.words : `${word}${now.words ? `: ${now.words}` : ""}`]);
        }),
        ...(layout.sensors || []).map((sensor) => {
          const now = (scene.sensors || {})[sensor.id] || {};
          const known = now.active === true || now.active === false;
          return row(sensor, now.state || (known ? "OK" : "NOT_OBSERVABLE"), false, [`${known ? (now.active ? "on" : "off") : "not observable"}${now.words ? `: ${now.words}` : ""}`]);
        }));
    }
    for (const robot of robots) places[robot.id].textContent = place(((scene.robots || {})[robot.id] || {}).tool_mm);
  }
  return { el, update, clear() { shown = ""; places = {}; el.replaceChildren(); } };
}

export function render(root) {
  const query = new URLSearchParams(location.hash.split("?")[1] || "");
  let mode = query.get("log") ? "replay" : "live";
  let timeline = null; // the replay that is loaded
  let layout = null; // the layout on the stage
  let shown = null; // the scene on the stage
  let asked = 0; // counts the requests, so a late answer of another source is dropped

  const light = lamp("UNKNOWN", { size: "big" });
  const word = h("div", { class: "cell-word display" }, "…");
  const state = h("div", { class: "cell-state st-UNKNOWN", "aria-live": "polite" }, light, word);
  const boxes = h("span", { class: "cell-boxes num" });
  const source = h("span", { class: "cell-source" });
  const liveButton = h("button", { type: "button", onclick: () => choose("live") }, "Live");
  const replayButton = h("button", { type: "button", onclick: () => choose("replay") }, "Replay");
  const picker = h("select", { class: "hidden", "aria-label": "Run log to replay", onchange: () => openReplay(picker.value) });
  const stageHost = h("div");
  const empty = h("div", { class: "cell-empty on-ink" }, badge("UNKNOWN"), h("p", {}, "asking GET /api/cell"));
  const devices = deviceList();
  const notes = h("div", { class: "cell-notes muted small" });
  const playerHost = h("div", { class: "hidden" });
  root.append(h("div", { class: "cell" },
    h("div", { class: "cell-head" }, state, boxes, source,
      h("div", { class: "segments", role: "group", "aria-label": "Source of the picture" }, liveButton, replayButton), picker),
    h("div", { class: "cell-main" }, h("div", { class: "cell-view" }, stageHost, empty), h("aside", { class: "cell-side" }, devices.el, notes)),
    playerHost));

  const stage = mountStage(stageHost, { geo, calm });
  const player = mountPlayer(playerHost, { onTime: (t) => {
    if (mode !== "replay" || !timeline) return;
    // less motion asked: no track goes in a line between its keys, so every place jumps at its key
    draw(calm() ? geo.sceneAt({ ...timeline, linear: [] }, t) : geo.travelAt(timeline, t));
  } });

  function head(lampState, text, box, label) {
    state.className = `cell-state st-${lampState}`;
    setLamp(light, lampState);
    Object.assign(word, { textContent: text, title: text });
    boxes.textContent = box;
    Object.assign(source, { textContent: label, title: label }); // cell.css cuts a long label; the whole text is here and on the stage
    source.classList.toggle("hidden", !label);
  }

  // No picture: say why in words, with a lamp, where the picture would be.
  function problem(lampState, title, words) {
    shown = null;
    stageHost.classList.add("hidden");
    empty.classList.remove("hidden");
    empty.replaceChildren(badge(lampState), h("p", {}, words));
    head(lampState, title, "", "");
    devices.clear();
    notes.replaceChildren();
  }

  function useLayout(next) { // the stage is built again only for another layout
    if (JSON.stringify(next) === JSON.stringify(layout)) return;
    layout = next;
    stage.setLayout(next);
  }

  function draw(scene) {
    shown = scene;
    empty.classList.add("hidden");
    stageHost.classList.remove("hidden");
    stageHost.dataset.kind = (scene.source || {}).kind || "";
    stage.setBanner((scene.source || {}).label || "");
    stage.draw(scene);
    const run = scene.run || {};
    head(RUN_LAMP[run.state] || (run.state ? "OK" : "UNKNOWN"), run.words || STATE_LABELS[run.state] || run.state || "Run state unknown",
      run.boxes ? `Box ${run.box} of ${run.boxes}` : "", (scene.source || {}).label || "");
    devices.update(layout, scene);
    const lines = [layout.title, timeline && mode === "replay" ? timeline.banner : null, ...((scene.source || {}).notes || []),
      timeline && mode === "replay" && typeof timeline.rows_read === "number" ? `${timeline.rows_read} log rows read, ${timeline.rows_used} used` : null, ...(layout.notes || [])].filter(Boolean);
    if (notes.dataset.key !== lines.join("\n")) {
      notes.dataset.key = lines.join("\n");
      notes.replaceChildren(...lines.map((line) => h("p", {}, line)));
    }
  }

  let busy = false;
  async function askLive() {
    if (mode !== "live" || busy) return;
    busy = true;
    const mine = (asked += 1);
    try {
      const reply = await getJSON("/api/cell");
      if (mine !== asked || mode !== "live") return;
      const lacks = !reply.layout || !reply.layout.view_mm ? "layout" : reply.scene ? "" : "scene";
      if (lacks) problem("WARN", `No ${lacks}`, `GET /api/cell answered without a ${lacks}: the picture needs both (cellview/README.md)`);
      else {
        useLayout(reply.layout);
        const from = shown;
        if (!calm() && geo.moved(from, reply.scene)) player.sweep(GLIDE_S, (k) => { if (mode === "live") draw(geo.glide(from, reply.scene, k)); });
        else draw(reply.scene);
      }
    } catch (error) {
      if (mine === asked && mode === "live") problem(error.status === 404 ? "UNKNOWN" : "FAIL", "No answer", `no answer from GET /api/cell: ${errorWords(error)}`);
    } finally {
      busy = false;
    }
  }

  async function openReplay(name, at = 0, play = false) {
    const mine = (asked += 1);
    player.pause();
    timeline = null;
    try {
      const reply = await getJSON(`/api/cell/replay/${encodeURIComponent(name)}`);
      if (mine !== asked || mode !== "replay") return;
      if (!reply.layout || !reply.layout.view_mm || !reply.tracks) throw new Error("the answer has no layout or no tracks");
      timeline = reply;
      useLayout(reply.layout);
      player.load(reply);
      player.seek(at);
      if (play) player.play();
    } catch (error) {
      if (mine === asked && mode === "replay") problem("FAIL", "No replay", `no replay of ${name}: ${errorWords(error)}`);
    }
  }

  // The log of the link is opened at once; the picker gets the run logs, the newest first (as on the Logs
  // screen). Without a log in the link the newest one is opened.
  async function openLogs(wanted, at, play) {
    if (wanted) openReplay(wanted, at, play);
    let names = [];
    let failed = "";
    try { names = ((await getJSON("/api/logs")).logs || []).map((log) => log.name); } catch (error) { failed = errorWords(error); }
    if (mode !== "replay") return;
    picker.replaceChildren(...[...new Set([wanted, ...names])].filter(Boolean).map((item) => h("option", { value: item }, item)));
    if (wanted) picker.value = wanted;
    else if (names.length) openReplay(names[0]);
    else if (failed) problem("FAIL", "No run logs", `no answer from GET /api/logs: ${failed}`);
    else problem("UNKNOWN", "No run log", "no real run has been logged yet: each run writes one CSV in testing/live_runs, and a replay needs one");
  }

  function choose(next, wanted = "", at = 0, play = false) {
    mode = next;
    asked += 1;
    player.pause();
    timeline = null;
    liveButton.className = mode === "live" ? "on" : "";
    replayButton.className = mode === "replay" ? "on" : "";
    picker.classList.toggle("hidden", mode !== "replay");
    playerHost.classList.toggle("hidden", mode !== "replay");
    problem("UNKNOWN", "…", mode === "live" ? "asking GET /api/cell" : "asking for the run logs");
    if (mode === "live") askLive(); else openLogs(wanted, at, play);
  }

  choose(mode, query.get("log") || "", Number(query.get("t")) || 0, query.get("play") === "1");
  const timer = setInterval(askLive, LIVE_POLL_MS);
  return () => { asked += 1; clearInterval(timer); player.destroy(); stage.destroy(); };
}
