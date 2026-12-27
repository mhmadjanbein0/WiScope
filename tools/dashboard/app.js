// WiScope dashboard: asks the program for its state once a second and draws it.
// The charts are in charts.js.
"use strict";

let state = null;
let selected = null; // BSSID
let selectedBle = null; // number of a Bluetooth device
let seconds = 60;
let hide = false; // names and addresses
let chosenAttempt = null; // null: always show the newest handshake
const ALARM_SECONDS = 60; // how long a flood of disconnect messages stays on top of the page
let view = "wifi"; // the screen: "wifi", "ble" or "sdr". "band": the replay of a spectrum alone
let turns = false; // do Wi-Fi and Bluetooth share the radio?
let tuningUntil = 0; // after a choice, ignore older answers about the radio

// ---- Usage ----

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

// ---- Security and events ----

function drawChecks() {
  const network = state.networks.find((n) => n.bssid === selected);
  $("checks-hint").hidden = Boolean(network);
  $("checks").hidden = !network;
  const text = JSON.stringify(network?.checks);
  if (!network || $("checks").dataset.shown === text) return;
  $("checks").dataset.shown = text;
  $("checks").replaceChildren(...network.checks.map(({ title, good, text }) => {
    const row = el("li", { class: good === null ? "unknown" : good ? "good" : "bad" });
    row.append(el("strong", {}, title), el("p", {}, text));
    return row;
  }));
}

function describe(event) {
  const network = event.network ?? (state.hidden ? event.bssid : `Hidden network (${event.bssid.slice(-5)})`);
  const device = state.clients.find((c) => c.mac === event.client);
  const who = event.client === null ? "all devices" : device ? deviceName(device) : event.client;
  const times = event.count > 1 ? ` (${number(event.count)} messages)` : "";
  const why = event.reason ? `. Reason: ${event.reason}` : "";
  const onOff = (value) => value ? "on" : "off";
  switch (event.kind) {
    case "new": return `${network} appeared on channel ${event.new}`;
    case "back": return `${network} is back, on channel ${event.new}`;
    case "gone": return `${network} is no longer heard on channel ${event.old}. It was switched off, moved to another channel, or is too far away`;
    case "channel": return `${network} moved from channel ${event.old} to ${event.new}`;
    case "name": return `${event.old ?? "A network"} is now called ${event.new ?? "something else"}`;
    case "security": return `${network} changed its security from ${event.old} to ${event.new}`;
    case "wps": return `${network} switched WPS ${onOff(event.new)}`;
    case "pmf": return `${network} changed its protection of disconnect messages (PMF) from ${event.old} to ${event.new}`;
    case "disconnect": return event.from_network ? `${network} disconnected ${who}${times}${why}` : `${who} left ${network}${times}${why}`;
    case "flood": return `${number(event.count)} messages that disconnect devices from ${network}, in a short time. Somebody may be attacking it, or the access point is faulty. The sender's address can be faked`;
    default: return event.kind;
  }
}

function drawEvents() {
  const events = state.events.filter((e) => !selected || e.bssid === selected).map((e) => ({ ...e, id: String(e.id) }));
  fillTable($("events"), events, "id", () => {
    const row = makeRow(["", "event"]);
    row.cells[1].dir = "auto";
    return row;
  }, (row, event) => {
    setText(row.cells[0], new Date(event.time * 1000).toLocaleTimeString("en-GB"));
    setText(row.cells[1], describe(event));
    row.cells[1].classList.toggle("bad", event.good === false);
  });
  $("events").hidden = !events.length;
  $("events").closest(".card").querySelector(".empty").hidden = events.length > 0;

  const flood = state.events.find((e) => e.kind === "flood" && e.age < ALARM_SECONDS);
  $("alarm").hidden = !flood;
  if (flood) setText($("alarm"), `${describe(flood)}.`);
}

// ---- Tables ----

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
    const row = makeRow(["", "", "n", "n", "", "", "", "n", "", "mac", "n"]);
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
    setText(row.cells[5], n.wps ? "On" : "Off");
    row.cells[5].classList.toggle("weak-security", n.wps);
    setText(row.cells[6], { off: "Off", optional: "Optional", required: "Required" }[n.pmf] ?? "–");
    setText(row.cells[7], n.clients);
    setText(row.cells[8], n.maker ?? "–");
    setText(row.cells[9], n.bssid);
    setText(row.cells[10], n.age < 5 ? "now" : ago(n.age));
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

