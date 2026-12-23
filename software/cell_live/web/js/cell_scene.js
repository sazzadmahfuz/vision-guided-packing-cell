// The cell at one instant, as numbers: the scene of a timeline at a time, a blend of two scenes, and the
// geometry a view needs to place a scene (cell frame in mm: x away from the M1 Pro towards the belts, y to its
// left; on the screen right = +y and down = +x). Shapes: cellview/README.md. Pure: no page, no backend, and
// nothing here knows the hardware. sceneAt gives the same scene as scene_at in cellview/timeline.py.

const ROBOT_PARTS = { pose: null, joints: "joints_deg", target: "target_mm", holding: "holding", vacuum: "vacuum", action: "action", state: "state" };
const numbers = (value) => Array.isArray(value) && value.every((item) => typeof item === "number");
const sameLength = (a, b) => numbers(a) && numbers(b) && a.length === b.length;
const mix = (a, b, k) => a + (b - a) * k;

export function newRobot() {
  return { tool_mm: null, r_deg: null, joints_deg: null, target_mm: null, holding: null, vacuum: "off", action: "", state: "OK", old: false };
}

// The index of the last key at or before t (0 before the first key), -1 for a track without keys.
export function keyIndex(keys, t) {
  if (!Array.isArray(keys) || !keys.length) return -1;
  let low = 0;
  let high = keys.length - 1;
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    if (keys[middle][0] <= t) low = middle; else high = middle - 1;
  }
  return low;
}

// A track's value at t: the last key holds; a linear track goes in a straight line to the next key.
export function valueAt(keys, t, linear = false) {
  const index = keyIndex(keys, t);
  if (index < 0) return undefined;
  const [t0, value] = keys[index];
  const next = keys[index + 1];
  if (!linear || !next || t <= t0 || next[0] <= t0 || !sameLength(value, next[1])) return value;
  const k = (t - t0) / (next[0] - t0);
  return value.map((item, at) => mix(item, next[1][at], k));
}

export function sceneAt(timeline, t) {
  const tracks = timeline.tracks || {};
  const linear = timeline.linear || [];
  const layout = timeline.layout || {};
  const at = (name) => valueAt(tracks[name], t, linear.includes(name));
  const scene = {
    source: { kind: timeline.kind ?? null, label: timeline.label ?? null, notes: timeline.notes || [] }, t_s: t,
    run: at("run") ?? { state: "IDLE", step: "", words: "", box: 0, boxes: 0, pause_reason: "", fault: "" },
    robots: {}, conveyors: {}, sensors: {},
    box: at("box") ?? { at_mm: null, state: "none", contents: [], lid: "none", lid_at_mm: null, angle_deg: 0 },
    objects: at("objects") ?? [],
  };
  for (const robot of layout.robots || []) scene.robots[robot.id] = newRobot();
  for (const belt of layout.conveyors || []) scene.conveyors[belt.id] = { running: null, words: "", state: "UNKNOWN" };
  for (const sensor of layout.sensors || []) scene.sensors[sensor.id] = { active: null, words: "" };
  for (const name of Object.keys(tracks)) {
    const [group, id, part] = name.split(".");
    const value = at(name);
    if (value === undefined || !id) continue;
    if (group === "conveyors" || group === "sensors") scene[group][id] = value;
    if (group !== "robots" || !(part in ROBOT_PARTS) || (part === "pose" && !Array.isArray(value))) continue;
    const robot = scene.robots[id] || (scene.robots[id] = newRobot());
    if (part === "pose") Object.assign(robot, { tool_mm: value.slice(0, 3), r_deg: value[3] ?? null });
    else robot[ROBOT_PARTS[part]] = value;
  }
  return scene;
}

