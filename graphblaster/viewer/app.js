"use strict";

const SVGNS = "http://www.w3.org/2000/svg";
const UNIT = 100;                       // board pixels per map unit
const DIFFICULTY_COLOURS = ["#4ade80", "#facc15", "#fb923c", "#f43f5e"];   // easy .. very hard
const PARCEL_SIZE = [0, 13, 17, 21, 25];    // by weight: light, medium, heavy, huge
let breakLeft = 0;
const $ = (id) => document.getElementById(id);

let setup = null, controls = false, gameId = null;
let snap = null, mode = "lobby", tickMs = 600, lastTick = -1;
let nodePos = [], adjacency = [], layers = {}, planetEls = {}, shipObjs = {};

/* A match is a series when it lasts more than one game: a fixed number of rounds, or first to N wins. */
const isSeries = (match) => (match.rounds ? match.rounds > 1 : match.first_to > 1);

function svg(tag, attrs, parent) {
  const node = document.createElementNS(SVGNS, tag);
  for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, value);
  if (parent) parent.appendChild(node);
  return node;
}

/* A small icon for an upgrade, drawn from the shared 16x16 shape lists. */
function upgradeIcon(name, size) {
  const icon = svg("svg", { viewBox: "0 0 16 16", width: size, height: size, class: "upgrade-icon" });
  for (const [kind, ...args] of setup.icons[name] || []) {
    if (kind === "rect") svg("rect", { x: args[0], y: args[1], width: args[2], height: args[3], fill: args[4] }, icon);
    else if (kind === "poly") svg("polygon", { points: args[0].map((p) => p.join(",")).join(" "), fill: args[1] }, icon);
    else if (kind === "circle") svg("circle", { cx: args[0], cy: args[1], r: args[2], fill: args[3] }, icon);
    else svg("circle", { cx: args[0], cy: args[1], r: args[2], fill: "none", stroke: args[4], "stroke-width": args[3] }, icon);
  }
  return icon;
}

function html(tag, props, parent) {
  const node = document.createElement(tag);
  Object.assign(node, props || {});
  if (parent) parent.appendChild(node);
  return node;
}

function planetColour(name) {
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `hsl(${h} 60% 60%)`;
}

/* ------------------------------------------------------------------ setup */
async function loadSetup() {
  const data = await (await fetch("/api/setup")).json();
  setup = data.setup;
  setup.problems = data.problems;
  gameId = data.game_id;
  controls = data.controls;
  $("controls").hidden = !controls;
  lastTick = -1;
  buildBoard();
}

