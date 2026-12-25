"""Five visual directions for the landscape report, on real data. Read-only; a design sample, not part of the refresh.

  "C:\\Users\\k-ble\\AppData\\Local\\Programs\\Python\\Python313\\python.exe" analysis\\depth_landscape\\mockups_v1.py
"""
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from fdb import landscape_live, landscape_report  # noqa: E402

conn = sqlite3.connect(f"file:{(ROOT / 'database' / 'fdb.db').as_posix()}?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
data = landscape_report.collect(conn)
moves = []
for s in landscape_live.compute(conn)[1]:   # computed, not read: the live mart has no previous team yet
    if s["status"] == "NEW":
        when, _, before = s["detail"].partition("; ")
        moves.append({"name": s["player_name"], "pos": s["position"], "to": s["team"], "from": before.replace("from ", "") if before.startswith("from") else "new to the league",
                      "when": when.replace("first roster week ", "")})
keys = ("team", "conf", "side", "pos", "slot", "name", "injury", "tags", "g", "l3", "season", "trend", "weeks")
blob = json.dumps({"as_of": data["as_of"][:10], "players": [{k: p[k] for k in keys} for p in data["players"]],
                   "moves": sorted(moves, key=lambda m: m["when"], reverse=True)}).replace("<", "\\u003c")
page = (Path(__file__).with_name("mockups_v1.html")).read_text(encoding="utf-8").replace("__DATA__", blob)
out = ROOT / "reports" / "landscape" / "mockups" / "landscape_mockups.html"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(page, encoding="utf-8")
print(out, len(moves), "moves")
