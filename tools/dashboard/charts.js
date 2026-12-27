// The charts and names that the dashboard and the report share.
// The page defines `state` (what the program answered), `selected` (a BSSID or null),
// select(bssid), and for SignalChart `selectedBle` (a device number or null) and
// selectBle(number). Network names come from strangers' radios, so they are only ever set as text,
// never as HTML.
"use strict";

const SVG = "http://www.w3.org/2000/svg";
const KINDS = [["management", "Management"], ["control", "Control"], ["data", "Data"]];
const DIRECTIONS = [["sent", "Sent by the device"], ["received", "Received by the device"]];
const FULL_FRAME_BYTES = 1500;
const ROW_HEIGHT = 24;
const LEVELS = [["Up to 10 per second", 0, 0.25], ["Up to 100", 10, 0.5], ["More than 100", 100, 1]];
// The colours of the waterfall, always from dark to bright, so they also work without seeing hues.
const HEAT = [[0, 10, 15, 22], [0.12, 13, 35, 71], [0.35, 20, 86, 168], [0.6, 23, 165, 207], [0.82, 143, 227, 192], [1, 255, 246, 196]];
const HEAT_LABELS = [0, 0.05, 0.25, 0.5, 1]; // parts of the scale
const NOT_MEASURED = [38, 44, 52];
const TRACES = [["now", "Now", "accent", 2], ["busy", "Average", "ink-2", 1.5], ["highest", "Busiest second", "peak", 1.5]];
const MOST_LANES = 4; // rows of networks above the spectrum
const LANE_HEIGHT = 22;
const FEW_FRAMES = 50; // below this, a percentage says nothing
const MOST_LINES = 20; // more lines than this cannot be told apart
const FRESH_SECONDS = 30; // older networks leave the map and are dimmed in the table

const $ = (id) => document.getElementById(id);
const color = (name) => `var(--${name})`;
const number = (n) => n.toLocaleString("en-US");
const nameOf = (network) => network.ssid ?? "Hidden network";
const freshNetworks = () => state.networks.filter((n) => n.age <= FRESH_SECONDS);

// The part of the band that a network uses, in MHz. 40 MHz adds 20 on one side.
function bandOf(network) {
  const middle = 2407 + 5 * network.channel;
  return [middle - 10 + Math.min(0, network.secondary * 20), middle + 10 + Math.max(0, network.secondary * 20)];
}

const networksAt = (mhz) => freshNetworks().filter((n) => bandOf(n)[0] <= mhz && mhz <= bandOf(n)[1])
  .sort((a, b) => b.rssi - a.rssi);

// "TP-Link Systems Inc (a0:01)": the end of the address tells two of the same maker apart.
function deviceName(device) {
  if (state.hidden) return device.mac; // "Device 3"
  const end = device.mac.slice(-5);
  if (device.randomized) return `Private address (${end})`;
  return device.maker ? `${device.maker} (${end})` : device.mac;
}

function bleName(device) {
  if (state.hidden) return device.address; // "Bluetooth device 3"
  if (device.name) return device.name;
  return `${device.company ?? "No name"} (${device.address.slice(-5)})`;
}

function size(bytes) {
  for (const unit of ["B", "KB", "MB"]) {
    if (bytes < 1000) return `${bytes < 10 && unit !== "B" ? bytes.toFixed(1) : Math.round(bytes)} ${unit}`;
    bytes /= 1000;
  }
  return `${bytes.toFixed(1)} GB`;
}

function ago(s) {
  if (s < 60) return `${Math.round(s)} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min${s % 60 && s < 600 ? ` ${Math.round(s % 60)} s` : ""} ago`;
  return `${Math.floor(s / 3600)} h ago`;
}

const busiest = () => state.clients
  .filter((c) => (!selected || c.bssid === selected) && c.sent + c.received > 0)
  .sort((a, b) => b.sent + b.received - a.sent - a.received || a.mac.localeCompare(b.mac))
  .slice(0, 8);

