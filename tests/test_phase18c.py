"""Phase 18c: pbp plays -> per-play fantasy events (synthetic rows, no DB)."""
import unittest

import numpy as np
import pandas as pd

from fdb.recap_points import PBP_COLS, event_units
from fdb.scoring import Rule


def plays(*rows):
    df = pd.DataFrame([{c: np.nan for c in PBP_COLS} | {"game_id": "g", "play_id": i, "play_type": "run"} | r
                       for i, r in enumerate(rows, 1)])
    return df


def ev(df, **kw):
    e = event_units(df, **kw)
    return {(r.gsis_id, r.event): r.units for r in e.itertuples()}


class Events(unittest.TestCase):
    def test_own_recovery_does_not_score_fc_but_opponent_does(self):
        df = plays({"fumble_recovery_1_player_id": "A", "fumble_recovery_1_team": "KC", "fumbled_1_team": "KC"},
                   {"fumble_recovery_1_player_id": "B", "fumble_recovery_1_team": "DEN", "fumbled_1_team": "KC"})
        e = ev(df)
        self.assertNotIn(("A", "FC"), e)
        self.assertEqual(e[("B", "FC")], 1)

    def test_two_point_try_counts_no_attempt_or_target(self):
        df = plays({"rush_attempt": 1, "two_point_attempt": 1, "two_point_conv_result": "success", "rusher_player_id": "R"},
                   {"pass_attempt": 1, "two_point_attempt": 1, "receiver_player_id": "W", "passer_player_id": "Q"})
        e = ev(df)
        self.assertNotIn(("R", "RA"), e)
        self.assertNotIn(("W", "TGT"), e)
        self.assertEqual(e[("R", "R2")], 1)

    def test_half_sacks_and_tackle_with_assist_is_solo(self):
        df = plays({"half_sack_1_player_id": "D1", "half_sack_2_player_id": "D2", "tackle_with_assist_1_player_id": "T"})
        e = ev(df)
        self.assertEqual(e[("D1", "SK")], 0.5)
        self.assertEqual(e[("T", "TK")], 1)
        self.assertNotIn(("T", "AS"), ev(df, tackle_with_assist="none"))

    def test_threshold_bonus_posts_on_the_crossing_play(self):
        rules = [Rule("-50-999", "*0.1"), Rule("-50-999", "5/100")]
        cum, posted = 0.0, []
        for yds in (60, 30, 20, 15):   # 60, 90, 110 crosses 100, 125
            before = sum(r.points(cum) for r in rules)
            cum += yds
            posted.append(round(sum(r.points(cum) for r in rules) - before, 2))
        self.assertEqual(posted, [6.0, 3.0, 7.0, 1.5])
        self.assertAlmostEqual(sum(posted), sum(r.points(cum) for r in rules))


class Mart(unittest.TestCase):
    def test_builder_registered_and_table_owned(self):
        from fdb import builders, registry
        self.assertIn("recap_points.build", builders.BUILDERS)
        self.assertEqual(registry.owner_of("mart_recap_play_points"), "recap_points.build")

    def test_returns_and_blocks_are_events(self):
        df = plays({"play_type": "kickoff", "kickoff_returner_player_id": "K", "return_yards": 37},
                   {"play_type": "punt", "punt_returner_player_id": "P", "return_yards": 12},
                   {"play_type": "field_goal", "blocked_player_id": "B"})
        e = ev(df)
        self.assertEqual(e[("K", "KY")], 37)
        self.assertEqual(e[("P", "UY")], 12)
        self.assertEqual(e[("B", "BLF")], 1)


if __name__ == "__main__":
    unittest.main()
