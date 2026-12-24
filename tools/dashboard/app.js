// WiScope dashboard: asks the program for its state once a second and draws it.
// Network names come from strangers' radios, so they are only ever set as text, never as HTML.
"use strict";

const SVG = "http://www.w3.org/2000/svg";
const KINDS = [["management", "Management"], ["control", "Control"], ["data", "Data"]];
const DIRECTIONS = [["sent", "Sent by the device"], ["received", "Received by the device"]];
const FULL_FRAME_BYTES = 1500;
const ROW_HEIGHT = 24;
const LEVELS = [["Up to 10 per second", 0, 0.25], ["Up to 100", 10, 0.5], ["More than 100", 100, 1]];
const FEW_FRAMES = 50; // below this, a percentage says nothing
const FRESH_SECONDS = 30; // older networks leave the map and are dimmed in the table

const $ = (id) => document.getElementById(id);
const color = (name) => `var(--${name})`;
const number = (n) => n.toLocaleString("en-US");
const nameOf = (network) => network.ssid ?? "Hidden network";

// "TP-Link Systems Inc (18:16)": the end of the address tells two of the same maker apart.
function deviceName(device) {
  const end = device.mac.slice(-5);
  if (device.randomized) return `Private address (${end})`;
  return device.maker ? `${device.maker} (${end})` : device.mac;
}

function size(bytes) {
  for (const unit of ["B", "KB", "MB"]) {
    if (bytes < 1000) return `${bytes < 10 && unit !== "B" ? bytes.toFixed(1) : Math.round(bytes)} ${unit}`;
    bytes /= 1000;
  }
  return `${bytes.toFixed(1)} GB`;
}

let state = null;
let selected = null; // BSSID
let seconds = 60;
let chosenAttempt = null; // null: always show the newest handshake
let tuningUntil = 0; // after a choice, ignore older answers about the channel

function el(tag, attributes = {}, text) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

function svg(parent, tag, attributes = {}, text) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  parent.append(node);
  return node;
}

// ---- Tooltip ----

// lines: [value, label, colour or null]
function showTooltip(chart, x, y, title, lines) {
  const tip = $("tooltip");
  tip.replaceChildren(el("p", { class: "title", dir: "auto" }, title));
  for (const [value, label, key] of lines) {
    const row = el("p");
    if (key) row.append(el("span", { class: "key line", style: `background:${key}` }));
    row.append(el("b", {}, value), ` ${label}`);
    tip.append(row);
  }
  tip.hidden = false;
  const box = chart.getBoundingClientRect();
  const left = box.left + x + 14;
  const fits = left + tip.offsetWidth < innerWidth - 8;
  tip.style.left = `${Math.max(8, fits ? left : box.left + x - tip.offsetWidth - 14)}px`;
  tip.style.top = `${Math.min(Math.max(8, box.top + y - 20), innerHeight - tip.offsetHeight - 8)}px`;
}

// ---- Charts ----

// Every chart is redrawn from scratch each second, so what the reader points at is kept
// here as an index and survives the redraw.
class Chart {
  constructor(id, margin) {
    this.box = $(id);
    this.margin = margin;
    this.active = null;
    this.box.addEventListener("pointermove", (event) => {
      const area = this.box.getBoundingClientRect();
      this.point(this.at(event.clientX - area.left, event.clientY - area.top));
    });
    this.box.addEventListener("pointerleave", () => this.point(null));
    this.box.addEventListener("blur", () => this.point(null));
    this.box.addEventListener("keydown", (event) => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
      if (event.key === "Escape") this.point(null);
      if (!step || !this.count()) return;
      event.preventDefault();
      const last = this.count() - 1;
      const next = this.active === null ? (step > 0 ? 0 : last) : this.active + step;
      this.point(Math.min(last, Math.max(0, next)));
    });
    new ResizeObserver(() => this.draw()).observe(this.box);
  }

  point(index) {
    if (index === this.active) return;
    this.active = index;
    if (index === null) $("tooltip").hidden = true;
    this.draw();
  }

  draw() {
    if (!state) return;
    this.width = this.box.clientWidth;
    this.height = this.box.clientHeight;
    this.right = this.width - this.margin.right;
    this.bottom = this.height - this.margin.bottom;
    const root = document.createElementNS(SVG, "svg");
    root.setAttribute("height", this.height);
    root.setAttribute("viewBox", `0 0 ${this.width} ${this.height}`);
    this.render(root);
    this.box.replaceChildren(root);
  }

  // Horizontal lines with round numbers. Returns the scale.
  valueAxis(root, highest, unit = "") {
    const rough = Math.max(highest, 4) / 4;
    const power = 10 ** Math.floor(Math.log10(rough));
    const step = [1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough);
    const top = step * Math.max(1, Math.ceil(highest / step));
    const y = (value) => this.bottom - (value / top) * (this.bottom - this.margin.top);
    for (let value = 0; value <= top; value += step) this.gridLine(root, y(value), number(value) + unit, value === 0);
    return y;
  }

  gridLine(root, y, label, isBase) {
    svg(root, "line", { x1: this.margin.left, x2: this.right, y1: y, y2: y, stroke: color(isBase ? "axis" : "grid") });
    svg(root, "text", { x: this.margin.left - 8, y: y + 4, "text-anchor": "end" }, label);
  }
}

