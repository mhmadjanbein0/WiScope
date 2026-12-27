// The SDR screen: how strong the signals in the band are, as the board's own radio hears them.
// It asks for new rows several times a second, and draws each one. It uses the chart helpers in
// charts.js, and `view` from app.js.
"use strict";

const SDR_SECONDS = 60; // the height of the waterfall
const SDR_PAUSE_MS = 120; // between two questions. The board reports about every 125 ms
const SDR_PATIENCE_MS = 2000; // the radio needs a moment to switch
const SDR_NOW_SECONDS = 0.5; // what counts as "now". Also the height of one step with the arrow keys
const SDR_TRACES = [["now", "Now", "accent", 2], ["average", "Average of the last minute", "ink-2", 1.5], ["highest", "Strongest in the last minute", "peak", 1.5]];
const BLE_ADVERTISING = [[37, 2402], [38, 2426], [39, 2480]];
const OWN_SIGNALS = [2440, 2448, 2480]; // weak ones that come from the board itself
const SILENT = -127.5;
const LOUD = -50; // dB. In our tests, silence was below it unless the radio amplified too much
const QUIET_NOISE = 4; // dB. The strongest of several looks is above the average even in silence

const sdr = { rows: [], first: 2402, step: 0.15625, gain: null, answers: null, paused: false,
  since: Date.now(), // when the last row came, or this screen was opened
  now: null, average: null, highest: null, quiet: null, low: null, top: null, dark: null };

const decibel = (level) => `${Math.round(level)} dB`;
const wifiChannel = (channel) => 2407 + 5 * channel; // its middle, in MHz

function addRows(answer) {
  if (answer.gain !== sdr.gain || answer.first_mhz !== sdr.first || answer.step_mhz !== sdr.step) {
    // Levels with another gain cannot be compared, so the picture begins again.
    Object.assign(sdr, { rows: [], gain: answer.gain, first: answer.first_mhz, step: answer.step_mhz, low: null });
  }
  for (const row of answer.rows) {
    // An average of decibels would be wrong, so keep the power as well.
    row.power = Float32Array.from(row.average, (level) => 10 ** (level / 10));
    sdr.rows.push(row);
  }
  const oldest = sdr.rows.at(-1)?.time - SDR_SECONDS;
  while (sdr.rows.length && sdr.rows[0].time < oldest) sdr.rows.shift();
}

function summarize() {
  const { rows } = sdr, points = rows[0].average.length, end = rows.at(-1).time;
  const now = new Float32Array(points).fill(SILENT), highest = new Float32Array(points).fill(SILENT);
  const sum = new Float64Array(points);
  let looks = 0;
  for (const row of rows) {
    const isNow = row.time > end - SDR_NOW_SECONDS;
    looks += row.looks;
    for (let i = 0; i < points; i++) {
      sum[i] += row.power[i] * row.looks;
      if (row.strongest[i] > highest[i]) highest[i] = row.strongest[i];
      if (isNow && row.strongest[i] > now[i]) now[i] = row.strongest[i];
    }
  }
  const average = Float32Array.from(sum, (power) => 10 * Math.log10(power / looks));
  const quiet = [...average].sort((a, b) => a - b)[Math.floor(points / 5)];
  // Whole tens. They stay while they fit, so that the picture does not jump back and forth.
  const wanted = quiet - 5;
  let { low } = sdr;
  if (low === null || wanted < low || wanted > low + 12) low = Math.floor(wanted / 10) * 10;
  const top = Math.max(low + 40, Math.min(0, Math.ceil(highest.reduce((a, b) => Math.max(a, b)) / 10) * 10));
  // The colours begin just above the quiet level, so that what stands out is a signal.
  Object.assign(sdr, { now, highest, average, quiet, low, top, dark: Math.round(quiet) + QUIET_NOISE });
}

// The two charts share their axis, and what is pointed at in one is marked in the other.
class SdrChart extends Chart {
  static all = [];
  constructor(id, margin) {
    super(id, margin);
    SdrChart.all.push(this);
  }

  point(index) {
    if (index === this.active) return;
    super.point(index);
    for (const other of SdrChart.all) if (other !== this) other.draw();
  }

  points() { return sdr.now?.length ?? 0; }
  mhz(point) { return sdr.first + point * sdr.step; }
  x(mhz) {
    const part = (mhz - sdr.first) / (this.points() * sdr.step);
    return this.margin.left + part * (this.right - this.margin.left);
  }
  column(x) {
    const column = Math.floor(((x - this.margin.left) / (this.right - this.margin.left)) * this.points());
    return column >= 0 && column < this.points() ? column : null;
  }
  pointed() { return this.active === null ? null : this.active % this.points(); }

