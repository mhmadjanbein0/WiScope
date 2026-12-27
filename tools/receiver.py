"""How strong the signals in the 2.4 GHz band are, as the board's own radio hears them when it
works as a receiver (SDR).

The board sends about eight reports per second, each with a level for 512 frequencies. The page
draws every one of them as a row, so they are passed on as they are.
"""
import threading
from collections import deque

KEPT_SECONDS = 60   # what fits on the page
SILENT_SECONDS = 3


class ReceiverModel:
    """Collects reports from one thread and gives them to others."""

    def __init__(self):
        self._lock = threading.Lock()
        self._rows = deque()
        self._scale = {"first_mhz": None, "step_mhz": None, "gain": None}
        self._reported = float("-inf")
        self._answers = False

    def report(self, now, report):
        """`report` is what wiscope.sdr_report returns. No looks means that the radio gave no
        samples."""
        with self._lock:
            self._reported, self._answers = now, report["looks"] > 0
            if not self._answers:
                return
            scale = {key: report[key] for key in self._scale}
            if scale != self._scale:
                self._rows.clear()  # with another gain, the levels cannot be compared
                self._scale = scale
            if self._rows:
                now = max(now, self._rows[-1]["time"] + 1e-3)  # no two rows have the same time
            self._rows.append({"time": now, **{key: report[key] for key in (
                "looks", "clipped", "average", "strongest")}})
            while self._rows[0]["time"] < now - KEPT_SECONDS:
                self._rows.popleft()

    def snapshot(self, now, after=0):
        """Plain data for JSON: the rows that are newer than `after`, the oldest first. The levels
        are in dB below the largest possible value, one for each step from `first_mhz` on."""
        with self._lock:
            return {
                # Does the radio give samples? None: no news, so it does something else.
                "answers": self._answers if now - self._reported <= SILENT_SECONDS else None,
                **self._scale,
                "rows": [row for row in self._rows if row["time"] > after],
            }