function buildBoard() {
  const board = $("board");
  board.replaceChildren();
  nodePos = setup.nodes.map((n) => ({ x: n.x * UNIT, y: n.y * UNIT }));
  adjacency = setup.nodes.map(() => []);
  for (const e of setup.edges) {
    adjacency[e.a].push({ to: e.b, edge: e.id });
    adjacency[e.b].push({ to: e.a, edge: e.id });
  }
  const xs = nodePos.map((p) => p.x), ys = nodePos.map((p) => p.y);
  const pad = 90;
  const minX = Math.min(...xs) - pad, minY = Math.min(...ys) - pad - 55;
  const w = Math.max(...xs) + pad - minX, h = Math.max(...ys) + pad + 30 - minY;
  board.setAttribute("viewBox", `${minX} ${minY} ${w} ${h}`);

  const glow = svg("radialGradient", { id: "lamp-glow" }, svg("defs", {}, board));     /* light fading into the dark */
  for (const [offset, opacity] of [[0, 0.95], [0.3, 0.6], [0.65, 0.2], [1, 0]]) {
    svg("stop", { offset, "stop-color": "#fff3a0", "stop-opacity": opacity }, glow);
  }

  for (const name of ["edges", "danger", "nodes", "planets", "parcels", "bombs", "fx", "ships"]) {
    layers[name] = svg("g", { id: "layer-" + name }, board);
  }
  for (const e of setup.edges) {
    const a = nodePos[e.a], b = nodePos[e.b];
    svg("line", {
      x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "edge",
      stroke: DIFFICULTY_COLOURS[e.difficulty - 1], "stroke-opacity": e.difficulty === 1 ? 0.7 : 0.95,
    }, layers.edges);
  }
  drawLegend();
  const planetNodes = new Set(setup.planets.map((p) => p.node));
  nodePos.forEach((p, i) => {
    if (!planetNodes.has(i)) svg("circle", { cx: p.x, cy: p.y, r: 7, class: "node" }, layers.nodes);
  });
  planetEls = {};
  for (const planet of setup.planets) {
    const p = nodePos[planet.node];
    const colour = planetColour(planet.name);
    const g = svg("g", { transform: `translate(${p.x} ${p.y})` }, layers.planets);
    if (planet.armoury) {
      svg("circle", { r: 37, fill: "none", stroke: "#fb923c", "stroke-width": 3, "stroke-dasharray": "5 5" }, g);
    }
    if (planet.workshop) {
      svg("circle", { r: 40, fill: "rgba(56, 189, 248, 0.18)", stroke: "#38bdf8", "stroke-width": 6, class: "shop-ring" }, g);
    }
    svg("circle", { r: 27, fill: "#10162e", stroke: colour, class: "planet-body" }, g);
    svg("circle", { r: 13, fill: colour, opacity: 0.35 }, g);
    svg("text", { y: 52, class: "planet-label" }, g).textContent = planet.name;
    const tag = planet.armoury ? svg("text", { y: 68, class: "armoury-tag" }, g) : null;
    if (planet.workshop) {
      const badge = svg("g", { transform: "translate(0 76)" }, g);
      svg("rect", { x: -56, y: -12, width: 112, height: 24, rx: 12, class: "shop-badge" }, badge);
      svg("text", { class: "shop-badge-text" }, badge).textContent = "UPGRADE SHOP";
    }
    planetEls[planet.name] = { tag };
  }
  shipObjs = {};
  setup.ships.forEach((s, i) => makeShip(s, i));
}

function drawLegend() {
  const legend = $("legend");
  legend.replaceChildren();
  html("b", { textContent: "Edges" }, legend);
  setup.difficulties.forEach((name, i) => {
    const item = html("span", {}, legend);
    html("i", {}, item).style.background = DIFFICULTY_COLOURS[i];
    item.append(name);
  });
  const key = html("span", { className: "key" }, legend);
  key.append("Planet shows:  ■ parcel waiting   □ parcel wanted");
}

const SHAPES = {
  dart: (g, c, a) => {
    svg("polygon", { points: "0,-20 13,15 0,8 -13,15", fill: c, stroke: a, "stroke-width": 2 }, g);
  },
  saucer: (g, c, a) => {
    svg("ellipse", { rx: 20, ry: 8, cy: 3, fill: c, stroke: a, "stroke-width": 2 }, g);
    svg("path", { d: "M-9,0 A9,9 0 0 1 9,0 Z", transform: "translate(0 -1)", fill: a, opacity: 0.9 }, g);
  },
  rocket: (g, c, a) => {
    svg("polygon", { points: "-8,6 -17,18 -8,14", fill: a }, g);
    svg("polygon", { points: "8,6 17,18 8,14", fill: a }, g);
    svg("polygon", { points: "0,-22 9,-6 9,14 -9,14 -9,-6", fill: c, stroke: a, "stroke-width": 2 }, g);
    svg("circle", { cy: -4, r: 3.5, fill: a }, g);
  },
  wing: (g, c, a) => {
    svg("polygon", { points: "0,-16 20,14 0,6 -20,14", fill: c, stroke: a, "stroke-width": 2 }, g);
  },
};

