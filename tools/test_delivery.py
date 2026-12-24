"""Tests for what block acks say about deliveries: python -m unittest discover tools"""
import unittest

import airmodel
from test_dashboard import AP, PHONE, beacon, block_ack, data_up, eapol, element, qos_up


class RepeatTest(unittest.TestCase):
    def add(self, stream, first, bits):
        numbers = [(first + i) & 0xFFF for i in range(64) if bits >> i & 1]
        return self.count(stream, numbers, first)

    def count(self, stream, *args, **more):
        """(new frames, frames that were sent again)"""
        before = stream.repeated
        return stream.add(*args, **more), stream.repeated - before

    def test_a_gap_that_is_filled_later_was_sent_again(self):
        stream = airmodel.Stream()
        self.add(stream, 100, 0b1)
        self.assertEqual(self.add(stream, 101, 0b1101), (4, 0))   # 102 is missing
        self.assertEqual(stream.seen, 4)
        self.assertEqual(self.add(stream, 101, 0b1101), (0, 0))   # still
        self.assertEqual(self.add(stream, 102, 0b1111), (1, 1))   # it arrived, and 105 is new
        self.assertEqual(self.add(stream, 102, 0b1111), (0, 0))   # counted only once
        self.assertEqual(stream.seen, 6)

    def test_the_end_of_a_block_ack_is_not_a_gap(self):
        stream = airmodel.Stream()
        self.add(stream, 100, 0b1)
        self.add(stream, 100, 0b11)  # 102 and later: maybe never sent so far
        self.assertEqual(self.add(stream, 100, 0b1111), (2, 0))

    def test_a_missed_block_ack_is_not_a_gap(self):
        stream = airmodel.Stream()
        self.add(stream, 100, 0b1)
        self.add(stream, 110, 0b1)   # nothing is known about 101 to 109
        self.assertEqual(self.add(stream, 101, 0b1111111111), (9, 0))

    def test_the_numbers_tell_how_many_we_missed(self):
        stream = airmodel.Stream()
        self.assertEqual(stream.add([20], now=0), 1)
        self.assertEqual(stream.add([25], now=0.5), 5)            # 21 to 24 were sent too
        self.assertEqual((stream.seen, stream.repeated), (2, 0))
        self.assertEqual(self.add(stream, 21, 0b1), (0, 0))       # they are already counted
        self.assertEqual(stream.seen, 3)
        stream.add([25], now=1)
        self.assertEqual(stream.add([3025], now=6), 3000)         # also after a big step
        self.assertEqual(stream.add([3000], now=6), 0)            # an old one again
        self.assertEqual(stream.add([3090], now=60), 1)           # too long to be sure

    def test_across_the_end_of_the_numbers(self):
        stream = airmodel.Stream()
        self.add(stream, 4090, 0b1)
        self.assertEqual(self.add(stream, 4094, 0b1101), (4, 0))  # 4095 is missing, 0 and 1 are not
        self.assertEqual(self.add(stream, 4094, 0b1111), (0, 1))
        for first in range(2, 4090, 64):                          # a full turn later
            self.add(stream, first, (1 << 64) - 1)
        self.assertEqual(self.add(stream, 4094, 0b1111)[1], 0)

    def test_a_frame_that_says_it_is_a_repeat(self):
        stream = airmodel.Stream()
        self.assertEqual(self.count(stream, [7]), (1, 0))
        self.assertEqual(self.count(stream, [7], retry=True), (0, 1))
        self.assertEqual(self.count(stream, [7], retry=True), (0, 0))
        self.assertEqual(self.count(stream, [8], retry=True), (1, 1))     # we missed the first try


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.model = airmodel.Model()
        self.model.frame(100, -50, 6, beacon(element(3, b"\x06")))

    def test_counts(self):
        for frame in (qos_up(5), qos_up(5, retry=True), block_ack(AP, PHONE, 40, 1),
                      block_ack(AP, PHONE, 41, 0b101), block_ack(AP, PHONE, 41, 0b111)):
            self.model.frame(100, -50, 6, frame)
        client = self.model.snapshot(101, 60)["clients"][0]
        self.assertEqual((client["sent"], client["received"]), (1, 4))
        self.assertEqual((client["seen"], client["repeated"]), (5, 2))
        self.assertEqual(client["bytes_heard"], 100)  # the repeat adds no data

    def test_frames_without_qos_do_not_show_what_we_missed(self):
        for number in (3, 9):
            self.model.frame(100, -50, 6, data_up(number))
        self.assertEqual(self.model.snapshot(101, 60)["clients"][0]["sent"], 2)

    def test_joining_again_starts_new_numbers(self):
        for frame in (qos_up(5), eapol(1, 1), qos_up(900)):
            self.model.frame(100, -50, 6, frame)
        self.assertEqual(self.model.snapshot(101, 60)["clients"][0]["sent"], 2)

    def test_activity(self):
        for number in range(40):
            self.model.frame(100 + number // 10, -50, 6, qos_up(number))
        client = self.model.snapshot(110, 60)["clients"][0]
        self.assertEqual(len(client["activity"]), 60)
        self.assertEqual(client["activity"][:50], [None] * 50)    # before the capture
        self.assertEqual(client["activity"][50:54], [10.0] * 4)
        self.assertEqual(client["activity"][-1], 0)
        late = self.model.snapshot(500, 60)["clients"][0]         # silent in this minute
        self.assertIsNone(late["activity"])


if __name__ == "__main__":
    unittest.main()