class MapChart extends Chart {
  constructor() {
    super("map", { left: 62, right: 12, top: 22, bottom: 38 });
    this.items = [];
    this.box.addEventListener("click", () => {
      select(this.active === null ? null : this.items[this.active].bssid);
    });
    this.box.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && this.active !== null) select(this.items[this.active].bssid);
    });
  }

  count() { return this.items.length; }
  x(channel) { return this.margin.left + ((channel + 1.5) / 17) * (this.right - this.margin.left); }
  y(dbm) {
    const share = (Math.max(-100, dbm) + 100) / (this.top + 100);
    return this.bottom - share * (this.bottom - this.margin.top);
  }

  // 20 MHz is four channel numbers wide. 40 MHz adds four more on one side.
  span(network) {
    return [network.channel - 2 + Math.min(0, network.secondary * 4),
            network.channel + 2 + Math.max(0, network.secondary * 4)];
  }

  at(x, y) {
    let best = null, distance = Infinity;
    this.items.forEach((network, index) => {
      const [from, to] = this.span(network);
      if (x < this.x(from) || x > this.x(to)) return;
      const away = Math.abs(y - this.y(network.rssi)) + Math.abs(x - this.x((from + to) / 2)) / 20;
      if (away < distance) { best = index; distance = away; }
    });
    return y > this.bottom ? null : best;
  }

  draw() {
    // Keep pointing at the same network when the list changes.
    const kept = this.items[this.active]?.bssid;
    this.items = !state ? [] : state.networks.filter((n) => n.age <= FRESH_SECONDS)
      .sort((a, b) => a.channel - b.channel || a.bssid.localeCompare(b.bssid));
    if (kept) {
      const index = this.items.findIndex((n) => n.bssid === kept);
      this.active = index < 0 ? null : index;
      if (index < 0) $("tooltip").hidden = true;
    }
    super.draw();
  }

  render(root) {
    // Leave room for the name above the strongest network.
    const strongest = Math.max(-80, ...this.items.map((n) => n.rssi));
    this.top = Math.min(0, Math.ceil((strongest + 5) / 10) * 10);
    for (let dbm = -100; dbm <= this.top; dbm += this.top > -50 ? 20 : 10) {
      this.gridLine(root, this.y(dbm), `${dbm} dBm`, dbm === -100);
    }
    for (let c = 1; c <= 13; c++) {
      svg(root, "text", { x: this.x(c), y: this.bottom + 18, "text-anchor": "middle" }, c);
    }
    svg(root, "text", { x: (this.margin.left + this.right) / 2, y: this.height - 3, "text-anchor": "middle" }, "Channel");

    const active = this.items[this.active];
    const chosen = active ?? this.items.find((n) => n.bssid === selected);
    const order = [...this.items].sort((a, b) => (a === chosen) - (b === chosen));
    for (const network of order) {
      const [from, to] = this.span(network).map((c) => this.x(c));
      const top = this.y(network.rssi), slope = this.x(1) - this.x(0);
      const path = `M${from} ${this.bottom}C${from + slope * 0.6} ${this.bottom} ${from + slope * 0.3} ${top} ${from + slope} ${top}` +
        `L${to - slope} ${top}C${to - slope * 0.3} ${top} ${to - slope * 0.6} ${this.bottom} ${to} ${this.bottom}`;
      const quiet = chosen && network !== chosen;
      const paint = color(quiet ? "axis" : "accent");
      svg(root, "path", { d: path, fill: paint, "fill-opacity": quiet ? 0.04 : 0.1, stroke: paint, "stroke-width": 2, "stroke-linejoin": "round" });
    }

    // Names: the chosen network, then those that have a name, strongest first. A name that
    // would collide is left out; the table and the tooltip have it.
    const taken = [];
    const byRank = [...this.items].sort((a, b) => (b === chosen) - (a === chosen) ||
      (b.ssid !== null) - (a.ssid !== null) || b.rssi - a.rssi);
    for (const network of byRank) {
      const [from, to] = this.span(network);
      const full = nameOf(network);
      const label = full.length > 24 ? `${full.slice(0, 23)}…` : full;
      const text = svg(root, "text", { class: "name", y: this.y(network.rssi) - 6, "text-anchor": "middle" }, label);
      root.style.cssText = "position:absolute;visibility:hidden";
      this.box.append(root); // text can only be measured inside the page
      const half = text.getComputedTextLength() / 2;
      const x = Math.min(this.right - half, Math.max(this.margin.left + half, this.x((from + to) / 2)));
      const y = this.y(network.rssi) - 6;
      if (taken.some((t) => Math.abs(t.x - x) < t.half + half + 8 && Math.abs(t.y - y) < 15)) {
        text.remove();
        continue;
      }
      text.setAttribute("x", x);
      taken.push({ x, y, half });
    }
    root.style.cssText = "";

    if (active) {
      const [from, to] = this.span(active);
      showTooltip(this.box, this.x((from + to) / 2), this.y(active.rssi), nameOf(active), [
        [`${active.rssi} dBm`, "signal"],
        [`${active.channel}`, `channel, ${active.secondary ? 40 : 20} MHz wide`],
        [active.security, "security"],
        [number(active.clients), active.clients === 1 ? "device" : "devices"],
      ]);
    }
  }
}

