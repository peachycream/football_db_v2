"""Phase 18e: pure helpers of the recap renderer (labels, names, window text, SRT stamps)."""
import unittest

from fdb.recap_render import ease, person, play_label, srt_ts, surname, window_label


class Helpers(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(play_label({"#R": 1, "RY": 34, "RA": 1}), "34-yd rush TD")
        self.assertEqual(play_label({"SK": 0.5, "TK": 1}), "half sack")
        self.assertEqual(play_label({"KY": 37.0}), "37-yd kick return")
        self.assertEqual(play_label({"TK": 1}), "tackle")

    def test_names(self):
        self.assertEqual(person("Washington Jr., Mike"), "Mike Washington Jr.")
        self.assertEqual(surname("Washington Jr., Mike"), "Washington")

    def test_window_label_and_srt(self):
        self.assertEqual(window_label({"slot": "2026-11-22 early", "kickoff_et": "2026-11-22 13:00"}), "SUN EARLY · 1:00 PM ET")
        self.assertEqual(srt_ts(61.5), "00:01:01,500")

    def test_ease_is_clamped(self):
        self.assertEqual((ease(-1), ease(2)), (0.0, 1.0))


if __name__ == "__main__":
    unittest.main()
