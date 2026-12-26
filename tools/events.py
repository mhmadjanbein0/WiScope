"""What changed on the air: networks that come, go or change, and disconnected devices.

The radio is on one channel at a time, so silence alone proves nothing. Time only counts while
we listened to the channel in question.
"""
from collections import deque

from security import is_weak

MOST_EVENTS = 200
SETTLE_SECONDS = 3     # what we hear in the first seconds on a channel was there before
STEADY = 3             # announcements that must agree. A single one can be damaged
GONE_LISTENED = 3      # seconds on its channel without a beacon, of which there are 10 each
GONE_SECONDS = 20      # and this long in total
STRONG = -80           # dBm. Weaker networks are heard only now and then, new or not
MERGE_SECONDS = 10     # the same device, disconnected again: still the same event
# Leaving takes a few messages, and a restarting access point sends one or two per device.
FLOOD, FLOOD_SECONDS = 20, 10
FLOOD_PAUSE = 30       # the same flood goes on after a pause of up to this

REASONS = {  # from the 802.11 standard, table "Reason codes"
    2: "the login is no longer valid",
    3: "the sender is leaving",
    4: "the device was silent for too long",
    5: "the access point has too many devices",
    6: "the device was not logged in",
    7: "the device was not part of the network",
    8: "the device is leaving",
    14: "a checksum was wrong",
    15: "the handshake took too long, often because of a wrong password",
    16: "the key exchange took too long",
    23: "the login was refused",
}


class Watch:
    """What the log remembers about a network."""

    def __init__(self, is_new):
        self.is_new = is_new
        self.gone = False
        self.heard = 0          # announcements since it appeared
        self.listened = 0.0     # how long we had listened to its channel at the last one
        self.steady = {}        # what it announces, once several announcements agreed
        self.candidates = {}    # what it may have changed to: (value, announcements)


class EventLog:
    """Not safe for threads: the model calls it while it holds its lock."""

    def __init__(self):
        self._events = deque(maxlen=MOST_EVENTS)
        self._number = 0
        self._listened = {}     # channel: seconds since the start
        self._checked = None    # the second of the last search for networks that are gone
        self._recent = {}       # bssid: when the latest devices were disconnected
        self._open = {}         # (bssid, device), or bssid for a flood: the event that goes on
        self._last_sent = None

    def _add(self, now, kind, bssid, name, good=None, **more):
        self._number += 1
        event = {"id": self._number, "kind": kind, "time": now, "last": now, "bssid": bssid,
                 "network": name, "good": good, "old": None, "new": None, "client": None,
                 "from_network": None, "reason": None, "count": 1, **more}
        self._events.append(event)
        return event

    def listened(self, channel, seconds):
        self._listened[channel] = self._listened.get(channel, 0) + seconds

    def announced(self, now, radio_channel, bssid, network, frame, is_beacon):
        """A network described itself."""
        if network.watch is None:
            network.watch = Watch(self._listened.get(radio_channel, 0) >= SETTLE_SECONDS)
        watch = network.watch
        watch.listened = self._listened.get(network.channel, 0)
        watch.heard += 1
        if watch.heard == STEADY:
            if watch.gone or watch.is_new and network.rssi >= STRONG:
                self._add(now, "back" if watch.gone else "new", bssid, network.ssid,
                          new=network.channel)
            watch.gone = watch.is_new = False
        if not is_beacon:
            return  # an answer to somebody can differ, above all in WPS
        for what, value in (("channel", frame.ap_channel), ("name", frame.ssid),
                            ("security", frame.security), ("wps", frame.wps), ("pmf", frame.pmf)):
            old = watch.steady.get(what)
            if value is None or value == old:
                watch.candidates.pop(what, None)
                continue
            candidate, times = watch.candidates.get(what, (None, 0))
            times = times + 1 if candidate == value else 1
            watch.candidates[what] = value, times
            if times < STEADY:
                continue
            del watch.candidates[what]
            watch.steady[what] = value
            if old is not None:
                worse = {"security": is_weak(value), "wps": value is True, "pmf": value == "off"}
                self._add(now, what, bssid, old if what == "name" else network.ssid,
                          False if worse.get(what) else None, old=old, new=value)

    def look_for_gone(self, now, networks):
        """At most once per second."""
        if self._checked == int(now):
            return
        self._checked = int(now)
        for bssid, network in networks.items():
            watch = network.watch
            if (watch.heard >= STEADY and network.rssi >= STRONG and
                    now - network.seen >= GONE_SECONDS and
                    self._listened.get(network.channel, 0) - watch.listened >= GONE_LISTENED):
                watch.gone, watch.heard = True, 0
                self._add(now, "gone", bssid, network.ssid, old=network.channel)

    def disconnected(self, now, frame, network):
        """Somebody ended a connection. `network` is None if we do not know it."""
        sent = frame.transmitter, frame.sequence
        if frame.retry and sent == self._last_sent:
            return
        self._last_sent = sent
        bssid = frame.bssid
        from_network = frame.transmitter == bssid
        client = frame.receiver if from_network else frame.transmitter
        if len(self._recent) > MOST_EVENTS or len(self._open) > MOST_EVENTS:
            self._recent.clear()  # addresses can be made up without end
            self._open.clear()
        recent = self._recent.setdefault(bssid, deque(maxlen=FLOOD))
        recent.append(now)

        flood, event = self._open.get(bssid), self._open.get((bssid, client))
        name = network.ssid if network else None
        if flood is not None and now - flood["last"] <= FLOOD_PAUSE:
            flood["count"] += 1
            flood["last"] = now
            return
        if len(recent) == FLOOD and now - recent[0] <= FLOOD_SECONDS:
            # It takes the place of the single events that it began with.
            kept = [e for e in self._events if e["kind"] != "disconnect" or e["bssid"] != bssid or
                    e["last"] < recent[0]]
            self._events = deque(kept, MOST_EVENTS)
            self._open[bssid] = self._add(now, "flood", bssid, name, False, count=FLOOD)
            self._open[bssid]["time"] = recent[0]
        elif event is not None and now - event["last"] <= MERGE_SECONDS:
            event["count"] += 1
            event["last"] = now
        elif network is not None:
            self._open[bssid, client] = self._add(
                now, "disconnect", bssid, name, client=client, from_network=from_network,
                reason=REASONS.get(frame.reason))

    def rows(self, now, networks):
        """The newest first, as plain data. A client that is None means: all devices."""
        rows = []
        for event in reversed(self._events):
            network, client = networks.get(event["bssid"]), event["client"]
            # A name that we learned later is better than none.
            name = event["network"] or (network.ssid if network else None)
            rows.append(dict(event, bssid=event["bssid"].hex(":"), network=name,
                             client=None if client is None or client[0] & 1 else client.hex(":"),
                             age=max(0, round(now - event["last"]))))
        return rows