  draw() { if (sdr.rows.length) super.draw(); }

  markPointed(root) {
    const point = SdrChart.all.map((chart) => chart.pointed()).find((p) => p !== null) ?? null;
    if (point === null) return;
    const x = this.x(this.mhz(point));
    svg(root, "line", { x1: x, x2: x, y1: this.margin.top, y2: this.bottom, stroke: color("ink"), "stroke-opacity": 0.55 });
  }
}

class SdrSpectrumChart extends SdrChart {
  constructor() { super("sdr-spectrum", { left: 56, right: 16, top: 52, bottom: 30 }); }

  count() { return sdr.rows.length ? this.points() : 0; }
  at(x, y) { return y > this.bottom ? null : this.column(x); }

  // Where the channels of Wi-Fi are, and those on which Bluetooth LE devices announce themselves.
  channels(root) {
    const marks = [["Wi-Fi", 14, Array.from({ length: 13 }, (_, i) => [i + 1, wifiChannel(i + 1)])],
                   ["BLE", 32, BLE_ADVERTISING]];
    for (const [label, y, channels] of marks) {
      svg(root, "text", { x: this.margin.left - 8, y, "text-anchor": "end" }, label);
      for (const [channel, mhz] of channels) {
        // The first and the last one of Bluetooth are close to the edge.
        const x = Math.min(this.x(mhz), this.right - 7);
        svg(root, "text", { x: Math.max(x, this.margin.left + 7), y, "text-anchor": "middle", class: "lane" }, channel);
        svg(root, "line", { x1: this.x(mhz), x2: this.x(mhz), y1: y + 4, y2: y + 8, stroke: color("axis") });
      }
    }
  }

  render(root) {
    const { low, top } = sdr, last = this.mhz(this.points());
    const y = (level) => this.bottom - ((Math.max(low, level) - low) / (top - low)) * (this.bottom - this.margin.top);
    for (let level = low; level <= top; level += 10) this.gridLine(root, y(level), level === top ? `${level} dB` : level, level === low);
    const every = this.width < 600 ? 20 : 10;
    for (let mhz = Math.ceil(sdr.first / 2) * 2; mhz < last; mhz += 2) {
      const x = this.x(mhz), named = mhz % every === 0;
      if (named) svg(root, "line", { x1: x, x2: x, y1: this.margin.top, y2: this.bottom, stroke: color("grid") });
      svg(root, "line", { x1: x, x2: x, y1: this.bottom, y2: this.bottom + (named ? 7 : 4), stroke: color("axis") });
      if (named) svg(root, "text", { x: Math.min(x, this.right - 14), y: this.bottom + 21, "text-anchor": "middle" }, mhz);
    }
    svg(root, "text", { x: this.margin.left - 16, y: this.bottom + 21, "text-anchor": "end" }, "MHz");
    this.channels(root);

    const colours = svg(svg(root, "defs"), "linearGradient", { id: "sdr-below", gradientUnits: "userSpaceOnUse", x1: 0, x2: 0, y1: this.bottom, y2: this.margin.top });
    for (let percent = 0; percent <= 100; percent += 5) {
      svg(colours, "stop", { offset: `${percent}%`, "stop-color": `rgb(${levelColor(low + (percent / 100) * (top - low))})` });
    }
    const line = (levels) => Array.from(levels, (level, i) => `${i ? "L" : "M"}${this.x(this.mhz(i)).toFixed(1)} ${y(level).toFixed(1)}`).join("");
    svg(root, "path", { d: `${line(sdr.now)}V${this.bottom}H${this.margin.left}Z`, fill: "url(#sdr-below)", "fill-opacity": 0.75 });
    for (const [key, , paint, width] of [...SDR_TRACES].reverse()) {
      svg(root, "path", { d: line(sdr[key]), fill: "none", stroke: color(paint), "stroke-width": width, "stroke-linejoin": "round" });
    }
    this.markPointed(root);
    if (this.active === null) return;

    const mhz = this.mhz(this.active), style = getComputedStyle(this.box);
    const paint = (name) => style.getPropertyValue(`--${name}`); // the tooltip is outside of the dark part
    const lines = [[decibel(sdr.now[this.active]), "now", paint("accent")],
                   [decibel(sdr.average[this.active]), "average of the last minute", paint("ink-2")],
                   [decibel(sdr.highest[this.active]), "strongest in the last minute", paint("peak")]];
    showTooltip(this.box, this.x(mhz), this.margin.top + 24, `${mhz.toFixed(1)} MHz`, [...lines, ...whoUses(mhz)]);
  }
}