// ---- Bluetooth ----

const ADDRESS_KINDS = {
  public: ["Fixed", "Given by the maker, and never changes"],
  static: ["Random, stays", "Made up by the device, and kept at least until it restarts"],
  resolvable: ["Private, changes", "Changes every few minutes. Only devices it was paired with recognize it"],
  "non-resolvable": ["Private, changes", "Made up, and tells nobody who it is"],
};

// What a device says besides its name, company and type.
function alsoSays(device) {
  const beacon = device.beacon ?? {};
  const parts = [device.format];
  if (beacon.url) parts.push(beacon.url);
  if (beacon.uuid) parts.push(`${beacon.uuid}, ${beacon.major}/${beacon.minor}`);
  if (beacon.namespace) parts.push(`${beacon.namespace}/${beacon.instance}`);
  if (beacon.battery_mv) parts.push(`battery ${(beacon.battery_mv / 1000).toFixed(2)} V`);
  if ((beacon.temperature_c ?? null) !== null) parts.push(`${beacon.temperature_c} °C`);
  for (const service of device.services) {
    // These two are the format itself, so they would say the same thing twice.
    if (device.format && ["feaa", "fe2c"].includes(service.uuid)) continue;
    parts.push(service.name ?? `service ${service.uuid}`);
  }
  return parts.filter(Boolean).join(", ") || "–";
}

function drawBluetooth() {
  const { devices, rate } = state.bluetooth;
  if (!devices.some((d) => d.number === selectedBle)) selectedBle = null;
  setText($("t-ble-devices"), devices.length);
  setText($("t-ble-rate"), number(Math.round(rate)));
  setText($("t-adverts"), number(state.totals.adverts));
  setText($("t-ble-lost"), lostText());
  setText($("ble-count"), devices.length || "");
  const rows = devices.map((d) => ({ ...d, id: String(d.number) })).sort(byStrength("id"));
  fillTable($("ble-devices"), rows, "id", (d) => {
    const row = makeRow(["", "", "", "", "says", "mac", "", "n", "n"]);
    row.cells[0].append(el("button", { type: "button", dir: "auto" }));
    signalCell(row.cells[1]);
    row.addEventListener("click", () => selectBle(selectedBle === d.number ? null : d.number));
    return row;
  }, (row, d) => {
    const name = row.cells[0].firstChild;
    // The company and the address have columns of their own.
    setText(name, state.hidden ? bleName(d) : d.name ?? "No name");
    name.title = bleName(d);
    name.setAttribute("aria-pressed", d.number === selectedBle);
    name.classList.toggle("unnamed", d.name === null && !state.hidden);
    updateSignal(row.cells[1], d.rssi);
    setText(row.cells[2], d.company ?? (d.company_id === null ? "–" : `Number ${d.company_id}`));
    setText(row.cells[3], d.type ?? "–");
    setText(row.cells[4], alsoSays(d));
    row.cells[4].title = alsoSays(d);
    setText(row.cells[5], d.address);
    const [kind, meaning] = ADDRESS_KINDS[d.address_type] ?? ["Unknown", ""];
    setText(row.cells[6], kind);
    row.cells[6].title = meaning;
    setText(row.cells[7], number(d.adverts));
    setText(row.cells[8], d.age < 5 ? "now" : ago(d.age));
    row.classList.toggle("selected", d.number === selectedBle);
    row.classList.toggle("old", d.age > FRESH_SECONDS);
  });
  $("ble-devices").closest(".card").querySelector(".empty").hidden = devices.length > 0;
}

function selectBle(number) {
  selectedBle = number;
  draw();
}

// ---- The whole band ----

