"""Phase 18c reconciliation (read-only, ?mode=ro): per-starter rebuilt points vs MFL's reported score, one league-week.
Run: python tools\recap_phase18c_recon.py [season week [tackle_with_assist]]   (default 2026 11 solo)"""
import sqlite3
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fdb.recap_points import play_points  # noqa: E402

LEAGUE = "30590"
season = int(sys.argv[1]) if len(sys.argv) > 1 else 2026
week = int(sys.argv[2]) if len(sys.argv) > 2 else 11
twa = sys.argv[3] if len(sys.argv) > 3 else "solo"

conn = sqlite3.connect(f"file:{(ROOT / 'database' / 'fdb.db').as_posix()}?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
rows, st = play_points(conn, LEAGUE, season, week, twa)
st["null_score"] = st["mfl_score"].isna()
st["mfl_score"] = st["mfl_score"].fillna(0.0)   # MFL leaves the score NULL for a starter with no stats
st["diff"] = st["points"] - st["mfl_score"]
st["abs"] = st["diff"].abs()
st["cls"] = pd.cut(st["abs"], [-1, 0.05, 0.5, 1e9], labels=["EXACT", "CLOSE", "OFF"])
print(f"{season} wk{week} tackle_with_assist={twa}: starters {len(st)}, plays-rows {len(rows)}")
print("\nEXACT/CLOSE/OFF by position (MFL listing):")
t = st.groupby(["position", "cls"], observed=False).size().unstack(fill_value=0)
t["n"] = t.sum(axis=1)
t.loc["ALL"] = t.sum()
t["exact%"] = (100 * t["EXACT"] / t["n"]).round(1)
print(t.to_string())
nz = st[st["mfl_score"] != 0]
print(f"\nnon-zero MFL scores: {len(nz)}; EXACT {(nz.cls=='EXACT').sum()}, CLOSE {(nz.cls=='CLOSE').sum()}, OFF {(nz.cls=='OFF').sum()}")
print("sum diff (rebuilt - MFL) all starters: %.2f ; sum |diff| of OFF: %.2f" % (st["diff"].sum(), st.loc[st.cls == 'OFF', 'abs'].sum()))
print("\nfranchise totals (rebuilt vs MFL weekly_results):")
wr = pd.read_sql_query("SELECT DISTINCT id AS franchise_id, score FROM core_mfl_weekly_results WHERE league_id=? AND season=? AND week=?",
                       conn, params=(LEAGUE, season, week))
ft = st.groupby("franchise_id").agg(rebuilt=("points", "sum"), lineup=("mfl_score", "sum")).reset_index().merge(wr, on="franchise_id")
ft["diff"] = (ft["rebuilt"] - ft["score"]).round(2)
print(f"  franchises {len(ft)}; |diff|<=0.5: {(ft['diff'].abs()<=0.5).sum()}; <=5: {(ft['diff'].abs()<=5).sum()}; max |diff| {ft['diff'].abs().max():.2f}; lineup==weekly: {((ft.lineup-ft.score).abs()<0.06).sum()}")
for f in ("0013", "0014"):
    r = ft[ft.franchise_id == f]
    if len(r):
        print("  ", r.iloc[0].to_dict())
print("\nlargest residuals (rebuilt - MFL), non-EXACT:")
cols = ["franchise_id", "mfl_id", "name", "position", "mfl_score", "points", "diff"]
print(st[st.cls != "EXACT"].sort_values("abs", ascending=False).head(40)[cols].round(2).to_string(index=False))
if len(sys.argv) > 4:
    pd.to_pickle((rows, st), sys.argv[4])
