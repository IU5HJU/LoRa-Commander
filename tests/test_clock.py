"""Controllo dell'orologio."""
import time
import unittest
from unittest import mock

from lora_commander import clock
from lora_commander.clock import Clock


class ClockTest(unittest.TestCase):
    def state(self, synced, *offsets):
        c = Clock()
        for offset in offsets:
            c.network_time(time.time() + offset)
        with mock.patch.object(clock, "synchronized", return_value=synced):
            state = c.state()
        return state["ok"], None if state["difference"] is None else round(state["difference"])

    def test_states(self):
        for synced, offsets, expected in (
                (True, (), (True, None)), (False, (), (False, None)), (None, (), (True, None)),
                (False, (3600,), (False, None)),  # un solo orario non basta
                (False, (3600, 3590, 3500), (False, 3590)),
                (False, (-5, -100, 90000), (False, -5)),  # uno falso non conta
                (False, (0, 90000), (False, None)),  # non concordi
                (None, (3600, 3600), (False, 3600)), (None, (-20, -110), (True, -110)),
                (True, (3600, 3600), (True, 3600))):  # Internet vale più della radio
            self.assertEqual(self.state(synced, *offsets), expected, (synced, offsets))

    def test_clock_corrected_after_the_samples(self):
        c = Clock()
        with mock.patch.object(clock.time, "time", return_value=time.time() - 7200):  # ora sbagliata di due ore
            c.network_time(time.time() + 7200)
            c.network_time(time.time() + 7200)
            self.assertEqual(round(c.difference() / 10), 720)
        self.assertLess(abs(c.difference()), 5)  # corretta l'ora, la differenza sparisce

    def test_reads_the_system(self):
        self.assertIn(clock.synchronized(), (True, False, None))


if __name__ == "__main__":
    unittest.main()
