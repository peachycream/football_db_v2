import json
import unittest
from types import SimpleNamespace

from fdb.loaders import get
from fdb.loaders.pff import PASS_RUSH_ERRATA


class UpcomingWithoutPairings(unittest.TestCase):
    def valid(self, body):
        ld = get("mfl.upcoming_games")
        ld.raw_rec = SimpleNamespace(read_bytes=lambda: json.dumps({"weeklyResults": body}).encode())
        return ld.empty_is_valid(None, None)

    def test_franchise_list_without_matchups_is_the_sources_answer(self):
        self.assertTrue(self.valid({"week": "14", "franchise": [{"id": "0001"}]}))

    def test_a_truly_empty_answer_is_still_refused(self):
        self.assertFalse(self.valid({"week": "14"}))
        self.assertFalse(self.valid({"week": "14", "franchise": []}))

    def test_pairings_that_parse_to_nothing_are_still_refused(self):
        self.assertFalse(self.valid({"week": "14", "matchup": [{}], "franchise": [{"id": "0001"}]}))

    def test_the_two_2026_pff_rows_are_named(self):
        self.assertIn((2026, "REG", 6, 174971), PASS_RUSH_ERRATA)
        self.assertIn((2026, "REG", 7, 100612), PASS_RUSH_ERRATA)


if __name__ == "__main__":
    unittest.main()