class TimelineChart extends Chart {
  constructor() { super("timeline", { left: 46, right: 14, top: 10, bottom: 26 }); }

  count() { return state ? state.timeline.points.length : 0; }
  x(index) { return this.margin.left + (index / (this.count() - 1)) * (this.right - this.margin.left); }
  at(x) {
    if (!this.count()) return null;
    const share = (x - this.margin.left) / (this.right - this.margin.left);
    return Math.min(this.count() - 1, Math.max(0, Math.round(share * (this.count() - 1))));
  }

  render(root) {
    const points = state.timeline.points;
    const y = this.valueAxis(root, Math.max(0, ...points.flatMap((p) => p ?? [])));
    const last = points.length - 1;
    for (const [index, anchor] of [[0, "start"], [last / 2, "middle"], [last, "end"]]) {
      svg(root, "text", { x: this.x(index), y: this.bottom + 18, "text-anchor": anchor },
        index === last ? "now" : ago((1 - index / last) * points.length * state.timeline.step));
    }
    const point = points[this.active];
    if (this.active !== null) {
      svg(root, "line", { x1: this.x(this.active), x2: this.x(this.active), y1: this.margin.top, y2: this.bottom, stroke: color("axis") });
    }
    KINDS.forEach(([kind], series) => {
      let path = "";
      points.forEach((p, i) => { if (p) path += `${path ? "L" : "M"}${this.x(i)} ${y(p[series])}`; });
      if (path) svg(root, "path", { d: path, fill: "none", stroke: color(kind), "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" });
      if (point) svg(root, "circle", { cx: this.x(this.active), cy: y(point[series]), r: 4, fill: color(kind), stroke: color("surface"), "stroke-width": 2 });
    });
    if (this.active !== null) {
      const when = this.active === last ? "Now" : ago((last - this.active) * state.timeline.step);
      showTooltip(this.box, this.x(this.active), this.margin.top + 24, when, point
        ? KINDS.map(([kind, label], i) => [number(point[i]), `${label.toLowerCase()} frames/s`, color(kind)])
        : [["No capture", "at this time"]]);
    }
  }
}

