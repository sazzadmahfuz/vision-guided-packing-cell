// What the console draws from one run (GET /api/run): a mark for each station of the cycle strip, and the
// last changes in the run log. Pure functions: no imports, no page, no requests.

// "done", "now" or "" for each station. The step decides, not the state: PAUSED and FAULT change only the
// state and keep the step. BOX_DONE comes after the last station, so every station is done.
export function stationMarks(run, steps) {
  const step = run ? run.step : null;
  if (step === "BOX_DONE") return steps.map(() => "done");
  const now = steps.indexOf(step); // -1: no step, or one that is not a station
  return steps.map((_station, index) => (index === now ? "now" : index < now ? "done" : ""));
}

const ROBOT_COMMAND = /^port \d+$/; // control/runlog.py: one row for each command to the robot
const ENTERED = /^enter ([A-Z_]+)$/;
// The reason can hold brackets too: the step code is the first capital word after ") in " that ends at ";" or at the end.
const PAUSED_IN = /^(PAUSED \(.*?\) in )([A-Z_]+)(?=;|$)/s;

const trimmed = (value) => String(value ?? "").trim();

function timeText(value) {
  const time_s = trimmed(value) === "" ? NaN : Number(value); // Number("") would be 0
  return Number.isFinite(time_s) ? `${time_s.toFixed(1)} s` : "";
}

function changeText(event, fault, labels) {
  const entered = ENTERED.exec(event);
  const words = entered ? labels[entered[1]] || event
    : event.replace(PAUSED_IN, (_found, start, step) => start + (labels[step] || step));
  return fault && !event.includes(fault) ? `${words} (${fault})` : words;
}

// The last rows of the run log (run.events, the oldest first) as { time, text }, the newest first. Robot commands
// are left out: they are in the trace and in the log file.
export function recentChanges(events, limit = 3, labels = {}) {
  if (!Array.isArray(events)) return [];
  return events.filter((row) => trimmed(row?.event) && !ROBOT_COMMAND.test(trimmed(row.event)))
    .reverse().slice(0, limit) // filter() made a new list, so events keeps its order
    .map((row) => ({ time: timeText(row.time_s), text: changeText(trimmed(row.event), trimmed(row.fault), labels) }));
}
