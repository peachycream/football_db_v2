"""Defense matchup signal tests (read-only). Source: database/fdb.db (opened mode=ro)."""
import sqlite3, warnings, os
import numpy as np, pandas as pd
from scipy import stats
import statsmodels.api as sm
from sklearn.linear_model import Ridge
import lightgbm as lgb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

warnings.filterwarnings("ignore")
OUT = os.path.dirname(os.path.abspath(__file__))
DB = r"C:\Users\k-ble\Desktop\Documents\GitHub\football_db_v2\database\fdb.db"
con = sqlite3.connect("file:" + DB.replace("\\", "/") + "?mode=ro", uri=True)
SEASONS = (2024, 2025, 2026)
K_PASS, K_RUSH = 300, 250

# ---------------- Step 1: team-week EPA ----------------
pbp = pd.read_sql(
    f"""select season, week, game_id, posteam, defteam, epa, wp, qb_dropback, rush, qb_kneel, qb_spike,
               two_point_attempt, special_teams_play, pass_oe, play_type
        from core_pbp where season_type='REG' and season in {SEASONS}""", con)
n0 = len(pbp)
pbp = pbp[pbp.epa.notna() & (pbp.qb_kneel != 1) & (pbp.qb_spike != 1) & (pbp.two_point_attempt != 1)
          & (pbp.special_teams_play != 1) & pbp.posteam.notna() & pbp.defteam.notna()]
pbp = pbp[(pbp.wp.isna()) | ((pbp.wp >= .05) & (pbp.wp <= .95))]
print(f"pbp rows {n0} -> {len(pbp)} after filters")
db_ = pbp[pbp.qb_dropback == 1]
ru_ = pbp[(pbp.rush == 1) & (pbp.qb_dropback != 1)]
sc_ = pbp[(pbp.qb_dropback == 1) | (pbp.rush == 1)]


def agg(df, by, col="epa"):
    g = df.groupby(by + ["season", "week"]).agg(s=(col, "sum"), n=(col, "count")).reset_index()
    return g


D = {"pass": agg(db_, ["defteam"]), "rush": agg(ru_, ["defteam"])}
D["proe"] = agg(sc_.dropna(subset=["pass_oe"]), ["defteam"], "pass_oe")
O = {"pass": agg(db_, ["posteam"]), "rush": agg(ru_, ["posteam"])}

# ---------------- Test 1: split-half ----------------
def wmean(g):
    return g.s.sum() / g.n.sum() if g.n.sum() > 0 else np.nan


def split_half(tab, team, mode):
    rows = []
    for (s, t), g in tab.groupby(["season", team]):
        wk = sorted(g.week.unique())
        if len(wk) < 6:
            continue
        if mode == "oddeven":
            a, b = g[g.week % 2 == 1], g[g.week % 2 == 0]
        else:
            h = len(wk) // 2
            a, b = g[g.week.isin(wk[:h])], g[g.week.isin(wk[h:])]
        rows.append((s, t, wmean(a), wmean(b), a.n.sum() + b.n.sum()))
    return pd.DataFrame(rows, columns=["season", "team", "A", "B", "n_plays"]).dropna()


t1, scat = [], {}
for label, tab, team in [("defense pass EPA", D["pass"], "defteam"), ("defense rush EPA", D["rush"], "defteam"),
                         ("defense PROE faced", D["proe"], "defteam"),
                         ("offense pass EPA", O["pass"], "posteam"), ("offense rush EPA", O["rush"], "posteam")]:
    for mode in ("oddeven", "firstsecond"):
        r = split_half(tab, team, mode)
        pr = stats.pearsonr(r.A, r.B)[0]
        sr = stats.spearmanr(r.A, r.B)[0]
        # Spearman-Brown full-length reliability
        t1.append(dict(metric=label, split=mode, n=len(r), pearson=round(pr, 3), spearman=round(sr, 3),
                       spearman_brown=round(2 * pr / (1 + pr), 3) if pr > -1 else np.nan,
                       flag_n_lt_50=len(r) < 50))
        scat[(label, mode)] = r
t1 = pd.DataFrame(t1)
t1.to_csv(f"{OUT}/test1_stability.csv", index=False)
# 2026-only secondary
sec = []
for label, tab, team in [("defense pass EPA", D["pass"], "defteam"), ("defense rush EPA", D["rush"], "defteam")]:
    r = split_half(tab[tab.season == 2026], team, "oddeven")
    sec.append(dict(metric=label + " (2026 only, odd/even)", n=len(r),
                    pearson=round(stats.pearsonr(r.A, r.B)[0], 3), flag_n_lt_50=True))
