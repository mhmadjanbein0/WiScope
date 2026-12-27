"""Tests for the capture program: python -m unittest discover tools"""
import contextlib
import io
import os
import re
import struct
import tempfile
import threading
import time
import unittest
import zlib

import wiscope

GOLDEN = os.path.join(os.path.dirname(__file__), "..", "test", "test_wire")
ACK = bytes([0xD4, 0, 0, 0, 1, 2, 3, 4, 5, 6])
# Bluetooth LE: flags, and the name "WiScope".
ADVERT = (wiscope.ADVERT_HEADER.pack(1_000_000, -70, 3, 1, bytes([0xC0, 1, 2, 3, 4, 5])) +
          b"\x02\x01\x06\x08\x09WiScope")


def golden(name):
    with open(os.path.join(GOLDEN, name)) as file:
        return bytes(int(x, 16) for x in re.findall(r"0x([0-9a-f]{2})", file.read()))


def cobs_encode(data):
    out = bytearray()
    for i, block in enumerate(data.split(b"\0")):
        while len(block) >= 254:
            out += b"\xff" + block[:254]
            block = block[254:]
        out += bytes([len(block) + 1]) + block
    return bytes(out)


def packet(kind, sequence, payload):
    body = struct.pack("<BI", kind, sequence) + payload
    return b"\0" + cobs_encode(body + struct.pack("<I", zlib.crc32(body))) + b"\0"


def frame(sequence, device_us=0, data=ACK, rate=48, flags=wiscope.SHORT_PREAMBLE):
    header = wiscope.FRAME_HEADER.pack(device_us, -42, 6, rate, flags)
    return packet(wiscope.FRAME, sequence, header + data)


def hello(sequence, device_us=0):
    return packet(wiscope.HELLO, sequence, struct.pack("<BQ", wiscope.PROTOCOL_VERSION, device_us))


def capture_of(stream, now_us=5_000_000, ble=None):
    out = io.BytesIO()
    decoder = wiscope.Decoder()
    capture = wiscope.Capture(wiscope.Output(wiscope.pcap_header(), lambda: out), ble,
                              now_us=lambda: now_us)
    for message in decoder.feed(stream):
        capture.handle(*message)
    return capture, decoder, out.getvalue()


class DecoderTest(unittest.TestCase):
    def test_packet_written_by_the_firmware(self):
        self.assertEqual(golden("golden_packet.inc"), frame(7, 1_000_000))
        self.assertEqual(list(wiscope.Decoder().feed(golden("golden_packet.inc"))),
                         [(wiscope.FRAME, 7, wiscope.FRAME_HEADER.pack(1_000_000, -42, 6, 48, 8) + ACK)])

    def test_advertisement_written_by_the_firmware(self):
        self.assertEqual(list(wiscope.Decoder().feed(golden("golden_advert.inc"))),
                         [(wiscope.ADVERT, 8, ADVERT)])

    def test_spectrum_written_by_the_firmware(self):
        payload = wiscope.SPECTRUM_HEADER.pack(1_000_000, 54) + struct.pack("<4H", 0, 1, 54, 300)
        self.assertEqual(list(wiscope.Decoder().feed(golden("golden_spectrum.inc"))),
                         [(wiscope.SPECTRUM, 9, payload)])

    def test_sdr_written_by_the_firmware(self):
        (kind, sequence, payload), = wiscope.Decoder().feed(golden("golden_sdr.inc"))
        self.assertEqual((kind, sequence), (wiscope.SDR, 10))
        self.assertEqual(wiscope.sdr_report(payload), {
            "device_us": 1_000_000, "first_mhz": 2402.0, "step_mhz": 0.15625, "gain": 20,
            "looks": 12, "clipped": 1, "average": [-127.5, -65.0, 0.0],
            "strongest": [-100.0, -45.0, 0.0]})

    def test_every_length_survives_in_small_pieces(self):
        for length in (0, 1, 230, 231, 232, 233, 234, 235, 236, 237, 238, 239, 240, 508, 4091):
            for fill in (b"\0", b"\x55"):
                stream = frame(1, data=fill * length)
                decoder = wiscope.Decoder()
                got = [m for i in range(0, len(stream), 7) for m in decoder.feed(stream[i:i + 7])]
                self.assertEqual(len(got), 1)
                self.assertEqual(got[0][2][12:], fill * length)

    def test_damage_costs_one_packet(self):
        bad = bytearray(frame(1))
        bad[12] ^= 0x10
        capture, decoder, _ = capture_of(b"boot text\r\n" + hello(0) + bad + frame(2))
        self.assertEqual((capture.frames, capture.lost, decoder.damaged), (1, 1, 2))


