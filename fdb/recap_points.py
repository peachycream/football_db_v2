"""Phase 18c: fantasy points per PLAY for one MFL league-week (PHASE18_SPEC.md). Read-only: it returns rows, writes nothing.

Truth is MFL's reported score (core_mfl_lineups.score). This module rebuilds each starter's score from nflverse pbp and
reports how far it lands from MFL's; it never adjusts to match (the A/B decision is Turon's, at the gate).

* Identity: MFL id -> gsis only through player_ids(source='mfl') by exact key; pbp carries gsis ids. No names.
* Rules: fdb.scoring.catch_all_rules (additive per position, measured), unchanged. A player's points for an event are
  the telescoped difference Rule.points(total after the play) - Rule.points(total before it), so a threshold bonus
  ('5/300') posts on the play whose running total crosses it, and the sum over plays equals scoring.py's per-game result.
* Events with no pbp source (D2) and the assumed-meaning codes are listed in NO_SOURCE / ASSUMED.
"""
from collections import defaultdict

import pandas as pd

from .scoring import catch_all_rules

# Event -> how pbp produces it. (column list, filter, units) interpreted in _events().
NO_SOURCE = ("D2",)
ASSUMED = ("#IT", "#KT", "#UT", "#MF", "#BF", "#BP", "#FR", "FLS")

PBP_COLS = ["game_id", "play_id", "qtr", "game_seconds_remaining", "time_of_day", "desc", "play_type", "posteam", "defteam",
            "passer_player_id", "rusher_player_id", "receiver_player_id", "passing_yards", "rushing_yards", "receiving_yards",
            "pass_attempt", "rush_attempt", "complete_pass", "pass_touchdown", "rush_touchdown", "return_touchdown",
            "interception", "sack", "fumble_lost", "two_point_attempt", "two_point_conv_result", "td_player_id",
            "interception_player_id", "sack_player_id", "half_sack_1_player_id", "half_sack_2_player_id",
            "tackle_for_loss_1_player_id", "tackle_for_loss_2_player_id", "qb_hit_1_player_id", "qb_hit_2_player_id",
            "forced_fumble_player_1_player_id", "forced_fumble_player_2_player_id", "solo_tackle_1_player_id",
            "solo_tackle_2_player_id", "assist_tackle_1_player_id", "assist_tackle_2_player_id", "assist_tackle_3_player_id",
            "assist_tackle_4_player_id", "tackle_with_assist_1_player_id", "tackle_with_assist_2_player_id",
            "pass_defense_1_player_id", "pass_defense_2_player_id", "fumbled_1_player_id", "fumble_recovery_1_player_id", "fumble_recovery_1_team",
            "fumbled_1_team", "return_yards", "kickoff_returner_player_id", "punt_returner_player_id", "blocked_player_id", "field_goal_result",
            "safety_player_id", "qb_kneel", "qb_spike"]


def load_plays(conn, season: int, week: int) -> pd.DataFrame:
    cols = ", ".join(f'"{c}"' for c in PBP_COLS)
    df = pd.read_sql_query(f"SELECT {cols} FROM core_pbp WHERE season = ? AND week = ? AND season_type = 'REG' "
                           f"AND play_type IS NOT NULL AND play_type != 'no_play'", conn, params=(season, week))
    return df


