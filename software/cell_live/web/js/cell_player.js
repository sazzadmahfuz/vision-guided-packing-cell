// The player of a recorded timeline (cellview/README.md): Play or Pause, a time slider, the time in words and
// the speed. It owns the one frame loop of the Cell screen. The loop runs only while a timeline plays or a
// sweep is on its way, and stops itself after the last frame: a still cell gives a still picture.
// No imports: this file is also put into the stand-alone page as it is.

const PLAYER_SPEEDS = [0.5, 1, 2, 4]; // SETTING (display choice): the speeds a person can pick
const PLAYER_STEP_MAX_S = 0.25; // SETTING: the most one frame adds, so a window that was hidden does not jump ahead

function playerEl(tag, attrs = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  node.append(...kids);
  return node;
}

// onTime(t_s) is called for every time the player shows: draw the scene of that time there.
export function mountPlayer(host, { onTime = () => {} } = {}) {
  const button = playerEl("button", { type: "button", class: "cell-play", disabled: "" }, "Play");
  const slider = playerEl("input", { type: "range", min: "0", max: "0", step: "0.1", value: "0", "aria-label": "Time in the recording, in seconds" });
  const clock = playerEl("span", { class: "cell-time" }, "0.0 / 0.0 s");
  const speeds = playerEl("select", { "aria-label": "Speed of the replay" },
    ...PLAYER_SPEEDS.map((value) => playerEl("option", { value: String(value) }, `${value}x`)));
  speeds.value = "1";
  host.classList.add("cell-player");
  host.replaceChildren(button, slider, clock, speeds);

  let duration = 0; // s, of the loaded timeline
  let t = 0; // s, the time shown
  let speed = 1;
  let playing = false;
  let frame = 0; // the id of the asked frame, 0 = the loop stands still
  let last = 0; // ms, the time of the frame before
  let sweeping = null; // { start ms, length ms, step(k) }

  function show() {
    slider.value = String(t);
    clock.textContent = `${t.toFixed(1)} / ${duration.toFixed(1)} s`;
    button.textContent = playing ? "Pause" : "Play";
    button.setAttribute("aria-pressed", String(playing));
    onTime(t);
  }

  function tick(now) {
    frame = 0;
    if (playing) {
      t = Math.min(duration, t + Math.min(PLAYER_STEP_MAX_S, (now - last) / 1000) * speed);
      if (t >= duration) playing = false;
      show();
    }
    if (sweeping) {
      const k = Math.min(1, (now - sweeping.start) / sweeping.length);
      const { step } = sweeping;
      if (k >= 1) sweeping = null;
      step(k);
    }
    last = now;
    if (playing || sweeping) frame = requestAnimationFrame(tick);
  }

  function wake() {
    if (frame) return;
    last = performance.now();
    frame = requestAnimationFrame(tick);
  }

  function seek(seconds) {
    t = Math.min(duration, Math.max(0, Number(seconds) || 0));
    show();
  }

  function play() {
    if (!duration) return;
    if (t >= duration) t = 0; // Play at the end starts again
    playing = true;
    show();
    wake();
  }

  function pause() {
    playing = false;
    show();
  }

  // A timeline with duration_s; it stands at 0 s, paused, until play() or seek().
  function load(timeline) {
    duration = Math.max(0, Number(timeline && timeline.duration_s) || 0);
    slider.max = String(duration);
    button.disabled = !duration;
    playing = false;
    seek(0);
  }

  // One move from k = 0 to 1 in `seconds` (the last call has k = 1). A new sweep takes the place of the one
  // on its way. Used for a new live scene: the picture goes from the place it shows to the new place.
  function sweep(seconds, step) {
    sweeping = { start: performance.now(), length: Math.max(1, seconds * 1000), step };
    wake();
  }

  button.addEventListener("click", () => (playing ? pause() : play()));
  slider.addEventListener("input", () => seek(slider.value));
  speeds.addEventListener("change", () => { speed = Number(speeds.value) || 1; });

  return {
    load, play, pause, seek, sweep,
    setSpeed(k) { speed = Number(k) > 0 ? Number(k) : 1; speeds.value = String(speed); },
    time: () => t,
    playing: () => playing,
    destroy() {
      playing = false;
      sweeping = null;
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
      host.replaceChildren();
      host.classList.remove("cell-player");
    },
  };
}
