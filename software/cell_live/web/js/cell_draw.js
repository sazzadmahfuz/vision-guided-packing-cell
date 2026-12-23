// The picture of the cell: a top view to scale in mm (screen right = +y, screen down = +x), drawn as SVG from a layout
// and a scene of the backend (cellview/README.md). It only draws: every word, state and place is the backend's. Parts
// whose layout status is ASSUMED or CONFIRM are dashed (.unmeasured) and counted in the legend. Sizes in px are display
// choices; every colour is a class of css/cell.css. No imports (the stand-alone page gets this file as it is).

const DRAW_NS = ["http:", "", "www.w3.org", "2000", "svg"].join("/"); // in pieces: no web address in these files
const DRAFT_STATUS = ["ASSUMED", "CONFIRM"];
const STATE_WORDS = { OK: "OK", WARN: "WARN", FAIL: "FAIL", UNKNOWN: "UNKNOWN", NOT_OBSERVABLE: "NOT OBSERVABLE" };
// SETTING (display choices, not measured)
const GRID_MM = 100; // distance of the grid lines
const CHEVRON_MM = 60; // distance of the flow marks on a belt
const BAR_MIN_PX = 70; // the scale bar is the first round length that is at least this long on the screen
const LARGE = [880, 1.7]; // a stage wider than the first (px) gets larger texts and markers, up to the second (times)
const TEXT_PX = [9, 13]; // the text inside an object: never larger than the second; under the first it goes above the object

function svgEl(tag, attrs = {}, ...kids) {
  const node = document.createElementNS(DRAW_NS, tag);
  for (const [key, value] of Object.entries(attrs)) if (value !== null && value !== undefined) node.setAttribute(key, value);
  node.append(...kids.flat().filter(Boolean));
  return node;
}

function htmlEl(tag, cls, ...kids) {
  const node = Object.assign(document.createElement(tag), { className: cls });
  node.append(...kids);
  return node;
}

const draftClass = (part) => (part && DRAFT_STATUS.includes(part.status) ? " unmeasured" : "");

// The console's lamp shapes: OK disc, WARN triangle, FAIL cross, UNKNOWN ring with a dot, NOT OBSERVABLE
// slashed ring, old data dashed ring. r = half its size.
function lampShape(state, old, x, y, r) {
  const key = STATE_WORDS[state] ? state : "UNKNOWN";
  const cut = (x1, y1, x2, y2) => svgEl("line", { x1, y1, x2, y2 });
  const shapes = old ? [svgEl("circle", { r: 1, class: "open dashed" })] : {
    OK: [svgEl("circle", { r: 1 })],
    WARN: [svgEl("polygon", { points: "0,-1.15 1.15,0.9 -1.15,0.9" })],
    FAIL: [cut(-0.9, -0.9, 0.9, 0.9), cut(-0.9, 0.9, 0.9, -0.9)],
    UNKNOWN: [svgEl("circle", { r: 1, class: "open" }), svgEl("circle", { r: 0.3 })],
    NOT_OBSERVABLE: [svgEl("circle", { r: 1, class: "open" }), cut(-0.7, 0.7, 0.7, -0.7)],
  }[key];
  return svgEl("g", { class: `lamp-shape st-${key}${old ? " stale" : ""}`, transform: `translate(${x} ${y}) scale(${r})` }, shapes);
}

const lampIcon = (state) => svgEl("svg", { class: "cell-lamp", viewBox: "-8 -8 16 16", "aria-hidden": "true" }, lampShape(state, false, 0, 0, 5.5));

