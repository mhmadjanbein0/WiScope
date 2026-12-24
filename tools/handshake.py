"""Follows WPA2 4-way handshakes message by message.

    1  network -> device  a random number (ANonce)
    2  device -> network  its own random number (SNonce), and a proof (MIC)
    3  network -> device  the network's proof, and the group key, encrypted
    4  device -> network  done

The board only reports complete handshakes. This keeps the incomplete ones too, to show what
was heard and what was missed.
"""
from collections import deque, namedtuple

SNAP_EAPOL = b"\xaa\xaa\x03\x00\x00\x00\x88\x8e"
ATTEMPTS = 20
TIMEOUT_SECONDS = 10

Message = namedtuple("Message", "number counter nonce")


def parse_message(payload):
    """The handshake message in the body of a data frame, or None."""
    if len(payload) < 8 + 99 or payload[:8] != SNAP_EAPOL:
        return None
    eapol = payload[8:]
    info = int.from_bytes(eapol[5:7], "big")
    if eapol[1] != 3 or not info & 0x0008:  # not a key frame, or only a group key update
        return None
    from_network, has_mic = info & 0x0080, info & 0x0100
    if from_network:
        number = 3 if has_mic else 1
    elif has_mic:
        number = 2 if int.from_bytes(eapol[97:99], "big") else 4  # only message 2 has data
    else:
        return None
    return Message(number, int.from_bytes(eapol[9:17], "big"), bytes(eapol[17:49]))


class _Heard:
    """One of the four messages. It may be sent several times, each with a new counter."""

    def __init__(self, first, nonce):
        self.first = first
        self.nonce = nonce
        self.counters = set()
        self.count = 0


class _Attempt:
    def __init__(self, identity, now, bssid, client):
        self.id = identity
        self.bssid = bssid
        self.client = client
        self.started = self.latest = now
        self.heard = {}  # message number: _Heard

    def fits(self, message, now):
        """Does the message belong to this attempt, or did a new one begin?"""
        if now - self.latest > TIMEOUT_SECONDS:
            return False
        number = message.number
        if number in (1, 3):
            # The network keeps its random number for the whole attempt, also when it repeats.
            other = self.heard.get(1) or self.heard.get(3)
            if number == 1 and self.complete:
                return False
            if other is not None:
                return other.nonce == message.nonce
            return number == 3 and 4 not in self.heard
        # An answer repeats the counter of the message it answers.
        question = self.heard.get(number - 1) or self.heard.get(number)
        if question is not None:
            return message.counter in question.counters
        return not any(n > number for n in self.heard)

    def add(self, message, now, sent):
        heard = self.heard.setdefault(message.number, _Heard(sent, message.nonce))
        heard.counters.add(message.counter)
        heard.count += 1
        self.latest = now

    @property
    def complete(self):
        return len(self.heard) == 4


class Handshakes:
    def __init__(self):
        self.complete = 0
        self._attempts = deque(maxlen=ATTEMPTS)
        self._count = 0

    def observe(self, now, bssid, client, message, sent):
        """`sent` is when the message was on the air, in seconds of the board's clock. Several
        messages reach the computer at once, so `now` is too coarse for the time between them."""
        attempt = next((a for a in reversed(self._attempts)
                        if a.client == client and a.bssid == bssid), None)
        if attempt is None or not attempt.fits(message, now):
            self._count += 1
            attempt = _Attempt(self._count, now, bssid, client)
            self._attempts.append(attempt)
        was_complete = attempt.complete
        attempt.add(message, now, sent)
        if attempt.complete and not was_complete:
            self.complete += 1

    def rows(self, now):
        """Newest first, as plain data."""
        return [{"id": a.id, "bssid": a.bssid.hex(":"), "client": a.client.hex(":"),
                 "age": max(0, round(now - a.started)), "complete": a.complete,
                 "messages": [self._message(a, number) for number in range(1, 5)]}
                for a in reversed(self._attempts)]

    @staticmethod
    def _message(attempt, number):
        if number not in attempt.heard:
            return None
        heard = attempt.heard[number]
        begin = min(h.first for h in attempt.heard.values())
        return {"ms": round((heard.first - begin) * 1000), "count": heard.count,
                # Message 4 has no random number of its own.
                "nonce": heard.nonce[:8].hex() if any(heard.nonce) and number < 4 else None}