// One column per channel, made of parts: [value, colour].
class ColumnChart extends Chart {
  constructor(id, unit = "") {
    super(id, { left: 46, right: 8, top: 10, bottom: 26 });
    this.unit = unit;
  }

  count() { return state ? state.channels.length : 0; }
  slot() { return (this.right - this.margin.left) / 13; }
  at(x) {
    const index = Math.floor((x - this.margin.left) / this.slot());
    return index >= 0 && index < this.count() ? index : null;
  }

  render(root) {
    const total = (c) => this.parts(c).reduce((sum, [value]) => sum + value, 0);
    const y = this.valueAxis(root, Math.max(0, ...state.channels.map(total)), this.unit);
    const width = Math.min(24, this.slot() * 0.62);
    state.channels.forEach((c, index) => {
      const middle = this.margin.left + (index + 0.5) * this.slot();
      if (index === this.active) {
        svg(root, "rect", { x: middle - this.slot() / 2, y: this.margin.top, width: this.slot(), height: this.bottom - this.margin.top, fill: color("wash") });
      }
      svg(root, "text", { x: middle, y: this.bottom + 18, "text-anchor": "middle" }, c.channel);
      const parts = this.parts(c).filter(([value]) => value > 0);
      let base = 0;
      parts.forEach(([value, paint], i) => {
        const isTop = i === parts.length - 1;
        const low = y(base) - (i ? 2 : 0); // a gap of 2 px between the parts
        base += value;
        const high = y(base), height = low - high;
        if (height < 0.5) return;
        const r = isTop ? Math.min(4, height, width / 2) : 0;
        const left = middle - width / 2, right = middle + width / 2;
        svg(root, "path", { fill: paint, d: `M${left} ${low}V${high + r}Q${left} ${high} ${left + r} ${high}H${right - r}Q${right} ${high} ${right} ${high + r}V${low}Z` });
      });
    });
    const c = state.channels[this.active];
    if (c) {
      const lines = c.management === null ? [["Not heard", "in this time"]] : this.lines(c);
      showTooltip(this.box, this.margin.left + (this.active + 0.5) * this.slot(), this.margin.top + 24, `Channel ${c.channel}`, lines);
    }
  }
}

class ActivityChart extends ColumnChart {
  constructor() { super("channels"); }
  parts(c) { return KINDS.map(([kind]) => [c[kind] ?? 0, color(kind)]); }
  lines(c) { return KINDS.map(([kind, label]) => [number(c[kind]), `${label.toLowerCase()} frames/s`, color(kind)]); }
}

class BusyChart extends ColumnChart {
  constructor() { super("busy", "%"); }
  parts(c) { return [[c.busy ?? 0, color("accent")]]; }
  lines(c) {
    return c.busy === null ? [["Unknown", "for this older capture"]]
      : [[`${c.busy}%`, "of the time busy, or more"], [`${c.listened} s`, "listened"]];
  }
}

// One row per device, one cell per moment. The three steps are ten times apart, because a
// phone in a pocket and a download differ by that much.
class DeviceChart extends Chart {
  constructor() {
    super("activity", { left: 230, right: 14, top: 4, bottom: 24 });
    this.devices = [];
    this.box.addEventListener("keydown", (event) => {
      const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
      if (!step || !this.count()) return;
      event.preventDefault();
      const next = (this.active ?? -this.points()) + step * this.points();
      if (next >= 0 && next < this.count()) this.point(next);
    });
  }

  points() { return state.timeline.points.length; }
  count() { return state ? this.devices.length * this.points() : 0; }
  at(x, y) {
    const column = Math.floor((x - this.margin.left) / this.cell);
    const row = Math.floor((y - this.margin.top) / ROW_HEIGHT);
    const inside = column >= 0 && column < this.points() && row >= 0 && row < this.devices.length;
    return inside ? row * this.points() + column : null;
  }

  draw() {
    if (!state) return;
    this.devices = busiest().filter((c) => c.activity);
    if (this.active !== null && this.active >= this.count()) this.point(null);
    $("activity-empty").hidden = this.devices.length > 0;
    this.box.hidden = this.devices.length === 0;
    this.margin.left = this.box.clientWidth < 600 ? 110 : 230;
    this.box.style.height = `${this.margin.top + this.devices.length * ROW_HEIGHT + this.margin.bottom}px`;
    super.draw();
  }

