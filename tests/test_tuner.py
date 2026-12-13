import math
import unittest

from tuner import detect


def note_at(frequency):
    return [
        0.1 * math.sin(2 * math.pi * frequency * i / 6000)
        + 0.04 * math.sin(4 * math.pi * frequency * i / 6000)
        for i in range(1024)
    ]


class TunerTests(unittest.TestCase):
    def test_guitar_notes(self):
        for note, frequency in (("E2", 82.4069), ("A2", 110), ("E4", 329.6276), ("A4", 440)):
            with self.subTest(note=note):
                reading = detect(note_at(frequency))
                self.assertEqual(reading["note"], note)
                self.assertLessEqual(abs(reading["cents"]), 4)

    def test_detuning_and_silence(self):
        reading = detect(note_at(110 * 2 ** (18 / 1200)))
        self.assertEqual(reading["note"], "A2")
        self.assertLessEqual(abs(reading["cents"] - 18), 3)
        self.assertIsNone(detect([0.0] * 1024))