def event_units(df: pd.DataFrame, tackle_with_assist: str = "solo") -> pd.DataFrame:
    """-> long frame (gsis_id, game_id, play_id, event, units), one row per player-event-play with units != 0.
    tackle_with_assist: how nflverse's tackle_with_assist_N ids count: 'solo' | 'assist' | 'none' (decided by reconciliation)."""
    out = []

    def add(mask, idcol, event, units=1.0):
        sub = df.loc[mask & df[idcol].notna(), ["game_id", "play_id", idcol]].copy()
        if sub.empty:
            return
        u = units[sub.index] if hasattr(units, "__getitem__") and not isinstance(units, (int, float)) else units
        sub["units"] = u
        sub = sub.rename(columns={idcol: "gsis_id"})
        sub["event"] = event
        out.append(sub[sub["units"] != 0])

    ones = pd.Series(1.0, index=df.index)
    t = lambda c: df[c] == 1  # noqa: E731
    # passing
    add(ones.astype(bool), "passer_player_id", "PY", df["passing_yards"].fillna(0))
    add(t("pass_touchdown"), "passer_player_id", "#P")
    add(t("complete_pass"), "passer_player_id", "PC")
    add(t("interception"), "passer_player_id", "IN")
    add(t("interception") & t("return_touchdown"), "passer_player_id", "#IT")
    add(t("sack"), "passer_player_id", "TSK")
    two = t("two_point_attempt") & (df["two_point_conv_result"] == "success")
    add(two & t("pass_attempt"), "passer_player_id", "P2")
    add(two & t("rush_attempt"), "rusher_player_id", "R2")
    add(two & t("pass_attempt"), "receiver_player_id", "C2")
    # rushing
    # MFL counts no attempt / target on a two-point try (measured: Hubbard RA, Pickens TGT, 2026 wk11)
    no2 = df["two_point_attempt"] != 1
    add(t("rush_attempt") & no2, "rusher_player_id", "RA")
    add(ones.astype(bool), "rusher_player_id", "RY", df["rushing_yards"].fillna(0))
    add(t("rush_touchdown"), "rusher_player_id", "#R")
    # receiving
    add(t("pass_attempt") & (df["sack"] != 1) & no2, "receiver_player_id", "TGT")
    add(t("complete_pass"), "receiver_player_id", "CC")
    add(ones.astype(bool), "receiver_player_id", "CY", df["receiving_yards"].fillna(0))
    add(t("pass_touchdown"), "receiver_player_id", "#C")
    # turnovers
    add(t("fumble_lost"), "fumbled_1_player_id", "FLO")
    # return touchdowns (td_player_id is the scorer)
    rtd = t("return_touchdown")
    add(rtd & t("interception"), "td_player_id", "#IR")
    add(rtd & ~t("interception") & df["fumble_recovery_1_player_id"].notna() & df["play_type"].isin(["run", "pass"]), "td_player_id", "#DR")
    add(rtd & (df["play_type"] == "kickoff"), "td_player_id", "#KT")
    add(rtd & (df["play_type"] == "punt"), "td_player_id", "#UT")
    add(rtd & (df["play_type"] == "field_goal"), "td_player_id", "#MF")
    # defence
    for c in ("solo_tackle_1_player_id", "solo_tackle_2_player_id"):
        add(ones.astype(bool), c, "TK")
    for c in ("assist_tackle_1_player_id", "assist_tackle_2_player_id", "assist_tackle_3_player_id", "assist_tackle_4_player_id"):
        add(ones.astype(bool), c, "AS")
    if tackle_with_assist != "none":
        for c in ("tackle_with_assist_1_player_id", "tackle_with_assist_2_player_id"):
            add(ones.astype(bool), c, "TK" if tackle_with_assist == "solo" else "AS")
    for c in ("tackle_for_loss_1_player_id", "tackle_for_loss_2_player_id"):
        add(ones.astype(bool), c, "TKL")
    add(ones.astype(bool), "sack_player_id", "SK", 1.0)
    for c in ("half_sack_1_player_id", "half_sack_2_player_id"):
        add(ones.astype(bool), c, "SK", 0.5)
    for c in ("qb_hit_1_player_id", "qb_hit_2_player_id"):
        add(ones.astype(bool), c, "QH")
    for c in ("pass_defense_1_player_id", "pass_defense_2_player_id"):
        add(ones.astype(bool), c, "PD")
    add(ones.astype(bool), "interception_player_id", "IC")
    for c in ("forced_fumble_player_1_player_id", "forced_fumble_player_2_player_id"):
        add(ones.astype(bool), c, "FF")
    # FC: only a recovery by a team other than the fumbling team (a QB, or a punt returner, recovering his own fumble scored nothing)
    add(df["fumble_recovery_1_team"].notna() & df["fumbled_1_team"].notna() & (df["fumble_recovery_1_team"] != df["fumbled_1_team"]),
        "fumble_recovery_1_player_id", "FC")
    # returns and blocked kicks (KY / UY: return yards, 1 point per full 10; BL*: credit to the blocker)
    add(df["kickoff_returner_player_id"].notna(), "kickoff_returner_player_id", "KY", df["return_yards"].fillna(0))
    add(df["punt_returner_player_id"].notna(), "punt_returner_player_id", "UY", df["return_yards"].fillna(0))
    add(df["play_type"] == "field_goal", "blocked_player_id", "BLF")
    add(df["play_type"] == "punt", "blocked_player_id", "BLP")
    add(df["play_type"] == "extra_point", "blocked_player_id", "BLE")
    add(ones.astype(bool), "safety_player_id", "SF")
    if not out:
        return pd.DataFrame(columns=["gsis_id", "game_id", "play_id", "event", "units"])
    ev = pd.concat(out, ignore_index=True)
    return ev.groupby(["gsis_id", "game_id", "play_id", "event"], as_index=False)["units"].sum()


