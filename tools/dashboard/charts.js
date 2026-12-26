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
const BAND_LEVELS = [["Under 10%", 1, 0.25], ["10 to 29%", 10, 0.5], ["30 to 59%", 30, 0.75], ["60% or more", 60, 1]];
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

// What the two charts of the whole band share: one MHz is as wide and in the same place in both.
class BandChart extends Chart {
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

  frequencies(root) {
    const every = this.width < 600 ? 20 : 10;
    for (let mhz = this.first(); mhz < this.first() + this.mhz(); mhz += every) {
      svg(root, "text", { x: this.x(mhz + 0.5), y: this.bottom + 18, "text-anchor": "middle" }, mhz);
    }
    svg(root, "text", { x: this.right, y: this.height - 3, "text-anchor": "end" }, "MHz");
  }
}

// The Wi-Fi networks, and below them one column per MHz. What can be pointed at: first every
// MHz, then every network.
class SpectrumChart extends BandChart {
  constructor() {
    super("spectrum", { left: 62, right: 14, top: 10, bottom: 38 });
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
    this.margin.top = 10 + rows.length * LANE_HEIGHT;
    this.box.style.height = `${this.margin.top + 190 + this.margin.bottom}px`;
    super.draw();
  }

  render(root) {
    const { busy } = state.spectrum;
    this.markSelected(root);
    // Never less than 10%, so that a quiet band also looks quiet.
    const y = this.valueAxis(root, Math.max(10, ...busy), "%");
    this.frequencies(root);
    const gap = this.x(1) - this.x(0) > 6 ? 2 : 0.5;
    busy.forEach((share, i) => {
      const left = this.x(this.first() + i) + gap / 2, right = this.x(this.first() + i + 1) - gap / 2;
      if (i === this.active) {
        svg(root, "rect", { x: left - gap / 2, width: right - left + gap, y: this.margin.top, height: this.bottom - this.margin.top, fill: color("grid") });
      }
      if (!share) return;
      const top = y(share), r = Math.min(3, (right - left) / 2, this.bottom - top);
      svg(root, "path", { fill: color("accent"), d: `M${left} ${this.bottom}V${top + r}Q${left} ${top} ${left + r} ${top}H${right - r}Q${right} ${top} ${right} ${top + r}V${this.bottom}Z` });
    });

    this.lanes.forEach(({ network, lane }, i) => {
      const [from, to] = bandOf(network).map((mhz) => this.x(mhz + 0.5));
      const stands = network.bssid === selected || this.active === this.mhz() + i;
      svg(root, "rect", { x: from + 1, width: to - from - 2, y: lane * LANE_HEIGHT + 1, height: LANE_HEIGHT - 4, rx: 4, cursor: "pointer",
        fill: color("accent"), "fill-opacity": stands ? 0.25 : 0.1, stroke: color(stands ? "accent" : "axis") });
      const letters = Math.floor((to - from - 12) / 7), name = nameOf(network);
      if (letters < 3) return;
      svg(root, "text", { x: (from + to) / 2, y: lane * LANE_HEIGHT + 14, "text-anchor": "middle", class: "lane" },
        name.length > letters ? `${name.slice(0, letters - 1)}…` : name);
    });

    if (this.leftOut) {
      svg(root, "text", { x: this.margin.left - 8, y: (MOST_LANES - 1) * LANE_HEIGHT + 14, "text-anchor": "end" }, `+${this.leftOut} more`);
    }

    if (this.active === null) return;
    if (this.active < this.mhz()) {
      const mhz = this.first() + this.active, there = networksAt(mhz);
      const lines = there.slice(0, 4).map((n) => [nameOf(n), `channel ${n.channel}, ${n.rssi} dBm`]);
      if (there.length > 4) lines.push([`${there.length - 4}`, "more networks"]);
      showTooltip(this.box, this.x(mhz + 0.5), this.margin.top + 24, `${mhz} MHz`, [
        [`${busy[this.active]}%`, "of the time busy", color("accent")],
        ...(there.length ? lines : [["No Wi-Fi network", "heard here"]])]);
    } else {
      const { network, lane } = this.lanes[this.active - this.mhz()], [from, to] = bandOf(network);
      showTooltip(this.box, this.x((from + to) / 2), lane * LANE_HEIGHT + 20, nameOf(network), [
        [`${from} to ${to} MHz`, `channel ${network.channel}`], [`${network.rssi} dBm`, "signal"]]);
    }
  }
}

// One row per moment, the newest on top, and one cell per MHz.
class WaterfallChart extends BandChart {
  constructor() {
    super("waterfall", { left: 62, right: 14, top: 4, bottom: 38 });
    this.box.addEventListener("keydown", (event) => {
      const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
      if (!step || !this.count()) return;
      event.preventDefault();
      const next = (this.active ?? -this.mhz()) + step * this.mhz();
      if (next >= 0 && next < this.count()) this.point(next);
    });
  }

  count() { return state?.spectrum.busy ? this.mhz() * state.spectrum.timeline.length : 0; }
  row(index) { return this.margin.top + (index / state.spectrum.timeline.length) * (this.bottom - this.margin.top); }
  at(x, y) {
    if (!this.count()) return null;
    const column = this.column(x), rows = state.spectrum.timeline.length;
    const row = Math.floor(((y - this.margin.top) / (this.bottom - this.margin.top)) * rows);
    return column === null || row < 0 || row >= rows ? null : row * this.mhz() + column;
  }

  render(root) {
    const { timeline, step } = state.spectrum, last = timeline.length - 1;
    const moments = [...timeline].reverse();
    // Thousands of cells, so each colour is one shape and neighbours of the same colour are joined.
    const none = "none", silent = "silent", shapes = new Map([[none, ""], [silent, ""], ...BAND_LEVELS.map((level) => [level, ""])]);
    moments.forEach((shares, row) => {
      const top = this.row(row), height = this.row(row + 1) - top;
      const levels = Array.from({ length: this.mhz() }, (_, i) => shares === null ? none
        : BAND_LEVELS.findLast(([, from]) => shares[i] >= from) ?? silent);
      for (let from = 0; from < levels.length;) {
        let to = from + 1;
        while (levels[to] === levels[from]) to++;
        const left = this.x(this.first() + from);
        shapes.set(levels[from], `${shapes.get(levels[from])}M${left} ${top}H${this.x(this.first() + to)}v${height}H${left}Z`);
        from = to;
      }
    });
    for (const [level, d] of shapes) {
      if (!d) continue;
      const signal = Array.isArray(level);
      svg(root, "path", { d, fill: color(signal ? "accent" : "grid"), "fill-opacity": signal ? level[2] : level === none ? 0.35 : 1, "shape-rendering": "crispEdges" });
    }
    this.markSelected(root);
    this.frequencies(root);
    svg(root, "text", { x: this.margin.left - 8, y: this.margin.top + 10, "text-anchor": "end" }, "now");
    svg(root, "text", { x: this.margin.left - 8, y: this.bottom, "text-anchor": "end" }, ago(last * step));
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
    for (const [label, paint, opacity] of [["No signal", "grid", 1], ...BAND_LEVELS.map(([label, , o]) => [label, "accent", o])]) {
      const item = el("li");
      item.append(el("span", { class: "key", style: `background:${color(paint)};opacity:${opacity}` }), label);
      $("band-legend").append(item);
    }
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
