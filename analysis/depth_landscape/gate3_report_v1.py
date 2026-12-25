"""Gate 3 numbers from mart_landscape_snaps: arithmetic for 10+ players, range check, gaps. Read-only.

Run from the repo root (path argument optional, default database\\fdb.db):
  "C:\\Users\\k-ble\\AppData\\Local\\Programs\\Python\\Python313\\python.exe" analysis\\depth_landscape\\gate3_report_v1.py
"""
import sqlite3
import sys

db = sqlite3.connect(f"file:{sys.argv[1] if len(sys.argv) > 1 else 'database/fdb.db'}?mode=ro", uri=True)
db.row_factory = sqlite3.Row


def pct(v):
    return "-" if v is None else f"{v:.1f}%"


def show(label, where, order="season_snaps DESC"):
    r = db.execute(f"SELECT * FROM mart_landscape_snaps WHERE {where} ORDER BY {order}, player_key LIMIT 1").fetchone()
    if r is None:
        print(f"\n{label}: none")
        return
    print(f"\n{label}: {r['player_name']} ({r['team']} {r['position']}{r['slot']}, {r['side']}) flags={r['flags'] or '-'}")
    num = den = 0
    for i in (1, 2, 3):
        s, t = r[f"g{i}_snaps"], r[f"g{i}_team_snaps"]
        shown = "DNP" if s is None else ("ST only" if r[f"g{i}_st_only"] else str(s))
        print(f"  g{i} week {r[f'g{i}_week']} {r[f'g{i}_team']}: {shown} / {t} = {pct(r[f'snap_pct_g{i}'])}")
        num, den = num + (s or 0), den + (t or 0)
    print(f"  L3      {num} / {den} = {pct(r['snap_pct_l3'])} (played {r['l3_games_played']})")
    print(f"  season  {r['season_snaps']} / {r['season_team_snaps']} = {pct(r['snap_pct_season'])} ({r['season_games']} games)")
    print(f"  all     {r['season_snaps']} / {r['all_team_snaps']} = {pct(r['snap_pct_season_all'])} ({r['all_games']} games)")
    t, v = r["trend_l3"], r["l3_vs_season"]
    print(f"  trend {'-' if t is None else f'{t:+.1f}'} {r['trend_label']} | L3 vs season {'-' if v is None else f'{v:+.1f}'}")


show("Full-time QB", "position='QB' AND slot=1 AND l3_games_played=3", "snap_pct_l3 DESC")
show("Committee RB", "position='RB' AND l3_games_played=3 AND snap_pct_l3 BETWEEN 35 AND 60")
show("WR", "position='WR' AND slot=1 AND l3_games_played=3")
show("TE", "position='TE' AND slot=1 AND l3_games_played=3")
show("Rotational DT", "position='DT' AND l3_games_played=3 AND snap_pct_l3 BETWEEN 35 AND 60")
show("Edge rusher", "position='DE' AND slot=1 AND l3_games_played=3")
show("Every-down LB", "position='LB' AND l3_games_played=3", "snap_pct_l3 DESC")
show("CB/S", "position IN ('CB','S') AND l3_games_played=3")
show("Traded", "instr(COALESCE(flags,''),'multi_team')>0")
show("Missed a game in the window", "g1_snaps IS NOT NULL AND g2_snaps IS NULL AND g3_snaps IS NOT NULL")
show("Bye inside the window", "g3_week - g1_week > 2 AND l3_games_played=3")
for side in ("OFF", "DEF"):
    show(f"Two-way ({side})", f"""side='{side}' AND gsis_id IN (SELECT gsis_id FROM mart_landscape_snap_counts
         GROUP BY gsis_id HAVING COUNT(DISTINCT side)=2)""")

cols = ("snap_pct_g1", "snap_pct_g2", "snap_pct_g3", "snap_pct_l3", "snap_pct_season", "snap_pct_season_all")
where = " OR ".join(f"{c} NOT BETWEEN 0 AND 100" for c in cols)
print("\nrows", db.execute("SELECT COUNT(*) FROM mart_landscape_snaps").fetchone()[0],
      "| values outside 0-100:", db.execute(f"SELECT COUNT(*) FROM mart_landscape_snaps WHERE {where}").fetchone()[0])
print("trend labels", dict(db.execute("SELECT trend_label, COUNT(*) FROM mart_landscape_snaps GROUP BY 1").fetchall()))
print("flags", dict(db.execute("SELECT COALESCE(flags,'-'), COUNT(*) FROM mart_landscape_snaps GROUP BY 1").fetchall()))
for r in db.execute("""SELECT player_name, team, position, slot, gsis_id FROM mart_landscape_snaps
                       WHERE slot = 1 AND (season_games = 0 OR season_games IS NULL) ORDER BY team, position"""):
    print("  starter with no side snaps this season:", r["player_name"], r["team"], r["position"], r["gsis_id"] or "no gsis")