def starters(conn, league: str, season: int, week: int) -> pd.DataFrame:
    """Starters with the MFL listing position (display + rule position) and the exact-key gsis id."""
    return pd.read_sql_query("""SELECT l.franchise_id, l.id AS mfl_id, l.score AS mfl_score, p.position, p.name, i.gsis_id
        FROM core_mfl_lineups l
        LEFT JOIN core_mfl_players p ON p.season = l.season AND p.league_id = l.league_id AND p.id = l.id
        LEFT JOIN player_ids i ON i.source = 'mfl' AND i.source_id = l.id
        WHERE l.league_id = ? AND l.season = ? AND l.week = ? AND l.status = 'starter'""", conn, params=(league, season, week))


def play_points(conn, league: str, season: int, week: int, tackle_with_assist: str = "solo", extra_events: pd.DataFrame | None = None, drop_events: tuple = ()) -> tuple[pd.DataFrame, pd.DataFrame]:
    """-> (rows, per_starter). rows: one row per (franchise, mfl_id, game_id, play_id, event) with points, in game order.
    per_starter: starters with rebuilt `points` next to `mfl_score`."""
    rules, _ = catch_all_rules(conn, league)
    st = starters(conn, league, season, week)
    plays = load_plays(conn, season, week)
    ev = event_units(plays, tackle_with_assist)
    if drop_events:
        ev = ev[~ev["event"].isin(drop_events)]
    if extra_events is not None and len(extra_events):   # (gsis_id, game_id, play_id, event, units): events pbp columns not yet in core_pbp
        ev = pd.concat([ev, extra_events], ignore_index=True)
    ctx = plays[["game_id", "play_id", "qtr", "game_seconds_remaining", "time_of_day", "desc"]]
    # game order inside a game: descending game_seconds_remaining (play_id breaks ties)
    ev = ev.merge(ctx, on=["game_id", "play_id"], how="left")
    ev = ev.sort_values(["gsis_id", "game_id", "game_seconds_remaining", "play_id"], ascending=[True, True, False, True])
    ev_by = {g: d for g, d in ev.groupby("gsis_id")}
    rows, totals = [], {}
    for s in st.itertuples():
        pos_rules = rules.get(s.position, {}) if s.position else {}
        total = 0.0
        if s.gsis_id and s.gsis_id in ev_by:
            cum = defaultdict(float)
            for r in ev_by[s.gsis_id].itertuples():
                rl = pos_rules.get(r.event)
                if not rl:
                    continue
                before = sum(x.points(cum[r.event]) for x in rl)
                cum[r.event] += r.units
                pts = sum(x.points(cum[r.event]) for x in rl) - before
                if abs(pts) > 1e-12:
                    rows.append((league, season, week, s.franchise_id, s.mfl_id, s.gsis_id, r.game_id, r.play_id, r.event,
                                 r.units, pts, r.qtr, r.game_seconds_remaining, r.time_of_day, r.desc))
                    total += pts
        totals[(s.franchise_id, s.mfl_id)] = total
    cols = ["league_id", "season", "week", "franchise_id", "mfl_id", "gsis_id", "game_id", "play_id", "event", "units", "points",
            "qtr", "game_seconds_remaining", "time_of_day", "desc"]
    st["points"] = [totals[(r.franchise_id, r.mfl_id)] for r in st.itertuples()]
    return pd.DataFrame(rows, columns=cols), st


LEAGUE = "30590"
INSERT_COLS = ["league_id", "season", "season_type", "week", "franchise_id", "mfl_id", "gsis_id", "game_id", "play_id", "event",
               "units", "points", "qtr", "game_seconds_remaining", "time_of_day", "desc"]
MAX_FRANCHISE_MISS = 25.0   # a franchise total this far from MFL's score is a defect, not a provider disagreement (seen: 10.9)