  render(root) {
    const last = this.points() - 1, step = state.timeline.step;
    this.cell = (this.right - this.margin.left) / this.points();
    this.devices.forEach((device, row) => {
      const y = this.margin.top + row * ROW_HEIGHT;
      const letters = Math.floor((this.margin.left - 12) / 7);
      const name = deviceName(device); // the end of the address stays, it tells them apart
      svg(root, "text", { x: 0, y: y + 16, class: "device" }, name.length > letters ? `${name.slice(0, letters - 9)}…${name.slice(-8)}` : name);
      device.activity.forEach((rate, column) => {
        const level = rate === null ? null : LEVELS.findLast(([, above]) => rate > above);
        const index = row * this.points() + column;
        svg(root, "rect", { x: this.margin.left + column * this.cell, y: y + 3, width: Math.max(1, this.cell - 1), height: ROW_HEIGHT - 6, rx: 1,
          fill: color(level ? "accent" : "grid"), "fill-opacity": level ? level[2] : rate === null ? 0.35 : 1,
          ...(index === this.active ? { stroke: color("ink"), "stroke-width": 1.5 } : {}) });
      });
    });
    for (const [column, anchor] of [[0, "start"], [last, "end"]]) {
      svg(root, "text", { x: column ? this.right : this.margin.left, y: this.height - 6, "text-anchor": anchor },
        column ? "now" : ago(last * step));
    }
    if (this.active === null) return;
    const device = this.devices[Math.floor(this.active / this.points())];
    const column = this.active % this.points(), rate = device.activity[column];
    const when = column === last ? "now" : ago((last - column) * step);
    showTooltip(this.box, this.margin.left + column * this.cell, this.margin.top + (this.devices.indexOf(device) + 1) * ROW_HEIGHT, deviceName(device),
      [rate === null ? ["No capture", when] : [number(rate), `data frames/s, ${when}`]]);
  }
}

// ---- Usage ----

const busiest = () => state.clients
  .filter((c) => (!selected || c.bssid === selected) && c.sent + c.received > 0)
  .sort((a, b) => b.sent + b.received - a.sent - a.received || a.mac.localeCompare(b.mac))
  .slice(0, 8);

const repeated = (c) => c.seen < FEW_FRAMES ? "–" : `${((c.repeated / c.seen) * 100).toFixed(1)}%`;

function drawUsage() {
  const devices = busiest();
  const most = Math.max(1, ...devices.map((c) => c.sent + c.received));
  const rows = new Map([...$("usage").children].map((row) => [row.dataset.key, row]));
  devices.forEach((c, index) => {
    let row = rows.get(c.mac);
    rows.delete(c.mac);
    if (!row) {
      row = el("div", { class: "usage-row", tabindex: "0", "data-key": c.mac });
      const bars = el("span", { class: "bars" });
      bars.append(el("i"), el("i"));
      row.append(el("span", { class: "who" }), bars, el("span", { class: "total" }));
      const show = () => {
        const now = state.clients.find((other) => other.mac === c.mac);
        if (!now) return;
        showTooltip(row, row.offsetWidth * 0.4, 0, deviceName(now), [
          ...DIRECTIONS.map(([key, label]) => [number(now[key]), label.toLowerCase(), color(key)]),
          [size((now.sent + now.received) * FULL_FRAME_BYTES), "rough size"],
          [repeated(now), "sent again, or more"]]);
      };
      const hide = () => { $("tooltip").hidden = true; };
      for (const event of ["pointerenter", "focus"]) row.addEventListener(event, show);
      for (const event of ["pointerleave", "blur"]) row.addEventListener(event, hide);
    }
    const [who, bars, total] = row.children;
    setText(who, deviceName(c));
    const [sent, received] = bars.children;
    sent.style.width = `${(c.sent / most) * 100}%`;
    received.style.width = `${(c.received / most) * 100}%`;
    sent.hidden = !c.sent;
    received.hidden = !c.received;
    sent.classList.toggle("end", !c.received);
    received.classList.add("end");
    setText(total, number(c.sent + c.received));
    if ($("usage").children[index] !== row) $("usage").insertBefore(row, $("usage").children[index] ?? null);
  });
  rows.forEach((row) => row.remove());
  $("usage-empty").hidden = devices.length > 0;
}

