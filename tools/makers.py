"""Names for numbers: who made a device, and what a Bluetooth device says it is.

The IEEE sells address prefixes to companies, and the Bluetooth SIG gives numbers to companies,
services and kinds of devices. Wireshark comes with the full lists, so we ask the installed
Wireshark instead of downloading or shipping our own copy.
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


def _ask_wireshark(table, start=""):
    """The lines of one of its tables that begin with `start`. Empty if that is not possible.

    One table has more than a million lines. Taking them one by one lets the thread that
    reads the board go on in between."""
    tshark = _tshark()
    if tshark is None:
        return []
    start = start.encode()
    try:
        with subprocess.Popen([tshark, "-G", table], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as process:
            timer = threading.Timer(60, process.kill)
            timer.start()
            try:
                lines = [line.decode("utf-8", "replace").rstrip("\r\n")
                         for line in process.stdout if line.startswith(start)]
            finally:
                timer.cancel()
    except OSError:
        return []
    return lines if process.returncode == 0 else []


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
        self._prefixes = parse_list(_ask_wireshark("manuf"))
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


BLUETOOTH_FIELDS = "btcommon.eir_ad.entry."


def parse_values(lines):
    """{field: {number: name}} from lines "V  btcommon.eir_ad.entry.<field>  number  name"."""
    tables = {"company_id": {}, "uuid_16": {}, "appearance": {}}
    for line in lines:
        fields = line.split("\t")
        if len(fields) == 4 and fields[0] == "V" and fields[1].startswith(BLUETOOTH_FIELDS):
            table = tables.get(fields[1][len(BLUETOOTH_FIELDS):])
            if table is not None:
                try:
                    table[int(fields[2], 0)] = fields[3].strip()
                except ValueError:
                    continue
    return tables


class BluetoothNames:
    def __init__(self, tables=None):
        self._tables = tables or parse_values([])
        self.available = self._asked = tables is not None

    def load(self):
        """In the background, like Makers. Only the first call does anything."""
        if self._asked:
            return
        self._asked = True
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        self._tables = parse_values(_ask_wireshark("values", "V\t" + BLUETOOTH_FIELDS))
        self.available = bool(self._tables["company_id"])

    def company(self, number):
        return self._tables["company_id"].get(number)

    def service(self, number):
        return self._tables["uuid_16"].get(number)

    def appearance(self, number):
        """The lowest 6 bits are the exact kind. If it is not in the list, name the group."""
        if number < 64:
            return None  # "Unknown"
        names = self._tables["appearance"]
        return names.get(number) or names.get(number & ~63)
