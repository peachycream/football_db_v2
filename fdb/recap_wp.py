"""Phase 18d: win probability for one MFL head-to-head, after every scoring play (PHASE18_SPEC.md). Read-only on the DB.

Model (stdlib + a seeded RNG; nothing fitted beyond per-position spread):
  * Points so far per franchise = the sum of mart_recap_play_points up to that play (it reproduces MFL's reported scores).
  * Each starter's remaining mean = (position-calibrated, see calibration()) pregame projection x (his game's seconds remaining / 3600): 1 before kickoff, 0 after the
    final play; overtime follows its own clock. The projection is the LAST core_mfl_projected_scores snapshot strictly before
    the week's first kickoff; a starter without one gets the mean of his last 4 reported scores, flagged.
  * Remaining spread = per-position SD of weekly reported starter scores (this league, 2023 on) x sqrt(fraction remaining).
  * 10,000 draws with a fixed seed; the standard normals are drawn once per starter (common random numbers), so the curve does
    not jitter. P(A finishes ahead), P(tie) and P(B ahead) are reported separately (a tie is |final difference| < 0.025).
  * A play's swing = WP after it minus WP at the same instant with that play's points removed (clock movement is not a swing).
Output (not a table): output/recap/<league>_<season>_w<week>/wp.csv, wp_summary.json, wp_curve.png.
Run: python -m fdb.recap_wp --league 30590 --season 2026 --week 11 --a 0013 --b 0014
"""
import argparse
import bisect
import csv
import json
import math
import random
import sqlite3
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .timeutil import eastern_to_utc, parse_utc

DRAWS = 10_000
SEED = 20261128
SD_FROM_SEASON = 2023


def _ts(s):
    return parse_utc(s).timestamp()