// ---- Handshake ----

const STEPS = [
  { toDevice: true, title: "The network sends a random number",
    text: "It is new each time, so an old recording cannot be played again." },
  { toDevice: false, title: "The device answers with its own number, and a proof",
    text: "It mixes the password, both numbers and both addresses into a key. The proof (MIC) is calculated with that key, so only somebody with the password can make it." },
  { toDevice: true, title: "The network proves itself too",
    text: "The device now knows that this is the real network. The message also carries, encrypted, the key for traffic that goes to everybody." },
  { toDevice: false, title: "The device confirms",
    text: "From now on, everything between the two is encrypted." },
];

function buildSteps() {
  STEPS.forEach((step, index) => {
    const row = el("li", { class: step.toDevice ? "to-device" : "to-network" });
    const lane = el("div", { class: "lane", role: "img", "aria-label": step.toDevice ? "From the network to the device" : "From the device to the network" });
    lane.append(el("span", {}, "Device"), el("span", { class: "arrow" }), el("span", {}, "Network"));
    const text = el("div");
    text.append(el("p", {}, `${index + 1}. ${step.title}`), el("p", {}, step.text), el("p", { class: "nonce" }));
    row.append(lane, text, el("div", { class: "result" }));
    $("steps").append(row);
  });
}

function drawHandshake() {
  const attempts = state.handshakes.attempts.filter((a) => !selected || a.bssid === selected);
  const attempt = attempts.find((a) => a.id === chosenAttempt) ?? attempts[0];
  $("attempt-row").hidden = !attempt;
  $("handshake-hint").hidden = Boolean(attempt);

  const list = $("attempt");
  if (document.activeElement !== list || list.options.length !== attempts.length) {
    list.replaceChildren(...attempts.map((a) => {
      const device = state.clients.find((c) => c.mac === a.client);
      const network = state.networks.find((n) => n.bssid === a.bssid);
      const label = `${device ? deviceName(device) : a.client} joining ${network ? nameOf(network) : a.bssid}, ${ago(a.age)}`;
      return el("option", { value: a.id }, label);
    }));
    if (attempt) list.value = attempt.id;
  }
  if (attempt) {
    const heard = attempt.messages.filter(Boolean).length;
    $("attempt-result").className = attempt.complete ? "complete" : "partial";
    setText($("attempt-result"), attempt.complete ? "Complete: all 4 messages heard" : `${heard} of 4 messages heard`);
  }
  [...$("steps").children].forEach((row, index) => {
    const message = attempt?.messages[index];
    row.classList.toggle("heard", Boolean(message));
    const result = row.lastChild;
    result.className = `result${!attempt ? "" : message ? " yes" : " no"}`;
    const times = message?.count > 1 ? `, ${message.count} times` : "";
    setText(result, !attempt ? "" : message ? `Heard at ${number(message.ms)} ms${times}` : "Not heard");
    const nonce = row.querySelector(".nonce");
    nonce.hidden = !message?.nonce;
    if (message?.nonce && nonce.dataset.value !== message.nonce) {
      nonce.dataset.value = message.nonce;
      nonce.replaceChildren("Random number: ", el("code", {}, `${message.nonce}…`));
    }
  });
}

// ---- Tables ----

function ago(s) {
  if (s < 60) return `${Math.round(s)} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min${s % 60 && s < 600 ? ` ${Math.round(s % 60)} s` : ""} ago`;
  return `${Math.floor(s / 3600)} h ago`;
}

// Rows are kept and updated in place, so focus and text selection survive.
function fillTable(table, items, key, make, update) {
  const body = table.tBodies[0];
  const old = new Map([...body.rows].map((row) => [row.dataset.key, row]));
  items.forEach((item, index) => {
    let row = old.get(item[key]);
    old.delete(item[key]);
    if (!row) {
      row = make(item);
      row.dataset.key = item[key];
    }
    update(row, item);
    if (body.rows[index] !== row) body.insertBefore(row, body.rows[index] ?? null);
  });
  old.forEach((row) => row.remove());
}

function setText(node, text) {
  if (node.textContent !== String(text)) node.textContent = text;
}

function makeRow(classes) {
  const row = el("tr");
  for (const name of classes) row.append(el("td", name ? { class: name } : {}));
  return row;
}

