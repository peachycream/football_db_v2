"""Depth chart landscape Phase 3 (fdb/landscape_snaps.py, schema 067). Synthetic players only."""
import tempfile
import unittest
from pathlib import Path

from fdb import builders, db, registry
from fdb import landscape_snaps as S


class TeamTotal(unittest.TestCase):
    def test_full_time_player(self):
        self.assertEqual(S.team_total([(65, 1.0), (33, 0.51)]), 65)

    def test_nobody_at_100_percent(self):
        self.assertEqual(S.team_total([(65, 0.94), (40, 0.58), (7, 0.10)]), 69)

    def test_no_integer_fits(self):
        self.assertIsNone(S.team_total([(65, 0.90), (60, 0.50)]))

    def test_a_100_percent_player_beats_a_bad_row(self):
        self.assertEqual(S.team_total([(51, 1.0), (3, 0.40)]), 51)


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conn = db.connect(Path(self.tmp.name) / "t.db")
        self.addCleanup(self.conn.close)
        db.apply_schema(self.conn)
        self.conn.execute("PRAGMA foreign_keys = OFF")
        for i in (1, 2, 3):
            self.insert("players", gsis_id=f"g{i}", display_name=f"Player {i}", players_source="nflverse_players")
        for i in (1, 2, 3):
            self.insert("player_ids", source="pfr", source_id=f"p{i}", gsis_id=f"g{i}", method="id_map")

    def insert(self, table, **kv):
        for col, decl, notnull, default, pk in [tuple(r)[1:] for r in self.conn.execute(f"PRAGMA table_info({table})")]:
            if col not in kv and notnull and default is None:
                kv[col] = 0 if "INT" in decl.upper() else "x"
        self.conn.execute(f"INSERT INTO {table} ({', '.join(kv)}) VALUES ({', '.join('?' * len(kv))})", list(kv.values()))

    def depth(self, key, slot, team="ARI"):
        self.insert("mart_landscape_depth", season=2026, as_of="2026-12-24", team=team, side="OFF", position="WR",
                    slot=slot, player_key=key, gsis_id=None if key.startswith("espn") else key, player_name=key,
                    position_source="WR")

    def snap(self, pid, week, off, total=50, team="ARI", st=0):
        self.insert("core_snap_counts", game_id=f"{team}{week}", season=2026, week=week, team=team, pfr_player_id=pid,
                    game_type="REG", season_type="REG", offense_snaps=off, offense_pct=round(off / total, 2),
                    defense_snaps=60 if pid == "full" else 0,   # someone always plays defense
                    defense_pct=1.0 if pid == "full" else 0.0, st_snaps=st, st_pct=0.0)

    def test_window_skips_bye_dnp_st_only_and_traded(self):
        for week in (1, 2, 4, 5):                  # week 3 is ARI's bye
            self.snap("full", week, 50)
        self.snap("p1", 1, 50), self.snap("p1", 2, 10), self.snap("p1", 4, 20), self.snap("p1", 5, 30)
        self.snap("p2", 4, 0, st=9)                # special teams only; DNP in weeks 2 and 5
        self.snap("p3", 2, 40, total=40, team="ATL"), self.snap("full", 2, 40, total=40, team="ATL"), self.snap("p3", 4, 25), self.snap("p3", 5, 25)
        for w in (1, 2, 4, 5):
            self.insert("core_rosters_weekly", season=2026, week=w, team="ARI", gsis_id="g2", game_type="REG")
        for n, key in enumerate(("g1", "g2", "g3", "espn:7"), 1):
            self.depth(key, n)
        self.assertEqual(S.build(self.conn)["failures"], [])
        got = {r["player_key"]: r for r in self.conn.execute("SELECT * FROM mart_landscape_snaps")}
        a = got["g1"]
        self.assertEqual((a["g1_week"], a["g2_week"], a["g3_week"]), (2, 4, 5))
        self.assertEqual((a["snap_pct_g1"], a["snap_pct_g3"], a["trend_label"]), (20.0, 60.0, "UP"))
        self.assertEqual((a["snap_pct_l3"], a["snap_pct_season"]), (40.0, 55.0))     # 60/150, 110/200
        b = got["g2"]
        self.assertEqual((b["g1_snaps"], b["g2_snaps"], b["g2_st_only"], b["trend_label"]), (None, 0, 1, "N/A"))
        self.assertEqual((b["l3_games_played"], b["season_games"], b["snap_pct_season"], b["snap_pct_season_all"]),
                         (1, 0, None, 0.0))
        c = got["g3"]
        self.assertEqual((c["g1_team"], c["g1_team_snaps"], c["flags"]), ("ATL", 40, "multi_team"))
        self.assertEqual(c["snap_pct_season"], 100.0 * 90 / 140)
        d = got["espn:7"]
        self.assertEqual((d["flags"], d["snap_pct_l3"], d["snap_pct_season_all"]), ("no_pfr_id", None, None))

    def test_registered(self):
        self.assertIn("landscape.snaps", registry.owners("builder"))
        names = list(builders.BUILDERS)
        self.assertLess(names.index("landscape.live"), names.index("landscape.snaps"))


if __name__ == "__main__":
    unittest.main()
