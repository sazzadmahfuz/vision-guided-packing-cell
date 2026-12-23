// Vision screen: the camera picture with Choton's overlay, the pick area and the stop line (drawn by
// the backend), the counts, whether the object belt would stop, the table of detections and, while there
// is a depth picture, the button that saves a depth snapshot. All numbers come from /api/vision.
import { getJSON, postJSON } from "./api.js";
import { depthPanel } from "./depth.js";
import { endPicture, livePicture } from "./streams.js";
import { badge, h, say, seconds, text } from "./ui.js";

const KINDS = ["card", "candy", "box", "lid"];
// The depth snapshot request and its last reply. Kept here, so leaving the screen loses neither of them.
const snapshot = { running: false, reply: null };

// startButton: false puts a hint where the Start camera button would be (the Live screen only asks).
export function cameraPanel({ startButton = true } = {}) {
  const content = h("div", { class: "vf-content" });
  const chip = h("span", { class: "vf-chip" }, "no picture");
  const picture = h("div", { class: "viewfinder on-ink" }, content,
    h("div", { class: "vf-frame", "aria-hidden": "true" }, h("i"), h("i"), h("i"), h("i")), chip);
  const counts = h("div", { class: "counts" });
  const ready = h("div", { class: "ready st-UNKNOWN" }, "Ready flag: unknown");
  const cell = h("div", { class: "cell-notes" }); // what a run would do with the box and the lid now
  const note = h("p", { class: "muted small" });
  let streaming = false;
  let stream = null; // the live picture on the page now: ended by name, never just taken off (streams.js)
  let closed = false; // the screen was left: an answer that comes after that starts no new picture
  let shown = ""; // the state and reason the no-camera block shows now

  // Rebuilt only when the state or the reason changes, so a click on Start camera is never lost to a redraw.
  function noCamera(summary) {
    streaming = false;
    stream = endPicture(stream);
    chip.textContent = "no picture";
    const key = `${summary.state}|${summary.reason || ""}`;
    if (key === shown) return;
    shown = key;
    const start = startButton ? h("button", { type: "button", "data-operator": true, onclick: async () => {
      try { const reply = await postJSON("/api/vision/start"); say(reply.message, reply.ok ? "info" : "warn"); } catch (error) { say(error.message, "fail"); }
    } }, "Start camera") : h("p", {}, "Start the camera on the Vision screen");
    content.replaceChildren(h("div", { class: "no-camera" }, badge(summary.state), h("p", {}, summary.reason || "no camera picture"), start));
  }

  function update(summary) {
    if (closed) return;
    if (summary.state === "OK") {
      if (!streaming) {
        stream = endPicture(stream);
        stream = livePicture("/api/camera.mjpg", "Live camera picture with the detections");
        content.replaceChildren(stream);
        streaming = true;
        shown = "";
      }
      const camera = summary.camera || {};
      chip.textContent = `${summary.source === "run" ? "running cycle" : "live view"} ${text(camera.width_px)}×${text(camera.height_px)}`;
    } else {
      noCamera(summary);
    }
    const seen = summary.counts || {};
    const usable = summary.usable || {};
    counts.replaceChildren(...KINDS.map((kind) => h("div", { class: "count" },
      h("span", { class: "num count-n" }, seen[kind] === undefined ? "?" : seen[kind]), h("span", { class: "count-kind" }, kind),
      usable[kind] !== undefined ? h("span", { class: "muted small" }, `${usable[kind]} usable`) : null)));
    if (summary.state === "OK" && summary.v2) { // the V2 cell: the backend sends no V1 rule and says why in summary.v2
      ready.className = "muted small";
      ready.textContent = summary.v2;
    } else if (summary.state !== "OK") {
      ready.className = "ready st-NOT_OBSERVABLE";
      ready.replaceChildren(badge("NOT_OBSERVABLE"), "Ready flag: no camera");
    } else {
      // The run's own stop rule: the full set in the pick area, or a needed object at the stop line.
      const want = Object.entries(summary.want || {}).map(([kind, n]) => `${n} ${kind}`).join(" + ");
      const feed = summary.feed || {};
      const line = typeof feed.stop_y_mm === "number" ? `stop line y = ${feed.stop_y_mm} mm` : "no stop line";
      ready.className = `ready ${feed.stop ? "st-OK" : "st-WARN"}`;
      ready.replaceChildren(badge(feed.stop ? "OK" : "WARN"), feed.stop
        ? `Object belt would stop: ${feed.reason}`
        : `Object belt would keep running: ${feed.counts || `${want} needed`} (${line})`);
    }
    const view = summary.view_note ? { ok: false, words: summary.view_note } : null;
    // The V2 cell: one line per robot's 3D calibration, with the state its check gives it.
    const robots = { m1pro: "M1 Pro", nova2: "Nova 2" };
    const calibrations = Object.entries(summary.calibrations || {}).map(([robot, one]) => [`3D calibration, ${robots[robot] || robot}`, one]);
    cell.replaceChildren(...[["Box", summary.box], ["Lid", summary.lid], ["Camera view", view], ...calibrations].filter(([, part]) => summary.state === "OK" && part)
      .map(([name, part]) => h("p", { class: "cell-note" }, badge(part.state || (part.ok ? "OK" : "WARN")), h("span", {}, h("strong", {}, `${name}: `), part.words))));
    note.textContent = summary.state !== "OK" ? "" : summary.v2
      ? `Detections from the live view, ${seconds(summary.detections_age_s)} old. A grey box is cut by a picture edge. ${summary.positions_note || ""}`
      : `Detections from the ${summary.source === "run" ? "running cycle" : "live view"}, ${seconds(summary.detections_age_s)} old. Grey boxes: at a picture edge, out of reach or outside the pick area (the rectangle). Red line: the stop line. Yellow circles (cal 1 to 5): the calibration marks; while the tape crosses are in place each circle sits on its cross.`;
  }

  function close() {
    closed = true;
    streaming = false;
    stream = endPicture(stream);
  }

  return { picture, counts, ready, cell, note, update, close };
}