function drawBand() {
  const { answers, busy, first_mhz: first } = state.spectrum;
  // It belongs to the Wi-Fi screen, but a replay may have no such screen.
  const shown = state.tuning.spectrum && (view === "wifi" || !state.tuning.available);
  $("band").hidden = !shown;
  if (!shown) return;
  const waiting = answers === null && !busy;
  $("band-hint").hidden = answers !== false && !waiting;
  setText($("band-hint"), waiting ? (state.status.state === "ended" ? "Nothing was measured in this time." : "Waiting for the first measurement.")
    : "The nRF24L01+ module does not answer. Is it connected? VCC to 3V3 (never 5 V), GND to GND, CE to 9, CSN to 10, MOSI to 11, SCK to 12, MISO to 13.");
  $("scope").hidden = !busy;
  if (busy) {
    const { now, step } = state.spectrum, most = now && Math.max(...now);
    setText($("band-busiest"), most ? `${first + now.indexOf(most)} MHz, ${most}%` : now ? "nothing" : "–");
    setText($("band-range"), `${first} to ${first + busy.length - 1} MHz`);
    setText($("band-step"), `${step} s`);
    HEAT_LABELS.forEach((part, i) => setText($("heat").children[i + 1], `${part * bandTop()}%`));
  }
  $("band-table").closest("details").hidden = !busy;
  const rows = (busy ?? []).map((share, i) => ({ id: String(first + i), share }));
  fillTable($("band-table"), rows, "id", () => makeRow(["", "n", ""]), (row, { id, share }) => {
    setText(row.cells[0], `${id} MHz`);
    setText(row.cells[1], `${share}%`);
    setText(row.cells[2], networksAt(Number(id)).map(nameOf).join(", ") || "–");
  });
}

// ---- Page ----

const charts = [new MapChart(), new TimelineChart(), new ActivityChart(), new BusyChart(), new DeviceChart(), new SignalChart(),
  new SpectrumChart(), new WaterfallChart()];

function lostText() {
  const lost = state.totals.lost_on_board + state.totals.lost_on_usb;
  return lost ? `${number(lost)} lost on the way` : "none lost";
}

// The radio decides which screens there are, and it may have been told by another window.
function followRadio(listen) {
  if (listen === "both") {
    turns = true;
    if (view !== "ble") view = "wifi";
  } else {
    if (listen !== "sdr") turns = false; // coming back from SDR, they share again
    view = listen ?? "band";
  }
}

function showParts() {
  const { available } = state.tuning, analyzer = view === "wifi" || view === "ble";
  $("view").hidden = view === "band";
  $("view").disabled = !available;
  if (view !== "band") document.querySelector(`#view [value=${view}]`).checked = true;
  for (const part of document.querySelectorAll(".wifi, .ble, .sdr, .band")) part.hidden = !part.classList.contains(view);
  $("turns").hidden = !available || !analyzer;
  $("turns").firstChild.checked = turns;
  setText($("turns").lastChild, `Also listen to ${view === "ble" ? "Wi-Fi" : "Bluetooth"}`);
  $("measure").hidden = !available || view !== "wifi";
  $("both-hint").hidden = !turns || !analyzer;
}

// Each screen needs the radio for itself, unless Wi-Fi and Bluetooth take turns.
function show(wanted, share = turns) {
  view = wanted;
  turns = share;
  const listen = view !== "sdr" && turns ? "both" : view;
  $("tooltip").hidden = true;
  sdr.since = Date.now();
  if (state) draw(true);
  if (listen !== state?.tuning.listen) setRadio("listen", listen);
}

