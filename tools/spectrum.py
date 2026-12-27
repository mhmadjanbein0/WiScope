"""How busy each MHz of the 2.4 GHz band is, as an nRF24L01+ module on the board measures it.

The module only knows "there is a signal stronger than about -64 dBm right now, or not". It
looks at every MHz about 50 times per second, and the share of looks with a signal says how
busy that MHz is. It cannot tell what sent the signal: Wi-Fi, Bluetooth or a microwave oven.
"""
import threading
from collections import deque

from airmodel import HISTORY_SECONDS, time_spans
from wiscope import SPECTRUM_MHZ

SILENT_SECONDS = 3  # the board reports about once per second


class _Second:
    def __init__(self, second, channels):
        self.second = second
        self.sweeps = 0
        self.busy = [0] * channels


def _percent(entries, digits=None):
    """For each MHz, over all of these seconds. None: not measured."""
    sweeps = sum(entry.sweeps for entry in entries)
    if not sweeps:
        return None
    return [round(100 * sum(counts) / sweeps, digits)
            for counts in zip(*(entry.busy for entry in entries))]


class SpectrumModel:
    """Collects reports from one thread and gives snapshots to others."""

    def __init__(self):
        self._lock = threading.Lock()
        self._history = deque()
        self._reported = float("-inf")
        self._answers = False

    def report(self, now, sweeps, busy):
        """`busy` says for each MHz in how many of the sweeps there was a signal. No sweeps
        means that the module does not answer."""
        with self._lock:
            self._reported, self._answers = now, sweeps > 0
            if not sweeps:
                return
            if not self._history or self._history[-1].second < int(now):
                self._history.append(_Second(int(now), len(busy)))
                while self._history[0].second < int(now) - HISTORY_SECONDS:
                    self._history.popleft()
            entry = self._history[-1]
            entry.sweeps += sweeps
            entry.busy = [a + b for a, b in zip(entry.busy, busy)]

    def snapshot(self, now, seconds):
        """Plain data for JSON. All of the lists begin at `first_mhz`, with one number per MHz."""
        with self._lock:
            end = int(now)
            by_second = {entry.second: entry for entry in self._history}
            # Two seconds at least, because the reports are slightly more than one apart.
            step, spans = time_spans(self._history, end, seconds, at_least=2)
            counted = [entry for entry in self._history if end - seconds <= entry.second <= end]
            return {
                # Does the module answer? None: no news, so it is off or the board is away.
                "answers": self._answers if now - self._reported <= SILENT_SECONDS else None,
                "first_mhz": SPECTRUM_MHZ[0],
                "busy": _percent(counted, 1),
                "now": _percent([entry for entry in counted if entry.second >= end - 2], 1),
                # The busiest second of each MHz.
                "highest": [max(shares) for shares in zip(*(_percent([entry], 1)
                                                            for entry in counted))] or None,
                "step": step,  # seconds between two rows of "timeline"
                "timeline": [_percent([by_second[s] for s in range(*span) if s in by_second])
                             if span else None for span in spans],
            }