function signalCell(cell) {
  const line = el("div", { class: "signal" });
  const meter = el("span", { class: "meter" });
  meter.append(el("i"));
  line.append(meter, el("span"));
  cell.append(line);
}

function updateSignal(cell, rssi) {
  const [meter, text] = cell.firstChild.children;
  meter.hidden = rssi === null;
  meter.firstChild.style.width = `${Math.min(100, Math.max(3, ((rssi + 95) / 65) * 100))}%`;
  setText(text, rssi === null ? "not heard directly" : `${rssi} dBm`);
}

// Groups of 5 dB, so that rows do not swap places with every small change.
const byStrength = (key) => (a, b) =>
  Math.round((b.rssi ?? -200) / 5) - Math.round((a.rssi ?? -200) / 5) || a[key].localeCompare(b[key]);

function drawTables() {
  const networks = [...state.networks].sort(byStrength("bssid"));
  setText($("networks-count"), networks.length || "");
  fillTable($("networks"), networks, "bssid", (n) => {
    const row = makeRow(["", "", "n", "n", "", "n", "", "mac", "n"]);
    row.cells[0].append(el("button", { type: "button", dir: "auto" }));
    signalCell(row.cells[1]);
    row.addEventListener("click", () => select(selected === n.bssid ? null : n.bssid));
    return row;
  }, (row, n) => {
    const name = row.cells[0].firstChild;
    setText(name, nameOf(n));
    name.title = nameOf(n);
    name.setAttribute("aria-pressed", n.bssid === selected);
    name.classList.toggle("unnamed", n.ssid === null);
    updateSignal(row.cells[1], n.rssi);
    setText(row.cells[2], n.channel);
    setText(row.cells[3], n.secondary ? "40 MHz" : "20 MHz");
    setText(row.cells[4], n.security);
    row.cells[4].classList.toggle("weak-security", ["Open", "WEP", "WPA"].includes(n.security));
    setText(row.cells[5], n.clients);
    setText(row.cells[6], n.maker ?? "–");
    setText(row.cells[7], n.bssid);
    setText(row.cells[8], n.age < 5 ? "now" : ago(n.age));
    row.classList.toggle("selected", n.bssid === selected);
    row.classList.toggle("old", n.age > FRESH_SECONDS);
  });
  document.querySelector("#networks").closest(".card").querySelector(".empty").hidden = networks.length > 0;

  const clients = state.clients.filter((c) => !selected || c.bssid === selected).sort(byStrength("mac"));
  setText($("clients-count"), clients.length || "");
  fillTable($("clients"), clients, "mac", () => {
    const row = makeRow(["mac", "", "", "", "n", "n", "n", "n", "n"]);
    signalCell(row.cells[2]);
    row.cells[3].dir = "auto";
    return row;
  }, (row, c) => {
    setText(row.cells[0], c.mac);
    setText(row.cells[1], c.randomized ? "Private address" : c.maker ?? "–");
    updateSignal(row.cells[2], c.rssi);
    setText(row.cells[3], c.network ?? c.bssid);
    setText(row.cells[4], number(c.sent));
    setText(row.cells[5], number(c.received));
    setText(row.cells[6], c.sent + c.received ? size((c.sent + c.received) * FULL_FRAME_BYTES) : "–");
    setText(row.cells[7], repeated(c));
    setText(row.cells[8], c.age < 5 ? "now" : ago(c.age));
    row.classList.toggle("old", c.age > 300);
  });
  const empty = document.querySelector("#clients").closest(".card").querySelector(".empty");
  empty.hidden = clients.length > 0;
  setText(empty, selected ? "No devices heard on this network yet."
    : "No devices heard yet. They appear when they send or receive data.");

  const rate = (n) => n === null ? "–" : number(n);
  const last = state.timeline.points.length - 1;
  const times = state.timeline.points.map((p, i) => ({ when: ago((last - i) * state.timeline.step), p }))
    .filter((t) => t.p).reverse();
  const fill = (row, values) => values.forEach((value, i) => setText(row.cells[i], value));
  fillTable($("timeline-table"), times, "when", () => makeRow(["", "n", "n", "n"]),
    (row, t) => fill(row, [t.when, ...t.p.map(rate)]));
  const channels = state.channels.map((c) => ({ ...c, id: String(c.channel) }));
  fillTable($("channels-table"), channels, "id", () => makeRow(["", "n", "n", "n", "n", "n"]),
    (row, c) => fill(row, [c.channel, rate(c.management), rate(c.control), rate(c.data),
      c.busy === null ? "–" : `${c.busy}%`, `${c.listened} s`]));
}

