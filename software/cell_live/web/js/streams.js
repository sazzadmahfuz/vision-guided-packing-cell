// A live picture of the camera is ONE request that never ends. A browser allows six requests to one server at a
// time, and a picture that is only taken off the page keeps its request until the browser clears it away, some
// time later or never. On 14 Dec 2026 at the cell five such pictures were left over from visits to the Live and
// Vision screens; with the event stream that made six, and every other request of the page waited for ever: the
// Run screen stayed at "Checking the gate" while the backend answered the same question in 0.65 s.
// So a live picture is ended by name, when its panel lets go of it and when its screen is left: it is given an
// empty picture of one pixel, which ends its request at once.
import { h } from "./ui.js";

const NOTHING = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==";

export function livePicture(path, alt) {
  return h("img", { src: `${path}?t=${Date.now()}`, alt });
}

// Always returns null, to be kept in the variable that held the picture.
export function endPicture(picture) {
  if (picture) {
    picture.src = NOTHING;
    picture.remove();
  }
  return null;
}
