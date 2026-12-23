// CrossPoint as a desktop program. Its window (software/cell_desktop) gives the page a few functions of its own:
// the program's name and version, a second window for the projector, and full screen. In a browser none of them
// exist, this file changes nothing, and the page works as before.
import { say } from "./ui.js";

function connect(api) {
  document.body.classList.add("desktop");
  api.app_info().then((info) => {
    // Which files this program reads: the project folder on this PC, or the copy its installer brought
    const version = document.getElementById("version");
    version.textContent = `${info.name} ${info.version}${info.root_kind ? `, ${info.root_kind}` : ""}`;
    if (info.root) version.title = `Settings, calibrations and logs: ${info.root} (${info.root_kind})`;
  }).catch(() => { /* the window is closing */ });

  // A second window for the projector: it opens in Viewer mode on the Live screen (Run and Settings locked there)
  const second = document.getElementById("second");
  second.classList.remove("hidden");
  second.addEventListener("click", () => {
    api.open_viewer().catch((error) => say(`No second window: ${error.message || error}`, "warn"));
  });

  window.addEventListener("keydown", (event) => {
    if (event.key !== "F11") return;
    event.preventDefault();
    api.toggle_fullscreen().catch(() => { /* the window is closing */ });
  });
}

export function mountDesktop() {
  const ready = () => { if (window.pywebview && window.pywebview.api) connect(window.pywebview.api); };
  if (window.pywebview && window.pywebview.api) ready();
  else window.addEventListener("pywebviewready", ready, { once: true });
}
