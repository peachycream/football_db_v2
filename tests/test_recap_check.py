"""tools/recap_check.py: the pure pieces of the independent recap fact check (no DB, no raw files)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import recap_check as C  # noqa: E402


class RecapCheckTest(unittest.TestCase):
    def test_rule_kinds_and_range(self):
        self.assertEqual(C.rule_points("0-99", "*.75", 4), 3.0)
        self.assertEqual(C.rule_points("-50-999", "10/100", 250), 20)
        self.assertEqual(C.rule_points("-50-999", "10/100", -3), 0.0)    # no negative increments
        self.assertEqual(C.rule_points("100-999", "5", 99), 0.0)

    def test_yardage_step_posts_on_the_play_that_crosses_it(self):
        by_play, total = C.score_plays([(1, "RY", 95), (2, "RY", 10)], {"RY": [("-50-999", "10/100")]})
        self.assertEqual((by_play[1], by_play[2], total), (0.0, 10.0, 10.0))

    def test_two_point_try_counts_no_attempt(self):
        play = {"two_point_attempt": "1", "rush_attempt": "1", "rusher_player_id": "x", "two_point_conv_result": "success"}
        self.assertEqual([e for _, e, _ in C.play_events(play)], ["R2"])

    def test_lead_changes_ignore_ties(self):
        self.assertEqual(C.count_lead_changes([(1, 0), (1, 1), (1, 2), (3, 2), (3, 3)]), 2)

    def test_parse_who_and_raw_codes(self):
        self.assertEqual(C.parse_who("Blankenship, Reed (AS) +2.50; Taylor, Jonathan (RA,RY) +1.35"),
                         [("Blankenship, Reed", 2.5), ("Taylor, Jonathan", 1.35)])
        self.assertTrue(C.raw_code("Chris Olave 2 plays · TGT"))
        self.assertFalse(C.raw_code("Chris Olave 8-yd TD catch"))
        self.assertFalse(C.raw_code("A Player interception return TD"))


if __name__ == "__main__":
    unittest.main()