const repeated = (c) => c.seen < FEW_FRAMES ? "–" : `${((c.repeated / c.seen) * 100).toFixed(1)}%`;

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
    this.box.addEventListener("pointermove", (event) => this.pointAt(event));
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

  pointAt(event) {
    const area = this.box.getBoundingClientRect();
    this.point(this.at(event.clientX - area.left, event.clientY - area.top));
  }

  point(index) {
    if (index === this.active) return;
    this.active = index;
    if (index === null) $("tooltip").hidden = true;
    this.draw();
  }

  draw() {
    if (!state || !this.box.clientWidth) return; // hidden: it is drawn when it appears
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
    this.items = !state ? [] : freshNetworks()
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

// One line per Bluetooth device. There can be dozens, so colour does not tell them apart: one
// device stands out, and the others are the background to compare it with.
class SignalChart extends Chart {
  constructor() {
    super("signals", { left: 62, right: 14, top: 10, bottom: 26 });
    this.devices = [];
    this.usual = null; // the device that stands out while none is chosen
    this.box.addEventListener("click", () => {
      if (this.active !== null) this.choose();
    });
    this.box.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && this.active !== null) this.choose();
      const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
      if (!step || !this.count()) return;
      event.preventDefault();
      const next = (this.active ?? this.points() - 1 - (step > 0 ? this.points() : 0)) + step * this.points();
      if (next >= 0 && next < this.count()) this.point(next);
    });
  }

  choose() {
    const device = this.devices[Math.floor(this.active / this.points())];
    selectBle(device.number === selectedBle ? null : device.number);
  }

  points() { return this.devices[0]?.signal.length ?? 0; }
  count() { return this.devices.length * this.points(); }
  x(column) { return this.margin.left + (column / (this.points() - 1)) * (this.right - this.margin.left); }
  y(dbm) {
    return this.bottom - ((Math.max(-100, dbm) + 100) / (this.top + 100)) * (this.bottom - this.margin.top);
  }

  // The line that is closest at this moment.
  at(x, y) {
    if (!this.count()) return null;
    const share = (x - this.margin.left) / (this.right - this.margin.left);
    const column = Math.min(this.points() - 1, Math.max(0, Math.round(share * (this.points() - 1))));
    let best = null, distance = Infinity;
    this.devices.forEach((device, row) => {
      if (device.signal[column] === null) return;
      const away = Math.abs(this.y(device.signal[column]) - y);
      if (away < distance) { best = row * this.points() + column; distance = away; }
    });
    return best;
  }

  draw() {
    if (!state) return;
    const column = this.active === null ? null : this.active % this.points();
    const kept = this.active === null ? null : this.devices[Math.floor(this.active / this.points())].number;
    const strongest = state.bluetooth.devices.filter((d) => d.rssi !== null).sort((a, b) => b.rssi - a.rssi);
    this.devices = strongest.filter((d, i) => i < MOST_LINES || d.number === selectedBle);
    if (kept !== null) {
      const row = this.devices.findIndex((d) => d.number === kept);
      this.active = row < 0 ? null : row * this.points() + column;
      if (row < 0) $("tooltip").hidden = true;
    }
    if (!this.devices.some((d) => d.number === this.usual)) this.usual = this.devices[0]?.number ?? null;
    this.box.hidden = $("signal-legend").hidden = this.devices.length === 0;
    $("signals-empty").hidden = this.devices.length > 0;
    super.draw();
  }

  render(root) {
    const highest = Math.max(-80, ...this.devices.flatMap((d) => d.signal.filter((v) => v !== null)));
    this.top = Math.min(0, Math.ceil((highest + 5) / 10) * 10);
    for (let dbm = -100; dbm <= this.top; dbm += this.top > -50 ? 20 : 10) {
      this.gridLine(root, this.y(dbm), `${dbm} dBm`, dbm === -100);
    }
    const last = this.points() - 1, step = state.bluetooth.step;
    for (const [column, anchor] of [[0, "start"], [last, "end"]]) {
      svg(root, "text", { x: this.x(column), y: this.bottom + 18, "text-anchor": anchor }, column ? "now" : ago(last * step));
    }

    const active = this.active === null ? null : this.devices[Math.floor(this.active / this.points())];
    const chosen = active ?? this.devices.find((d) => d.number === selectedBle) ??
      this.devices.find((d) => d.number === this.usual);
    for (const device of [...this.devices].sort((a, b) => (a === chosen) - (b === chosen))) {
      const stands = device === chosen, values = device.signal;
      let path = "";
      values.forEach((value, i) => {
        if (value === null) return;
        const starts = (values[i - 1] ?? null) === null;
        path += `${starts ? "M" : "L"}${this.x(i)} ${this.y(value)}`;
        // A moment on its own would be a line without length.
        if (starts && (values[i + 1] ?? null) === null) path += "h0.01";
      });
      svg(root, "path", { d: path, fill: "none", stroke: color(stands ? "accent" : "ink-2"), "stroke-opacity": stands ? 1 : 0.6, "stroke-width": stands ? 2.5 : 1.5, "stroke-linejoin": "round", "stroke-linecap": "round" });
    }
    $("signal-who").textContent = bleName(chosen);
    const others = state.bluetooth.devices.length - 1;
    $("signal-others").hidden = others === 0;
    $("signal-others").lastElementChild.textContent = this.devices.length <= others
      ? `The ${this.devices.length - 1} strongest others` : others === 1 ? "The other device" : `The ${others} others`;

    if (!active) return;
    const column = this.active % this.points(), value = active.signal[column];
    const when = column === last ? "now" : ago((last - column) * step);
    if (value !== null) {
      svg(root, "circle", { cx: this.x(column), cy: this.y(value), r: 4, fill: color("accent"), stroke: color("surface"), "stroke-width": 2 });
    }
    showTooltip(this.box, this.x(column), value === null ? this.margin.top + 24 : this.y(value), bleName(active),
      [value === null ? ["Nothing heard", when] : [`${value} dBm`, when]]);
  }
}