// sceneAt, and the things that lie on a conveyor that runs travel towards their place at the next key of
// their track (drawn between two logged places, not measured). A view may use it while a replay plays.
export function travelAt(timeline, t) {
  const scene = sceneAt(timeline, t);
  const tracks = timeline.tracks || {};
  const belts = ((timeline.layout || {}).conveyors || []).filter((belt) => (scene.conveyors[belt.id] || {}).running === true && belt.rect_mm);
  const carried = (x, y) => belts.some(({ rect_mm: r }) => x >= r.x[0] && x <= r.x[1] && y >= r.y[0] && y <= r.y[1]);
  const step = (keys) => {
    const index = keyIndex(keys, t);
    const next = index < 0 ? null : keys[index + 1];
    return next && next[0] > keys[index][0] && t > keys[index][0] ? [next[1], (t - keys[index][0]) / (next[0] - keys[index][0])] : [null, 0];
  };
  const [objects, k] = step(tracks.objects);
  if (Array.isArray(objects)) {
    scene.objects = scene.objects.map((item) => {
      const goal = objects.find((other) => other.id === item.id);
      return goal && carried(item.x_mm, item.y_mm) ? { ...item, x_mm: mix(item.x_mm, goal.x_mm, k), y_mm: mix(item.y_mm, goal.y_mm, k) } : item;
    });
  }
  const [box, kBox] = step(tracks.box);
  if (box && sameLength(scene.box.at_mm, box.at_mm) && carried(scene.box.at_mm[0], scene.box.at_mm[1])) {
    scene.box = { ...scene.box, at_mm: scene.box.at_mm.map((item, at) => mix(item, box.at_mm[at], kBox)) };
  }
  return scene;
}

// The scene `to` with every place a share k (0 to 1) of the way from where it is in `from`: the arms (tool,
// turn, joints), the box and the objects that both scenes have. Words, states and targets are those of `to`.
export function glide(from, to, k) {
  if (!from || !to || k >= 1) return to;
  const share = Math.max(0, k);
  const blend = (a, b) => (sameLength(a, b) ? a.map((item, at) => mix(item, b[at], share)) : b);
  const robots = {};
  for (const [id, now] of Object.entries(to.robots || {})) {
    const was = (from.robots || {})[id] || {};
    const turn = typeof was.r_deg === "number" && typeof now.r_deg === "number" ? mix(was.r_deg, now.r_deg, share) : now.r_deg;
    robots[id] = { ...now, tool_mm: blend(was.tool_mm, now.tool_mm), joints_deg: blend(was.joints_deg, now.joints_deg), r_deg: turn };
  }
  const objects = (to.objects || []).map((item) => {
    const was = (from.objects || []).find((other) => other.id === item.id);
    const [x_mm, y_mm] = was ? blend([was.x_mm, was.y_mm], [item.x_mm, item.y_mm]) : [item.x_mm, item.y_mm];
    return { ...item, x_mm, y_mm };
  });
  const box = to.box && from.box ? { ...to.box, at_mm: blend(from.box.at_mm, to.box.at_mm) } : to.box;
  return { ...to, robots, objects, box };
}

// True when glide(from, to, k) would show something on its way: a view starts no motion without it.
export function moved(from, to) {
  return Boolean(from && to) && JSON.stringify(glide(from, to, 0)) !== JSON.stringify(to);
}

// Cell frame [x, y] in mm -> screen [right, down] in mm.
export function toScreen(point) {
  return [point[1], point[0]];
}

// The unit vector on the screen of a cell-frame direction (degrees, counter-clockwise from +x).
export function heading(deg) {
  const rad = (deg * Math.PI) / 180;
  return [Math.sin(rad), Math.cos(rad)];
}

// The angle for a text that lies along that direction and stays upright (degrees for an SVG rotate).
export function textDeg(deg) {
  const turn = (((90 - deg) % 360) + 360) % 360;
  return turn > 90 && turn <= 270 ? turn - 180 : turn > 270 ? turn - 360 : turn;
}

// A SCARA arm in the cell frame: the elbow and the tool point from the base, the base angle, the two link
// lengths and the joint angles [shoulder, elbow] in degrees.
export function scaraPoints(base, baseDeg, links, joints) {
  const shoulder = ((baseDeg + joints[0]) * Math.PI) / 180;
  const fore = shoulder + (joints[1] * Math.PI) / 180;
  const elbow = [base[0] + links[0] * Math.cos(shoulder), base[1] + links[0] * Math.sin(shoulder)];
  return { elbow, tool: [elbow[0] + links[1] * Math.cos(fore), elbow[1] + links[1] * Math.sin(fore)] };
}

// The four corners (cell frame) of a rectangle of size [along, across] whose "along" side lies at deg.
export function corners(at, size, deg = 0) {
  const rad = (deg * Math.PI) / 180;
  const [ax, ay] = [Math.cos(rad) * size[0] / 2, Math.sin(rad) * size[0] / 2];
  const [bx, by] = [-Math.sin(rad) * size[1] / 2, Math.cos(rad) * size[1] / 2];
  return [[at[0] - ax - bx, at[1] - ay - by], [at[0] + ax - bx, at[1] + ay - by], [at[0] + ax + bx, at[1] + ay + by], [at[0] - ax + bx, at[1] - ay + by]];
}
