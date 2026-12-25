"""Depth chart landscape Phase 2 (fdb/landscape_live.py, schema 066). Synthetic players only."""
import tempfile
import unittest
from pathlib import Path

from fdb import builders, db, registry
from fdb import landscape_live as L
from fdb.loaders.nflverse_landscape import DepthChartsLoader

DT = "2026-12-24T17:01:17Z"


class Parse(unittest.TestCase):
    def test_keeps_only_each_teams_latest_snapshot(self):
        payload = b"dt,team,player_name\n2026-01-01,A,old\n2026-02-01,A,new\n2026-01-01,B,only\n2026-02-01,A,new2\n"
        _, rows = DepthChartsLoader().parse(payload)
        self.assertEqual(sorted(r["player_name"] for r in rows), ["new", "new2", "only"])

    def test_registered(self):
        self.assertIn("landscape.live", registry.owners("builder"))
        self.assertIn("landscape.live", builders.BUILDERS)
        for lid in ("nflverse.depth_charts", "nflverse.contracts"):
            self.assertIn(lid, registry.weekly_loaders())


class Compute(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conn = db.connect(Path(self.tmp.name) / "t.db")
        self.addCleanup(self.conn.close)
        db.apply_schema(self.conn)
        self.conn.execute("PRAGMA foreign_keys = OFF")   # load_id rows are not needed here
        for i in range(1, 8):
            self.insert("players", gsis_id=f"g{i}", display_name=f"Player {i}", players_source="nflverse_players",
                        rookie_season=2026 if i == 2 else 2020)

    def insert(self, table, **kv):
        for col, decl, notnull, default, pk in [tuple(r)[1:] for r in self.conn.execute(f"PRAGMA table_info({table})")]:
            if col not in kv and notnull and default is None:
                kv[col] = 0 if "INT" in decl.upper() else "x"
        self.conn.execute(f"INSERT INTO {table} ({', '.join(kv)}) VALUES ({', '.join('?' * len(kv))})", list(kv.values()))

    def chart(self, gsis, abb, rank, slot=1):
        self.insert("core_nflverse_depth_charts", season=2026, dt=DT, team="ARI", gsis_id=gsis, player_name=gsis,
                    pos_grp="g", pos_abb=abb, pos_slot=slot, pos_rank=rank)

    def roster(self, gsis, week, status="ACT", code="A01", dcp="WR"):
        self.insert("core_rosters_weekly", season=2026, week=week, team="ARI", gsis_id=gsis, status=status,
                    status_description_abbr=code, depth_chart_position=dcp, position=dcp)

    def test_slots_statuses_and_free_agents(self):
        for week, day in ((1, "2026-09-13"), (15, "2026-12-13"), (16, "2026-12-20")):
            self.insert("core_schedule", game_id=f"g{week}", season=2026, week=week, home_team="ARI", away_team="ATL",
                        gameday=day, season_type="REG", game_type="REG")
        self.chart("g1", "WR", 1), self.chart("g2", "LWR", 2), self.chart("g3", "WR", 3), self.chart("g1", "RWR", 4)
        for w in (1, 15, 16):
            self.roster("g1", w, "RES", "R01"), self.roster("g2", w)
        self.roster("g3", 16, "DEV", "P01")                       # joined this week, practice squad
        self.roster("g4", 1, "RES", "R01", "RB")                  # gone before week 16: free agent
        for w in (1, 15, 16):
            self.roster("g5", w, "RES", "R01", "TE")              # injured reserve, not on the chart
        self.roster("g6", 1, "RET", "R02")                        # retired: not a free agent
        self.insert("player_ids", source="otc", source_id="9", gsis_id="g2", method="id_map")
        for row, signed, active in ((1, 2023, "FALSE"), (2, 2025, "TRUE")):   # extension over an unexpired deal
            self.insert("core_nflverse_contracts", src_row=row, otc_id="9", team="Cardinals", year_signed=signed,
                        years=3 if active == "FALSE" else 2, is_active=active)
        entries, statuses, _ = L.compute(self.conn)
        slots = {(e["position"], e["slot"]): e for e in entries}
        self.assertEqual([slots["WR", i]["gsis_id"] for i in (1, 2, 3)], ["g2", "g3", "g1"])   # healthy first
        self.assertEqual((slots["WR", 3]["injury"], slots["WR", 3]["source_rank"], slots["WR", 3]["other_spots"]),
                         ("IR", 1, "RWR"))
        self.assertEqual((slots["TE", 1]["gsis_id"], slots["TE", 1]["source_rank"]), ("g5", None))
        got = {(s["gsis_id"], s["status"]): s for s in statuses}
        self.assertEqual(sorted(got), [("g1", "INJ"), ("g2", "ROOKIE"), ("g2", "UFA"), ("g3", "NEW"), ("g3", "PS"),
                                       ("g4", "FA"), ("g5", "INJ")])
        self.assertIn("UNRELIABLE", got["g2", "UFA"]["detail"])
        self.assertEqual((got["g4", "FA"]["team"], got["g4", "FA"]["position"]), ("FA", "RB"))

    def test_off_season_chart_with_no_rosters_or_games_yet(self):
        self.insert("core_nflverse_depth_charts", season=2027, dt="2027-04-01T00:00:00Z", team="ARI", gsis_id="g1",
                    player_name="x", pos_grp="g", pos_abb="WLB", pos_slot=1, pos_rank=1)
        self.roster("g1", 17, dcp="LB"), self.roster("g2", 17)
        self.insert("player_ids", source="mfl", source_id="1500", gsis_id="g1", method="id_map")
        self.insert("core_mfl_players", season=2026, league_id="1", id="1500", position="DE")
        entries, statuses, _ = L.compute(self.conn)
        self.assertEqual([(e["gsis_id"], e["season"], e["position"]) for e in entries], [("g1", 2027, "DE")])
        self.assertEqual([(s["gsis_id"], s["status"]) for s in statuses], [("g2", "FA")])

    def test_defense_takes_the_mfl_position(self):
        self.chart("g1", "WLB", 1)
        self.insert("player_ids", source="mfl", source_id="1500", gsis_id="g1", method="id_map")
        self.insert("core_mfl_players", season=2026, league_id="1", id="1500", position="DE")
        entries, _, _ = L.compute(self.conn)
        self.assertEqual((entries[0]["position"], entries[0]["position_source"], entries[0]["side"]), ("DE", "LB", "DEF"))


if __name__ == "__main__":
    unittest.main()