// Where the axis and the colours end. Most bands are quiet, and on a scale up to 100% they would
// be dark everywhere. Only three sizes, so that it does not change all the time.
const bandTop = () => [20, 40, 100].find((top) => top >= Math.max(...state.spectrum.highest));

// `part` of the way to the top, from 0 to 1. The root spreads weak signals over more colours.
function heat(part) {
  const level = Math.sqrt(part), above = Math.max(1, HEAT.findIndex(([at]) => at >= level));
  const [from, ...low] = HEAT[above - 1], [to, ...high] = HEAT[above];
  return low.map((value, i) => value + (high[i] - value) * ((level - from) / (to - from)));
}

// What the two charts of the whole band share: one MHz is as wide and in the same place in both,
// and what is pointed at in one is marked in the other.
class BandChart extends Chart {
  static all = [];
  constructor(id, margin) {
    super(id, margin);
    BandChart.all.push(this);
  }

  point(index) {
    if (index === this.active) return;
    super.point(index);
    for (const other of BandChart.all) if (other !== this) other.draw();
  }

  first() { return state.spectrum.first_mhz; }
  mhz() { return state.spectrum.busy?.length ?? 0; }
  x(mhz) { // the left end of its column. The middle is at mhz + 0.5
    return this.margin.left + ((mhz - this.first()) / this.mhz()) * (this.right - this.margin.left);
  }
  column(x) {
    const column = Math.floor(((x - this.margin.left) / (this.right - this.margin.left)) * this.mhz());
    return column >= 0 && column < this.mhz() ? column : null;
  }

  draw() {
    if (!state) return;
    this.box.hidden = !state.spectrum.busy;
    if (this.active !== null && this.active >= this.count()) this.point(null);
    super.draw();
  }

  markSelected(root) {
    const network = freshNetworks().find((n) => n.bssid === selected);
    if (!network) return;
    const [from, to] = bandOf(network).map((mhz) => this.x(mhz + 0.5));
    svg(root, "rect", { x: from, width: to - from, y: this.margin.top, height: this.bottom - this.margin.top, fill: color("wash") });
  }