/* A team's composed ship: a few coloured shapes in a 40x40 box, nose pointing up. */
function drawDesign(g, parts) {
  for (const p of parts) {
    const style = { fill: p.fill };
    if (p.stroke) { style.stroke = p.stroke; style["stroke-width"] = 2; }
    if (p.shape === "circle" || p.shape === "ellipse") {
      svg("ellipse", { cx: p.x, cy: p.y, rx: p.w / 2, ry: p.h / 2, ...style }, g);
    } else if (p.shape === "rect") {
      svg("rect", { x: p.x - p.w / 2, y: p.y - p.h / 2, width: p.w, height: p.h, ...style }, g);
    } else if (p.shape === "triangle") {
      const top = p.y - p.h / 2, bottom = p.y + p.h / 2;
      svg("polygon", { points: `${p.x},${top} ${p.x + p.w / 2},${bottom} ${p.x - p.w / 2},${bottom}`, ...style }, g);
    } else {
      svg("polygon", { points: p.points.map((pt) => pt.join(",")).join(" "), ...style }, g);
    }
  }
}

function makeShip(info, index) {
  const root = svg("g", { opacity: 0 }, layers.ships);
  if (info.team_colour) {          /* a ring in the team's colour, so teammates are easy to spot */
    svg("circle", { r: 25, fill: info.team_colour, "fill-opacity": 0.18, stroke: info.team_colour, "stroke-width": 3 }, root);
  }
  const lamp = svg("circle", { r: 90, fill: "url(#lamp-glow)", class: "lamp" }, root);     /* the ship's light, when it is on */
  lamp.style.display = "none";
  const rot = svg("g", {}, root);
  if (info.image) {
    svg("image", { href: info.image, x: -22, y: -22, width: 44, height: 44 }, rot);
  } else if (info.design) {
    drawDesign(rot, info.design);
  } else {
    (SHAPES[info.shape] || SHAPES.dart)(rot, info.colour, info.accent);
  }
  svg("text", { y: -30, class: "ship-name" }, root).textContent = info.name;
  const cargo = svg("g", { transform: "translate(0 32)" }, root);
  const angle = index * 2.4;
  shipObjs[info.name] = {
    root, rot, cargo, lamp, info, x: 0, y: 0, angle: 0, placed: false, alive: false,
    offset: { x: Math.cos(angle) * 12, y: Math.sin(angle) * 12 },
    cargoKey: "",
  };
}

/* ---------------------------------------------------------------- updates */
function applyState(data) {
  snap = data.snapshot;
  mode = data.mode;
  tickMs = data.tick_ms;
  $("tick").textContent = snap.tick;
  $("max-ticks").textContent = snap.max_ticks;
  const status = $("status");
  breakLeft = data.break_left || 0;
  status.textContent = {
    lobby: "Ready", running: "Live", paused: "Paused", intermission: "Next round", finished: "Final",
  }[mode] || mode;
  status.className = "pill " + mode;
  const series = isSeries(snap.match);
  $("match").hidden = !series;
  if (series) {
    const { round, rounds, first_to } = snap.match;
    $("match").textContent = rounds ? `Round ${round} of ${rounds}` : `Round ${round} · first to ${first_to} wins`;
  }
  if (controls) updateControls();

  drawDanger();
  drawBombs();
  drawParcels();
  if (snap.tick !== lastTick) {
    if (lastTick >= 0) {
      drawExplosions();
      drawPurchases();
    }
    lastTick = snap.tick;
  }
  updateShips();
  drawScoreboard();
  drawRequests();
  drawEvents();
  drawOverlay();
}

function dangerZone(bomb) {
  const dist = new Map([[bomb.node, 0]]);
  const queue = [bomb.node];
  for (let i = 0; i < queue.length; i++) {
    const n = queue[i];
    if (dist.get(n) >= bomb.range) continue;
    for (const link of adjacency[n]) {
      if (!dist.has(link.to)) { dist.set(link.to, dist.get(n) + 1); queue.push(link.to); }
    }
  }
  const edges = setup.edges.filter((e) =>
    Math.min(dist.has(e.a) ? dist.get(e.a) : 99, dist.has(e.b) ? dist.get(e.b) : 99) < bomb.range);
  return { nodes: [...dist.keys()], edges };
}