print(t1.to_string()); print(pd.DataFrame(sec).to_string())

fig, ax = plt.subplots(figsize=(5.5, 5))
r = scat[("defense pass EPA", "oddeven")]
ax.scatter(r.A, r.B, c=r.season.map({2024: "#1f77b4", 2025: "#ff7f0e", 2026: "#2ca02c"}), s=28)
ax.set_xlabel("Dropback EPA allowed, odd weeks"); ax.set_ylabel("Dropback EPA allowed, even weeks")
ax.set_title(f"Defense pass EPA split-half (r={stats.pearsonr(r.A, r.B)[0]:.2f}, n={len(r)})")
ax.axhline(0, c="grey", lw=.5); ax.axvline(0, c="grey", lw=.5)
fig.tight_layout(); fig.savefig(f"{OUT}/chart_split_half_def_pass.png", dpi=130); plt.close(fig)

# ---------------- to-date defense features (no look-ahead) ----------------
allw = (pbp[["season", "week"]].drop_duplicates().sort_values(["season", "week"]))
teams = sorted(pbp.defteam.unique())


def todate(tab, k, name):
    """for each season/week w, team stats using weeks < w."""
    out = []
    for s, wks in allw.groupby("season").week:
        sub = tab[tab.season == s]
        for w in sorted(wks):
            p = sub[sub.week < w]
            if p.empty:
                continue
            g = p.groupby("defteam").agg(s=("s", "sum"), n=("n", "sum"), games=("week", "nunique"))
            lm = g.s.sum() / g.n.sum()
            g[name + "_raw"] = g.s / g.n
            g[name + "_shr"] = (g.s + k * lm) / (g.n + k)
            g["season"], g["week"] = s, w
            g = g.rename(columns={"n": name + "_n", "games": name + "_games"}).drop(columns="s")
            out.append(g.reset_index().rename(columns={"defteam": "opp"}))
    return pd.concat(out)


dp = todate(D["pass"], K_PASS, "dp")
dr = todate(D["rush"], K_RUSH, "dr")
dq = todate(D["proe"], 300, "dq")
defn = dp.merge(dr.drop(columns=[]), on=["opp", "season", "week"]).merge(dq, on=["opp", "season", "week"], how="left")
defn = defn.rename(columns={"dp_games_x": "games"}) if "dp_games_x" in defn else defn
defn["games"] = defn["dp_games"]
for m in ("dp_raw", "dr_raw"):
    defn[m + "_rank"] = defn.groupby(["season", "week"])[m].rank(method="first")  # 1 = best defense (lowest EPA)
for m in ("dp", "dr"):
    rk = defn[m + "_raw_rank"]
    defn[m + "_good10"] = (rk <= 10).astype(int)
    defn[m + "_soft10"] = (rk >= 23).astype(int)  # bottom 10 of 32

# ---------------- Player-week + usage ----------------
ps = pd.read_sql(
    f"""select player_id, position, season, week, team, opponent_team opp, carries, targets, attempts,
               fantasy_points_ppr ppr from core_player_stats
        where season_type='REG' and season in {SEASONS} and position in ('QB','RB','WR','TE')""", con)
sn = pd.read_sql(
    f"""select gsis_id player_id, season, week, offense_pct from mart_player_week
        where season_type='REG' and season in {SEASONS}""", con)
sn = sn.groupby(["player_id", "season", "week"], as_index=False).offense_pct.max()
ps = ps.merge(sn, on=["player_id", "season", "week"], how="left")
rt = pd.read_sql(f"""select gsis_id player_id, season, week, sum(routes) routes from mart_pff_receiving_week
                     where season_type='REG' and season in {SEASONS} group by 1,2,3""", con)
tdb = pd.read_sql(f"""select season, week, posteam team, count(*) team_db from core_pbp
                      where season_type='REG' and season in {SEASONS} and qb_dropback=1 and posteam is not null
                      group by 1,2,3""", con)
ps = ps.merge(rt, on=["player_id", "season", "week"], how="left").merge(tdb, on=["season", "week", "team"], how="left")
ps["routes"] = ps.routes.fillna(0)
ps["rshare"] = ps.routes / ps.team_db
ps = ps.sort_values(["player_id", "season", "week"])
ps["touch"] = ps.carries.fillna(0) + ps.targets.fillna(0)
for c in ("targets", "carries", "attempts", "offense_pct", "ppr", "routes", "rshare"):
    g = ps.groupby(["player_id", "season"])[c]
    ps[c + "_t3"] = g.transform(lambda x: x.shift(1).rolling(3, min_periods=1).mean())
    ps[c + "_std"] = g.transform(lambda x: x.shift(1).expanding().mean())