  markPointed(root) {
    const column = BandChart.all.map((chart) => chart.pointed()).find((c) => c !== null) ?? null;
    if (column === null) return;
    const x = this.x(this.first() + column + 0.5);
    svg(root, "line", { x1: x, x2: x, y1: this.margin.top, y2: this.bottom, stroke: color("ink"), "stroke-opacity": 0.55 });
  }
}

// The Wi-Fi networks, and below them the signal at each MHz. What can be pointed at: first every
// MHz, then every network.
class SpectrumChart extends BandChart {
  constructor() {
    super("spectrum", { left: 56, right: 16, top: 10, bottom: 30 });
    this.lanes = []; // {network, lane}
    this.box.addEventListener("click", (event) => {
      this.pointAt(event); // a finger does not move over it first
      this.choose();
    });
    this.box.addEventListener("keydown", (event) => { if (event.key === "Enter") this.choose(); });
  }

  choose() {
    const network = this.lanes[this.active - this.mhz()]?.network;
    if (this.active !== null && network) select(network.bssid === selected ? null : network.bssid);
  }

  pointed() { return this.active !== null && this.active < this.mhz() ? this.active : null; }
  count() { return state?.spectrum.busy ? this.mhz() + this.lanes.length : 0; }
  at(x, y) {
    if (!this.count()) return null;
    if (y < this.margin.top - 8) {
      const index = this.lanes.findIndex(({ network, lane }) => {
        const [from, to] = bandOf(network).map((mhz) => this.x(mhz + 0.5));
        return x >= from && x <= to && Math.floor(y / LANE_HEIGHT) === lane;
      });
      return index < 0 ? null : this.mhz() + index;
    }
    return y > this.bottom ? null : this.column(x);
  }

  draw() {
    if (!state) return;
    const kept = this.lanes[this.active - this.mhz()]?.network.bssid;
    // The strongest first. Each goes to the first row in which its part of the band is free.
    const rows = [];
    this.lanes = [];
    this.leftOut = 0;
    for (const network of freshNetworks().sort((a, b) => (b.bssid === selected) - (a.bssid === selected) ||
        b.rssi - a.rssi || a.bssid.localeCompare(b.bssid))) {
      const [from, to] = bandOf(network);
      let lane = rows.findIndex((row) => row.every(([low, high]) => to <= low || from >= high));
      if (lane < 0) lane = rows.length;
      if (lane >= MOST_LANES) {
        this.leftOut++; // the table and the tooltip have it
        continue;
      }
      (rows[lane] ??= []).push([from, to]);
      this.lanes.push({ network, lane });
    }
    if (this.active !== null && kept) {
      const index = this.lanes.findIndex(({ network }) => network.bssid === kept);
      this.active = index < 0 ? null : this.mhz() + index;
      if (index < 0) $("tooltip").hidden = true;
    }
    this.margin.top = 14 + rows.length * LANE_HEIGHT;
    this.box.style.height = `${this.margin.top + 230 + this.margin.bottom}px`;
    super.draw();
  }

  frequencies(root) {
    const every = this.width < 600 ? 20 : 10, last = this.first() + this.mhz() - 1;
    for (let mhz = this.first(); mhz <= last; mhz++) {
      const x = this.x(mhz + 0.5), named = (mhz - this.first()) % every === 0;
      if (named) svg(root, "line", { x1: x, x2: x, y1: this.margin.top, y2: this.bottom, stroke: color("grid") });
      if (named || mhz % 2 === 0) svg(root, "line", { x1: x, x2: x, y1: this.bottom, y2: this.bottom + (named ? 7 : 4), stroke: color("axis") });
      if (named) svg(root, "text", { x, y: this.bottom + 21, "text-anchor": "middle" }, mhz);
    }
    svg(root, "text", { x: this.margin.left - 16, y: this.bottom + 21, "text-anchor": "end" }, "MHz");
  }

