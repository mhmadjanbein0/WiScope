"""How long frames keep a channel busy.

Two sources: the length and speed of each frame we heard, and the reservations that frames
carry. Before sending fast data, devices agree on "the channel is taken for the next N
microseconds" with slow, easy to hear control frames (RTS and CTS). So the channel counts as
busy even when the data itself was too fast for our radio.
"""
from math import ceil

from wiscope import HT, SHORT_GUARD, SHORT_PREAMBLE, WIDE_40_MHZ

FCS_LEN = 4
CCK_RATES = (2, 4, 11, 22)  # 802.11b, in units of 500 kbit/s
# Data bits per symbol for MCS 0-7 with one spatial stream.
HT20_BITS = (26, 52, 78, 104, 156, 208, 234, 260)
HT40_BITS = (54, 108, 162, 216, 324, 432, 486, 540)
MAX_RESERVATION_US = 32767

RTS, CTS, ACK, BLOCK_ACK, CF_END = 11, 12, 13, 9, 14


def airtime_us(length, rate, flags):
    """Time on the air of `length` bytes, or None if we do not know how they were sent."""
    if flags & HT:
        if rate > 31:
            return None
        streams = rate // 8 + 1
        per_symbol = (HT40_BITS if flags & WIDE_40_MHZ else HT20_BITS)[rate % 8] * streams
        symbols = ceil((22 + 8 * length) / per_symbol)
        return 32 + 4 * streams + symbols * (3.6 if flags & SHORT_GUARD else 4)
    if rate == 0:
        return None
    if rate in CCK_RATES:
        return (96 if flags & SHORT_PREAMBLE else 192) + 16 * length / rate
    return 20 + 4 * ceil((22 + 8 * length) / (2 * rate))


class ChannelClock:
    """Adds up busy time without counting any moment twice.

    Frames come in order, each with the time at which it began.
    """

    def __init__(self):
        self._until = 0.0         # everything before this is already counted
        self._start = None        # of the latest transmission
        self._length = 0
        self._sender = None
        self._request = None      # an RTS that waits for its answer: (start, end, sender)

    def add(self, start, length, rate, flags, frame):
        """Returns the busy microseconds that this frame adds. Less than 0: it ended a
        reservation early."""
        if self._start is None or start < self._start - 1_000_000:  # first frame, or a reset
            self._until, self._request = start, None
        length += FCS_LEN
        if start == self._start and frame.transmitter == self._sender:
            length += self._length  # several frames sent as one transmission
        self._start, self._length, self._sender = start, length, frame.transmitter
        duration = airtime_us(length, rate, flags)
        if duration is None:
            return 0
        begin, end = start, start + duration
        control = frame.subtype if frame.kind == 1 else None

        if control == CF_END:
            change = end - self._until
            self._until = end
            return change
        if control == RTS:
            # Only a request. It counts when somebody answers it.
            self._request = (start, end + frame.duration, frame.transmitter)
        else:
            end += frame.duration
            if self._request:
                asked, expires, sender = self._request
                if start > expires:
                    self._request = None
                elif control in (CTS, ACK, BLOCK_ACK) and frame.receiver == sender:
                    begin, self._request = asked, None
        busy = max(0.0, end - max(begin, self._until))
        self._until = max(self._until, end)
        return busy