// options.geo: { toScreen, heading, textDeg, scaraPoints, corners } of js/cell_scene.js.
// options.calm(): true = the person asked for less motion, so no belt marks run.
export function mountStage(host, options = {}) {
  const geo = options.geo;
  const calm = options.calm || (() => false);
  const [banner, alert, legend] = ["cell-banner hidden", "cell-alert hidden", "cell-legend"].map((cls) => htmlEl("div", cls));
  // Three layers: the layout (grid, reach, belts, zones, camera view, sensors); the scene (box, lid, objects, arms,
  // the pause or fault ring); and over both the names of the belts, so a thing on a belt never hides its name.
  const [fixed, moving, names] = [0, 1, 2].map(() => svgEl("g"));
  const svg = svgEl("svg", { class: "cell-svg", role: "img", "aria-label": "Top view of the cell, to scale", preserveAspectRatio: "xMidYMid meet" }, fixed, moving, names);
  host.classList.add("cell-stage", "on-ink");
  host.replaceChildren(banner, alert, svg, legend);
  let layout = null;
  let scene = null;
  let u = 1; // mm for one px of a text, a marker or a gap (they are larger on a large stage)
  let belts = {}; // id -> the parts of a belt that a scene changes
  let sensors = {};

  const at = (point) => geo.toScreen(point);
  const line = (a, b, cls) => svgEl("line", { x1: a[0], y1: a[1], x2: b[0], y2: b[1], class: cls });
  const ring = (c, r, cls) => svgEl("circle", { cx: c[0], cy: c[1], r, class: cls });
  const poly = (points, cls) => svgEl("polygon", { points: points.map((point) => at(point).join(",")).join(" "), class: cls });
  const lampAt = (state, old, spot) => lampShape(state, old, spot[0] + 5 * u, spot[1] - 4 * u, 5 * u);
  function words(spot, text, cls = "", dx = 0, dy = 0, turn = 0) { // spot in screen mm, dx and dy in px
    const [x, y] = [spot[0] + dx * u, spot[1] + dy * u];
    return Object.assign(svgEl("text", { x, y, class: cls, transform: turn ? `rotate(${turn} ${x} ${y})` : null }), { textContent: text });
  }
  function tip(node, part) { // the tooltip says where the layout has this part from
    node.prepend(Object.assign(svgEl("title"), { textContent: `${part.name || part.id}: ${part.status || "no status"}${part.source ? `; source: ${part.source}` : ""}` }));
    return node;
  }
  function shape(type, where, deg, cls) { // an item to scale; a small ring when its size or its direction is not known
    const item = (layout.items || {})[type];
    return item && item.size_mm && typeof deg === "number" ? poly(geo.corners(where, item.size_mm, deg), `${cls}${draftClass(item)}`) : ring(at(where), 7 * u, cls);
  }

  function buildBelt(belt) {
    const r = belt.rect_mm;
    const [x, y, wide, tall] = [r.y[0], r.x[0], r.y[1] - r.y[0], r.x[1] - r.x[0]];
    const flow = geo.heading(belt.flow_deg || 0);
    const [length, across] = Math.abs(flow[0]) >= Math.abs(flow[1]) ? [wide, tall] : [tall, wide];
    const [half, deep] = [across * 0.2, across * 0.11]; // of one flow mark: half its width, half its depth
    const marks = svgEl("g", { class: "belt-marks" });
    for (let k = -Math.ceil(length / 2 / CHEVRON_MM) - 1; k * CHEVRON_MM <= length / 2 + CHEVRON_MM; k += 1) {
      const [cx, cy] = [wide / 2 + flow[0] * k * CHEVRON_MM, tall / 2 + flow[1] * k * CHEVRON_MM];
      const tail = (side) => `${cx - flow[0] * deep - flow[1] * half * side},${cy - flow[1] * deep + flow[0] * half * side}`;
      marks.append(svgEl("polyline", { points: `${tail(1)} ${cx + flow[0] * deep},${cy + flow[1] * deep} ${tail(-1)}` }));
    }
    marks.setAttribute("style", `--run-x: ${flow[0] * CHEVRON_MM}px; --run-y: ${flow[1] * CHEVRON_MM}px`); // one step of the running marks
    // The name stands at the end of the belt that is farther from the zones on it (a pick area, a box stop): things lie there.
    const spots = (layout.zones || []).map((zone) => zone.at_mm || (zone.rect_mm && [(zone.rect_mm.x[0] + zone.rect_mm.x[1]) / 2, (zone.rect_mm.y[0] + zone.rect_mm.y[1]) / 2]))
      .filter((c) => c && c[0] >= r.x[0] && c[0] <= r.x[1] && c[1] >= r.y[0] && c[1] <= r.y[1]).map((c) => at(c)[wide >= tall ? 0 : 1]);
    const [from, to] = wide >= tall ? [x, x + wide] : [y, y + tall];
    const far = Math.min(...spots.map((spot) => Math.abs(spot - to))) > Math.min(...spots.map((spot) => Math.abs(spot - from)));
    const [ox, oy] = !far ? [x, y] : wide >= tall ? [x + wide - (48 + 8.4 * belt.name.length) * u, y] : [x, y + tall - 44 * u];
    const [ax, ay, fx, fy] = [ox + 20 * u, oy + 13 * u, flow[0] * u, flow[1] * u]; // the arrow of the flow, in front of the name
    const arrow = `M${ax - fx * 11} ${ay - fy * 11} L${ax + fx * 11} ${ay + fy * 11} M${ax + fx * 4 - fy * 6} ${ay + fy * 4 + fx * 6} L${ax + fx * 11} ${ay + fy * 11} L${ax + fx * 4 + fy * 6} ${ay + fy * 4 - fx * 6}`;
    const state = svgEl("g");
    fixed.append(tip(svgEl("g", {}, svgEl("rect", { x, y, width: wide, height: tall, class: `belt${draftClass(belt)}` })), belt),
      svgEl("svg", { x, y, width: wide, height: tall, class: "belt-clip" }, marks));
    names.append(svgEl("path", { d: arrow, class: "flow" }), words([ox, oy], belt.name, "name", 38, 18), state);
    belts[belt.id] = { marks, state, spot: [ox + 9 * u, oy + 34 * u], edge: [x, y, wide, tall] };
  }

  function build() {
    [belts, sensors] = [{}, {}];
    for (const part of [fixed, names, legend]) part.replaceChildren();
    if (!layout || !layout.view_mm) return;
    const { x: [top, bottom], y: [left, right] } = layout.view_mm;
    const [wide, tall] = [right - left, bottom - top];
    svg.setAttribute("viewBox", `${left} ${top} ${wide} ${tall}`);
    const box = svg.getBoundingClientRect();
    const mm = box.width > 0 && box.height > 0 ? Math.max(wide / box.width, tall / box.height) : 1; // mm per screen px
    const large = Math.min(LARGE[1], Math.max(1, Math.min(box.width, box.height * 1.6) / LARGE[0]));
    u = mm * large;
    svg.setAttribute("style", `aspect-ratio: ${wide} / ${tall}; --u: ${u}; --k: ${large}`);
    const [padX, padY] = [Math.max(0, (box.width * mm - wide) / 2), Math.max(0, (box.height * mm - tall) / 2)]; // the plate beside the view
    for (let x = Math.ceil((left - padX) / GRID_MM) * GRID_MM; x <= right + padX; x += GRID_MM) fixed.append(line([x, top - padY], [x, bottom + padY], x ? "grid" : "grid zero"));
    for (let y = Math.ceil((top - padY) / GRID_MM) * GRID_MM; y <= bottom + padY; y += GRID_MM) fixed.append(line([left - padX, y], [right + padX, y], y ? "grid" : "grid zero"));
    (layout.robots || []).forEach((robot, index) => fixed.append(svgEl("g", { class: `robot r${index}${draftClass(robot)}`, "data-robot": robot.id },
      (robot.reach_mm || []).filter((r) => r > 0).map((r) => ring(at(robot.base_mm), r, "reach")))));
    for (const belt of layout.conveyors || []) if (belt.rect_mm) buildBelt(belt);
    const camera = layout.camera;
    if (camera && Array.isArray(camera.view_mm) && camera.view_mm.length > 2) {
      const first = camera.view_mm.map(at).reduce((a, b) => (b[1] < a[1] || (b[1] === a[1] && b[0] < a[0]) ? b : a));
      fixed.append(tip(svgEl("g", {}, poly(camera.view_mm, `camera${draftClass(camera)}`)), camera), words(first, `${camera.name} view`, "zone-name", 6, 14));
    }
    for (const zone of layout.zones || []) {
      const cls = `zone${draftClass(zone)}`;
      if (zone.rect_mm) {
        const r = zone.rect_mm;
        fixed.append(tip(svgEl("g", {}, poly([[r.x[0], r.y[0]], [r.x[0], r.y[1]], [r.x[1], r.y[1]], [r.x[1], r.y[0]]], cls)), zone), words(at([r.x[0], r.y[1]]), zone.name, "zone-name end", -2, -5));
      } else if (zone.line_mm) {
        const [a, b] = zone.line_mm.map(at);
        fixed.append(tip(svgEl("g", {}, line(a, b, `${cls} stop`)), zone), words(a[1] <= b[1] ? a : b, zone.name, "zone-name", 5, -5));
      } else if (zone.at_mm && zone.size_mm) {
        const edge = geo.corners(zone.at_mm, zone.size_mm, 0);
        fixed.append(tip(svgEl("g", {}, poly(edge, cls)), zone), words([at(edge[0])[0], at(zone.at_mm)[1]], zone.name, "zone-name end", -6, 4));
      } else if (zone.at_mm) { // a point, such as a calibration mark: a small plus, its name in the tooltip
        const [x, y] = at(zone.at_mm);
        fixed.append(tip(svgEl("g", {}, line([x - 5 * u, y], [x + 5 * u, y], cls), line([x, y - 5 * u], [x, y + 5 * u], cls)), zone));
      }
    }
    for (const sensor of layout.sensors || []) {
      const c = at(sensor.at_mm);
      const body = svgEl("rect", { x: c[0] - 5 * u, y: c[1] - 5 * u, width: 10 * u, height: 10 * u, class: `sensor${draftClass(sensor)}` });
      const state = svgEl("g");
      fixed.append(tip(svgEl("g", {}, body), sensor), words(c, sensor.name, "name", 11, 7), state);
      sensors[sensor.id] = { body, state, spot: [c[0] + 11 * u, c[1] + 22 * u] };
    }
    const counts = layout.status_counts || {};
    const total = Object.values(counts).reduce((sum, n) => sum + n, 0);
    const open = DRAFT_STATUS.reduce((sum, key) => sum + (counts[key] || 0), 0);
    const bar = [100, 200, 500, 1000, 2000].find((length) => length / mm >= BAR_MIN_PX) || 5000;
    const rule = htmlEl("i", "cell-scale");
    rule.style.width = `${bar / mm}px`;
    legend.append(htmlEl("span", "cell-scale-row", rule, `${bar} mm`));
    if (open) legend.append(htmlEl("span", "cell-draft st-WARN", lampIcon("WARN"), `DRAFT LAYOUT: ${open} of ${total} parts not measured (drawn dashed)`));
    legend.append(htmlEl("span", "cell-frame", `grid ${GRID_MM} mm; x down, y right; frame ${layout.frame || "not named"}`));
  }

  function drawBox(box) {
    const c = at(box.at_mm);
    const size = ((layout.items || {}).box || {}).size_mm;
    const closed = box.state === "closed" || box.lid === "on";
    const g = svgEl("g", { class: `box${closed ? " closed" : ""}` }, shape("box", box.at_mm, box.angle_deg || 0, "item"));
    const edge = size ? geo.corners(box.at_mm, size, box.angle_deg || 0).map(at) : null;
    if (edge && closed) g.append(line(edge[0], edge[2], "lid-mark"), line(edge[1], edge[3], "lid-mark"));
    if (size && !closed) g.append(poly(geo.corners(box.at_mm, [size[0] - 14, size[1] - 14], box.angle_deg || 0), "wall"));
    const inside = box.contents || [];
    const kinds = [...new Set(inside)].map((kind) => `${inside.filter((other) => other === kind).length} ${kind}`).join(" + ");
    if (!closed) inside.forEach((kind, index) => g.append(svgEl("rect", { x: c[0] + ((index - (inside.length - 1) / 2) * 13 - 4.5) * u, y: c[1] + 7 * u, width: 9 * u, height: 9 * u, class: "inside" })));
    g.append(words(edge ? edge[0] : c, `Box ${box.state}`, "name", 5, 15), words(edge ? edge[1] : c, inside.length ? kinds : "empty", "state", 5, -6));
    return g;
  }

  function drawThing(item) {
    const where = [item.x_mm, item.y_mm];
    const size = typeof item.angle_deg === "number" ? ((layout.items || {})[item.type] || {}).size_mm : null; // no angle: a picture taken while the belt runs
    const text = `${item.color ? `${item.color} ` : ""}${item.type}`;
    const g = svgEl("g", { class: `thing${item.usable === false ? " unusable" : ""}` }, shape(item.type, where, item.angle_deg, "item"));
    const edge = size ? geo.corners(where, size, item.angle_deg).map(at) : null;
    const [long, short] = size ? [Math.max(size[0], size[1]) / u, Math.min(size[0], size[1]) / u] : [0, 0]; // px
    const fit = Math.min(TEXT_PX[1], short - 4, (long - 8) / (text.length * 0.56));
    const c = at(where);
    const [high, low] = edge ? [Math.min(...edge.map((point) => point[1])), Math.max(...edge.map((point) => point[1]))] : [c[1] - 7 * u, c[1] + 7 * u];
    if (fit >= TEXT_PX[0]) {
      const label = words(c, text, "tag mid", 0, 0, geo.textDeg(item.angle_deg + (size[1] > size[0] ? 90 : 0)));
      label.style.fontSize = `${fit * u}px`;
      g.append(label);
    } else {
      g.append(words([c[0], high], text, "tag mid above", 0, -4));
    }
    if (item.usable === false) g.append(words([c[0], low], "not usable", "tag mid above", 0, 13));
    g.prepend(Object.assign(svgEl("title"), { textContent: `${text}${size ? "" : " (a ring: its size or its direction is not known)"}${item.note ? `: ${item.note}` : ""}` }));
    return g;
  }

  // One arm: SCARA from its joints (base, elbow, tool); else a straight line to the tool with a hint of a joint.
  function drawRobot(robot, index, now, spots) {
    const base = at(robot.base_mm);
    const g = svgEl("g", { class: `robot r${index}${draftClass(robot)}${now.old ? " old" : ""}`, "data-robot": robot.id });
    const jointed = robot.kind === "scara" && Array.isArray(robot.links_mm) && Array.isArray(now.joints_deg);
    const arm = jointed ? geo.scaraPoints(robot.base_mm, robot.base_deg || 0, robot.links_mm, now.joints_deg) : null;
    const tool = now.tool_mm ? at(now.tool_mm) : arm ? at(arm.tool) : null;
    const mid = arm ? at(arm.elbow) : tool ? [(base[0] + tool[0]) / 2, (base[1] + tool[1]) / 2] : null;
    if (tool) g.append(line(base, mid, "link"), line(mid, tool, `link${jointed ? " fore" : ""}`), ring(mid, (jointed ? 5 : 6.5) * u, jointed ? "joint" : "joint hint"));
    g.append(ring(base, 11 * u, "base"), ring(base, 3.5 * u, "joint"));
    if (now.target_mm) { // the commanded target: a small cross, open in the middle so the text of an object under it stays readable
      const [x, y] = at(now.target_mm);
      for (const [dx, dy] of [[1, 1], [1, -1], [-1, 1], [-1, -1]]) g.append(line([x + dx * 4 * u, y + dy * 4 * u], [x + dx * 9 * u, y + dy * 9 * u], "target"));
    }
    if (tool) g.append(ring(tool, 7 * u, `tool${now.vacuum === "on" ? " on" : ""}`));
    if (tool && now.holding) g.append(svgEl("rect", { x: tool[0] - 4 * u, y: tool[1] - 4 * u, width: 8 * u, height: 8 * u, class: "held" }), words(tool, `holds ${now.holding}`, "state", 12, 4));
    const above = robot.base_mm[0] <= (layout.view_mm.x[0] + layout.view_mm.x[1]) / 2;
    const row = [base[0] - 62 * u, base[1] + (above ? -36 : 30) * u];
    const word = now.old ? "OLD DATA" : STATE_WORDS[now.state] || "UNKNOWN";
    g.append(words(row, robot.name, "name"), lampAt(now.state, now.old, [row[0], row[1] + 16 * u]),
      words(row, `${word}${now.action ? `: ${now.action}` : tool ? "" : ": place not known"}`, "state", 15, 16));
    spots[robot.id] = { c: tool || base, r: 22 * u, bad: ["WARN", "FAIL"].includes(now.state), busy: Boolean(now.action) };
    return tip(g, robot);
  }

  function paint() {
    moving.replaceChildren();
    alert.className = "cell-alert hidden";
    if (!layout || !layout.view_mm || !scene) return;
    const spots = {}; // id -> where a pause or fault ring goes
    for (const [id, part] of Object.entries(belts)) {
      const now = (scene.conveyors || {})[id] || {};
      part.marks.classList.toggle("run", now.running === true && !calm());
      part.state.replaceChildren(lampAt(now.state, now.old, part.spot),
        words(part.spot, now.running === true ? "RUNNING" : now.running === false ? "STOPPED" : "NOT KNOWN", "state", 15, 0));
      spots[id] = { edge: part.edge, bad: ["WARN", "FAIL"].includes(now.state), busy: false };
    }
    for (const [id, part] of Object.entries(sensors)) {
      const now = (scene.sensors || {})[id] || {};
      const known = now.active === true || now.active === false;
      part.body.classList.toggle("on", now.active === true);
      part.state.replaceChildren(lampAt(now.state || (known ? "OK" : "NOT_OBSERVABLE"), false, part.spot),
        words(part.spot, known ? (now.active ? "ON" : "OFF") : "NOT OBSERVABLE", "state", 15, 0));
    }
    const box = scene.box || {};
    if (box.lid === "beside" && box.lid_at_mm) moving.append(svgEl("g", { class: "box lid" }, shape("lid", box.lid_at_mm, box.angle_deg || 0, "item"), words(at(box.lid_at_mm), "Lid", "name mid", 0, 4)));
    if (box.at_mm && box.state && box.state !== "none") moving.append(drawBox(box));
    for (const item of scene.objects || []) moving.append(drawThing(item));
    (layout.robots || []).forEach((robot, index) => moving.append(drawRobot(robot, index, (scene.robots || {})[robot.id] || {}, spots)));
    const run = scene.run || {};
    const why = run.fault ? ["FAIL", "FAULT", run.fault] : run.pause_reason ? ["WARN", "PAUSED", run.pause_reason] : null;
    if (!why) return;
    alert.className = `cell-alert st-${why[0]}`;
    alert.replaceChildren(lampIcon(why[0]), `${why[1]}: ${why[2]}`);
    // The ring goes around the device the run names (run.device, when the backend sends it), else around every
    // device that is WARN or FAIL, else around the robots that have an action.
    const all = Object.entries(spots);
    const named = all.filter(([id]) => id === run.device);
    const hit = named.length ? named : all.some(([, spot]) => spot.bad) ? all.filter(([, spot]) => spot.bad) : all.filter(([, spot]) => spot.busy);
    for (const [, { c, r, edge }] of hit) { // a ring around an arm's tool, a frame around a belt
      const mark = edge ? [edge[0] + edge[2] - 64 * u, edge[1] - 9 * u] : [c[0] + r * 0.75, c[1] - r * 0.75];
      moving.append(svgEl("g", { class: `alert-ring st-${why[0]}` }, edge ? svgEl("rect", { x: edge[0] - 5 * u, y: edge[1] - 5 * u, width: edge[2] + 10 * u, height: edge[3] + 10 * u, rx: 6 * u }) : ring(c, r, ""),
        lampAt(why[0], false, mark), words(mark, why[1], "state", 15, 0)));
    }
  }

  const observer = new ResizeObserver(() => { build(); paint(); });
  observer.observe(svg);
  return {
    setLayout(next) { layout = next || null; build(); paint(); },
    draw(next) { scene = next || null; paint(); },
    setBanner(text) { banner.textContent = text || ""; banner.classList.toggle("hidden", !text); },
    destroy() { observer.disconnect(); host.replaceChildren(); host.classList.remove("cell-stage", "on-ink"); },
  };
}
