"""Depth chart landscape seed (fdb/landscape_seed.py, schema 065). Synthetic players only; the seed-file test reads config/."""
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from fdb import builders, db, registry
from fdb import landscape_seed as L

HEADER = "image_date,position,team,slot,slot_order,player_name_raw,flags,gsis_id\n"
EXPECTED = {"RB": {"players": 95, "FA": 4, "NEW": 3, "ROOKIE": 1, "UFA": 19, "INJ": 17, "NEED": 0, "RISK": 0},
            "QB": {"players": 78, "FA": 3, "NEW": 5, "ROOKIE": 0, "UFA": 23, "INJ": 12, "NEED": 11, "RISK": 2}}


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conn = db.connect(Path(self.tmp.name) / "t.db")
        self.addCleanup(self.conn.close)
        db.apply_schema(self.conn)
        self.conn.execute("INSERT INTO players (gsis_id, display_name, first_name, last_name, players_source) "
                          "VALUES ('00-1', 'Sam Example', 'Sam', 'Example', 'nflverse_players')")
        self.path = Path(self.tmp.name) / "seed.csv"

    def build(self, *lines):
        self.path.write_text(HEADER + "".join(l + "\n" for l in lines), encoding="utf-8")
        return L.build(self.conn, self.path)

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM core_landscape_image_seed").fetchone()[0]

    def test_registered_and_in_weekly(self):
        self.assertIn("landscape.seed", builders.BUILDERS)
        self.assertIn("landscape.seed", registry.owners("builder"))

    def test_missing_file_writes_nothing(self):
        self.assertEqual(L.build(self.conn, self.path)["failures"], [])
        self.assertEqual(self.count(), 0)

    def test_loads_twice_and_normalises_team_in_the_mart(self):
        for _ in range(2):
            res = self.build("2026-12-09,RB,LAR,1,1,Sam Example,UFA|INJ,00-1", "2026-12-09,RB,LAR,2,1,Nobody Here,,")
        self.assertEqual(res["failures"], [])
        self.assertIn("1 without an id", res["summary"])
        self.assertEqual(self.count(), 2)
        row = self.conn.execute("SELECT team, display_name FROM mart_landscape_seed WHERE gsis_id = '00-1'").fetchone()
        self.assertEqual(tuple(row), ("LA", "Sam Example"))

    def test_bad_rows_keep_the_previous_load(self):
        good = "2026-12-09,RB,ARI,1,1,Sam Example,,00-1"
        self.build(good)
        for bad in ("2026-12-09,RB,ARI,2,1,Alex Other,,00-1",      # duplicate id and a disagreeing name
                    "2026-12-09,QB,ARI,1,1,Alex Other,,00-1",      # name rejects the id
                    "2026-12-09,QB,ARI,1,1,Sam Example,,00-9",     # id not in players
                    "2026-12-09,QB,XXX,1,1,Sam Example,,00-1",     # unknown team
                    "2026-12-09,QB,ARI,1,1,Sam Example,HURT,00-1"):  # unknown flag
            self.assertTrue(self.build(good, bad)["failures"], bad)
            self.assertEqual(self.count(), 1)


class SeedFile(unittest.TestCase):
    def test_counts_match_the_runbook(self):
        approved, proposed = L.SEED_PATH, L.SEED_PATH.with_name("landscape_seed.proposed.csv")
        rows = L.read(approved if approved.exists() else proposed)
        for pos, want in EXPECTED.items():
            mine = [r for r in rows if r[1] == pos]
            charted = [r for r in mine if r[2] != "FA"]
            flags = Counter(f for r in charted if r[6] for f in r[6].split("|"))
            got = {"players": len(charted), "FA": len(mine) - len(charted), **{f: flags[f] for f in L.FLAGS}}
            self.assertEqual(got, want, pos)
            self.assertEqual(len({r[2] for r in charted}), 32, pos)


if __name__ == "__main__":
    unittest.main()