  render(root) {
    const { spectrum } = state;
    this.markSelected(root);
    this.frequencies(root);
    const top = bandTop(), y = this.valueAxis(root, top, "%");

    // Below the line, the same colours as in the waterfall.
    const colours = svg(svg(root, "defs"), "linearGradient", { id: "heat-below", gradientUnits: "userSpaceOnUse", x1: 0, x2: 0, y1: y(0), y2: y(top) });
    for (let percent = 0; percent <= 100; percent += 2) {
      svg(colours, "stop", { offset: `${percent}%`, "stop-color": `rgb(${heat(percent / 100).map(Math.round)})` });
    }
    const line = (shares) => shares.map((share, i) => `${i ? "L" : "M"}${this.x(this.first() + i + 0.5).toFixed(1)} ${y(share).toFixed(1)}`).join("");
    if (spectrum.now) {
      const [from, to] = [0.5, this.mhz() - 0.5].map((i) => this.x(this.first() + i));
      svg(root, "path", { d: `${line(spectrum.now)}L${to} ${this.bottom}H${from}Z`, fill: "url(#heat-below)", "fill-opacity": 0.75 });
    }
    for (const [key, , paint, width] of [...TRACES].reverse()) {
      if (spectrum[key]) svg(root, "path", { d: line(spectrum[key]), fill: "none", stroke: color(paint), "stroke-width": width, "stroke-linejoin": "round" });
    }
    this.markPointed(root);

    this.lanes.forEach(({ network, lane }, i) => {
      const [from, to] = bandOf(network).map((mhz) => this.x(mhz + 0.5));
      const stands = network.bssid === selected || this.active === this.mhz() + i;
      svg(root, "rect", { x: from + 1, width: to - from - 2, y: lane * LANE_HEIGHT + 4, height: LANE_HEIGHT - 4, rx: 4, cursor: "pointer",
        fill: color("accent"), "fill-opacity": stands ? 0.3 : 0.1, stroke: color(stands ? "accent" : "axis") });
      const letters = Math.floor((to - from - 12) / 7), name = nameOf(network);
      if (letters < 3) return;
      svg(root, "text", { x: (from + to) / 2, y: lane * LANE_HEIGHT + 17, "text-anchor": "middle", class: "lane" },
        name.length > letters ? `${name.slice(0, letters - 1)}…` : name);
    });

    if (this.leftOut) {
      svg(root, "text", { x: this.margin.left - 8, y: (MOST_LANES - 1) * LANE_HEIGHT + 17, "text-anchor": "end" }, `+${this.leftOut} more`);
    }

    if (this.active === null) return;
    if (this.active < this.mhz()) {
      const mhz = this.first() + this.active, there = networksAt(mhz);
      const lines = there.slice(0, 4).map((n) => [nameOf(n), `channel ${n.channel}, ${n.rssi} dBm`]);
      if (there.length > 4) lines.push([`${there.length - 4}`, "more networks"]);
      showTooltip(this.box, this.x(mhz + 0.5), this.margin.top + 24, `${mhz} MHz`, [
        [spectrum.now ? `${spectrum.now[this.active]}%` : "–", "busy now"],
        [`${spectrum.busy[this.active]}%`, "on average"],
        [`${spectrum.highest[this.active]}%`, "in the busiest second"],
        ...(there.length ? lines : [["No Wi-Fi network", "heard here"]])]);
    } else {
      const { network, lane } = this.lanes[this.active - this.mhz()], [from, to] = bandOf(network);
      showTooltip(this.box, this.x((from + to) / 2), lane * LANE_HEIGHT + 20, nameOf(network), [
        [`${from} to ${to} MHz`, `channel ${network.channel}`], [`${network.rssi} dBm`, "signal"]]);
    }
  }
}

// One row per moment, the newest on top. It continues the spectrum above and shares its axis.
class WaterfallChart extends BandChart {
  constructor() {
    super("waterfall", { left: 56, right: 16, top: 0, bottom: 12 });
    this.canvas = el("canvas"); // thousands of cells are too many for SVG
    this.box.addEventListener("keydown", (event) => {
      const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
      if (!step || !this.count()) return;
      event.preventDefault();
      const next = (this.active ?? -this.mhz()) + step * this.mhz();
      if (next >= 0 && next < this.count()) this.point(next);
    });
  }