def connect_ro():
    c = sqlite3.connect(f"file:{config.DB_PATH.as_posix()}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def position_sd(conn, league, upto_season):
    """-> {position: SD of a starter's weekly reported score}. NULL score = no stats = 0 (MFL leaves it blank)."""
    by = defaultdict(list)
    for r in conn.execute("""SELECT p.position pos, COALESCE(l.score, 0) s FROM core_mfl_lineups l
            JOIN core_mfl_players p ON p.season = l.season AND p.league_id = l.league_id AND p.id = l.id
            WHERE l.league_id = ? AND l.status = 'starter' AND l.season BETWEEN ? AND ? AND l.season_type = 'REG'""",
                          (league, SD_FROM_SEASON, upto_season)):
        by[r["pos"]].append(r["s"])
    return {p: statistics.pstdev(v) for p, v in by.items() if len(v) > 30}


def first_kickoff(conn, season, week):
    g = conn.execute("SELECT gameday, gametime FROM core_schedule WHERE season = ? AND week = ? AND season_type = 'REG' "
                     "ORDER BY gameday, gametime", (season, week)).fetchall()
    return min(eastern_to_utc(r["gameday"], r["gametime"]) for r in g)


def projections(conn, league, season, week, ko):
    """-> ({mfl_id: score}, snapshot_at): the last snapshot strictly before the first kickoff."""
    best = None
    for r in conn.execute("SELECT DISTINCT snapshot_at FROM core_mfl_projected_scores WHERE league_id = ? AND season = ? AND week = ?",
                          (league, season, week)):
        s = r["snapshot_at"]
        t = parse_utc(f"{s[:4]}-{s[4:6]}-{s[6:8]}T{s[9:11]}:{s[11:13]}:{s[13:15]}Z")
        if t < ko and (best is None or s > best):
            best = s
    if best is None:
        return {}, None
    return {r["id"]: r["score"] for r in conn.execute(
        "SELECT id, score FROM core_mfl_projected_scores WHERE league_id = ? AND season = ? AND week = ? AND snapshot_at = ? AND score IS NOT NULL",
        (league, season, week, best))}, best


def trailing_mean(conn, league, season, week, mfl_id):
    rows = conn.execute("""SELECT score FROM mart_mfl_reported_week WHERE league_id = ? AND mfl_id = ? AND score IS NOT NULL
                           AND season_type = 'REG' AND (season < ? OR (season = ? AND week < ?))
                           ORDER BY season DESC, week DESC LIMIT 4""", (league, mfl_id, season, season, week)).fetchall()
    return (sum(r["score"] for r in rows) / len(rows)) if rows else None


def calibration(conn, league, season, week):
    """-> {position: sum(reported) / sum(projected)} over the season's earlier weeks (starters that had a pre-kickoff projection).
    MFL's offensive projections run 2-3x what the same players report; IDP is close. Used only with calibrate=True."""
    num, den = defaultdict(float), defaultdict(float)
    for w in range(1, week):
        try:
            proj, snap = projections(conn, league, season, w, first_kickoff(conn, season, w))
        except ValueError:
            continue
        if not proj:
            continue
        for r in conn.execute("""SELECT p.position pos, l.id, COALESCE(l.score, 0) s FROM core_mfl_lineups l
                JOIN core_mfl_players p ON p.season = l.season AND p.league_id = l.league_id AND p.id = l.id
                WHERE l.league_id = ? AND l.season = ? AND l.week = ? AND l.status = 'starter'""", (league, season, w)):
            if r["id"] in proj:
                num[r["pos"]] += r["s"]
                den[r["pos"]] += proj[r["id"]]
    return {p: num[p] / den[p] for p in den if den[p] > 0}


def game_clocks(conn, season, week):
    """-> {game_id: (times[], gsr[], end_t)}: every play's wall-clock instant (forward-filled where the source has none) and the
    seconds left in the game at that snap."""
    out = {}
    cur = conn.execute("""SELECT game_id, play_id, time_of_day, game_seconds_remaining g FROM core_pbp
                          WHERE season = ? AND week = ? AND season_type = 'REG' AND game_seconds_remaining IS NOT NULL
                          ORDER BY game_id, play_id""", (season, week))
    cur_game, ts, gs, last = None, [], [], None
    rows = cur.fetchall()
    by = defaultdict(list)
    for r in rows:
        by[r["game_id"]].append(r)
    for gid, rs in by.items():
        ts, gs, last = [], [], None
        for r in rs:
            if r["time_of_day"]:
                last = _ts(r["time_of_day"])
            if last is None:
                continue
            ts.append(last)
            gs.append(float(r["g"]))
        out[gid] = (ts, gs)
    return out


def remaining_frac(clock, t):
    """Fraction of the game left at instant t: 1 before the first snap, then the clock of the last snap at or before t, 0 once the
    last play is done."""
    ts, gs = clock
    if not ts or t < ts[0]:
        return 1.0
    i = bisect.bisect_right(ts, t) - 1
    if i >= len(ts) - 1 and gs[-1] <= 0:
        return 0.0
    return max(0.0, min(1.0, gs[i] / 3600.0))


def normal_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def run(league, season, week, fa, fb, conn=None, calibrate=True):
    own = conn is None
    conn = conn or connect_ro()
    ko = first_kickoff(conn, season, week)
    proj, snap = projections(conn, league, season, week, ko)
    sd = position_sd(conn, league, season)
    factor = calibration(conn, league, season, week) if calibrate else {}
    clocks = game_clocks(conn, season, week)
    # starters of the two franchises, their game (through the exact gsis -> roster team -> schedule), position
    sched = conn.execute("SELECT game_id, home_team, away_team FROM core_schedule WHERE season = ? AND week = ? AND season_type = 'REG'",
                         (season, week)).fetchall()
    alias = {r["abbr"]: r["team"] for r in conn.execute("SELECT abbr, team FROM team_aliases")}
    team_game = {}
    for g in sched:
        team_game[alias.get(g["home_team"], g["home_team"])] = g["game_id"]
        team_game[alias.get(g["away_team"], g["away_team"])] = g["game_id"]
    roster = {r["gsis_id"]: alias.get(r["team"], r["team"]) for r in conn.execute(
        "SELECT gsis_id, team FROM core_rosters_weekly WHERE season = ? AND week = ? AND gsis_id IS NOT NULL", (season, week))}
    starters, flags = [], []
    for r in conn.execute("""SELECT l.franchise_id f, l.id mfl_id, l.score, p.position pos, p.name, i.gsis_id FROM core_mfl_lineups l
            LEFT JOIN core_mfl_players p ON p.season = l.season AND p.league_id = l.league_id AND p.id = l.id
            LEFT JOIN player_ids i ON i.source = 'mfl' AND i.source_id = l.id
            WHERE l.league_id = ? AND l.season = ? AND l.week = ? AND l.status = 'starter' AND l.franchise_id IN (?, ?)""",
                          (league, season, week, fa, fb)):
        gid = team_game.get(roster.get(r["gsis_id"])) if r["gsis_id"] else None
        mu, src = proj.get(r["mfl_id"]), "snapshot"
        if mu is not None:
            mu = mu * factor.get(r["pos"], 1.0)
        if mu is None:
            mu, src = trailing_mean(conn, league, season, week, r["mfl_id"]), "trailing4"
        if mu is None:
            mu, src = 0.0, "none"
        if src != "snapshot":
            flags.append((r["f"], r["mfl_id"], r["name"], r["pos"], src, round(mu, 2)))
        starters.append({"f": r["f"], "mfl_id": r["mfl_id"], "name": r["name"], "pos": r["pos"], "mu": float(mu), "src": src,
                         "sd": sd.get(r["pos"], 0.0), "game": gid if gid in clocks else None, "sign": 1 if r["f"] == fa else -1})
    # scoring plays (one entry per game/play, both franchises)
    ev = conn.execute("""SELECT franchise_id f, mfl_id, game_id, play_id, event, points, units, qtr, game_seconds_remaining g, time_of_day, "desc" d
                         FROM mart_recap_play_points WHERE league_id = ? AND season = ? AND week = ? AND franchise_id IN (?, ?)""",
                      (league, season, week, fa, fb)).fetchall()
    names = {s["mfl_id"]: s["name"] for s in starters}
    plays = {}
    for r in ev:
        k = (r["game_id"], r["play_id"])
        p = plays.setdefault(k, {"game": r["game_id"], "play_id": r["play_id"], "qtr": r["qtr"], "g": r["g"], "tod": r["time_of_day"],
                                 "desc": r["d"], "d": 0.0, "parts": defaultdict(float), "events": defaultdict(list), "units": defaultdict(float)})
        sign = 1 if r["f"] == fa else -1
        p["d"] += sign * r["points"]
        p["parts"][(r["f"], r["mfl_id"])] += r["points"]
        p["events"][(r["f"], r["mfl_id"])].append(r["event"])
        p["units"][(r["f"], r["mfl_id"], r["event"])] += r["units"]
    # an instant for every play: its own time_of_day, else the nearest earlier snap of the same game (by play_id)
    play_t = {}
    for gid, (ts, gs) in clocks.items():
        pass
    tmap = defaultdict(dict)
    last = {}
    for r in conn.execute("SELECT game_id, play_id, time_of_day FROM core_pbp WHERE season = ? AND week = ? AND season_type = 'REG' ORDER BY game_id, play_id",
                          (season, week)):
        if r["time_of_day"]:
            last[r["game_id"]] = _ts(r["time_of_day"])
        if r["game_id"] in last:
            tmap[r["game_id"]][r["play_id"]] = last[r["game_id"]]
    seq = sorted(plays.values(), key=lambda p: (tmap[p["game"]].get(p["play_id"], 0.0), p["play_id"]))
    for p in seq:
        p["t"] = tmap[p["game"]].get(p["play_id"])
    seq = [p for p in seq if p["t"] is not None]

    # simulation setup: standard normals once per starter; V_g[k] = sum over the game's starters of sign * sd * z
    rng = random.Random(SEED)
    games = sorted({s["game"] for s in starters if s["game"]})
    V = {g: [0.0] * DRAWS for g in games}
    for s in starters:
        z = [rng.gauss(0.0, 1.0) for _ in range(DRAWS)]
        if s["game"] and s["sd"]:
            c, v = s["sign"] * s["sd"], V[s["game"]]
            for k in range(DRAWS):
                v[k] += c * z[k]

    def wp(t, cur_diff):
        rem = {g: remaining_frac(clocks[g], t) for g in games}
        mean = sum(s["sign"] * s["mu"] * rem[s["game"]] for s in starters if s["game"])
        base = cur_diff + mean
        act = [(math.sqrt(r), V[g]) for g, r in rem.items() if r > 0]
        a = b = tie = 0
        if not act:
            return (1.0, 0.0, 0.0) if base > 0.025 else ((0.0, 1.0, 0.0) if base < -0.025 else (0.0, 0.0, 1.0)), rem
        for k in range(DRAWS):
            d = base
            for sq, v in act:
                d += sq * v[k]
            if d > 0.025:
                a += 1
            elif d < -0.025:
                b += 1
            else:
                tie += 1
        return (a / DRAWS, b / DRAWS, tie / DRAWS), rem

    rows = []
    first_t = ko.timestamp()
    (pa, pb, pt), _ = wp(first_t - 1, 0.0)
    rows.append({"kind": "pregame", "t": first_t, "cum_a": 0.0, "cum_b": 0.0, "wp_a": pa, "wp_b": pb, "tie": pt, "swing": 0.0,
                 "who": "", "desc": "pregame (projections)", "points": 0.0})
    cum_a = cum_b = 0.0
    for p in seq:
        pa0 = None
        da = sum(v for (f, m), v in p["parts"].items() if f == fa)
        db = sum(v for (f, m), v in p["parts"].items() if f == fb)
        (xa, _, _), _ = wp(p["t"], (cum_a - cum_b))                 # same instant, this play's points not yet counted
        cum_a += da
        cum_b += db
        (pa, pb, pt), _ = wp(p["t"], cum_a - cum_b)
        who = "; ".join(f"{names.get(m, m)} ({','.join(sorted(set(e)))}) {p['parts'][(f, m)]:+.2f}" for (f, m), e in p["events"].items())
        rows.append({"kind": "play", "t": p["t"], "game_id": p["game"], "play_id": p["play_id"], "qtr": p["qtr"], "cum_a": round(cum_a, 2),
                     "cum_b": round(cum_b, 2), "wp_a": pa, "wp_b": pb, "tie": pt, "swing": pa - xa, "who": who, "desc": p["desc"],
                     "points": round(p["d"], 2), "gsr": p["g"],
                     "parts": [{"f": f, "mfl_id": m, "name": names.get(m, m), "pts": v,
                                "events": {e: p["units"][(f, m, e)] for e in sorted(set(p["events"][(f, m)]))}}
                               for (f, m), v in p["parts"].items()]})
    # window boundaries: the instant each slot's last game ends (a slot = same gameday and kickoff hour bucket as in 18a)
    slot_of = {}
    for g in conn.execute("SELECT game_id, gameday, gametime FROM core_schedule WHERE season = ? AND week = ? AND season_type = 'REG'", (season, week)):
        h = int(g["gametime"].split(":")[0])
        slot_of[g["game_id"]] = f"{g['gameday']} {'early' if h < 15 else ('late' if h < 19 else 'night')}"
    ends = defaultdict(float)
    starts = {}
    for g in games:
        ts, gs = clocks[g]
        if ts:
            ends[slot_of.get(g, "?")] = max(ends[slot_of.get(g, "?")], ts[-1])
            starts[slot_of.get(g, "?")] = min(starts.get(slot_of.get(g, "?"), ts[0]), ts[0])
    kick_et = {}
    for g in conn.execute("SELECT game_id, gameday, gametime FROM core_schedule WHERE season = ? AND week = ? AND season_type = 'REG'", (season, week)):
        s = slot_of.get(g["game_id"])
        if s and (s not in kick_et or g["gametime"] < kick_et[s][1]):
            kick_et[s] = (g["gameday"], g["gametime"])
    for slot, t_end in sorted(ends.items(), key=lambda kv: kv[1]):
        done = [r for r in rows if r["kind"] == "play" and r["t"] <= t_end]
        ca, cb = (done[-1]["cum_a"], done[-1]["cum_b"]) if done else (0.0, 0.0)
        (pa, pb, pt), _ = wp(t_end + 1, ca - cb)
        rows.append({"kind": "window_end", "t": t_end, "cum_a": ca, "cum_b": cb, "wp_a": pa, "wp_b": pb, "tie": pt, "swing": 0.0,
                     "who": slot, "desc": f"window end {slot}", "points": 0.0})
    rows.sort(key=lambda r: (r["t"], {"pregame": 0, "play": 1, "window_end": 2}[r["kind"]]))
    final_t = max(r["t"] for r in rows) + 3600
    done = [r for r in rows if r["kind"] == "play"]
    ca, cb = (done[-1]["cum_a"], done[-1]["cum_b"]) if done else (0.0, 0.0)
    (pa, pb, pt), _ = wp(final_t, ca - cb)
    rows.append({"kind": "final", "t": final_t, "cum_a": ca, "cum_b": cb, "wp_a": pa, "wp_b": pb, "tie": pt, "swing": 0.0, "who": "",
                 "desc": "final", "points": 0.0})

    # sanity and summary
    mu_a = sum(s["mu"] for s in starters if s["f"] == fa and s["game"])
    mu_b = sum(s["mu"] for s in starters if s["f"] == fb and s["game"])
    var = sum(s["sd"] ** 2 for s in starters if s["game"])
    analytic = normal_cdf((mu_a - mu_b) / math.sqrt(var)) if var else None
    rep = {r["id"]: r["score"] for r in conn.execute("SELECT DISTINCT id, score FROM core_mfl_weekly_results WHERE league_id = ? AND season = ? AND week = ? AND id IN (?, ?)",
                                                     (league, season, week, fa, fb))}
    winner = fa if rep.get(fa, 0) > rep.get(fb, 0) else fb
    wcol = "wp_a" if winner == fa else "wp_b"
    swings = sorted((r for r in rows if r["kind"] == "play"), key=lambda r: -abs(r["swing"]))[:5]
    summary = {
        "league": league, "season": season, "week": week, "a": fa, "b": fb, "draws": DRAWS, "seed": SEED, "snapshot_at": snap, "calibrated": calibrate, "calibration_factors": {k: round(v, 3) for k, v in factor.items()},
        "first_kickoff_utc": ko.isoformat(), "projection_flags": flags, "starters": len(starters),
        "unplaced_starters": [(s["f"], s["mfl_id"], s["name"]) for s in starters if not s["game"]],
        "pregame": {"wp_a": rows[0]["wp_a"], "wp_b": rows[0]["wp_b"], "tie": rows[0]["tie"], "analytic_wp_a": analytic,
                    "projection_gap": round(mu_a - mu_b, 2), "proj_a": round(mu_a, 2), "proj_b": round(mu_b, 2)},
        "final": {"wp_a": rows[-1]["wp_a"], "wp_b": rows[-1]["wp_b"], "tie": rows[-1]["tie"], "cum_a": rows[-1]["cum_a"], "cum_b": rows[-1]["cum_b"],
                  "mfl_a": rep.get(fa), "mfl_b": rep.get(fb)},
        "winner": winner, "winner_min_wp_incl_pregame": min(r[wcol] for r in rows),
        "winner_min_wp_in_play": min(r[wcol] for r in rows if r["kind"] != "pregame"),
        "winner_min_at": next((r["desc"] or r["who"]) for r in rows if r["kind"] != "pregame" and r[wcol] == min(x[wcol] for x in rows if x["kind"] != "pregame"))[:120],
        "windows": [{"slot": s, "t0": starts[s], "t1": e, "kickoff_et": " ".join(kick_et.get(s, ("", "")))} for s, e in sorted(ends.items(), key=lambda kv: kv[1])],
        "window_boundaries": [(r["who"], round(r["cum_a"], 2), round(r["cum_b"], 2), round(r["wp_a"], 4)) for r in rows if r["kind"] == "window_end"],
        "top_swings": [{"who": r["who"], "desc": (r["desc"] or "")[:100], "swing": round(r["swing"], 4), "wp_after": round(r["wp_a"], 4), "points": r["points"]} for r in swings],
        "lead_changes": sum(1 for x, y in zip([r for r in rows if r["kind"] == "play"], [r for r in rows if r["kind"] == "play"][1:])
                            if (x["cum_a"] - x["cum_b"]) * (y["cum_a"] - y["cum_b"]) < 0),
    }
    if own:
        conn.close()
    return rows, summary


def write(rows, summary, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    cols = ["kind", "utc", "game_id", "play_id", "qtr", "cum_a", "cum_b", "points", "wp_a", "wp_b", "tie", "swing", "who", "desc"]
    with open(out_dir / "wp.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow([r["kind"], datetime.fromtimestamp(r["t"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), r.get("game_id", ""), r.get("play_id", ""),
                        r.get("qtr", ""), r["cum_a"], r["cum_b"], r["points"], round(r["wp_a"], 4), round(r["wp_b"], 4), round(r["tie"], 4),
                        round(r["swing"], 4), r["who"], (r["desc"] or "")[:200]])
    (out_dir / "wp_summary.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")


def plot(rows, summary, out_png, label_a, label_b):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    pts = [r for r in rows if r["kind"] in ("pregame", "play", "final")]
    t0 = rows[0]["t"]
    xs = [(r["t"] - t0) / 3600 for r in pts]
    fig, ax = plt.subplots(figsize=(12, 5), dpi=110)
    ax.step(xs, [100 * r["wp_a"] for r in pts], where="post", color="#2A8CE0", lw=2, label=label_a)
    ax.axhline(50, color="#888", lw=0.8, ls=":")
    for r in rows:
        if r["kind"] == "window_end":
            ax.axvline((r["t"] - t0) / 3600, color="#bbb", lw=0.8)
    ax.set_ylim(0, 100)
    ax.set_xlabel("hours since first kickoff")
    ax.set_ylabel(f"P({label_a} finishes ahead) %")
    ax.set_title(f"{label_a} vs {label_b}: win probability (10,000 draws, seed {summary['seed']})")
    ax.legend(loc="upper left")
    fig.tight_layout()
    fig.savefig(out_png)
    plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fdb.recap_wp")
    ap.add_argument("--league", required=True)
    ap.add_argument("--season", type=int, required=True)
    ap.add_argument("--week", type=int, required=True)
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--raw", action="store_true", help="use MFL's projections as published (default: scaled per position by the measured reported/projected ratio of earlier weeks; Turon chose this 2026-11-28)")
    a = ap.parse_args(argv)
    rows, summary = run(a.league, a.season, a.week, a.a, a.b, calibrate=not a.raw)
    out = Path(a.out) if a.out else config.ROOT / "output" / "recap" / (f"{a.league}_{a.season}_w{a.week}" + ("_raw" if a.raw else ""))
    write(rows, summary, out)
    conn = connect_ro()
    nm = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM core_mfl_franchises WHERE league_id = ? AND season = ?", (a.league, a.season))}
    plot(rows, summary, out / "wp_curve.png", nm.get(a.a, a.a), nm.get(a.b, a.b))
    print(json.dumps(summary, indent=1, default=str))
    print("written to", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
