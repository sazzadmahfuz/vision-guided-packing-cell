// The speeds of the V2 cell, on the Run screen: one number each for the M1 Pro, the Nova 2 and the long conveyor,
// set before a run. A press saves the number as a setting (the same route as the Settings screen); the gate then
// reads it, and the backend refuses a number above its limit. Nothing is sent to a robot from here.
import { postJSON } from "./api.js";
import { h, say } from "./ui.js";

const FIELDS = [
  { id: "m1", name: "M1 Pro speed", unit: "%", step: 1, section: "v2", key: "m1_speed_percent" },
  { id: "nova", name: "Nova 2 speed", unit: "%", step: 1, section: "v2", key: "nova_speed_percent" },
  { id: "long", name: "Long conveyor speed", unit: "V", step: 0.1, section: "v2", key: "long_speed_ao_v" },
];

export function speedControls(changed) {
  const result = h("div", { class: "small", "aria-live": "polite" });
  const rows = FIELDS.map((field) => {
    const input = h("input", { type: "number", min: 0, step: field.step, class: "num", id: `speed-${field.id}` });
    const words = h("span", { class: "muted small" });
    const button = h("button", { type: "button", "data-operator": true }, "Set");
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        const value = Number(input.value);
        await postJSON("/api/config", { section: field.section, key: field.key, value, status: "SETTING",
          source: `set on the Run screen before a run, ${new Date().toISOString().slice(0, 16).replace("T", " ")}` });
        result.textContent = `${field.name} saved: ${value} ${field.unit}`;
        say(result.textContent, "info");
        row.shown = null;
        changed();
      } catch (error) {
        result.textContent = error.message;
        say(error.message, "fail");
      }
      button.disabled = false;
    });
    const row = { field, input, words, shown: null,
      el: h("div", { class: "choice-row" }, h("label", { for: input.id }, h("strong", {}, field.name)), input, h("span", {}, field.unit), button, words) };
    return row;
  });
  const el = h("div", { class: "field hidden" }, h("h2", {}, "Speeds"),
    h("p", { class: "muted small" }, "Set before a run. Each number is saved as a setting and checked by the gate."), ...rows.map((row) => row.el), result);

  // gate.speeds comes from the backend on the V2 cell only: { m1: { value, max, note }, ... }. Returns whether it is shown.
  function update(gate, running) {
    const speeds = gate && gate.speeds;
    if (speeds) el.classList.remove("hidden");
    for (const row of rows) {
      const now = speeds ? speeds[row.field.id] : null;
      row.input.disabled = Boolean(running);
      if (!now) continue;
      const shown = `${now.value}|${now.max}|${now.note}`;
      if (shown === row.shown) continue;
      row.shown = shown;
      if (document.activeElement !== row.input) row.input.value = now.value ?? "";
      if (now.max !== null && now.max !== undefined) row.input.max = now.max;
      row.words.textContent = [now.max !== null && now.max !== undefined ? `highest ${now.max} ${row.field.unit}` : "", now.note || ""].filter(Boolean).join("; ");
    }
    return Boolean(speeds);
  }
  return { el, update };
}