function drawDanger() {
  layers.danger.replaceChildren();
  for (const bomb of snap.bombs) {
    const zone = dangerZone(bomb);
    const opacity = Math.min(0.5, 0.12 + (0.38 * (setup.config.bomb_timer - bomb.timer)) / setup.config.bomb_timer);
    for (const e of zone.edges) {
      const a = nodePos[e.a], b = nodePos[e.b];
      svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "danger-edge", opacity }, layers.danger);
    }
    for (const n of zone.nodes) {
      svg("circle", { cx: nodePos[n].x, cy: nodePos[n].y, r: 14, class: "danger-node", opacity }, layers.danger);
    }
  }
}

function drawBombs() {
  layers.bombs.replaceChildren();
  for (const bomb of snap.bombs) {
    const p = nodePos[bomb.node];
    const g = svg("g", { transform: `translate(${p.x} ${p.y})` }, layers.bombs);
    const pulse = svg("g", { class: bomb.timer <= 2 ? "bomb-pulse" : "" }, g);
    svg("circle", { r: 15, class: "bomb-body" }, pulse);
    svg("text", { class: "bomb-timer" }, pulse).textContent = bomb.timer;
  }
}

function drawParcels() {
  layers.parcels.replaceChildren();
  for (const planet of snap.planets) {
    const p = nodePos[planet.node];
    const total = planet.parcels.reduce((sum, parcel) => sum + PARCEL_SIZE[parcel.weight] + 3, 0);
    let x = p.x - total / 2;
    for (const parcel of planet.parcels) {
      const size = PARCEL_SIZE[parcel.weight];
      svg("rect", {
        x, y: p.y - 44 - size, width: size, height: size, rx: 3,
        fill: setup.colours[parcel.colour] || "#888", stroke: "#fff", "stroke-opacity": 0.8,
        "stroke-width": parcel.weight,
      }, layers.parcels);
      x += size + 3;
    }
    /* Demand: an empty square in the wanted colour for each open request at this planet. */
    const wanted = snap.requests.filter((r) => r.planet === planet.name);
    let wx = p.x - (wanted.length * 20) / 2 + 3;
    for (const request of wanted) {
      svg("rect", {
        x: wx, y: p.y - 96, width: 14, height: 14, rx: 3, fill: "none",
        stroke: setup.colours[request.colour] || "#888", "stroke-width": 3,
      }, layers.parcels);
      wx += 20;
    }
    const tag = planetEls[planet.name] && planetEls[planet.name].tag;
    if (tag) tag.textContent = `ARMOURY · ${planet.stock} bomb${planet.stock === 1 ? "" : "s"}`;
  }
}

function drawExplosions() {
  for (const boom of snap.explosions) {
    const fx = [];
    for (const i of boom.edges) {
      const e = setup.edges[i], a = nodePos[e.a], b = nodePos[e.b];
      fx.push(svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "boom-edge" }, layers.fx));
    }
    for (const n of boom.nodes) {
      fx.push(svg("circle", { cx: nodePos[n].x, cy: nodePos[n].y, r: 18, class: "boom-node" }, layers.fx));
    }
    const c = nodePos[boom.node];
    fx.push(svg("circle", { cx: c.x, cy: c.y, r: 30, class: "boom-core" }, layers.fx));
    setTimeout(() => fx.forEach((f) => f.remove()), 1100);
  }
}

