"""Walk-forward test of the wheel's matchup stats. Rules: pass_mark.md. Reads database/fdb.db read-only."""
import sqlite3
import numpy as np
import pandas as pd

c = sqlite3.connect("file:database/fdb.db?mode=ro", uri=True, timeout=60)
q = lambda s: pd.read_sql_query(s, c)
GROUP = {**dict.fromkeys(["DT", "NT", "DE", "DL"], "DL"), **dict.fromkeys(["LB", "ILB", "MLB", "OLB"], "LB"),
         "CB": "CB", **dict.fromkeys(["S", "SS", "FS", "SAF"], "S")}

stats = q("""SELECT season, week, player_id gsis_id, COALESCE(def_tackles_solo,0)+COALESCE(def_tackles_with_assist,0)
             +COALESCE(def_tackle_assists,0) tkl, COALESCE(def_sacks,0) sacks FROM core_player_stats
             WHERE season_type='REG' AND season>=2019""")
snaps = q("""SELECT season, week, gsis_id, team, position, defense_pct FROM mart_player_week
             WHERE season_type='REG' AND season>=2019 AND defense_snaps>0""")
opp = q("""SELECT season, week, team, opponent FROM mart_team_week_opponent WHERE season_type='REG' AND season>=2019""")
d = snaps.merge(stats, how="left").merge(opp).fillna({"tkl": 0, "sacks": 0})
d["group"] = d.position.map(GROUP)
d = d.dropna(subset=["group"]).sort_values(["season", "gsis_id", "week"]).reset_index(drop=True)

# baseline features: earlier games of the same season only
g = d.groupby(["season", "gsis_id"])
for col in ("tkl", "sacks"):
    d[f"{col}_l4"] = g[col].transform(lambda s: s.shift().rolling(4, min_periods=1).mean())
    d[f"{col}_avg"] = g[col].transform(lambda s: s.shift().expanding().mean())
d["snap3"] = g.defense_pct.transform(lambda s: s.shift().rolling(3, min_periods=1).mean())
d["prior"] = g.cumcount()

# team-game totals of what each offense conceded to each group
tg = d.groupby(["season", "week", "opponent", "team", "group"], as_index=False).tkl.sum().rename(columns={"opponent": "off", "team": "dfn"})


def split_half_k(frame, key):
    """games at which the stat is half signal: n(1-r)/r, r = odd/even week correlation on 2019-2020."""
    x = frame[frame.season <= 2020].copy()
    x["half"] = x.week % 2
    m = x.groupby(["season", key, "half"]).val.mean().unstack()
    r = max(m.corr().iloc[0, 1], 0.02)
    n = x.groupby(["season", key, "half"]).size().mean()
    return min(n * (1 - r) / r, 200.0), r


alpha = {}
for grp in ("DL", "LB", "S", "CB"):
    alpha[grp], r = split_half_k(tg[tg.group == grp].rename(columns={"tkl": "val"}), "off")
    print(f"{grp}: split-half r {r:.2f}, ridge penalty {alpha[grp]:.1f} games")


def ridge_offense(hist, a):
    offs, dfns = sorted(hist.off.unique()), sorted(hist.dfn.unique())
    X = np.zeros((len(hist), len(offs) + len(dfns)))
    X[np.arange(len(hist)), pd.Categorical(hist.off, offs).codes] = 1
    X[np.arange(len(hist)), len(offs) + pd.Categorical(hist.dfn, dfns).codes] = 1
    y = hist.tkl.to_numpy(float)
    b = np.linalg.solve(X.T @ X + a * np.eye(X.shape[1]), X.T @ (y - y.mean()))
    return dict(zip(offs, b[:len(offs)]))


adj, raw = [], []
for (season, grp), x in tg.groupby(["season", "group"]):
    for week in range(5, 19):
        h = x[x.week < week]
        if h.empty:
            continue
        adj += [(season, week, t, grp, v) for t, v in ridge_offense(h, alpha[grp]).items()]
        raw += [(season, week, t, grp, v) for t, v in h.groupby("off").tkl.mean().items()]
for name, rows in (("m_adj", adj), ("m_raw", raw)):
    d = d.merge(pd.DataFrame(rows, columns=["season", "week", "opponent", "group", name]), how="left")

