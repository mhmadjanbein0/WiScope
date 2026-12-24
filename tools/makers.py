"""Who made a device, from the first half of its address.

The IEEE sells address prefixes to companies. Wireshark comes with the full list, so we ask
the installed Wireshark instead of downloading or shipping our own copy.
"""
import os
import shutil
import subprocess
import threading

import wiscope


def _tshark():
    found = shutil.which("tshark")
    if found:
        return found
    try:
        folder = os.path.dirname(wiscope.find_wireshark())
    except SystemExit:
        return None
    path = os.path.join(folder, "tshark.exe" if os.name == "nt" else "tshark")
    return path if os.path.isfile(path) else None


def parse_list(lines):
    """{prefix length in bits: {prefix: name}} from lines "AA:BB:CC[:..][/bits] short long"."""
    prefixes = {}
    for line in lines:
        fields = [field.strip() for field in line.split("\t")]
        if len(fields) < 2 or not fields[0]:
            continue
        address, _, bits = fields[0].partition("/")
        try:
            digits = address.replace(":", "")
            value, bits = int(digits, 16), int(bits or 4 * len(digits))
        except ValueError:
            continue
        name = fields[2] if len(fields) > 2 and fields[2] else fields[1]
        prefixes.setdefault(bits, {})[value >> (4 * len(digits) - bits)] = name
    return prefixes


class Makers:
    def __init__(self, prefixes=None):
        self._prefixes = prefixes or {}
        self.available = prefixes is not None

    def load(self):
        """Takes a few seconds, so it runs in the background. Names appear when it is done."""
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        tshark = _tshark()
        if tshark is None:
            return
        try:
            result = subprocess.run([tshark, "-G", "manuf"], stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=60, check=True)
        except (OSError, subprocess.SubprocessError):
            return
        self._prefixes = parse_list(result.stdout.decode("utf-8", "replace").splitlines())
        self.available = bool(self._prefixes)

    def name(self, mac):
        """None if unknown, or if software made the address up."""
        if mac[0] & 0x02:
            return None
        value = int.from_bytes(mac, "big")
        for bits in sorted(self._prefixes, reverse=True):  # the most exact one first
            found = self._prefixes[bits].get(value >> (48 - bits))
            if found:
                return found
        return None