/* Show who just bought what, and where, so shoppers are easy to spot. */
function drawPurchases() {
  for (const buy of snap.purchases || []) {
    const p = nodePos[buy.node];
    const colour = ((shipObjs[buy.ship] || {}).info || {}).colour || "#38bdf8";
    const text = `${buy.ship} bought ${setup.upgrade_titles[buy.upgrade] || buy.upgrade} ${buy.level}`;
    const width = text.length * 9.5 + 28;
    const ring = svg("circle", { cx: p.x, cy: p.y, r: 44, class: "buy-ring" }, layers.fx);
    const outer = svg("g", { transform: `translate(${p.x} ${p.y - 78})` }, layers.fx);
    const pop = svg("g", { class: "buy-pop" }, outer);
    svg("rect", { x: -width / 2, y: -17, width, height: 34, rx: 17, fill: colour, class: "buy-box" }, pop);
    svg("text", { class: "buy-text" }, pop).textContent = text;
    setTimeout(() => { ring.remove(); outer.remove(); }, 2800);
  }
}

function shipTarget(ship) {
  return ship.node !== null && ship.node !== undefined ? nodePos[ship.node] : null;
}

function updateShips() {
  for (const ship of snap.ships) {
    const obj = shipObjs[ship.name];
    if (!obj) continue;
    const target = shipTarget(ship);
    obj.alive = ship.alive && target !== null;
    obj.lamp.style.display = obj.alive && ship.light ? "" : "none";
    if (obj.alive) {
      obj.target = { x: target.x + obj.offset.x, y: target.y + obj.offset.y };
      if (!obj.placed) { obj.x = obj.target.x; obj.y = obj.target.y; obj.placed = true; }
    } else {
      obj.placed = false;
    }
    const key = ship.cargo.map((c) => c.colour + c.weight).join(",");
    if (key !== obj.cargoKey) {
      obj.cargoKey = key;
      obj.cargo.replaceChildren();
      const total = ship.cargo.reduce((sum, c) => sum + PARCEL_SIZE[c.weight] * 0.8 + 2, 0);
      let x = -total / 2;
      for (const c of ship.cargo) {
        const size = PARCEL_SIZE[c.weight] * 0.8;
        svg("rect", {
          x, y: 0, width: size, height: size, rx: 2,
          fill: setup.colours[c.colour] || "#888", stroke: "#fff", "stroke-width": 1.5,
        }, obj.cargo);
        x += size + 2;
      }
    }
  }
}

let lastFrame = performance.now();
function frame(now) {
  const dt = Math.min(0.1, (now - lastFrame) / 1000);
  lastFrame = now;
  const tau = Math.max(0.08, (tickMs / 1000) * 0.3);
  const k = 1 - Math.exp(-dt / tau);
  for (const obj of Object.values(shipObjs)) {
    const opacity = parseFloat(obj.root.getAttribute("opacity"));
    const wanted = obj.alive ? 1 : 0;
    obj.root.setAttribute("opacity", opacity + (wanted - opacity) * Math.min(1, dt * 10));
    if (!obj.alive || !obj.target) continue;
    const dx = obj.target.x - obj.x, dy = obj.target.y - obj.y;
    if (Math.hypot(dx, dy) > 6) {
      const want = (Math.atan2(dy, dx) * 180) / Math.PI + 90;
      let diff = ((want - obj.angle + 540) % 360) - 180;
      obj.angle += diff * Math.min(1, dt * 12);
    }
    obj.x += dx * k;
    obj.y += dy * k;
    obj.root.setAttribute("transform", `translate(${obj.x} ${obj.y})`);
    obj.rot.setAttribute("transform", `rotate(${obj.angle})`);
  }
  requestAnimationFrame(frame);
}