function detectionTable(rows) {
  if (!rows.length) return h("p", { class: "muted" }, "No detections in the latest picture.");
  if (rows[0].v2) { // the V2 cell: what the model sees and, per robot with a usable 3D calibration, the top of the object
    const where = (row, robot) => {
      const point = (row.xyz || {})[robot];
      if (point) return point.map((value) => value.toFixed(0)).join(", ");
      return row.depth_mm === null ? "no depth" : "none";
    };
    return h("table", { class: "data ledger" },
      h("thead", {}, h("tr", {}, ...["type", "score", "colour", "u, v (px)", "pick area", "M1 Pro x, y, z (mm)", "Nova 2 x, y, z (mm)", "in the picture"].map((title) => h("th", {}, title)))),
      h("tbody", {}, ...rows.map((row) => h("tr", {}, h("td", {}, h("strong", {}, row.type)), h("td", { class: "num" }, text(row.conf)),
        h("td", {}, text(row.color)), h("td", { class: "num" }, typeof row.u === "number" ? `${row.u.toFixed(0)}, ${row.v.toFixed(0)}` : ""),
        h("td", {}, row.area || ""), h("td", { class: "num" }, where(row, "m1pro")), h("td", { class: "num" }, where(row, "nova2")),
        h("td", {}, row.edge ? "cut by a picture edge" : "whole")))));
  }
  return h("table", { class: "data ledger" },
    h("thead", {}, h("tr", {}, ...["type", "score", "colour", "robot X (mm)", "robot Y (mm)", "angle (deg)", "height (mm)", "use"].map((title, index) => h("th", { class: index > 0 && index < 7 ? "num" : "" }, title)))),
    h("tbody", {}, ...rows.map((row) => h("tr", {},
      h("td", {}, h("strong", {}, row.type)), h("td", { class: "num" }, text(row.conf)), h("td", {}, text(row.color)),
      h("td", { class: "num" }, text(row.x_robot)), h("td", { class: "num" }, text(row.y_robot)), h("td", { class: "num" }, text(row.angle)),
      h("td", { class: "num", title: row.height_note || undefined }, text(row.height_mm)),
      h("td", {}, row.edge ? "EDGE (not used)" : row.out_of_reach_mm ? `centre out of reach (${row.out_of_reach_mm} mm)`
        : row.out_of_reach_j1_deg ? `arm cannot reach (J1 ${row.out_of_reach_j1_deg}°)`
        : !row.reachable ? "outside the pick area" : row.top_edge ? "usable (touches the top edge)" : "usable")))));
}

export function render(root) {
  const camera = cameraPanel();
  const depth = depthPanel();
  const table = h("div");
  const status = h("span", { class: "muted" });
  const save = h("button", { type: "button", class: "hidden", "data-operator": true, onclick: saveSnapshot }, "Save depth snapshot");
  const saved = h("div", { class: "snapshot-reply", "aria-live": "polite" });
  root.append(
    h("div", { class: "screen-head" }, h("h1", {}, "Vision"), status),
    h("div", { class: "choice-row snapshot" }, save, saved),
    h("div", { class: "vision-grid" },
      h("section", {}, camera.picture, camera.note, depth.el),
      h("section", { class: "panel" }, h("h2", {}, "In the picture"), camera.counts, camera.ready, camera.cell, h("h2", {}, "Detections"), table)));

  let drawn = null; // the reply on the screen: drawn once and kept until the next press, so a person can copy the folder
  function drawSnapshot() {
    save.disabled = snapshot.running;
    if (snapshot.reply === drawn) return;
    drawn = snapshot.reply;
    saved.replaceChildren(...(drawn ? [badge(drawn.state), h("span", {}, drawn.words), h("span", { class: "muted" }, drawn.count)] : []));
  }
  async function saveSnapshot() {
    if (snapshot.running) return;
    Object.assign(snapshot, { running: true, reply: null });
    drawSnapshot();
    try {
      const reply = await postJSON("/api/depth/snapshot");
      snapshot.reply = { state: "OK", words: reply.message, count: `${reply.count} of ${reply.limit}` };
    } catch (error) {
      snapshot.reply = { state: "FAIL", words: error.message, count: "" };
    }
    snapshot.running = false;
    drawSnapshot();
  }

  let busy = false;
  async function refresh() {
    if (busy) return;
    busy = true;
    try {
      const summary = await getJSON("/api/vision");
      camera.update(summary);
      depth.update(summary.depth, summary.depth_quality, summary.detections);
      save.classList.toggle("hidden", summary.depth?.available !== true);
      table.replaceChildren(detectionTable(summary.detections || []));
      status.textContent = summary.state === "OK" ? `camera ${summary.camera?.width_px}×${summary.camera?.height_px}, ${text(summary.camera?.fps)} frames/s` : "";
    } catch (error) {
      camera.update({ state: "UNKNOWN", reason: `no answer from /api/vision (${error.message})` });
      save.classList.add("hidden");
    }
    drawSnapshot();
    busy = false;
  }
  refresh();
  const timer = setInterval(refresh, 1000);
  return () => { clearInterval(timer); camera.close(); depth.close(); };
}