class CaptureTest(unittest.TestCase):
    def test_pcap_uses_the_board_timestamps(self):
        # The board says 1.0 s at hello, when the PC clock says 5.0 s.
        _, _, data = capture_of(hello(0, 1_000_000) + frame(1, 1_250_000))
        self.assertEqual(struct.unpack_from("<I", data, 20)[0], 127)
        seconds, micros, saved, original = struct.unpack_from("<IIII", data, 24)
        self.assertEqual((seconds, micros), (5, 250_000))
        self.assertEqual((saved, original), (23 + len(ACK),) * 2)
        self.assertEqual(data[40 + 23:], ACK)

    def test_pcap_says_how_the_frame_was_sent(self):
        legacy = wiscope.pcap_record(0, 0, -42, 6, ACK, 48, wiscope.SHORT_PREAMBLE)[16:]
        self.assertEqual((legacy[2], legacy[16], legacy[17]), (23, 2, 48))
        self.assertEqual(legacy[23:], ACK)
        ht = wiscope.pcap_record(0, 0, -42, 6, ACK, 7, wiscope.HT | wiscope.WIDE_40_MHZ)[16:]
        self.assertEqual((ht[2], ht[23:26]), (26, bytes([7, 1, 7])))
        self.assertEqual(ht[26:], ACK)

    def test_reset_of_the_board_is_not_counted_as_loss(self):
        capture, _, _ = capture_of(hello(0) + frame(1) + hello(0) + frame(1))
        self.assertEqual((capture.frames, capture.lost), (2, 0))

    def test_board_drops_count_from_the_start_of_the_capture(self):
        stats = [packet(wiscope.STATS, i, wiscope.STATS_BODY.pack(100, d, 6, 0, 0))
                 for i, d in ((1, 40), (2, 43))]
        capture, _, _ = capture_of(hello(0) + b"".join(stats))
        self.assertEqual((capture.board_dropped, capture.lost, capture.channel), (3, 0, 6))

    def test_bluetooth_is_counted_and_kept_out_of_the_wifi_file(self):
        stats = [packet(wiscope.STATS, i, wiscope.STATS_BODY.pack(100, 4, 0, 50, d))
                 for i, d in ((2, 10), (3, 12))]
        capture, _, data = capture_of(hello(0) + packet(wiscope.ADVERT, 1, ADVERT) + b"".join(stats))
        self.assertEqual((capture.adverts, capture.frames, capture.lost), (1, 0, 0))
        self.assertEqual((capture.board_dropped, capture.channel), (2, None))
        self.assertEqual(data, b"")

    def test_the_spectrum_goes_to_a_table(self):
        def spectrum(sequence, sweeps, *busy):
            return packet(wiscope.SPECTRUM, sequence, wiscope.SPECTRUM_HEADER.pack(1_250_000, sweeps) +
                          struct.pack("<84H", *busy, *[0] * (84 - len(busy))))
        out = io.BytesIO()
        capture = wiscope.Capture(spectrum=wiscope.Output(wiscope.spectrum_header(), lambda: out),
                                  now_us=lambda: 1_700_000_000_000_000)
        self.assertIsNone(capture.module_answers)
        for message in wiscope.Decoder().feed(hello(0) + spectrum(1, 0)):
            capture.handle(*message)
        # Nothing was measured, so there is nothing to save.
        self.assertEqual((capture.module_answers, capture.measurements, out.getvalue()), (False, 0, b""))
        for message in wiscope.Decoder().feed(spectrum(2, 54, 0, 54, 300)):
            capture.handle(*message)
        self.assertEqual((capture.module_answers, capture.measurements, capture.lost), (True, 1, 0))
        first, second = out.getvalue().decode().splitlines()
        self.assertEqual(first, "time (UTC),sweeps," + ",".join(str(mhz) for mhz in range(2400, 2484)))
        self.assertEqual(second, "2023-11-14 22:13:21.250,54,0,54,300" + ",0" * 81)

    def test_a_spectrum_is_not_a_lost_packet(self):
        spectrum = packet(wiscope.SPECTRUM, 2, wiscope.SPECTRUM_HEADER.pack(0, 54) + b"\1\0" * 84)
        capture, _, _ = capture_of(hello(0) + frame(1) + spectrum + frame(3))
        self.assertEqual((capture.frames, capture.lost), (2, 0))

    def test_bluetooth_file(self):
        out = io.BytesIO()
        ble = wiscope.Output(wiscope.ble_pcap_header(), lambda: out)
        # The board says 0.75 s at hello, when the PC clock says 5.0 s. The advertisement: 1.0 s.
        capture_of(hello(0, 750_000) + packet(wiscope.ADVERT, 1, ADVERT), ble=ble)
        data = out.getvalue()
        self.assertEqual(struct.unpack_from("<I", data, 20)[0], 201)
        seconds, micros, saved, original = struct.unpack_from("<IIII", data, 24)
        self.assertEqual((seconds, micros, saved, original), (5, 250_000, 31, 31))
        # Written by hand from the Bluetooth specification: Vol 4, part E, 7.7.65.2.
        self.assertEqual(data[40:].hex(" "), "00 00 00 01 04 3e 18 02 01 03 01 05 04 03 02 01 c0 "
                         "0c 02 01 06 08 09 57 69 53 63 6f 70 65 ba")

    def test_files_are_created_when_there_is_something_to_save(self):
        with tempfile.TemporaryDirectory() as folder:
            wifi, ble = (os.path.join(folder, "new", name) for name in ("lab.pcap", "lab-ble.pcap"))
            capture = wiscope.Capture(*wiscope.outputs(wifi))
            self.assertEqual(capture.close(wifi), "Saved nothing.")
            with open(wifi, "wb") as file:
                file.write(b"yesterday")
            capture = wiscope.Capture(*wiscope.outputs(wifi))
            for message in wiscope.Decoder().feed(hello(0) + packet(wiscope.ADVERT, 1, ADVERT)):
                capture.handle(*message)
            self.assertEqual(capture.close(wifi), f"Saved 1 advertisements to {ble}.")
            with open(wifi, "rb") as file:
                self.assertEqual(file.read(), b"yesterday")  # no Wi-Fi came, so it is still there
            self.assertEqual(os.path.getsize(ble), 24 + 16 + 31)
            with self.assertRaises(SystemExit):
                wiscope.outputs(folder)

    def test_names_of_the_files(self):
        for path in ("a/lab.pcap", "a/lab-ble.pcap", "a/lab"):
            self.assertEqual(wiscope.spectrum_path(path), "a/lab-spectrum.csv")

    def test_handshake_report(self):
        report = packet(wiscope.HANDSHAKE, 1, bytes(range(12)))
        capture, _, _ = capture_of(hello(0) + report + frame(2))
        self.assertEqual((capture.handshakes, capture.frames, capture.lost), (1, 1, 0))

    def test_a_full_disk_stops_the_capture(self):
        class Full(io.BytesIO):
            def write(self, data):
                raise OSError("No space left on device")
        capture = wiscope.Capture(wiscope.Output(wiscope.pcap_header(), Full))
        with self.assertRaises(OSError):
            for message in wiscope.Decoder().feed(hello(0) + frame(1)):
                capture.handle(*message)