# pass blocking grade and listed starter's pressure-to-sack, both to date
pb = q("SELECT season, week, team, grade_x_snaps gx, pass_block_snaps n FROM mart_wheel_passblock_week WHERE season>=2019")
qb = q("SELECT season, week, CAST(player_id AS TEXT) pff_id, sacks, pressures FROM mart_wheel_qb_week WHERE season>=2019")
st = q("SELECT season, week, team, pff_id FROM mart_wheel_starter_week WHERE season>=2019")
x = qb[qb.season <= 2020].copy()
x["half"] = x.week % 2
h = x.groupby(["season", "pff_id", "half"])[["sacks", "pressures"]].sum()
h = h[h.pressures >= 30]
rate = (h.sacks / h.pressures).unstack().dropna()
r = max(rate.corr().iloc[0, 1], 0.02)
kq = h.pressures.mean() * (1 - r) / r
print(f"P2S: split-half r {r:.2f}, shrink {kq:.0f} pressures")
pbv, p2v = [], []
for season, sx in st.groupby("season"):
    for week in range(5, 19):
        hp = pb[(pb.season == season) & (pb.week < week)].groupby("team")[["gx", "n"]].sum()
        pbv += [(season, week, t, v) for t, v in (hp.gx / hp.n).items()]
        hq = qb[(qb.season == season) & (qb.week < week)]
        if hq.empty:
            continue
        league = hq.sacks.sum() / hq.pressures.sum()
        t = hq.groupby("pff_id")[["sacks", "pressures"]].sum()
        for row in sx[sx.week == week].itertuples():
            s, p = t.loc[row.pff_id] if row.pff_id in t.index else (0, 0)
            p2v.append((season, week, row.team, (s + kq * league) / (p + kq)))
d = d.merge(pd.DataFrame(pbv, columns=["season", "week", "opponent", "pass_block"]), how="left")
d = d.merge(pd.DataFrame(p2v, columns=["season", "week", "opponent", "p2s"]).drop_duplicates(["season", "week", "opponent"]), how="left")

d = d[(d.prior >= 3) & (d.snap3 >= 0.5) & (d.week >= 5)].copy()
d["t"] = d.season * 100 + d.week


def walk(x, target, extra):
    """out-of-sample errors of baseline and baseline+extra, both fitted on strictly earlier weeks."""
    base = [f"{target}_l4", f"{target}_avg", "snap3"]
    x = x.dropna(subset=base + [extra]).sort_values("t")
    A = np.column_stack([np.ones(len(x))] + [x[k] for k in base + [extra]]).astype(float)
    y, t, season = x[target].to_numpy(float), x.t.to_numpy(), x.season.to_numpy()
    out = []
    for week in np.unique(t[season >= 2021]):
        tr, te = t < week, t == week
        p = [A[te][:, cols] @ np.linalg.lstsq(A[tr][:, cols], y[tr], rcond=None)[0] for cols in ([0, 1, 2, 3], [0, 1, 2, 3, 4])]
        out.append((week // 100, week, y[te] - p[0], y[te] - p[1]))
    return out


def score(weeks, rmse):
    def err(e):
        return np.sqrt(np.mean(e ** 2)) if rmse else np.mean(np.abs(e))
    f = (lambda e: e ** 2) if rmse else np.abs
    a = np.array([f(w[2]).sum() for w in weeks]); b = np.array([f(w[3]).sum() for w in weeks])
    n = np.array([len(w[2]) for w in weeks])
    root = np.sqrt if rmse else (lambda v: v)
    i = np.random.default_rng(1).integers(0, len(weeks), (4000, len(weeks)))
    boot = 1 - root(b[i].sum(1) / n[i].sum(1)) / root(a[i].sum(1) / n[i].sum(1))
    gain = 1 - err(np.concatenate([w[3] for w in weeks])) / err(np.concatenate([w[2] for w in weeks]))
    return gain, np.percentile(boot, [2.5, 97.5]), int(n.sum())


TESTS = [(f"{g} tackles", g, "tkl", "m_adj", False) for g in ("LB", "S", "CB", "DL")] + \
        [("pass block → sacks", None, "sacks", "pass_block", True), ("QB P2S → sacks", None, "sacks", "p2s", True)] + \
        [(f"(raw, not deciding) {g} tackles", g, "tkl", "m_raw", False) for g in ("LB", "S", "CB", "DL")]
res = []
for name, grp, target, extra, rmse in TESTS:
    x = d[d.group == grp] if grp else d[(d.group == "DL") | (d.position == "OLB")]
    w = walk(x, target, extra)
    main = [r for r in w if r[0] <= 2025]
    gain, ci, n = score(main, rmse)
    yr = {s: score([r for r in main if r[0] == s], rmse)[0] for s in range(2021, 2026)}
    g26 = score([r for r in w if r[0] == 2026], rmse)[0]
    ok = gain >= .02 and sum(v > 0 for v in yr.values()) >= 4 and ci[0] > 0 and g26 > 0
    res.append({"stat": name, "rows": n, "gain_pct": round(100 * gain, 2), "ci_low": round(100 * ci[0], 2),
                "ci_high": round(100 * ci[1], 2), "seasons_better": sum(v > 0 for v in yr.values()),
                "gain_2026_pct": round(100 * g26, 2), "passes": ok})
out = pd.DataFrame(res)
out.to_csv("analysis/wheel_v2/results.csv", index=False)
print(out.to_string(index=False))
