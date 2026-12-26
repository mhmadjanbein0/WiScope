"""The report: a copy of the state without names and addresses, and a summary in sentences."""
import copy

import security

FULL_FRAME_BYTES = 1500
FEW_FRAMES = 50  # below this, a percentage says nothing

def _letters(number):
    """1: A, 26: Z, 27: AA"""
    text = ""
    while number:
        number, rest = divmod(number - 1, 26)
        text = chr(65 + rest) + text
    return text


def hide(state):
    """A copy that names networks and devices by letters and numbers. Networks with the same
    name get the same letter, because they usually belong together."""
    state = copy.deepcopy(state)
    letters = {}
    for network in sorted(state["networks"], key=lambda n: n["number"]):
        if network["ssid"] is not None:
            letters.setdefault(network["ssid"], f"Network {_letters(network['number'])}")
    networks = {n["bssid"]: f"Access point {n['number']}" for n in state["networks"]}
    devices = {c["mac"]: f"Device {c['number']}" for c in state["clients"]}
    for row in (state["networks"] + state["clients"] + state["handshakes"]["attempts"] +
                state["events"]):
        row["bssid"] = networks.get(row["bssid"], "Unknown network")
    for network in state["networks"]:
        network["ssid"] = letters.get(network["ssid"])
    for client in state["clients"]:
        client["mac"] = devices[client["mac"]]
        client["network"] = letters.get(client["network"])
    for attempt in state["handshakes"]["attempts"]:
        attempt["client"] = devices.get(attempt["client"], "Unknown device")
    for event in state["events"]:
        event["network"] = letters.get(event["network"])
        event["client"] = event["client"] and devices.get(event["client"], "Unknown device")
        if event["kind"] == "name":
            event["old"] = letters.get(event["old"])
            event["new"] = letters.get(event["new"])
    for device in state["bluetooth"]["devices"]:  # what a beacon says can name a place
        device["address"] = f"Bluetooth device {device['number']}"
        device["name"] = device["beacon"] = None
    state["hidden"] = True
    return state


def device_name(client, hidden):
    if hidden or not client["randomized"] and not client["maker"]:
        return client["mac"]
    return f"{client['maker'] or 'Private address'} ({client['mac'][-5:]})"


def _count(number, thing):
    return f"{number:,} {thing}{'' if number == 1 else 's'}"


def _size(frames):
    megabytes = frames * FULL_FRAME_BYTES / 1e6
    return f"{megabytes:,.0f} MB" if megabytes >= 10 else f"{megabytes:.1f} MB"


def _time(seconds):
    return f"{seconds // 60} minutes" if seconds >= 120 else f"{round(seconds)} seconds"


def summary(state, number=None):
    """The most important findings, as [{"good": True, False or None, "text": ...}]. With the
    number of a network it is about that one, otherwise about everything that was heard."""
    lines = []

    def say(text, good=None):
        lines.append({"good": good, "text": text})

    network = next((n for n in state["networks"] if n["number"] == number), None)
    heard = [c for c in state["channels"] if c["listened"] >= 0.2]
    clients = [c for c in state["clients"] if network is None or c["bssid"] == network["bssid"]]

    if network:
        name = network["ssid"] or "This hidden network"
        good, meaning = security.SECURITY.get(network["security"], security.UNKNOWN)
        say(f"{name} {meaning}.", good)
        for finding in security.check(network)[1:]:
            if finding["good"] is False:
                say(f"{finding['title']}. {finding['text']}", False)
    else:
        say(f"{_count(len(state['networks']), 'network')} heard near the board.")
        weak = [n for n in state["networks"] if security.is_weak(n["security"])]
        if weak:
            names = ", ".join(sorted({n["ssid"] or "a hidden network" for n in weak}))
            say(f"No protection, or an outdated one: {names}.", False)

    floods = [e for e in state["events"] if e["kind"] == "flood" and
              (network is None or e["bssid"] == network["bssid"])]
    if floods:
        say(f"{_count(sum(e['count'] for e in floods), 'message')} that disconnect devices came in "
            "a short time. Somebody may be attacking the network, or an access point is faulty.",
            False)

    active = sorted((c for c in clients if c["sent"] + c["received"]),
                    key=lambda c: -c["sent"] - c["received"])
    total = sum(c["sent"] + c["received"] for c in active)
    if active:
        text = f"{_count(len(active), 'device')} exchanged data, roughly {_size(total)} or less."
        if len(active) > 1:
            most = active[0]["sent"] + active[0]["received"]
            text += (f" The busiest, {device_name(active[0], state.get('hidden'))}, made up "
                     f"{100 * most / total:.0f}% of it.")
        say(text)
    else:
        say("No device exchanged data in this time, as far as the board could hear.")

    channels = [c for c in heard if c["busy"] is not None and
                (network is None or c["channel"] == network["channel"])]
    if channels:
        channel = max(channels, key=lambda c: c["busy"])
        text = f"Channel {channel['channel']} was busy at least {channel['busy']:.0f}% of the time"
        if channel["busy"] >= 50:
            say(f"{text}. That is a lot, and devices often have to wait.", False)
        else:
            say(f"{text}{', more than any other' if len(channels) > 1 else ''}.")

    seen, repeated = (sum(c[key] for c in clients) for key in ("seen", "repeated"))
    if seen >= FEW_FRAMES and repeated:  # none does not prove that all is well
        say(f"At least {100 * repeated / seen:.1f}% of the data frames "
            "had to be sent again. The real share can be much higher.")

    attempts = [a for a in state["handshakes"]["attempts"]
                if network is None or a["bssid"] == network["bssid"]]
    if attempts:
        complete = sum(a["complete"] for a in attempts)
        say(f"{_count(len(attempts), 'handshake')} heard, {complete} of them complete. That is "
            "how a device joins.")

    if network and network["rssi"] <= -80:
        say(f"The signal was weak where the board was ({network['rssi']} dBm), so it missed a "
            "part of the traffic.", False)
    if len(heard) > 1:
        own = next((c for c in heard if network and c["channel"] == network["channel"]), None)
        where = f" It spent {_time(own['listened'])} on channel {own['channel']}." if own else ""
        say(f"The radio went through {len(heard)} channels, so the counts are incomplete.{where}",
            False)
    lost = state["totals"]["lost_on_board"] + state["totals"]["lost_on_usb"]
    if lost:
        say(f"{_count(lost, 'frame')} got lost between the board and the computer.")
    return lines