ps["prior_games"] = ps.groupby(["player_id", "season"]).cumcount()

sch = pd.read_sql(f"""select season, week, home_team, away_team, spread_line, total_line, home_score
                      from core_schedule where season_type='REG' and season in {SEASONS}""", con)
# sign check: spread_line > 0 => home favored; verify against result
chk = sch.dropna(subset=["spread_line", "home_score"]).copy()
home = pd.DataFrame({"season": sch.season, "week": sch.week, "team": sch.home_team,
                     "implied": (sch.total_line + sch.spread_line) / 2})
away = pd.DataFrame({"season": sch.season, "week": sch.week, "team": sch.away_team,
                     "implied": (sch.total_line - sch.spread_line) / 2})
imp = pd.concat([home, away]).dropna()
print("\nSign sanity (5 games): home-favored by spread_line>0 -> home implied should exceed away")
x = sch.dropna(subset=["spread_line"]).sample(5, random_state=1).copy()
x["home_impl"] = (x.total_line + x.spread_line) / 2; x["away_impl"] = (x.total_line - x.spread_line) / 2
print(x[["season", "week", "home_team", "away_team", "spread_line", "total_line", "home_impl", "away_impl"]].to_string())
fav_home = chk[chk.spread_line > 0]
print("corr(spread_line, home margin) =",
      round(np.corrcoef(chk.spread_line, chk.home_score - chk.merge(sch[['season','week','home_team','away_team']].assign(a=0), on=['season','week','home_team','away_team']).assign(aw=0).a * 0)[0, 1], 3) if False else "")

res = pd.read_sql(f"select season, week, home_team, away_team, spread_line, home_score, away_score from core_schedule "
                  f"where season_type='REG' and season in {SEASONS} and home_score is not null and spread_line is not null", con)
print("corr(spread_line, home_score-away_score) =", round(np.corrcoef(res.spread_line, res.home_score - res.away_score)[0, 1], 3),
      "(positive => positive spread = home favored)")

df = ps.merge(defn, on=["opp", "season", "week"], how="inner").merge(imp, on=["season", "week", "team"], how="left")
df = df[(df.games >= 4) & (df.prior_games >= 2)]
df = df[((df.position == "QB") & (df.attempts >= 10)) | ((df.position != "QB") & (df.touch >= 1))]
df = df.dropna(subset=["implied", "ppr_t3", "ppr_std", "offense_pct_t3", "dp_raw", "dr_raw"])
df["t"] = df.season * 100 + df.week
print("\nmodeling rows:", len(df), df.groupby(["position"]).size().to_dict())

# ---------------- Models ----------------
USAGE = {"WR": ["targets_t3", "targets_std", "offense_pct_t3", "offense_pct_std", "routes_t3", "routes_std", "rshare_t3", "rshare_std", "ppr_t3", "ppr_std"],
         "TE": ["targets_t3", "targets_std", "offense_pct_t3", "offense_pct_std", "routes_t3", "routes_std", "rshare_t3", "rshare_std", "ppr_t3", "ppr_std"],
         "RB": ["targets_t3", "targets_std", "carries_t3", "carries_std", "offense_pct_t3", "offense_pct_std", "routes_t3", "routes_std", "rshare_t3", "rshare_std", "ppr_t3", "ppr_std"],
         "QB": ["attempts_t3", "attempts_std", "carries_t3", "carries_std", "offense_pct_t3", "ppr_t3", "ppr_std"]}
DEF_RAW = {"WR": ["dp_raw"], "TE": ["dp_raw"], "RB": ["dp_raw", "dr_raw"], "QB": ["dp_raw"]}
DEF_SHR = {"WR": ["dp_shr"], "TE": ["dp_shr"], "RB": ["dp_shr", "dr_shr"], "QB": ["dp_shr"]}
TIER = {"WR": ["dp_good10", "dp_soft10"], "TE": ["dp_good10", "dp_soft10"],
        "RB": ["dp_good10", "dp_soft10", "dr_good10", "dr_soft10"], "QB": ["dp_good10", "dp_soft10"]}


def specs(pos):
    u = USAGE[pos]
    return {"M0": u, "M1": u + DEF_RAW[pos], "M1s": u + DEF_SHR[pos], "M2": u + TIER[pos],
            "M3": u + ["implied"], "M4": u + ["implied"] + DEF_RAW[pos], "M4s": u + ["implied"] + DEF_SHR[pos]}


