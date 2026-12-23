// The depth picture of a RealSense D435: the console's second live picture. With a camera that has
// no depth, one line gives the reason and no empty frame is drawn. The backend decides (GET /api/vision,
// fields "depth", "depth_quality" and the detections' "height_mm"); nothing is computed here.
// The heights are display only: the pick heights stay taught.
import { endPicture, livePicture } from "./streams.js";
import { badge, h, text } from "./ui.js";

const HEIGHT_KINDS = ["card", "candy"];

export function depthPanel() {
  const content = h("div", { class: "vf-content" });
  const chip = h("span", { class: "vf-chip" }, "depth");
  const picture = h("div", { class: "viewfinder on-ink hidden" }, content,
    h("div", { class: "vf-frame", "aria-hidden": "true" }, h("i"), h("i"), h("i"), h("i")), chip);
  const line = h("p", { class: "cell-note depth-line" });
  const qualityLine = h("p", { class: "cell-note depth-quality" });
  const heightLine = h("p", { class: "cell-note depth-heights" });
  const el = h("div", { class: "depth" }, picture, line);
  let shown = ""; // rebuilt only when the answer changes, so the stream is not restarted every second
  let stream = null; // the live picture on the page now: ended by name, never just taken off (streams.js)
  let closed = false; // the screen was left: an answer that comes after that starts no new picture
  let shownQuality = "";
  let shownHeights = "";

  function qualityWords(quality) {
    const note = quality.note ? `; ${quality.note}` : "";
    return `depth quality: ${text(quality.valid_pct)} % of the pick area has depth, belt plane RMS ${text(quality.plane_rms_mm)} mm, camera ${text(quality.camera_height_mm)} mm above the belt${note}`;
  }

  function heightWords(rows) {
    const measured = (rows || []).filter((row) => HEIGHT_KINDS.includes(row.type) && typeof row.height_mm === "number");
    if (!measured.length) return "";
    return `Heights above the object belt (display only, the pick heights stay taught): ${measured.map((row) => `${row.type} ${text(row.height_mm)} mm`).join(", ")}`;
  }

  // A line is in the panel only while it has words, and rebuilt only when its words change (no animation).
  function place(node, key, after, ...children) {
    if (!key) { node.remove(); return; }
    if (node.parentNode !== el) after.after(node);
    node.replaceChildren(...children);
  }

  function updateLines(on, quality, rows) {
    const qualityKey = on && quality ? `${quality.state}|${qualityWords(quality)}` : "";
    if (qualityKey !== shownQuality) {
      shownQuality = qualityKey;
      place(qualityLine, qualityKey, line, qualityKey && badge(quality.state), qualityKey && h("span", {}, qualityWords(quality)));
    }
    const heights = on ? heightWords(rows) : "";
    if (heights !== shownHeights) {
      shownHeights = heights;
      place(heightLine, heights, qualityLine.parentNode === el ? qualityLine : line, h("span", {}, heights));
    }
  }

  function update(depth, quality, rows) {
    if (closed) return;
    const on = Boolean(depth && depth.available);
    const key = on ? "on" : `off|${(depth && depth.reason) || ""}`;
    if (key !== shown) {
      shown = key;
      picture.classList.toggle("hidden", !on);
      stream = endPicture(stream);
      if (on) {
        stream = livePicture("/api/depth.mjpg", "Live depth picture");
        content.replaceChildren(stream);
        line.replaceChildren(h("span", {}, h("strong", {}, "Depth picture: "), "white is near the camera, black is far or has no depth value."));
      } else {
        content.replaceChildren();
        line.replaceChildren(badge("NOT_OBSERVABLE"),
          h("span", {}, h("strong", {}, "Depth picture: "), (depth && depth.reason) || "no answer from the backend"));
      }
    }
    if (on) chip.textContent = `depth ${text(depth.near_mm)} to ${text(depth.far_mm)} mm`;
    updateLines(on, quality, rows);
  }

  function close() {
    closed = true;
    stream = endPicture(stream);
  }

  return { el, available: () => shown === "on", update, close };
}
