// The Live screen for the V2 cell: its devices, and what the whole cell says about its run.
// The backend builds other rows when cell.layout names a V2 layout (checks/v2_build.py); this file reads only
// which rows it sent. Pure functions like cell_state.js: no page, no requests, no actions.
import { DEVICES, WORDS, cellState, deviceState } from "./cell_state.js";
import { pauseNextV2 } from "./cycle_v2.js";

// The Nova 2 is needed here, each conveyor has its own lamp, and the two 3D calibrations belong to the camera.
export const DEVICES_V2 = [
  { id: "m1pro", name: "M1 Pro (Robot B)", checks: ["dobot_dashboard", "dobot_feedback"], needed: true },
  { id: "nova2", name: "Nova 2 (Robot A)", checks: ["nova_feedback"], sub: ["nova_readiness"], needed: true },
  { id: "camera", name: "Camera D435", checks: ["camera", "vision_model", "calib3d_m1", "calib3d_nova"], needed: true },
  { id: "long_conveyor", name: "Long conveyor", checks: ["long_run", "long_dir"], needed: true },
  { id: "belt_a", name: "Belt A (candy)", checks: ["belt_a_run", "belt_a_dir"], needed: true },
  { id: "belt_b", name: "Belt B (cards)", checks: ["belt_b_run", "belt_b_dir"], needed: true },
  { id: "box_sensors", name: "Box sensors", checks: ["sensor_nova", "sensor_m1"], needed: true },
  { id: "vacuum", name: "Vacuum", checks: [], needed: false }, // dobot.vacuum_do, as on the V1 cell
];
export const V2_RUN = "the run drives the three conveyors: the arms stand still, their steps are done by hand";
const GATE = "the safety gate on the Run screen decides before Arm";

export const isV2 = (components) => components.has("long_run");
export const devicesFor = (components) => (isV2(components) ? DEVICES_V2 : DEVICES);

// cellState of cell_state.js for the cell in use. On the V2 cell READY and NOT READY come from the V2 devices,
// and a pause gets the next thing to do for the V2 run's own reasons.
export function cellStateFor(run, components, connected, extras = {}) {
  const now = cellState(run, components, connected, extras);
  if (!isV2(components)) return now;
  if (now.word === "PAUSED" && pauseNextV2(run.pause_reason)) return { ...now, lines: [now.lines[0], pauseNextV2(run.pause_reason), now.lines[2]] };
  if (!["READY", "NOT READY"].includes(now.word)) return now;
  const blocking = DEVICES_V2.filter((device) => device.needed)
    .map((device) => ({ device, state: deviceState(device, components, extras).state }))
    .filter(({ state }) => state !== "OK");
  const names = blocking.map(({ device, state }) => `${device.name} (${WORDS[state]})`).join(", ");
  return blocking.length ? { state: "WARN", word: "NOT READY", lines: [`not OK: ${names}`, V2_RUN, GATE], cut: [0] }
    : { state: "OK", word: "READY", lines: ["every device row is OK", V2_RUN, GATE], cut: [] };
}