function draw(chosen = false) {
  const { status, tuning, totals } = state;
  if (!chosen && Date.now() > tuningUntil) followRadio(tuning.listen);
  const channelText = tuning.locked ? `staying on channel ${tuning.locked}` : `on channel ${tuning.channel ?? "–"}`;
  const place = { wifi: channelText, ble: "listening to Bluetooth", both: `Bluetooth and Wi-Fi ${channelText}`, sdr: "working as a receiver" }[tuning.listen];
  setStatus(status.state, status.state === "live" ? `Board connected, ${place}` : status.message);

  setText($("t-networks"), freshNetworks().length);
  setText($("t-clients"), state.clients.filter((c) => c.age <= 300).length);
  setText($("t-rate"), number(Math.round(state.rate)));
  setText($("t-handshakes"), state.handshakes.complete);
  setText($("t-frames"), number(totals.frames));
  setText($("t-lost"), lostText());

  const channel = $("channel");
  channel.disabled = !tuning.available;
  if (Date.now() > tuningUntil && document.activeElement !== channel) channel.value = tuning.locked ?? "";
  if (Date.now() > tuningUntil) {
    $("measure").firstChild.checked = tuning.spectrum;
    $("gain").value = tuning.gain ?? 20;
    setText($("gain-shown"), $("gain").value);
  }
  showParts();
  $("wireshark").title = tuning.available ? "Shows everything from now on, live" : "Opens the file that is playing";

  const network = state.networks.find((n) => n.bssid === selected);
  if (!network) selected = null;
  $("selection").hidden = !network || view !== "wifi";
  if (network) {
    setText($("selection").firstElementChild, nameOf(network));
    setText($("stay"), `Stay on channel ${network.channel}`);
    $("stay").hidden = !tuning.available || tuning.locked === network.channel;
  }
  drawChecks();
  drawEvents();
  drawTables();
  drawUsage();
  drawHandshake();
  drawBluetooth();
  drawBand();
  drawSdrTable();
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

function tune(channel) {
  $("channel").value = channel ?? "";
  return setRadio("channel", channel);
}

async function setRadio(what, value) { // what: "channel", "listen", "gain" or "spectrum"
  tuningUntil = Date.now() + 1500;
  try {
    await fetch(`/api/${what}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ [what]: value }),
    });
  } catch { /* the next refresh shows that the program is gone */ }
  refresh();
}

async function openWireshark() {
  const said = $("wireshark-said");
  let failed = null;
  $("wireshark").disabled = true;
  setText(said, "Wireshark is starting. This takes a few seconds.");
  try {
    const response = await fetch("/api/wireshark", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ wireshark: true }),
    });
    const { opened, error } = await response.json();
    failed = error;
    if (!error && !opened) setText(said, "Wireshark is open already.");
  } catch {
    failed = "The dashboard program is not running.";
  }
  if (failed) setText(said, failed);
  setTimeout(() => {
    if (!failed) setText(said, ""); // a problem stays until the next try
    $("wireshark").disabled = false;
  }, 6000);
}

let asked = 0;
async function refresh() {
  const mine = ++asked;
  try {
    const response = await fetch(`/api/state?seconds=${seconds}${hide ? "&hide=1" : ""}`);
    if (!response.ok) throw new Error(response.statusText);
    const answer = await response.json();
    if (mine !== asked) return; // a newer request is on its way
    // Hiding changes the addresses, but not the numbers.
    const number = state?.networks.find((n) => n.bssid === selected)?.number;
    selected = answer.networks.find((n) => n.number === number)?.bssid ?? null;
    state = answer;
    document.body.classList.remove("offline");
  } catch {
    if (mine === asked) setStatus("offline", "The dashboard program is not running. The page shows the last data.");
    return;
  }
  draw();
}

for (let c = 1; c <= 13; c++) $("channel").append(el("option", { value: c }, `Stay on channel ${c}`));
fillLegends();
fillSdrLegend();
$("channel").addEventListener("change", (event) => tune(event.target.value ? Number(event.target.value) : null));
$("view").addEventListener("change", (event) => show(event.target.value));
$("turns").addEventListener("change", (event) => show(view, event.target.checked));
$("gain").addEventListener("input", (event) => {
  tuningUntil = Date.now() + 1500;
  setText($("gain-shown"), event.target.value);
});
$("gain").addEventListener("change", (event) => setRadio("gain", Number(event.target.value)));
$("sdr-pause").addEventListener("click", () => {
  sdr.paused = !sdr.paused;
  $("sdr-pause").setAttribute("aria-pressed", sdr.paused);
  sdr.since = Date.now();
  setText($("sdr-pause"), sdr.paused ? "Go on" : "Pause");
});
$("measure").addEventListener("change", (event) => setRadio("spectrum", event.target.checked));
$("range").addEventListener("change", (event) => { seconds = Number(event.target.value); refresh(); });
$("hide").addEventListener("change", (event) => { hide = event.target.checked; refresh(); });
$("report").addEventListener("click", () => {
  const network = state?.networks.find((n) => n.bssid === selected);
  open(`/report?seconds=${seconds}${network ? `&network=${network.number}` : ""}`);
});
$("wireshark").addEventListener("click", openWireshark);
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
followReceiver();