// What can be at this frequency, as lines for a tooltip.
function whoUses(mhz) {
  const lines = [], channels = [];
  for (let c = 1; c <= 13; c++) if (Math.abs(wifiChannel(c) - mhz) <= 10) channels.push(c);
  if (channels.length > 1) lines.push([`Wi-Fi channels ${channels[0]} to ${channels.at(-1)}`, "use it"]);
  else if (channels.length) lines.push([`Wi-Fi channel ${channels[0]}`, "uses it"]);
  if (BLE_ADVERTISING.some(([, middle]) => Math.abs(middle - mhz) <= 1)) lines.push(["Bluetooth LE", "devices announce themselves here"]);
  if (OWN_SIGNALS.some((own) => Math.abs(own - mhz) <= 0.4)) lines.push(["The board itself", "makes a weak signal here"]);
  return lines;
}

// Decibels need no correction, so this undoes the one in heat().
const partColor = (part) => heat(Math.min(1, Math.max(0, part)) ** 2).map(Math.round);
const levelColor = (level) => partColor((level - sdr.dark) / (sdr.top - sdr.dark));

// One row for each report, the newest on top.
class SdrWaterfallChart extends SdrChart {
  constructor() {
    super("sdr-waterfall", { left: 56, right: 16, top: 0, bottom: 12 });
    this.canvas = el("canvas");
    this.small = el("canvas");
    this.box.addEventListener("keydown", (event) => {
      const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
      if (!step || !this.count()) return;
      event.preventDefault();
      const next = (this.active ?? -this.points()) + step * this.points();
      if (next >= 0 && next < this.count()) this.point(next);
    });
  }

  slots() { return SDR_SECONDS / SDR_NOW_SECONDS; }
  count() { return sdr.rows.length ? this.points() * this.slots() : 0; }
  y(age) { return this.margin.top + (age / SDR_SECONDS) * (this.bottom - this.margin.top); }
  at(x, y) {
    const column = this.column(x), slot = Math.floor(((y - this.margin.top) / (this.bottom - this.margin.top)) * this.slots());
    return column === null || slot < 0 || slot >= this.slots() ? null : slot * this.points() + column;
  }

  draw() {
    super.draw();
    if (sdr.rows.length && this.box.clientWidth) this.box.prepend(this.canvas); // below the SVG
  }

  paint() {
    const width = this.right - this.margin.left, height = this.bottom - this.margin.top;
    if (width <= 0) return;
    const { rows } = sdr, points = this.points(), lines = Math.round(height * devicePixelRatio);
    // One colour for each half decibel, written as one number for the four bytes of a pixel.
    const pixel = ([r, g, b]) => (255 << 24 | b << 16 | g << 8 | r) >>> 0;
    const colours = Uint32Array.from({ length: 256 }, (_, i) => pixel(levelColor(i / -2)));
    const image = new ImageData(points, lines), pixels = new Uint32Array(image.data.buffer);
    pixels.fill(pixel(NOT_MEASURED));
    const end = rows.at(-1).time;
    let index = rows.length - 1;
    for (let line = 0; line < lines; line++) {
      const time = end - ((line + 0.5) / lines) * SDR_SECONDS;
      while (index >= 0 && rows[index].time > time) index--;
      // The report that covers this moment is the one that came next.
      const row = rows[index + 1];
      if (!row || row.time - time > SDR_NOW_SECONDS) continue; // the radio did something else
      for (let i = 0; i < points; i++) pixels[line * points + i] = colours[row.strongest[i] * -2];
    }
    Object.assign(this.small, { width: points, height: lines }).getContext("2d").putImageData(image, 0, 0);
    Object.assign(this.canvas, { width: Math.round(width * devicePixelRatio), height: lines });
    Object.assign(this.canvas.style, { left: `${this.margin.left}px`, top: `${this.margin.top}px`, width: `${width}px`, height: `${height}px` });
    this.canvas.getContext("2d").drawImage(this.small, 0, 0, this.canvas.width, lines);
  }

