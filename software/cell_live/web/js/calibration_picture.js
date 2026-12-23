// The frozen camera picture of the Calibration screen: a click adds a tape cross at that picture pixel, and every
// cross is drawn with its number. The picture and all numbers come from the backend; nothing is measured here.
import { h } from "./ui.js";

const PICTURE = "/api/calibration/picture.jpg";
const ZOOMS = [{ word: "Fit", scale: 0 }, { word: "Full size", scale: 1 }, { word: "Twice", scale: 2 }];

// onCross(u, v): a click at picture pixel (u, v). Returns { el, update(state) }.
export function crossPicture(onCross) {
  const image = h("img", { alt: "The frozen camera picture: click the middle of each tape cross", draggable: "false" });
  const marks = h("div", { class: "cal-marks", "aria-hidden": "true" });
  const sheet = h("div", { class: "cal-sheet" }, image, marks);
  const scroller = h("div", { class: "cal-scroll" }, sheet);
  const empty = h("p", { class: "cal-empty muted" }, "No picture yet. Connect the robot, guide the arm out of the camera's view and press Freeze picture.");
  const taken = h("span", { class: "muted small" });
  const zoomKeys = h("div", { class: "segments" });
  const frame = h("div", { class: "hidden" }, h("div", { class: "choice-row cal-zoom" }, zoomKeys, taken), scroller);
  let size = null; // width_px and height_px of the frozen picture
  let shownNumber = null;
  let zoom = 0;
  let drawn = "";

  function applyZoom() {
    const scale = ZOOMS[zoom].scale;
    sheet.style.width = scale && size ? `${size.width_px * scale}px` : "";
    zoomKeys.replaceChildren(...ZOOMS.map((one, index) => h("button", {
      type: "button", class: index === zoom ? "on" : "", title: one.scale ? `one picture pixel is ${one.scale} screen pixel(s): finer clicks, scroll to move` : "the whole picture",
      onclick: () => { zoom = index; applyZoom(); },
    }, one.word)));
  }

  sheet.addEventListener("click", (event) => {
    if (!size) return;
    const box = image.getBoundingClientRect();
    if (!box.width || !box.height) return;
    const u = ((event.clientX - box.left) / box.width) * size.width_px;
    const v = ((event.clientY - box.top) / box.height) * size.height_px;
    if (u >= 0 && v >= 0 && u < size.width_px && v < size.height_px) onCross(Math.floor(u), Math.floor(v)); // the pixel under the pointer
  });

  function update(state) {
    const picture = state.picture;
    frame.classList.toggle("hidden", !picture);
    empty.classList.toggle("hidden", Boolean(picture));
    if (!picture) { size = null; shownNumber = null; drawn = ""; return; }
    size = { width_px: picture.width_px, height_px: picture.height_px };
    if (picture.number !== shownNumber) { // a new freeze: ask for the new JPEG once
      shownNumber = picture.number;
      image.src = `${PICTURE}?n=${picture.number}`;
      taken.textContent = `frozen at ${picture.taken}, ${picture.width_px} × ${picture.height_px}`;
      applyZoom();
    }
    const key = JSON.stringify([state.crosses, state.current]);
    if (key === drawn) return;
    drawn = key;
    marks.replaceChildren(...state.crosses.map((cross) => h("span", {
      class: `cal-mark${cross.robot_mm ? " recorded" : ""}${cross.number === state.current ? " now" : ""}`,
      style: `left:${((cross.u + 0.5) / size.width_px) * 100}%;top:${((cross.v + 0.5) / size.height_px) * 100}%`, // the pixel's middle
    }, h("i"), h("b", {}, cross.number))));
  }

  return { el: h("div", { class: "cal-picture" }, frame, empty), update };
}
