// The report: one moment, frozen. The browser turns it into a PDF.
"use strict";

const MOST_ROWS = 15;

let state = null;
let selected = null; // BSSID
let versions = null;

function select() {} // nothing to choose here

function fillRows(id, items, cells, thing) {
  const table = $(id);
  table.tBodies[0].replaceChildren(...items.slice(0, MOST_ROWS).map((item) => {
    const row = el("tr", item.bssid === selected && id === "networks" ? { class: "selected" } : {});
    for (const [text, kind] of cells(item)) row.append(el("td", kind ? { class: kind, dir: "auto" } : {}, text));
    return row;
  }));
  const left = items.length - MOST_ROWS;
  table.nextElementSibling.textContent = left > 0 ? `And ${left} more ${thing}.`
    : items.length ? "" : `No ${thing} heard.`;
}

function draw() {
  state = $("hide").checked ? versions.hidden : versions.shown;
  const network = state.networks.find((n) => n.number === versions.network);
  selected = network?.bssid ?? null;

  const when = new Date(versions.time * 1000);
  const listened = state.channels.filter((c) => c.listened >= 0.2);
  $("title").textContent = network ? `Wi-Fi report: ${nameOf(network)}` : "Wi-Fi report: all networks";
  $("about").textContent = [
    when.toLocaleString("en-GB", { dateStyle: "long", timeStyle: "short" }),
    `the last ${seconds / 60 === 1 ? "minute" : `${seconds / 60} minutes`}`,
    listened.length === 1 ? `channel ${listened[0].channel}` : `${listened.length} channels`,
  ].join(" · ");
  // Browsers suggest the title as the name of the file.
  const two = (n) => String(n).padStart(2, "0");
  document.title = `WiScope report ${when.getFullYear()}-${two(when.getMonth() + 1)}-${two(when.getDate())} ${two(when.getHours())}-${two(when.getMinutes())}`;

  $("summary").replaceChildren(...state.summary.map(({ good, text }) =>
    el("li", { dir: "auto", ...(good === null ? {} : { class: good ? "good" : "bad" }) }, text)));

  const devices = state.clients.filter((c) => !network || c.bssid === selected)
    .sort((a, b) => b.sent + b.received - a.sent - a.received || a.number - b.number);
  fillRows("devices", devices, (c) => [[deviceName(c), "name"], [c.network ?? c.bssid, "name"],
    [number(c.sent), "n"], [number(c.received), "n"],
    [c.sent + c.received ? size((c.sent + c.received) * FULL_FRAME_BYTES) : "–", "n"], [repeated(c), "n"]], "devices");
  fillRows("networks", [...state.networks].sort((a, b) => b.rssi - a.rssi), (n) => [[nameOf(n), "name"],
    [`${n.rssi} dBm`, "n"], [n.channel, "n"], [n.secondary ? "40 MHz" : "20 MHz", "n"], [n.security],
    [n.maker ?? "–", "name"], [n.bssid]], "networks");
  for (const chart of charts) chart.draw();
}

const wanted = new URLSearchParams(location.search);
const seconds = Number(wanted.get("seconds")) || 60;
const charts = [new MapChart(), new TimelineChart(), new BusyChart(), new DeviceChart()];
fillLegends();

async function load() {
  try {
    const response = await fetch(`/api/report?${new URLSearchParams({ seconds, network: wanted.get("network") ?? "" })}`);
    versions = await response.json();
    if (!response.ok) throw new Error(versions.error);
  } catch (error) {
    $("problem").hidden = false;
    $("problem").textContent = `The report could not be made: ${error.message}. Is the dashboard program running?`;
    $("bar").hidden = true;
    return;
  }
  document.querySelector("main").hidden = false;
  draw();
}

$("hide").addEventListener("change", draw);
$("print").addEventListener("click", () => print());
load();