  pointed() { return this.active === null ? null : this.active % this.mhz(); }
  count() { return state?.spectrum.busy ? this.mhz() * state.spectrum.timeline.length : 0; }
  row(index) { return this.margin.top + (index / state.spectrum.timeline.length) * (this.bottom - this.margin.top); }
  at(x, y) {
    if (!this.count()) return null;
    const column = this.column(x), rows = state.spectrum.timeline.length;
    const row = Math.floor(((y - this.margin.top) / (this.bottom - this.margin.top)) * rows);
    return column === null || row < 0 || row >= rows ? null : row * this.mhz() + column;
  }

  draw() {
    super.draw();
    if (this.count() && this.box.clientWidth) this.box.prepend(this.canvas); // below the SVG
  }

  paint(moments) {
    const width = this.right - this.margin.left, height = this.bottom - this.margin.top;
    if (width <= 0) return;
    // First one pixel per value. Then sideways with soft edges, because a signal does not end
    // at a whole MHz, and last downwards with hard ones: each row is a moment of its own.
    const small = new ImageData(this.mhz(), moments.length), top = bandTop();
    moments.forEach((shares, row) => {
      for (let i = 0; i < this.mhz(); i++) {
        small.data.set([...(shares === null ? NOT_MEASURED : heat(shares[i] / top)), 255], 4 * (row * this.mhz() + i));
      }
    });
    const [first, wide] = [el("canvas"), el("canvas")];
    Object.assign(first, { width: this.mhz(), height: moments.length }).getContext("2d").putImageData(small, 0, 0);
    Object.assign(wide, { width: Math.round(width * devicePixelRatio), height: moments.length });
    wide.getContext("2d").drawImage(first, 0, 0, wide.width, wide.height);
    Object.assign(this.canvas, { width: wide.width, height: Math.round(height * devicePixelRatio) });
    Object.assign(this.canvas.style, { left: `${this.margin.left}px`, top: `${this.margin.top}px`, width: `${width}px`, height: `${height}px` });
    const context = this.canvas.getContext("2d");
    context.imageSmoothingEnabled = false;
    context.drawImage(wide, 0, 0, this.canvas.width, this.canvas.height);
  }

  render(root) {
    const { timeline, step } = state.spectrum;
    const moments = [...timeline].reverse();
    this.paint(moments);
    this.markSelected(root);
    this.markPointed(root);
    svg(root, "text", { x: this.margin.left - 8, y: this.margin.top + 10, "text-anchor": "end" }, "now");
    for (const part of [0.25, 0.5, 0.75, 1]) {
      const age = timeline.length * part * step, clock = `${Math.floor(age / 60)}:${String(age % 60).padStart(2, "0")}`;
      svg(root, "text", { x: this.margin.left - 8, y: Math.min(this.row(timeline.length * part) + 4, this.bottom), "text-anchor": "end" }, clock);
    }
    if (this.active === null) return;
    const row = Math.floor(this.active / this.mhz()), column = this.active % this.mhz();
    const mhz = this.first() + column, when = row ? ago(row * step) : "now";
    svg(root, "rect", { x: this.x(mhz), width: this.x(mhz + 1) - this.x(mhz), y: this.row(row), height: this.row(1) - this.row(0), fill: "none", stroke: color("ink"), "stroke-width": 1.5 });
    showTooltip(this.box, this.x(mhz + 1), this.row(row), `${mhz} MHz`,
      [moments[row] === null ? ["Not measured", when] : [`${moments[row][column]}%`, `busy, ${when}`]]);
  }
}

function fillLegends() {
  if ($("band-legend")) { // the report has none
    for (const [, label, paint] of TRACES) {
      const item = el("li");
      item.append(el("span", { class: "key line", style: `background:${color(paint)}` }), label);
      $("band-legend").append(item);
    }
    const stops = HEAT.map(([at, ...rgb]) => `rgb(${rgb}) ${at * 100}%`);
    $("heat").append(el("i", { style: `background:linear-gradient(90deg, ${stops})` }),
      ...HEAT_LABELS.map((part) => el("span", { style: `left:${Math.sqrt(part) * 100}%` })));
  }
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
}