/* ------------------------------------------------------------------ panel */
function drawScoreboard() {
  const table = $("scoreboard");
  table.replaceChildren();
  const head = html("tr", {}, table);
  for (const label of ["Ship", "Score", "Bombs", "Cargo"]) html("th", { textContent: label }, head);
  const ranked = [...snap.ships].sort((a, b) => b.score - a.score || a.name.localeCompare(b.name));
  for (const ship of ranked) {
    const info = (shipObjs[ship.name] || {}).info || {};
    const row = html("tr", { className: ship.alive ? "" : "dead" }, table);
    const cell = html("td", {}, row);
    const swatch = html("span", { className: "swatch" }, cell);
    swatch.style.background = info.colour || "#888";
    html("span", { className: "name", textContent: ship.name }, cell);
    if (info.team && info.team !== ship.name) {
      html("span", { className: "team", textContent: " · " + info.team }, cell);
    }
    if (ship.alive && ship.light) html("span", { textContent: " 💡", title: "light on" }, cell);
    const won = isSeries(snap.match) ? snap.match.wins[ship.name] || 0 : 0;
    if (won) html("span", { className: "wins", textContent: " " + "★".repeat(won), title: `${won} round wins` }, cell);
    if (ship.error) {
      html("span", { className: "err", textContent: " ⚠", title: ship.error }, cell);
    }
    html("span", {
      className: "sub",
      textContent: ship.alive ? `${ship.deliveries} delivered · ${ship.deaths} lost` : `destroyed - back in ${ship.respawn_in}`,
    }, cell);
    const owned = Object.entries(ship.upgrades).filter(([, level]) => level > 0);
    const parts = html("span", { className: "sub upgrades" }, cell);
    if (!owned.length) parts.textContent = "no upgrades";
    for (const [name, level] of owned) {
      const part = html("span", { className: "up", title: `${setup.upgrade_titles[name]} ${level}` }, parts);
      part.appendChild(upgradeIcon(name, 17));
      html("b", { textContent: level }, part);
    }
    html("td", { className: "score", textContent: ship.score }, row);
    html("td", { textContent: "💣".repeat(Math.min(ship.bombs, 5)) || "–" }, row);
    const dots = html("td", { className: "dots" }, row);
    for (let i = 0; i < ship.capacity; i++) {
      const dot = html("span", {}, dots);
      const parcel = ship.cargo[i];
      if (parcel) {
        dot.style.background = setup.colours[parcel.colour] || "#888";
        dot.style.width = dot.style.height = PARCEL_SIZE[parcel.weight] * 0.8 + "px";
      } else {
        dot.className = "empty";
      }
    }
  }
}

function drawRequests() {
  const list = $("requests");
  list.replaceChildren();
  const requests = [...snap.requests].sort((a, b) => a.expires_in - b.expires_in);
  if (!requests.length) html("li", { textContent: "No open requests" }, list);
  for (const r of requests) {
    const li = html("li", { className: r.expires_in <= 15 ? "urgent" : "" }, list);
    html("span", { className: "parcel" }, li).style.background = setup.colours[r.colour] || "#888";
    const what = html("span", { className: "what" }, li);
    what.append("Deliver ");
    html("b", { textContent: r.colour }, what).style.color = setup.colours[r.colour] || "#fff";
    what.append(" parcel to ");
    html("b", { textContent: r.planet }, what);
    html("span", { className: "reward", textContent: "+" + r.reward }, li);
    html("span", { className: "ttl", textContent: r.expires_in + "t" }, li);
  }
}

function drawEvents() {
  const list = $("events");
  list.replaceChildren();
  for (const entry of [...snap.log].reverse()) {
    const li = html("li", { className: entry.kind }, list);
    html("span", { className: "t", textContent: entry.tick }, li);
    li.append(entry.text);
  }
}

function withTeam(name) {
  const ship = setup.ships.find((s) => s.name === name);
  return ship && ship.team && ship.team !== name ? `${name} (${ship.team})` : name;
}