  render(root) {
    this.paint();
    this.markPointed(root);
    svg(root, "text", { x: this.margin.left - 8, y: this.margin.top + 10, "text-anchor": "end" }, "now");
    for (const age of [15, 30, 45, 60]) {
      svg(root, "text", { x: this.margin.left - 8, y: Math.min(this.y(age) + 4, this.bottom), "text-anchor": "end" }, `${age} s`);
    }
    if (this.active === null) return;
    const slot = Math.floor(this.active / this.points()), point = this.pointed(), mhz = this.mhz(point);
    const age = slot * SDR_NOW_SECONDS, end = sdr.rows.at(-1).time - age;
    const there = sdr.rows.filter((row) => row.time <= end && row.time > end - SDR_NOW_SECONDS);
    svg(root, "circle", { cx: this.x(mhz), cy: this.y(age + SDR_NOW_SECONDS / 2), r: 5, fill: "none", stroke: color("ink"), "stroke-width": 1.5 });
    const when = age ? `${age} s ago` : "now";
    showTooltip(this.box, this.x(mhz), this.y(age), `${mhz.toFixed(1)} MHz`,
      [there.length ? [decibel(Math.max(...there.map((row) => row.strongest[point]))), when] : ["Not measured", when]]);
  }
}

const sdrCharts = [new SdrSpectrumChart(), new SdrWaterfallChart()];

function drawSdr() {
  const { rows } = sdr;
  if (rows.length) summarize();
  $("sdr-scope").hidden = !rows.length;
  $("sdr-table").closest("details").hidden = !rows.length;
  const recent = rows.filter((row) => row.time > rows.at(-1).time - 3);
  const tooStrong = recent.some((row) => row.clipped);
  const problem = sdr.answers === false ? "The radio gives no samples. Press RST on the board, or choose Wi-Fi and come back."
    : !sdr.paused && Date.now() - sdr.since > SDR_PATIENCE_MS ? "Waiting for the board."
    : tooStrong ? "A signal is too strong for this amplification, so the picture is not right. Choose a lower one."
    : sdr.quiet > LOUD ? "Even the quietest part of the band looks busy. Usually the amplification is too high for a strong signal nearby. Choose a lower one." : null;
  $("sdr-hint").hidden = !problem;
  if (problem) setText($("sdr-hint"), problem);
  if (!rows.length) return;
  const most = sdr.now.reduce((best, level, i) => level > sdr.now[best] ? i : best, 0);
  setText($("sdr-strongest"), `${(sdr.first + most * sdr.step).toFixed(1)} MHz, ${decibel(sdr.now[most])}`);
  setText($("sdr-quiet"), decibel(sdr.quiet));
  setText($("sdr-looks"), Math.round(recent.reduce((sum, row) => sum + row.looks, 0) / 3));
  [...$("sdr-heat").querySelectorAll("span")].forEach((label, i, all) => {
    setText(label, decibel(sdr.dark + (i / (all.length - 1)) * (sdr.top - sdr.dark)));
  });
  for (const chart of sdrCharts) chart.draw();
}

// Once a second is enough for this one, and only if somebody looks at it.
function drawSdrTable() {
  if (!sdr.rows.length || !$("sdr-table").closest("details").open) return;
  const perMhz = Math.round(1 / sdr.step * 10) / 10, items = [];
  for (let mhz = sdr.first; mhz < sdr.first + sdr.now.length * sdr.step; mhz++) {
    const from = Math.round((mhz - sdr.first) * perMhz), to = Math.round((mhz + 1 - sdr.first) * perMhz);
    const strongest = (levels) => decibel(Math.max(...levels.subarray(from, to)));
    items.push({ id: String(mhz), values: [`${mhz} MHz`, ...SDR_TRACES.map(([key]) => strongest(sdr[key]))] });
  }
  fillTable($("sdr-table"), items, "id", () => makeRow(["", "n", "n", "n"]),
    (row, { values }) => values.forEach((value, i) => setText(row.cells[i], value)));
}

async function followReceiver() {
  if (view === "sdr" && !sdr.paused && !document.hidden) {
    try {
      const response = await fetch(`/api/sdr?after=${sdr.rows.at(-1)?.time ?? 0}`);
      if (!response.ok) throw new Error(response.statusText);
      const answer = await response.json();
      sdr.answers = answer.answers;
      if (answer.rows.length) {
        sdr.since = Date.now();
        addRows(answer);
      }
      drawSdr();
    } catch (error) {
      if (!(error instanceof TypeError)) throw error; // the page says already that the program is gone
    }
  }
  setTimeout(followReceiver, SDR_PAUSE_MS);
}

function fillSdrLegend() {
  for (const [, label, paint] of SDR_TRACES) {
    const item = el("li");
    item.append(el("span", { class: "key line", style: `background:${color(paint)}` }), label);
    $("sdr-legend").append(item);
  }
  const stops = Array.from({ length: 11 }, (_, i) => `rgb(${partColor(i / 10)}) ${i * 10}%`);
  $("sdr-heat").append(el("i", { style: `background:linear-gradient(90deg, ${stops})` }),
    ...[0, 50, 100].map((left) => el("span", { style: `left:${left}%` })));
}