def fit_pred(kind, Xtr, ytr, Xte):
    mu, sd = Xtr.mean(), Xtr.std().replace(0, 1)
    A, B = (Xtr - mu) / sd, (Xte - mu) / sd
    if kind == "ols":
        m = sm.OLS(ytr.values, sm.add_constant(A, has_constant="add")).fit()
        return m.predict(sm.add_constant(B, has_constant="add"))
    if kind == "ridge":
        return Ridge(alpha=10.0).fit(A, ytr).predict(B)
    m = lgb.LGBMRegressor(n_estimators=150, learning_rate=0.05, num_leaves=8, min_child_samples=30,
                          subsample=.8, subsample_freq=1, colsample_bytree=.8, verbose=-1, random_state=0)
    return m.fit(A, ytr).predict(B)


tlist = sorted(df.t.unique())
MIN_TRAIN = 1500
preds = []  # rows: pos, kind, model, idx, pred
for pos in ("WR", "TE", "RB", "QB"):
    d = df[df.position == pos]
    sp = specs(pos)
    for t in tlist:
        te = d[d.t == t]
        tr = d[d.t < t]
        if len(te) == 0 or len(tr) < (MIN_TRAIN if pos in ("WR",) else 600 if pos == "RB" else 300):
            continue
        for kind in ("ols", "ridge", "lgbm"):
            for mname, cols in sp.items():
                if kind == "lgbm" and mname not in ("M0", "M1", "M3", "M4"):
                    continue
                p = fit_pred(kind, tr[cols], tr.ppr, te[cols])
                preds.append(pd.DataFrame({"pos": pos, "kind": kind, "model": mname, "idx": te.index, "pred": p}))
P = pd.concat(preds)
P = P.merge(df[["ppr", "season", "week", "position"]], left_on="idx", right_index=True)
P["err"] = P.pred - P.ppr


def metr(g):
    y = g.ppr
    return pd.Series({"n": len(g), "rmse": np.sqrt((g.err ** 2).mean()), "mae": g.err.abs().mean(),
                      "r2": 1 - (g.err ** 2).sum() / ((y - y.mean()) ** 2).sum()})


def table(P, scope):
    m = P.groupby(["pos", "kind", "model"]).apply(metr).reset_index()
    base = m[m.model == "M0"].set_index(["pos", "kind"])
    m["d_rmse_vs_M0"] = m.apply(lambda r: r.rmse - base.loc[(r.pos, r.kind), "rmse"], axis=1)
    m["d_r2_vs_M0"] = m.apply(lambda r: r.r2 - base.loc[(r.pos, r.kind), "r2"], axis=1)
    m["scope"] = scope
    m["flag_n_lt_50"] = m.n < 50
    return m


M_all = table(P, "2025-26 walk-forward")
M_26 = table(P[P.season == 2026], "2026 only")
M = pd.concat([M_all, M_26])
M.round(4).to_csv(f"{OUT}/test2_models.csv", index=False)
V = M[M.model.isin(["M0", "M3", "M4", "M4s", "M1", "M1s"])].copy()
V.round(4).to_csv(f"{OUT}/test3_vegas.csv", index=False)

# bootstrap-ish significance: paired MSE difference across player-weeks (OLS)
def paired(P, a, b, kind="ols"):
    rows = []
    for pos in ("WR", "TE", "RB", "QB"):
        x = P[(P.pos == pos) & (P.kind == kind)]
        pa = x[x.model == a].set_index("idx").err; pb = x[x.model == b].set_index("idx").err
        j = pa.index.intersection(pb.index)
        d = pa[j] ** 2 - pb[j] ** 2  # positive => b better
        t = stats.ttest_1samp(d, 0)
        rows.append(dict(pos=pos, a=a, b=b, n=len(j), mse_gain=d.mean(), t=t.statistic, p=t.pvalue))
    return pd.DataFrame(rows)


PT = pd.concat([paired(P, "M0", "M1"), paired(P, "M0", "M1s"), paired(P, "M0", "M2"), paired(P, "M0", "M3"),
                paired(P, "M3", "M4"), paired(P, "M3", "M4s"), paired(P, "M1", "M4")])
print("\nOLS paired MSE test (gain>0 means second model better):\n", PT.round(4).to_string())