class Pipe(io.BytesIO):
    """Stands for the pipe to Wireshark. It takes data only after `ready`."""

    def __init__(self, error=None):
        super().__init__()
        self.ready = threading.Event()
        self.error = error

    def write(self, data):
        self.ready.wait(5)
        if self.error and len(data) != 24:
            raise self.error
        return super().write(data)


class ViewerTest(unittest.TestCase):
    def capture(self, pipe, waiting=100):
        out = io.BytesIO()
        capture = wiscope.Capture(wiscope.Output(wiscope.pcap_header(), lambda: out),
                                  now_us=lambda: 0)
        capture.wifi.viewer = wiscope.Viewer(pipe, wiscope.pcap_header(), waiting)
        capture.wifi._open_pipe = self.fail  # it is open already
        for message in wiscope.Decoder().feed(hello(0) + frame(1) + frame(2)):
            capture.handle(*message)
        self.assertEqual(len(out.getvalue()), 24 + 2 * (16 + 23 + len(ACK)))
        return capture, out

    def wait_for(self, condition):
        end = time.monotonic() + 5
        while not condition():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.005)

    def test_the_file_does_not_wait_for_wireshark(self):
        pipe = Pipe()
        _, out = self.capture(pipe)
        self.assertEqual(pipe.getvalue(), b"")
        pipe.ready.set()  # it has started: now it gets everything from the beginning
        self.wait_for(lambda: pipe.getvalue() == out.getvalue())

    def test_wifi_and_bluetooth_get_a_window_each(self):
        pipes = [Pipe(), Pipe()]
        for pipe in pipes:
            pipe.ready.set()
        waiting = list(pipes)
        capture = wiscope.Capture(*(wiscope.Output(header, open_pipe=lambda: waiting.pop(0)) for header
                                    in (wiscope.pcap_header(), wiscope.ble_pcap_header())))
        stream = [hello(0), packet(wiscope.ADVERT, 1, ADVERT), packet(wiscope.ADVERT, 2, ADVERT)]
        for message in wiscope.Decoder().feed(b"".join(stream)):
            capture.handle(*message)
        self.assertEqual(len(waiting), 1)  # no frame yet, so no window for Wi-Fi
        for message in wiscope.Decoder().feed(frame(3)):
            capture.handle(*message)
        self.wait_for(lambda: len(pipes[0].getvalue()) == 24 + 2 * 47)
        self.wait_for(lambda: len(pipes[1].getvalue()) == 24 + 16 + 23 + len(ACK))
        self.assertEqual(pipes[0].getvalue()[:24], wiscope.ble_pcap_header())
        self.assertEqual(pipes[1].getvalue()[:24], wiscope.pcap_header())

    def test_a_window_opened_later_begins_with_the_header(self):
        pipe = Pipe()
        pipe.ready.set()
        capture = wiscope.Capture()
        decoder = wiscope.Decoder()
        for message in decoder.feed(hello(0) + frame(1)):
            capture.handle(*message)
        self.assertTrue(capture.wifi.show(lambda: pipe))
        self.assertFalse(capture.wifi.show(self.fail))  # it is open already
        for message in decoder.feed(frame(2)):
            capture.handle(*message)
        self.wait_for(lambda: len(pipe.getvalue()) == 24 + 16 + 23 + len(ACK))
        self.assertEqual(pipe.getvalue()[:24], wiscope.pcap_header())

    def test_closing_wireshark_changes_nothing_else(self):
        pipe = Pipe(BrokenPipeError())
        pipe.ready.set()
        with contextlib.redirect_stdout(io.StringIO()) as said:
            capture, _ = self.capture(pipe)
            self.wait_for(lambda: "Wireshark was closed" in said.getvalue())
        self.assertFalse(capture.wifi.viewer.open)

    def test_a_stuck_wireshark_does_not_fill_the_memory(self):
        pipe = Pipe()
        with contextlib.redirect_stdout(io.StringIO()):
            capture, _ = self.capture(pipe, waiting=1)
        self.assertFalse(capture.wifi.viewer.open)
        pipe.ready.set()


if __name__ == "__main__":
    unittest.main()
