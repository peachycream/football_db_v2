"""Depth chart landscape Phase 4 (fdb/landscape_report.py). Synthetic players only."""
import json
import tempfile
import unittest
from pathlib import Path

from fdb import db
from fdb import landscape_report as R


class Report(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.conn = db.connect(self.dir / "t.db")
        self.addCleanup(self.conn.close)
        db.apply_schema(self.conn)
        self.conn.execute("PRAGMA foreign_keys = OFF")
        self.insert("core_nflverse_depth_charts", season=2026, dt="2026-12-24T00:00:00Z", team="ARI", gsis_id="g1",
                    player_name="x", pos_grp="g", pos_abb="QB", pos_slot=1, pos_rank=1)

    def insert(self, table, **kv):
        for col, decl, notnull, default, pk in [tuple(r)[1:] for r in self.conn.execute(f"PRAGMA table_info({table})")]:
            if col not in kv and notnull and default is None:
                kv[col] = 0 if "INT" in decl.upper() else "x"
        self.conn.execute(f"INSERT OR IGNORE INTO {table} ({', '.join(kv)}) VALUES ({', '.join('?' * len(kv))})", list(kv.values()))

    def player(self, key, slot, name, status=None, g1=None, g3=None):
        common = dict(season=2026, as_of="2026-12-24", team="ARI", position="QB", player_key=key, gsis_id=key, player_name=name)
        self.insert("mart_landscape_depth", side="OFF", slot=slot, position_source="QB", **common)
        self.insert("mart_landscape_snap_counts", side="OFF", slot=slot, g1_week=13, g1_snaps=g1, g1_team_snaps=50,
                    g3_week=15, g3_snaps=g3, g3_team_snaps=50, **common)
        if status:
            self.insert("mart_landscape_status", status=status, detail="d", **common)

    def test_sections_movers_and_files(self):
        self.insert("teams", team="ARI", conference="NFC", division="NFC West")
        self.player("g1", 1, "Starter </script>", "UFA", g1=10, g3=40)
        self.player("g2", 2, "Backup", "UFA", g1=40, g3=10)
        self.player("g3", 3, "Third", g1=1, g3=5)          # under 10 snaps both games: not a mover
        old = self.dir / "history" / "2026-12-17"
        old.mkdir(parents=True)
        (old / "depth_chart.csv").write_text("team,side,pos,slot,name,key,tags\nATL,OFF,QB,1,Starter,g1,UFA\n"
                                             "ARI,OFF,QB,1,Backup,g2,INJ\nARI,OFF,QB,4,Cut,g9,\n", encoding="utf-8")
        (old / "statuses.csv").write_text("player_key,status\ng3,FA\n", encoding="utf-8")
        data = R.collect(self.conn, history=self.dir / "history")
        got = {s["id"]: s["rows"] for s in data["sections"]}
        self.assertEqual([(r["group"], r["cells"][1]) for r in got["movers"]],
                         [("QB up", "Starter </script>"), ("QB down", "Backup")])
        self.assertEqual(got["ufa2"][0]["cells"], ["ARI", "Starter </script> and Backup"])
        self.assertEqual({r["cells"][1]: r["cells"][3] for r in got["changes"]},
                         {"Starter </script>": "moved from ATL to ARI", "Backup": "QB1 to QB2, +UFA, -INJ",
                          "Third": "signed (was a free agent)", "Cut": "off the depth chart"})
        counts = R.write(data, self.dir / "out")
        self.assertEqual(counts["depth_chart.csv"], 3)
        html = (self.dir / "out" / "landscape.html").read_text(encoding="utf-8")
        self.assertEqual(html.count("</script>"), 1)       # a name cannot close the script
        blob = html.split("const D = ", 1)[1].split(";\nconst $", 1)[0]
        self.assertEqual(json.loads(blob)["players"][0]["name"], "Starter </script>")


if __name__ == "__main__":
    unittest.main()