// ---- Page ----

const charts = [new MapChart(), new TimelineChart(), new ActivityChart(), new BusyChart(), new DeviceChart()];

function draw() {
  const { status, tuning, totals } = state;
  const place = tuning.locked ? `staying on channel ${tuning.locked}` : `on channel ${tuning.channel ?? "–"}`;
  setStatus(status.state, status.state === "live" ? `Board connected, ${place}` : status.message);

  const fresh = state.networks.filter((n) => n.age <= FRESH_SECONDS).length;
  setText($("t-networks"), fresh);
  setText($("t-clients"), state.clients.filter((c) => c.age <= 300).length);
  setText($("t-rate"), number(Math.round(state.rate)));
  setText($("t-handshakes"), state.handshakes.complete);
  setText($("t-frames"), number(totals.frames));
  const lost = totals.lost_on_board + totals.lost_on_usb;
  setText($("t-lost"), lost ? `${number(lost)} lost on the way` : "none lost");

  const channel = $("channel");
  channel.disabled = !tuning.available;
  if (Date.now() > tuningUntil && document.activeElement !== channel) channel.value = tuning.locked ?? "";

  const network = state.networks.find((n) => n.bssid === selected);
  if (!network) selected = null;
  $("selection").hidden = !network;
  if (network) {
    setText($("selection").firstElementChild, nameOf(network));
    setText($("stay"), `Stay on channel ${network.channel}`);
    $("stay").hidden = !tuning.available || tuning.locked === network.channel;
  }
  drawTables();
  drawUsage();
  drawHandshake();
  for (const chart of charts) chart.draw();
}

function setStatus(kind, text) {
  $("status").className = `status ${kind}`;
  setText($("status").querySelector(".text"), text);
}

function select(bssid) {
  selected = bssid;
  draw();
}

async function tune(channel) {
  tuningUntil = Date.now() + 1500;
  $("channel").value = channel ?? "";
  try {
    await fetch("/api/channel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ channel }),
    });
  } catch { /* the next refresh shows that the program is gone */ }
  refresh();
}

let asked = 0;
async function refresh() {
  const mine = ++asked;
  try {
    const response = await fetch(`/api/state?seconds=${seconds}`);
    if (!response.ok) throw new Error(response.statusText);
    const answer = await response.json();
    if (mine !== asked) return; // a newer request is on its way
    state = answer;
    document.body.classList.remove("offline");
  } catch {
    if (mine === asked) setStatus("offline", "The dashboard program is not running. The page shows the last data.");
    return;
  }
  draw();
}

for (let c = 1; c <= 13; c++) $("channel").append(el("option", { value: c }, `Stay on channel ${c}`));
for (const [label, , opacity] of LEVELS) {
  const item = el("li");
  item.append(el("span", { class: "key", style: `background:${color("accent")};opacity:${opacity}` }), label);
  $("activity-legend").append(item);
}
for (const legend of document.querySelectorAll(".legend.kinds, .legend.directions")) {
  for (const [kind, label] of legend.classList.contains("kinds") ? KINDS : DIRECTIONS) {
    const item = el("li");
    item.append(el("span", { class: "key", style: `background:${color(kind)}` }), label);
    legend.append(item);
  }
}
$("channel").addEventListener("change", (event) => tune(event.target.value ? Number(event.target.value) : null));
$("range").addEventListener("change", (event) => { seconds = Number(event.target.value); refresh(); });
$("stay").addEventListener("click", () => tune(state.networks.find((n) => n.bssid === selected).channel));
$("attempt").addEventListener("change", (event) => {
  // Choosing the newest one means: keep following the newest.
  chosenAttempt = event.target.selectedIndex === 0 ? null : Number(event.target.value);
  drawHandshake();
});
$("clear").addEventListener("click", () => select(null));

buildSteps();
refresh();
setInterval(refresh, 1000);