# ---------------- coefficients (full-sample OLS, per SD) ----------------
coefs = []
for pos in ("WR", "TE", "RB", "QB"):
    d = df[df.position == pos]
    for mname in ("M1", "M1s", "M4", "M4s"):
        cols = specs(pos)[mname]
        mu, sd = d[cols].mean(), d[cols].std()
        X = sm.add_constant((d[cols] - mu) / sd)
        f = sm.OLS(d.ppr.values, X).fit(cov_type="cluster", cov_kwds={"groups": d.team.values})
        for c in (DEF_RAW[pos] + DEF_SHR[pos]):
            if c in cols:
                ci = f.conf_int().loc[c]
                coefs.append(dict(pos=pos, model=mname, feature=c, pts_per_SD=f.params[c], lo=ci[0], hi=ci[1],
                                  p=f.pvalues[c], n=len(d)))
C = pd.DataFrame(coefs)
print("\nCoefficients (PPR pts per 1 SD of def EPA; positive = softer defense => more points expected? see sign):\n",
      C.round(3).to_string())
C.round(4).to_csv(f"{OUT}/test2_coefficients.csv", index=False)

# ---------------- close calls ----------------
def close_calls(P, base, alt, kind="ols", thr=1.5):
    rows = []
    for pos in ("WR", "TE", "RB", "QB"):
        x = P[(P.pos == pos) & (P.kind == kind)]
        a = x[x.model == base].set_index("idx"); b = x[x.model == alt].set_index("idx")[["pred"]].rename(columns={"pred": "alt"})
        z = a.join(b, how="inner")
        tot = hit0 = hit1 = dis = dis_hit1 = 0
        for (s, w), g in z.groupby(["season", "week"]):
            p0, p1, y = g.pred.values, g.alt.values, g.ppr.values
            i, j = np.triu_indices(len(g), 1)
            m = (np.abs(p0[i] - p0[j]) <= thr) & (y[i] != y[j])
            i, j = i[m], j[m]
            if len(i) == 0:
                continue
            win = y[i] > y[j]
            c0 = (p0[i] > p0[j]) == win
            c1 = (p1[i] > p1[j]) == win
            d = (p0[i] > p0[j]) != (p1[i] > p1[j])
            tot += len(i); hit0 += c0.sum(); hit1 += c1.sum(); dis += d.sum(); dis_hit1 += (c1 & d).sum()
        rows.append(dict(pos=pos, base=base, alt=alt, close_pairs=tot, base_hit=hit0 / tot if tot else np.nan,
                         alt_hit=hit1 / tot if tot else np.nan, disagree_pairs=dis,
                         alt_wins_when_disagree=dis_hit1 / dis if dis else np.nan))
    return pd.DataFrame(rows)


CC = pd.concat([close_calls(P, "M0", "M1"), close_calls(P, "M0", "M1s"), close_calls(P, "M0", "M2"),
                close_calls(P, "M0", "M3"), close_calls(P, "M3", "M4"), close_calls(P, "M3", "M4s")])
CC.round(4).to_csv(f"{OUT}/test_close_calls.csv", index=False)
print("\nClose calls (within 1.5 pts under base model):\n", CC.round(3).to_string())

# ---------------- chart ----------------
g = M_all[(M_all.kind == "ols") & (M_all.model.isin(["M1", "M2", "M3", "M4"]))]
pv = g.pivot(index="pos", columns="model", values="d_r2_vs_M0")[["M1", "M2", "M3", "M4"]]
ax = pv.plot.bar(figsize=(7, 4.5), rot=0)
ax.axhline(0, c="k", lw=.6); ax.set_ylabel("Out-of-sample R² gain over M0 (OLS)")
ax.set_title("Walk-forward R² gain vs usage-only (2025-26)")
plt.tight_layout(); plt.savefig(f"{OUT}/chart_r2_gain.png", dpi=130); plt.close()

pd.set_option("display.width", 200)
print("\nMODEL TABLE (OLS, 2025-26):\n", M_all[M_all.kind == "ols"].round(4).to_string())
print("\nMODEL TABLE (ridge):\n", M_all[M_all.kind == "ridge"].round(4)[["pos","model","n","rmse","r2","d_r2_vs_M0"]].to_string())
print("\nMODEL TABLE (lgbm):\n", M_all[M_all.kind == "lgbm"].round(4)[["pos","model","n","rmse","r2","d_r2_vs_M0"]].to_string())
print("\n2026 only OLS:\n", M_26[M_26.kind == "ols"].round(4)[["pos","model","n","rmse","r2","d_r2_vs_M0"]].to_string())
