"""Gate 2 numbers from mart_landscape_depth / mart_landscape_status. Read-only.

Run from the repo root (path argument optional, default database\\fdb.db):
  "C:\\Users\\k-ble\\AppData\\Local\\Programs\\Python\\Python313\\python.exe" analysis\\depth_landscape\\gate2_report_v1.py
"""
import sqlite3
import sys

db = sqlite3.connect(f"file:{sys.argv[1] if len(sys.argv) > 1 else 'database/fdb.db'}?mode=ro", uri=True)
ORDER = ["QB", "RB", "FB", "WR", "TE", "DE", "DT", "LB", "CB", "S"]
MIN = {"QB": 3, "RB": 3, "FB": 1, "WR": 6, "TE": 3, "DE": 4, "DT": 4, "LB": 6, "CB": 5, "S": 4}


def q(sql, *a):
    return db.execute(sql, a).fetchall()


teams = {r[0] for r in q("select distinct team from mart_landscape_depth")}
print("as of", q("select max(as_of) from mart_landscape_depth")[0][0], "| teams", len(teams))
print("\npos | teams | players | injured | teams under the minimum")
for p in ORDER:
    per = dict(q("select team, count(*) from mart_landscape_depth where position=? group by team", p))
    inj = q("select count(*) from mart_landscape_depth where position=? and injury is not null", p)[0][0]
    under = sorted(t for t in (teams if p != "FB" else per) if per.get(t, 0) < MIN[p])
    print(p, len(per), sum(per.values()), inj, len(under), under if len(under) <= 8 else under[:8] + ["..."])

print("\nstatus rows by position (FA = free agents)")
counts = {(p, s): n for p, s, n in q("select position, status, count(*) from mart_landscape_status group by 1,2")}
cols = ["NEW", "ROOKIE", "UFA", "INJ", "PS", "FA", "NEED", "RISK"]
print("pos " + " ".join(f"{c:>6}" for c in cols))
for p in ORDER:
    print(f"{p:<3} " + " ".join(f"{counts.get((p, c), 0):>6}" for c in cols))
print("all " + " ".join(f"{sum(counts.get((p, c), 0) for p in ORDER):>6}" for c in cols))
print("UFA flagged unreliable (extension):", q("select count(*) from mart_landscape_status where status='UFA' and detail like '%UNRELIABLE%'")[0][0])

edge = q("select team, player_name, position_source, position_mfl from mart_landscape_depth "
         "where position_source in ('DE','LB') and position_mfl in ('DE','LB') and position_source<>position_mfl order by team, player_name")
print(f"\nedge disagreements (depth chart -> MFL): {len(edge)}")
for r in edge:
    print(f"  {r[0]:<3} {r[1]}: {r[2]} -> {r[3]}")
other = q("select position_source, position_mfl, count(*) from mart_landscape_depth where side='DEF' and position_mfl is not null "
          "and position_mfl<>position_source group by 1,2 order by 3 desc")
print("all defensive source -> MFL differences:", other)
print("defenders with no MFL position:", q("select count(*) from mart_landscape_depth where side='DEF' and position_mfl is null")[0][0])

ol = q("select d.team, d.player_name, d.position from mart_landscape_depth d join players p on p.gsis_id=d.gsis_id "
       "where p.position in ('C','G','T','OT','OG','OL')")
print(f"\noffensive linemen in the depth mart (by nflverse player position): {len(ol)}", ol)
gaps = [(t, p) for t in sorted(teams) for p in ORDER if p != "FB"
        and not q("select 1 from mart_landscape_depth where team=? and position=? and injury is null limit 1", t, p)]
print("team/position with no healthy player:", gaps)
print("players on two teams:", q("select count(*) from (select player_key from mart_landscape_depth group by 1 having count(distinct team)>1)")[0][0],
      "| FA also on a chart:", q("select count(*) from mart_landscape_status s join mart_landscape_depth d using (player_key) where s.status='FA'")[0][0])
print("two-way players:", q("select player_name, team, group_concat(position) from mart_landscape_depth group by player_key, team having count(*)>1"))