function drawOverlay() {
  const overlay = $("overlay");
  overlay.replaceChildren();
  overlay.hidden = !["lobby", "finished", "intermission"].includes(mode);
  if (overlay.hidden) return;
  const match = snap.match;
  const series = isSeries(match);
  const byWins = (a, b) => (match.team_wins[b] - match.team_wins[a]) || (match.team_points[b] - match.team_points[a]);
  if (mode === "intermission") {
    const last = match.history[match.history.length - 1];
    html("h3", { textContent: `ROUND ${last.round} COMPLETE` }, overlay);
    html("p", { textContent: `🏆 ${last.winners.map(withTeam).join(" & ")} win${last.winners.length > 1 ? "" : "s"} the round` }, overlay);
    const ol = html("ol", {}, overlay);
    Object.keys(match.team_wins).sort(byWins).forEach((team) =>
      html("li", { textContent: `${team} — ${"★".repeat(match.team_wins[team]) || "no wins yet"}` }, ol));
    const next = match.rounds ? `Round ${match.round + 1} of ${match.rounds}` : `First to ${match.first_to} wins. Next round`;
    html("p", { textContent: `${next} in ${Math.ceil(breakLeft)}s` }, overlay);
  } else if (mode === "finished" && series) {
    html("h3", { textContent: "MATCH OVER" }, overlay);
    html("p", { textContent: `🏆 ${match.champion} wins the match` }, overlay);
    const ol = html("ol", {}, overlay);
    Object.keys(match.team_wins).sort(byWins).forEach((team) =>
      html("li", { textContent: `${team} — ${match.team_wins[team]} round wins, ${match.team_points[team]} points` }, ol));
  } else if (mode === "lobby") {
    html("h3", { textContent: "READY TO LAUNCH" }, overlay);
    if (series) {
      html("p", { textContent: match.rounds ? `${match.rounds} rounds, then the most round wins takes the match`
                                            : `First to ${match.first_to} round wins takes the match` }, overlay);
    }
    html("p", { textContent: `${setup.ships.length} ships on the grid` }, overlay);
    html("p", { textContent: setup.ships.map((s) => s.name).join("  ·  ") }, overlay);
    for (const problem of setup.problems || []) html("p", { className: "problem", textContent: "⚠ " + problem }, overlay);
    if (!controls) html("p", { textContent: "Waiting for the host to start the game…" }, overlay);
  } else {
    html("h3", { textContent: "GAME OVER" }, overlay);
    const ranked = [...snap.ships].sort((a, b) => b.score - a.score);
    if (ranked.length) html("p", { textContent: `🏆 ${withTeam(ranked[0].name)} wins with ${ranked[0].score} points` }, overlay);
    const ol = html("ol", {}, overlay);
    ranked.forEach((s) => html("li", { textContent: `${withTeam(s.name)} — ${s.score}` }, ol));
  }
}

/* --------------------------------------------------------------- controls */
function send(body) {
  return fetch("/api/control", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
}

function updateControls() {
  $("btn-start").disabled = mode !== "lobby";
  const pause = $("btn-pause");
  pause.textContent = mode === "paused" ? "Resume" : "Pause";
  pause.disabled = mode !== "running" && mode !== "paused";
  const speed = $("speed");
  if (!Array.from(speed.options).some((o) => o.value === String(tickMs))) {
    html("option", { value: String(tickMs), textContent: `${tickMs} ms a tick` }, speed);
  }
  if (document.activeElement !== speed) speed.value = String(tickMs);
}

$("btn-start").onclick = () => send({ cmd: "start" });
$("btn-pause").onclick = () => send({ cmd: mode === "paused" ? "resume" : "pause" });
$("btn-restart").onclick = () => send({ cmd: "restart" });
$("speed").onchange = (e) => send({ cmd: "speed", tick_ms: Number(e.target.value) });

/* ------------------------------------------------------------------- poll */
async function poll() {
  try {
    const data = await (await fetch("/api/state")).json();
    if (data.game_id !== gameId) await loadSetup();
    applyState(data);
  } catch (err) {
    console.error(err);
    $("status").textContent = "disconnected";
    $("status").className = "pill";
  }
  setTimeout(poll, 150);
}

requestAnimationFrame(frame);
poll();
