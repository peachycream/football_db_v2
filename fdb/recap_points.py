"""Phase 18c: fantasy points per PLAY for one MFL league-week (PHASE18_SPEC.md). Read-only: it returns rows, writes nothing.

Truth is MFL's reported score (core_mfl_lineups.score). This module rebuilds each starter's score from nflverse pbp and
reports how far it lands from MFL's; it never adjusts to match (the A/B decision is Turon's, at the gate).

* Identity: MFL id -> gsis only through player_ids(source='mfl') by exact key; pbp carries gsis ids. No names.
* Rules: fdb.scoring.catch_all_rules (additive per position, measured), unchanged. A player's points for an event are
  the telescoped difference Rule.points(total after the play) - Rule.points(total before it), so a threshold bonus
  ('5/300') posts on the play whose running total crosses it, and the sum over plays equals scoring.py's per-game result.
* Events with no pbp source (BLE BLF BLP KY UY D2) and the assumed-meaning codes are listed in NO_SOURCE / ASSUMED.
"""
from collections import defaultdict

import pandas as pd

from .scoring import catch_all_rules

# Event -> how pbp produces it. (column list, filter, units) interpreted in _events().
NO_SOURCE = ("BLE", "BLF", "BLP", "KY", "UY", "D2")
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
    # FC: only a recovery by the team that did NOT have the ball (a QB recovering his own fumble scored nothing in MFL).
    add(df["fumble_recovery_1_team"].notna() & (df["fumble_recovery_1_team"] != df["posteam"]), "fumble_recovery_1_player_id", "FC")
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