def build_week(conn, league: str, season: int, week: int) -> tuple[int, list[str], dict]:
    """Delete the week's scope and insert it in ONE transaction; post-write checks roll it back. -> (rows, failures, stats)."""
    rows, st = play_points(conn, league, season, week)
    failures = []
    if rows.empty:
        return 0, [f"{league} {season} wk{week}: no play points (empty is never written)"], {}
    st["mfl_score"] = st["mfl_score"].fillna(0.0)
    wr = {r[0]: r[1] for r in conn.execute("SELECT DISTINCT id, score FROM core_mfl_weekly_results WHERE league_id = ? AND season = ? AND week = ?",
                                           (league, season, week))}
    tot = st.groupby("franchise_id")["points"].sum()
    off = {f: round(float(v - wr[f]), 2) for f, v in tot.items() if f in wr and abs(v - wr[f]) > MAX_FRANCHISE_MISS}
    if off:
        failures.append(f"franchise totals more than {MAX_FRANCHISE_MISS} from MFL's score: {off}")
    unmapped = int(st["gsis_id"].isna().sum())
    if unmapped:
        failures.append(f"{unmapped} starters with no player_ids(mfl) row")
    if rows["points"].isna().any():
        failures.append("NULL points")
    exact = int(((st["points"] - st["mfl_score"]).abs() <= 0.05).sum())
    stats = {"rows": len(rows), "starters": len(st), "exact": exact, "franchises": len(tot), "max_franchise_miss": float((tot - pd.Series(wr)).abs().max())}
    if failures:
        return 0, failures, stats
    rows = rows.assign(season_type="REG")[INSERT_COLS]
    sql = f'INSERT INTO mart_recap_play_points ({", ".join(chr(34) + c + chr(34) for c in INSERT_COLS)}) VALUES ({", ".join("?" * len(INSERT_COLS))})'
    data = [tuple(None if (isinstance(v, float) and v != v) else (v.item() if hasattr(v, "item") else v) for v in r)
            for r in rows.itertuples(index=False, name=None)]
    conn.execute("BEGIN")
    try:
        conn.execute("DELETE FROM mart_recap_play_points WHERE league_id = ? AND season = ? AND week = ?", (league, season, week))
        conn.executemany(sql, data)
        n = conn.execute("SELECT COUNT(*) FROM mart_recap_play_points WHERE league_id = ? AND season = ? AND week = ?", (league, season, week)).fetchone()[0]
        if n != len(data):
            conn.execute("ROLLBACK")
            return 0, [f"wrote {n} rows for {len(data)}"], stats
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return len(data), [], stats


def build(conn) -> dict:
    """Builder for `fdb weekly`: every completed REG week of the current season for league 30590 that has lineups, pbp and results.
    A week already built is rebuilt only if it is the latest (pbp and lineups of the newest week can still be corrected)."""
    from . import schedule
    season = schedule.current_season(conn)
    if season is None or not conn.execute("SELECT 1 FROM core_mfl_league WHERE league_id = ? AND season = ?", (LEAGUE, season)).fetchone():
        return {"failures": [], "summary": "no current season for league " + LEAGUE}
    weeks = sorted(w for t, w in schedule.completed_weeks(conn, season) if t == "REG")
    have = {r[0] for r in conn.execute("SELECT DISTINCT week FROM mart_recap_play_points WHERE league_id = ? AND season = ?", (LEAGUE, season))}
    ready = {r[0] for r in conn.execute("SELECT DISTINCT week FROM core_mfl_lineups WHERE league_id = ? AND season = ?", (LEAGUE, season))} & \
            {r[0] for r in conn.execute("SELECT DISTINCT week FROM core_mfl_weekly_results WHERE league_id = ? AND season = ?", (LEAGUE, season))}
    todo = [w for w in weeks if w in ready and (w not in have or w == max(w2 for w2 in weeks if w2 in ready))]
    failures, built = [], []
    for w in todo:
        n, f, stats = build_week(conn, LEAGUE, season, w)
        failures += [f"wk{w}: {x}" for x in f]
        if not f:
            built.append((w, n, stats["exact"], stats["starters"]))
    return {"failures": failures, "summary": f"{LEAGUE} {season}: weeks built {[b[0] for b in built]}, exact starters " +
            ", ".join(f"wk{w} {e}/{s}" for w, _, e, s in built)}
