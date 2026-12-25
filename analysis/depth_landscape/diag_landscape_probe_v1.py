"""Phase 0 probe for DEPTH_CHART_LANDSCAPE_BUILD.md. Read-only: opens the DB with mode=ro.

Run from the repo root:
  "C:\\Users\\k-ble\\AppData\\Local\\Programs\\Python\\Python313\\python.exe" analysis\\depth_landscape\\diag_landscape_probe_v1.py
"""
import sqlite3

import nflreadpy as nfl
import polars as pl

SEASON = 2026
GROUPS = {
    "QB": "QB", "RB": "RB HB TB", "FB": "FB", "WR": "WR LWR RWR SWR", "TE": "TE",
    "DE": "DE LDE RDE EDGE", "DT": "DT LDT RDT NT", "LB": "LB MLB ILB LILB RILB OLB WLB SLB",
    "CB": "CB LCB RCB NB", "S": "S SS FS",
}
LABEL = {lab: pos for pos, labs in GROUPS.items() for lab in labs.split()}

db = sqlite3.connect("file:database/fdb.db?mode=ro", uri=True)


def q(sql, *args):
    return db.execute(sql, args).fetchall()


def show(title):
    print(f"\n=== {title} ===")


show("DB freshness, 2026")
print("core_rosters_weekly", q("select game_type, max(week), count(*) from core_rosters_weekly where season=? group by 1", SEASON))
for t in ("core_snap_counts", "core_nflverse_injuries", "core_player_stats"):
    print(t, q(f"select season_type, max(week), count(*) from {t} where season=? group by 1", SEASON))
print("schedule: week, games, with result",
      q("select week, count(*), count(result) from core_schedule where season=? and week between 13 and 18 group by week", SEASON))
print("snap pct range", q("select min(offense_pct), max(offense_pct), min(defense_pct), max(defense_pct) from core_snap_counts where season=?", SEASON))
print("roster status (latest week)", q(
    "select status, status_description_abbr, count(*) from core_rosters_weekly where season=? and week="
    "(select max(week) from core_rosters_weekly where season=?) group by 1,2 order by 3 desc", SEASON, SEASON))
print("player_ids sources", q("select source, count(*) from player_ids group by 1"))

frames = {}
loaders = {
    "depth_charts": lambda: nfl.load_depth_charts(SEASON),
    "snap_counts": lambda: nfl.load_snap_counts(SEASON),
    "injuries": lambda: nfl.load_injuries(SEASON),
    "rosters_weekly": lambda: nfl.load_rosters_weekly(SEASON),
    "contracts": nfl.load_contracts,
}
for name, fn in loaders.items():
    show(f"nflreadpy {name}")
    try:
        df = fn()
    except Exception as e:  # report and carry on: this is a probe
        print("FAILED", type(e).__name__, e)
        continue
    frames[name] = df
    print("rows", df.height, "columns", df.columns)
    for c in ("dt", "week", "year_signed"):
        if c in df.columns:
            print("max", c, df[c].max())
    print(df.head(3).to_dicts())

show("Depth chart: latest dt per team")
dc = frames["depth_charts"]
dc = dc.filter(pl.col("dt") == pl.col("dt").max().over("team"))
print("teams", dc["team"].n_unique(), "dt range", dc["dt"].min(), dc["dt"].max(), "rows", dc.height)
print("all labels:", sorted(dc.group_by("pos_abb").len().rows()))
print("unmapped labels:", sorted(r for r in dc.group_by("pos_abb").len().rows() if r[0] not in LABEL))
print("null gsis_id rows:", dc["gsis_id"].null_count())

known = {r[0] for r in q("select gsis_id from players")}
pfr = {}
for sid, g in q("select source_id, gsis_id from player_ids where source='pfr'"):
    pfr[g] = sid
snapped = {r[0] for r in q("select distinct pfr_player_id from core_snap_counts where season=?", SEASON)}
mfl = dict(q(
    "select i.gsis_id, m.position from player_ids i join core_mfl_players m on m.id=i.source_id "
    "where i.source='mfl' and m.season=?", SEASON))

show("Match rates by group (distinct players)")
print("pos | chart | in players | has pfr id | has 2026 snaps | has MFL position")
unmatched, disagree, seen = [], [], set()
for r in dc.iter_rows(named=True):
    pos = LABEL.get(r["pos_abb"])
    if not pos or (pos, r["gsis_id"], r["player_name"]) in seen:
        continue
    seen.add((pos, r["gsis_id"], r["player_name"]))
for pos in GROUPS:
    rows = [(g, n) for p, g, n in seen if p == pos]
    print(pos, len(rows), sum(g in known for g, _ in rows), sum(g in pfr for g, _ in rows),
          sum(pfr.get(g) in snapped for g, _ in rows), sum(g in mfl for g, _ in rows))
    unmatched += [(pos, n, g, "not in players" if g not in known else "no pfr id")
                  for g, n in rows if g not in known or g not in pfr]
    if pos in ("DE", "LB"):
        disagree += [(n, pos, mfl[g]) for g, n in rows if g in mfl and mfl[g] != pos]

show("Unmatched (not in players, or no pfr id)")
for u in sorted(unmatched, key=str):
    print(u)
show("DE/LB where MFL position differs (name, depth, MFL)")
for d in sorted(disagree):
    print(d)

show("Contracts: join keys")
c = frames.get("contracts")
if c is not None:
    act = c.filter(pl.col("is_active"))
    otc = {r[0] for r in q("select cast(otc_id as text) from core_nflverse_players where otc_id is not null")}
    print("active rows", act.height, "with gsis_id", act.height - act["gsis_id"].null_count(),
          "otc_id in players", sum(str(x) in otc for x in act["otc_id"].to_list()))
    ids = set(act["gsis_id"].drop_nulls().to_list())
    charted = {g for p, g, _ in seen if g}
    print("charted players with an active contract row by gsis_id:", len(charted & ids), "of", len(charted))
