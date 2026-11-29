"""Phase 18a read-only diagnostics for the championship recap video (PHASE18_SPEC.md).

Opens database/fdb.db with ?mode=ro. No schema change, no loader, no network, writes nothing (stdout only).
Hardcoded inputs: league 30590, season 2026, week 17 (target). Test weeks are derived from the data.
No name-based matching: MFL ids reach gsis ids only through player_ids by exact (source, source_id) key.
Names are printed for the human reading the report; they never select anything.

Run:  "C:\\Users\\k-ble\\AppData\\Local\\Programs\\Python\\Python313\\python.exe" tools\\recap_phase18a_probe.py
"""
import collections
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fdb.timeutil import eastern_to_utc, parse_utc  # noqa: E402  (pure functions, no I/O)

LEAGUE, SEASON, TARGET_WEEK = "30590", 2026, 17
VIDEO_DIR = Path(r"C:\Users\k-ble\Desktop\NFL_Elite_Video")

conn = sqlite3.connect(f"file:{(ROOT / 'database' / 'fdb.db').as_posix()}?mode=ro", uri=True)
conn.row_factory = sqlite3.Row


def q(sql, params=()):
    return [dict(r) for r in conn.execute(sql, params)]


def hdr(s):
    print("\n" + "=" * 100 + "\n" + s + "\n" + "=" * 100)


def table(rows, cols=None, limit=None):
    if not rows:
        print("  (none)")
        return
    cols = cols or list(rows[0].keys())
    for r in rows[:limit]:
        print("  " + " | ".join(str(r.get(c)) for c in cols))
    if limit and len(rows) > limit:
        print(f"  ... {len(rows) - limit} more")


# ---------------------------------------------------------------------------------------------- 0. guard
hdr("0. Guard")
print("  query_only:", conn.execute("PRAGMA query_only").fetchone()[0], "(mode=ro enforced by the URI)")
try:
    conn.execute("CREATE TABLE _probe_must_fail (x)")
    print("  !! WRITE SUCCEEDED - abort")
    sys.exit(2)
except sqlite3.OperationalError as e:
    print("  write attempt refused, as required:", e)

# ---------------------------------------------------------------------------------------------- 1. format
hdr("1. Championship format (core_mfl_league + core_mfl_weekly_results)")
lg = q("SELECT season, startWeek, endWeek, lastRegularSeasonWeek, h2h, bestLineup FROM core_mfl_league "
       "WHERE league_id=? ORDER BY season", (LEAGUE,))
table(lg)
print("\n  rows / distinct franchises / distinct opponents per (season, week), weeks >= 12:")
fmt = q("""SELECT season, week, COUNT(*) rows_, COUNT(DISTINCT id) franchises,
                  ROUND(1.0*COUNT(*)/COUNT(DISTINCT id), 2) games_per_franchise
           FROM core_mfl_weekly_results WHERE league_id=? AND week>=12 GROUP BY season, week ORDER BY season, week""",
        (LEAGUE,))
table(fmt)
print("\n  final-week pairings (last loaded week per season, mutual pairs):")
for s in sorted({r["season"] for r in fmt}):
    last = max(r["week"] for r in fmt if r["season"] == s)
    rows = q("SELECT id, opponent_id, score, result, isHome FROM core_mfl_weekly_results "
             "WHERE league_id=? AND season=? AND week=? ORDER BY id", (LEAGUE, s, last))
    pairs = sorted({tuple(sorted((r["id"], r["opponent_id"]))) for r in rows})
    print(f"   {s} wk{last}: rows={len(rows)} pairs={pairs} "
          f"scores={[(r['id'], r['score'], r['result']) for r in rows][:4]}")
print("\n  2026 playoff weeks 14-17 loaded in weekly_results:",
      q("SELECT COUNT(*) n FROM core_mfl_weekly_results WHERE league_id=? AND season=? AND week>=14", (LEAGUE, SEASON))[0]["n"])
print("  Regular season weeks: two opponents per franchise per week, ONE lineup/score (see games_per_franchise = 2.0 for wk<=13);")
print("  weeks 14+ shrink 12 -> 8 -> 4 -> 2 rows = single head-to-heads (1 game per franchise).")
raw_mfl = ROOT / "data" / "raw" / "mfl"
print("\n  raw MFL endpoints on disk:", sorted(p.name for p in raw_mfl.iterdir()) if raw_mfl.exists() else "n/a")
print("  playoffBrackets / playoffs endpoint on disk:", any("playoff" in p.name.lower() for p in raw_mfl.iterdir()) if raw_mfl.exists() else False)
reg_dir = ROOT / "registry"
reg = "".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted(reg_dir.glob("*")) if p.is_file()) if reg_dir.exists() else ""
print("  registry files:", sorted(p.name for p in reg_dir.glob("*")) if reg_dir.exists() else "n/a",
      "| 'playoff' mentioned in registry:", "playoff" in reg.lower())

# ---------------------------------------------------------------------------------------------- 2. slots
hdr("2. Lineup slots (mart_mfl_position_slots, mart_mfl_lineup_size)")
table(q("SELECT position, min_slots, max_slots FROM mart_mfl_position_slots WHERE league_id=? ORDER BY min_slots, position", (LEAGUE,)))
ls = q("SELECT * FROM mart_mfl_lineup_size WHERE league_id=?", (LEAGUE,))
table(ls)
slots = q("SELECT position, min_slots, max_slots FROM mart_mfl_position_slots WHERE league_id=?", (LEAGUE,))
min_sum = sum(r["min_slots"] for r in slots)
total = ls[0]["total_starters"] if ls else None
print(f"\n  sum of position minimums = {min_sum}; total starters = {total}; flex pool = {None if total is None else total - min_sum}")
print("  Flexible positions (max > min):", [(r["position"], r["min_slots"], r["max_slots"]) for r in slots if r["max_slots"] > r["min_slots"]])
print("  QB 1-2 => a second QB may start in the flex pool (superflex-style); there is no D/ST or K slot in this league.")
print("  Actual starters per franchise-week (status='starter'), 2026:")
table(q("""SELECT week, MIN(n) min_n, MAX(n) max_n FROM (SELECT week, franchise_id, COUNT(*) n FROM core_mfl_lineups
           WHERE league_id=? AND season=? AND status='starter' GROUP BY week, franchise_id) GROUP BY week ORDER BY week""",
          (LEAGUE, SEASON)))
print("  Starters by MFL position, 2026 latest loaded week (core_mfl_players.position, display only):")
lw = q("SELECT MAX(week) w FROM core_mfl_lineups WHERE league_id=? AND season=?", (LEAGUE, SEASON))[0]["w"]
table(q("""SELECT p.position, COUNT(*) n FROM core_mfl_lineups l LEFT JOIN core_mfl_players p
           ON p.season=l.season AND p.league_id=l.league_id AND p.id=l.id
           WHERE l.league_id=? AND l.season=? AND l.week=? AND l.status='starter' GROUP BY p.position ORDER BY n DESC""",
          (LEAGUE, SEASON, lw)))

# ---------------------------------------------------------------------------------------------- 3. event map
hdr("3. mart_mfl_rules -> core_pbp event map (30590, latest rule season)")
rules = q("SELECT positions, event, \"range\", points, season FROM mart_mfl_rules WHERE league_id=? ORDER BY event, positions", (LEAGUE,))
print("  rule season:", {r["season"] for r in rules}, " rows:", len(rules))
same = q("""SELECT COUNT(*) n FROM (SELECT DISTINCT positions, event, "range", points FROM core_mfl_rules WHERE league_id=? AND season=2025
            EXCEPT SELECT DISTINCT positions, event, "range", points FROM core_mfl_rules WHERE league_id=? AND season=2026)""",
         (LEAGUE, LEAGUE))[0]["n"]
print("  2025 rule rows not in 2026:", same, "(0 = identical rule set)")
pbp_cols = {r["name"] for r in q("PRAGMA table_info(core_pbp)")}
SPEC_MISSING = ["time_of_day", "desc", "kicker_player_id", "passing_yards", "rushing_yards", "receiving_yards",
                "safety_player_id", "fumble_lost_player_id", "lateral_receiver_player_id"]
print("  Spec's nine missing core_pbp columns still absent:", all(c not in pbp_cols for c in SPEC_MISSING),
      [c for c in SPEC_MISSING if c in pbp_cols])
OTHER_MISSING = ["return_yards", "kick_returner_player_id", "punt_returner_player_id", "blocked_player_id",
                 "safety", "kickoff_returner_player_id", "td_team", "two_point_conv_result"]
print("  Other columns an event might need - absent from core_pbp:", [c for c in OTHER_MISSING if c not in pbp_cols],
      "| present:", [c for c in OTHER_MISSING if c in pbp_cols])

# MEANING column = my reading of MFL's event code. The repo verifies only the codes in scoring.py STAT_EVENTS /
# idp_start.EVENTS (marked V). The rest (marked A = assumed) have no description in data/raw/mfl/rules and MUST be
# confirmed against MFL's published scoring-event list or a reconciliation diff in 18c.
# kind: P per-play | T threshold (increments 'a/b' = a pts per FULL b units, posts on the play that crosses) |
#       G game-total | X no pbp source
EVENT_MAP = {
    "#P":  ("V", "passing TD", "P", ["passer_player_id", "pass_touchdown"], ""),
    "PY":  ("V", "passing yards (*0.05/yd; 5/300, 7/400, 10/500 bonuses)", "P+T", ["passer_player_id", "yards_gained (pass_attempt=1)", "passing_yards*"], "nflverse passing_yards excludes sacks; use pass_attempt plays only. * = 18b column"),
    "PC":  ("V", "completions (*1; 2/30 ... 10/50 bonuses)", "P+T", ["passer_player_id", "complete_pass"], ""),
    "IN":  ("V", "interception thrown", "P", ["passer_player_id", "interception"], ""),
    "#IT": ("A", "interception thrown returned for a TD (pick-six)", "P", ["passer_player_id", "interception", "return_touchdown"], "stacks with IN; 18c to confirm"),
    "TSK": ("V", "times sacked", "P", ["passer_player_id", "sack"], "sacked QB carried in passer_player_id on sack plays - verify below"),
    "P2":  ("V", "passing 2-pt conversion", "P", ["passer_player_id", "two_point_attempt", "two_point_conv_result"], ""),
    "RA":  ("V", "rushing attempts (RB/WR/TE *0.75 only)", "P", ["rusher_player_id", "rush_attempt"], "QB gets no RA points"),
    "RY":  ("V", "rushing yards (*0.1; 5/100 ... 30/300 bonuses)", "P+T", ["rusher_player_id", "yards_gained (rush_attempt=1)", "rushing_yards*"], "kneels / scrambles follow nflverse rush_attempt"),
    "#R":  ("V", "rushing TD", "P", ["rusher_player_id", "rush_touchdown"], ""),
    "R2":  ("V", "rushing 2-pt conversion", "P", ["rusher_player_id", "two_point_attempt", "two_point_conv_result"], ""),
    "TGT": ("V", "targets", "P", ["receiver_player_id", "pass_attempt"], "sack plays have no receiver"),
    "CC":  ("V", "receptions (*1/*2; 5/10 ... 20/30 bonuses)", "P+T", ["receiver_player_id", "complete_pass"], ""),
    "CY":  ("V", "receiving yards (*0.1; bonuses; TE 0.2/10)", "P+T", ["receiver_player_id", "yards_gained (complete_pass=1)", "receiving_yards*"], "laterals: lateral_receiver_player_id* (18b)"),
    "#C":  ("V", "receiving TD", "P", ["receiver_player_id", "pass_touchdown"], ""),
    "C2":  ("V", "receiving 2-pt conversion", "P", ["receiver_player_id", "two_point_attempt", "two_point_conv_result"], ""),
    "FLO": ("V", "fumble lost (own)", "P", ["fumbled_1_player_id", "fumble_lost"], "fumble_lost_player_id* (18b) would be exact"),
    "FLS": ("A", "fumble lost on special teams", "P", ["fumbled_1_player_id", "fumble_lost", "special_teams_play"], "meaning unconfirmed; may double-count FLO"),
    "KY":  ("V", "kick return yards", "X", [], "NO SOURCE: no return_yards / returner id column in core_pbp (not among the spec's nine)"),
    "UY":  ("V", "punt return yards", "X", [], "NO SOURCE: same"),
    "#KT": ("A", "kick return TD", "P", ["td_player_id", "return_touchdown", "play_type='kickoff'"], ""),
    "#UT": ("A", "punt return TD", "P", ["td_player_id", "return_touchdown", "play_type='punt'"], ""),
    "#MF": ("A", "missed-FG return TD", "P", ["td_player_id", "return_touchdown", "play_type='field_goal'"], ""),
    "#BF": ("A", "blocked-FG return TD", "P", ["td_player_id", "return_touchdown", "play_type='field_goal'"], "cannot be told from #MF without a blocked flag; fraction of cases is tiny"),
    "#BP": ("A", "blocked-punt return TD", "P", ["td_player_id", "return_touchdown", "play_type='punt'"], "cannot be told from #UT without a blocked flag"),
    "BLF": ("A", "blocked field goal (credit to blocker)", "X", [], "NO SOURCE: no blocker id column"),
    "BLP": ("A", "blocked punt (credit to blocker)", "X", [], "NO SOURCE: no blocker id column"),
    "BLE": ("A", "blocked extra point (credit to blocker)", "X", [], "NO SOURCE: no blocker id column"),
    "#FR": ("A", "fumble recovery TD", "P", ["td_player_id", "return_touchdown", "fumble_recovery_1_player_id"], "overlaps #DR; meaning unconfirmed"),
    "#DR": ("V", "defensive fumble-recovery TD", "P", ["td_player_id", "return_touchdown", "fumble_recovery_1_player_id"], ""),
    "#IR": ("V", "interception return TD", "P", ["td_player_id", "return_touchdown", "interception"], ""),
    "D2":  ("A", "defensive 2-pt conversion return", "X", [], "NO SOURCE in core_pbp (defensive_two_point_conv not loaded); rare"),
    "FC":  ("V", "fumble recovery", "P", ["fumble_recovery_1_player_id"], "own-team recoveries may count - 18c to test"),
    "FF":  ("V", "forced fumble", "P", ["forced_fumble_player_1_player_id", "forced_fumble_player_2_player_id"], ""),
    "SF":  ("V", "safety (defender credit)", "P", ["safety_player_id*"], "NO SOURCE until 18b adds safety_player_id"),
    "SK":  ("V", "sack (position rows DE/DT add on top of *10 catch-all)", "P", ["sack_player_id", "half_sack_1_player_id", "half_sack_2_player_id"], "half sacks = 0.5 unit each; composite: sack also yields TKL and TK (see check)"),
    "TKL": ("V", "tackle for loss", "P", ["tackle_for_loss_1_player_id", "tackle_for_loss_2_player_id"], "composite with SK"),
    "TK":  ("V", "solo tackle", "P", ["solo_tackle_1_player_id", "solo_tackle_2_player_id", "tackle_with_assist_1/2_player_id?"], "tackle_with_assist: solo or assist? decide by reconciliation (18c)"),
    "AS":  ("V", "assisted tackle", "P", ["assist_tackle_1..4_player_id"], ""),
    "QH":  ("V", "QB hit", "P", ["qb_hit_1_player_id", "qb_hit_2_player_id"], "sack plays also carry QB hits - check double count"),
    "PD":  ("V", "pass defended (CB *3 more, catch-all *8)", "P", ["pass_defense_1_player_id", "pass_defense_2_player_id"], "composite with IC"),
    "IC":  ("V", "interception caught (defense)", "P", ["interception_player_id"], "composite: INT also yields PD (v1 OI-8)"),
}
rule_events = sorted({r["event"] for r in rules})
print(f"\n  events in mart_mfl_rules: {len(rule_events)}")
unmapped = [e for e in rule_events if e not in EVENT_MAP]
print("  events with NO entry in this probe's map (meaning unknown):", unmapped)
print("  map entries not in the league's rules:", [e for e in EVENT_MAP if e not in rule_events])
print("\n  EVENT | verified? | meaning | kind | pbp columns | note   (rows: positions|range|points)")
by_event = collections.defaultdict(list)
for r in rules:
    by_event[r["event"]].append(r)
for e in rule_events:
    v, meaning, kind, cols, note = EVENT_MAP.get(e, ("?", "UNKNOWN", "?", [], ""))
    print(f"  {e:4s} [{v}] {meaning} | kind={kind} | cols={cols} | {note}")
    for r in by_event[e]:
        print(f"         rule: {r['positions']:28s} {r['range']:9s} {r['points']}")
no_src = [e for e in rule_events if EVENT_MAP.get(e, ("", "", "?"))[2] in ("X", "?")]
print("\n  EVENTS WITH NO PBP SOURCE:", no_src)
print("  Increment rules 'a/b' are game-total thresholds (int(v/b)*a, scoring.py): they post on the play whose running total crosses each multiple of b.")
print("  No team-defence (D/ST) or kicker events in 30590: no GAME_FINAL rows are needed for team-defence points allowed.")
inc = [(r["event"], r["points"]) for r in rules if "/" in r["points"]]
print("  threshold rules:", inc)

# empirical composite checks, 2026 REG, all loaded weeks (counts only; ids compared by exact value)
print("\n  Composite check (2026 REG pbp):")
sk = q("""SELECT COUNT(*) n,
          SUM(sack_player_id IN (tackle_for_loss_1_player_id, tackle_for_loss_2_player_id)) in_tfl,
          SUM(sack_player_id IN (solo_tackle_1_player_id, solo_tackle_2_player_id)) in_solo,
          SUM(sack_player_id IN (qb_hit_1_player_id, qb_hit_2_player_id)) in_qbhit
          FROM core_pbp WHERE season=? AND season_type='REG' AND sack_player_id IS NOT NULL""", (SEASON,))[0]
print("   full-sack plays with sack_player_id:", sk)
hs = q("""SELECT COUNT(*) n, SUM(half_sack_1_player_id IN (tackle_for_loss_1_player_id, tackle_for_loss_2_player_id)) in_tfl,
          SUM(half_sack_1_player_id IN (solo_tackle_1_player_id, solo_tackle_2_player_id, assist_tackle_1_player_id)) in_tackle_cols
          FROM core_pbp WHERE season=? AND season_type='REG' AND half_sack_1_player_id IS NOT NULL""", (SEASON,))[0]
print("   half-sack plays:", hs)
ic = q("""SELECT COUNT(*) n, SUM(interception_player_id IN (pass_defense_1_player_id, pass_defense_2_player_id)) in_pd
          FROM core_pbp WHERE season=? AND season_type='REG' AND interception_player_id IS NOT NULL""", (SEASON,))[0]
print("   interception plays:", ic)
sk_pass = q("""SELECT COUNT(*) n, SUM(passer_player_id IS NOT NULL) has_passer, SUM(receiver_player_id IS NOT NULL) has_receiver
               FROM core_pbp WHERE season=? AND season_type='REG' AND sack=1""", (SEASON,))[0]
print("   sack plays (sack=1): ", sk_pass)
tws = q("""SELECT COUNT(*) n, SUM(tackle_with_assist_1_player_id IS NOT NULL) a1, SUM(assist_tackle_1_player_id IS NOT NULL) assist1,
           SUM(solo_tackle_1_player_id IS NOT NULL) solo1
           FROM core_pbp WHERE season=? AND season_type='REG'""", (SEASON,))[0]
print("   tackle columns populated:", tws)
rt = q("""SELECT play_type, COUNT(*) n FROM core_pbp WHERE season=? AND season_type='REG' AND return_touchdown=1 GROUP BY play_type""", (SEASON,))
print("   return_touchdown plays by play_type:", {r["play_type"]: r["n"] for r in rt})
print("   td_player_id populated on return TDs:", q("SELECT COUNT(*) n, SUM(td_player_id IS NOT NULL) has FROM core_pbp WHERE season=? AND season_type='REG' AND return_touchdown=1", (SEASON,))[0])

# ---------------------------------------------------------------------------------------------- helpers
SCHED_CACHE = {}


def sched(season, week):
    k = (season, week)
    if k not in SCHED_CACHE:
        SCHED_CACHE[k] = q("""SELECT game_id, gameday, gametime, away_team, home_team FROM core_schedule
                              WHERE season=? AND week=? AND season_type='REG' ORDER BY gameday, gametime""", (season, week))
        for g in SCHED_CACHE[k]:
            g["utc"] = eastern_to_utc(g["gameday"], g["gametime"])
    return SCHED_CACHE[k]


ALIAS = {r["abbr"]: r["team"] for r in q("SELECT abbr, team FROM team_aliases")}
TEAMS = {r["team"] for r in q("SELECT team FROM teams")}


def norm_team(t):
    """Exact abbreviation -> team via the teams / team_aliases tables. Never a name."""
    if t in TEAMS:
        return t
    return ALIAS.get(t)


def snap_utc(s):
    s = s["snapshot_at"] if isinstance(s, dict) else s
    return parse_utc(f"{s[:4]}-{s[4:6]}-{s[6:8]}T{s[9:11]}:{s[11:13]}:{s[13:15]}Z")


def slot_label(g):
    h = int(g["gametime"].split(":")[0])
    part = "early" if h < 15 else ("late" if h < 19 else "night")
    return f"{g['gameday']} {part}"


def week_starters(season, week):
    return q("""SELECT l.franchise_id, l.id, l.score, p.name, p.position, p.team, i.gsis_id
                FROM core_mfl_lineups l
                LEFT JOIN core_mfl_players p ON p.season=l.season AND p.league_id=l.league_id AND p.id=l.id
                LEFT JOIN player_ids i ON i.source='mfl' AND i.source_id=l.id
                WHERE l.league_id=? AND l.season=? AND l.week=? AND l.status='starter'""", (LEAGUE, season, week))


def windows_for(season, week, starters):
    """starter -> game slot. Team comes from core_rosters_weekly by EXACT gsis_id (player_ids already mapped the MFL id);
    MFL's own team spelling (NOS, KCC, GBP...) is not used. Unplaceable starters get (None, None)."""
    games = {}
    for g in sched(season, week):
        games[g["home_team"]] = g
        games[g["away_team"]] = g
    team_of = {}
    for r in q("SELECT gsis_id, team FROM core_rosters_weekly WHERE season=? AND week=? AND gsis_id IS NOT NULL", (season, week)):
        team_of[r["gsis_id"]] = r["team"]
    out = {}
    for s in starters:
        t = norm_team(team_of.get(s["gsis_id"])) if s["gsis_id"] and team_of.get(s["gsis_id"]) else None
        g = games.get(t)
        out[(s["franchise_id"], s["id"])] = (slot_label(g), g["utc"]) if g else (None, None)
    return out


def pairs_for(season, week):
    rows = q("SELECT id, opponent_id, score, result FROM core_mfl_weekly_results WHERE league_id=? AND season=? AND week=?",
             (LEAGUE, season, week))
    opp = collections.defaultdict(set)
    for r in rows:
        opp[r["id"]].add(r["opponent_id"])
    score = {r["id"]: r["score"] for r in rows}
    done = set()
    for a, os_ in opp.items():
        for b in os_:
            if b and a in opp.get(b, ()) and (b, a) not in done:
                done.add((a, b))
    return sorted(done), score


def evaluate(season, week, label):
    hdr(f"{label}: {season} wk{week} candidate matchups")
    starters = week_starters(season, week)
    win = windows_for(season, week, starters)
    by_f = collections.defaultdict(list)
    for s in starters:
        by_f[s["franchise_id"]].append(s)
    pairs, score = pairs_for(season, week)
    cand = []
    for a, b in pairs:
        if len(by_f[a]) < 20 or len(by_f[b]) < 20:
            continue
        wa = {win[(a, s["id"])][0] for s in by_f[a]} - {None}
        wb = {win[(b, s["id"])][0] for s in by_f[b]} - {None}
        slots = sorted(wa | wb)
        utc = {win[(f, s["id"])][0]: win[(f, s["id"])][1] for f in (a, b) for s in by_f[f] if win[(f, s["id"])][0]}
        slots = sorted(slots, key=lambda x: utc[x])
        ra = rb = 0.0
        lead, changes, seq = None, 0, []
        for sl in slots:
            ra += sum(s["score"] or 0 for s in by_f[a] if win[(a, s["id"])][0] == sl)
            rb += sum(s["score"] or 0 for s in by_f[b] if win[(b, s["id"])][0] == sl)
            cur = "A" if ra > rb else ("B" if rb > ra else None)
            if cur and lead and cur != lead:
                changes += 1
            lead = cur or lead
            seq.append((sl, round(ra, 2), round(rb, 2)))
        sum_a = round(sum(s["score"] or 0 for s in by_f[a]), 2)
        sum_b = round(sum(s["score"] or 0 for s in by_f[b]), 2)
        unres = sum(1 for f in (a, b) for s in by_f[f] if win[(f, s["id"])][0] is None and (s["score"] or 0) != 0)
        cand.append({"a": a, "b": b, "score_a": score.get(a), "score_b": score.get(b), "sum_a": sum_a, "sum_b": sum_b,
                     "windows": len(slots), "wa": len(wa), "wb": len(wb), "lead_changes": changes,
                     "margin": round(abs((score.get(a) or 0) - (score.get(b) or 0)), 2), "no_window": unres, "seq": seq})
    good = [c for c in cand if c["wa"] >= 2 and c["wb"] >= 2 and c["no_window"] == 0
            and c["score_a"] and c["score_b"] and abs(c["score_a"] - c["sum_a"]) < 0.06 and abs(c["score_b"] - c["sum_b"]) < 0.06]
    good.sort(key=lambda c: (-min(c["lead_changes"], 2), c["margin"], -c["windows"]))
    mism = [(c["a"], c["score_a"], c["sum_a"]) for c in cand if c["score_a"] is not None and abs(c["score_a"] - c["sum_a"]) >= 0.06]
    print(f"  franchises whose starters' reported scores do not sum to the weekly_results score (>0.05): {len(mism)} e.g. {mism[:5]}")
    print(f"  unplaced (no team/game) starters with a non-zero score, all pairs: {sum(c['no_window'] for c in cand)}")
    print(f"  mutual pairs: {len(pairs)}; with full lineups: {len(cand)}; "
          f">=2 windows each, all starters placed, lineup sum == MFL franchise score: {len(good)}")
    print("  top candidates (lead changes at WINDOW granularity from reported scores; play-level lead changes need 18c):")
    for c in good[:6]:
        print(f"   {c['a']} {c['score_a']} vs {c['b']} {c['score_b']} | margin {c['margin']} | windows {c['windows']} "
              f"(A {c['wa']}, B {c['wb']}) | window-level lead changes {c['lead_changes']}")
    return good, by_f, win, cand


# ---------------------------------------------------------------------------------------------- 4/5/6
hdr("Completed weeks (fdb.schedule.completed_weeks, read-only)")
try:
    from fdb.schedule import completed_weeks
    cw = completed_weeks(conn, SEASON)
    print("  completed (season_type, week) for 2026:", cw[-6:], "... last:", cw[-1] if cw else None)
    last_week = max(w for t, w in cw if t == "REG")
except Exception as e:  # fall back to the loaded data, and say so
    print("  completed_weeks unavailable:", e)
    last_week = q("SELECT MAX(week) w FROM core_mfl_lineups WHERE league_id=? AND season=?", (LEAGUE, SEASON))[0]["w"]
loaded = {k: q(f"SELECT MAX(week) w FROM {t} WHERE {c} AND season=?", (SEASON,))[0]["w"]
          for k, (t, c) in {"lineups": ("core_mfl_lineups", f"league_id='{LEAGUE}'"), "weekly_results": ("core_mfl_weekly_results", f"league_id='{LEAGUE}'"),
                            "pbp": ("core_pbp", "1=1"), "schedule": ("core_schedule", "1=1")}.items()}
print("  max loaded week per table, 2026:", loaded)
TEST_WEEK = min(last_week, loaded["lineups"], loaded["pbp"], loaded["weekly_results"])
print("  TEST WEEK (most recent week complete in every table):", TEST_WEEK)

good, by_f, win, cand = evaluate(SEASON, TEST_WEEK, "6a. Spec test week")
chosen = good[0] if good else None

hdr("6b. Format rehearsal option: 2025 wk17 (a real single head-to-head championship)")
good25, by_f25, win25, cand25 = evaluate(2025, 17, "2025 wk17")
print("  2025 pbp weeks loaded:", q("SELECT COUNT(DISTINCT week) w FROM core_pbp WHERE season=2025 AND season_type='REG'")[0]["w"],
      "| 2025 projection snapshots:", q("SELECT COUNT(*) n FROM core_mfl_projected_scores WHERE league_id=? AND season=2025", (LEAGUE,))[0]["n"])
for c in cand25:
    print("  2025 wk17 final:", {k: c[k] for k in ("a", "b", "score_a", "score_b", "sum_a", "sum_b", "windows", "wa", "wb", "lead_changes", "no_window")})
    for s in c["seq"]:
        print("     ", s)

hdr("4. Identity coverage of starters (player_ids source='mfl', exact key)")
pbp_ids_cols = [c for c in pbp_cols if c.endswith("_player_id") and c != "load_id"]


def pbp_gsis(season, week):
    ids = set()
    for c in pbp_ids_cols:
        for r in conn.execute(f"SELECT DISTINCT {c} v FROM core_pbp WHERE season=? AND week=? AND season_type='REG' AND {c} IS NOT NULL", (season, week)):
            ids.add(r["v"])
    return ids


def coverage(season, week, only=None):
    st = week_starters(season, week)
    if only:
        st = [s for s in st if s["franchise_id"] in only]
    mapped = [s for s in st if s["gsis_id"]]
    ids = pbp_gsis(season, week)
    in_pbp = [s for s in mapped if s["gsis_id"] in ids]
    print(f"  {season} wk{week}{' franchises ' + str(sorted(only)) if only else ' ALL franchises'}: starters {len(st)}, "
          f"mapped to gsis {len(mapped)} ({100.0 * len(mapped) / max(len(st), 1):.1f}%), "
          f"mapped AND appearing in that week's pbp ids {len(in_pbp)}")
    um = [s for s in st if not s["gsis_id"]]
    if um:
        print("  UNMAPPED (MFL id | name as MFL writes it | pos | team | franchise | reported score):")
        for s in um:
            print(f"     {s['id']} | {s['name']} | {s['position']} | {s['team']} | {s['franchise_id']} | {s['score']}")
    return st, mapped, um


for wk in range(1, TEST_WEEK + 1):
    st = week_starters(SEASON, wk)
    m = sum(1 for s in st if s["gsis_id"])
    print(f"  2026 wk{wk}: {m}/{len(st)} mapped ({100.0 * m / max(len(st), 1):.1f}%)")
if chosen:
    coverage(SEASON, TEST_WEEK, {chosen["a"], chosen["b"]})
coverage(SEASON, TEST_WEEK)
if cand25:
    coverage(2025, 17, {cand25[0]["a"], cand25[0]["b"]})
# MFL starters whose player rows lack a team (cannot be placed in a window)
print("  Starters not placed in any game (no roster row / team), spec test week:",
      [(s["id"], s["team"]) for f in by_f.values() for s in f if win[(s["franchise_id"], s["id"])][0] is None][:20])

print("\n  Non-zero-score starters, test week, whose gsis id appears in NO pbp id column that week (id-space check):")
ids_t = pbp_gsis(SEASON, TEST_WEEK)
nz = [s for s in week_starters(SEASON, TEST_WEEK) if s["gsis_id"] and (s["score"] or 0) != 0 and s["gsis_id"] not in ids_t]
print("   count:", len(nz), "of", sum(1 for s in week_starters(SEASON, TEST_WEEK) if (s["score"] or 0) != 0), "non-zero starters")
for s in nz[:15]:
    print(f"     {s['id']} | {s['name']} | {s['position']} | {s['team']} | score {s['score']}")

hdr("5. Pregame projection coverage per week (snapshot strictly before the week's first kickoff)")
snaps = q("""SELECT week, snapshot_at, COUNT(*) n, COUNT(score) n_scored FROM core_mfl_projected_scores
             WHERE league_id=? AND season=? GROUP BY week, snapshot_at ORDER BY week, snapshot_at""", (LEAGUE, SEASON))
weeks = sorted({s["week"] for s in snaps} | set(range(1, TEST_WEEK + 1)))
print("  wk | first kickoff UTC | snapshots (before/after kickoff) | chosen snapshot (lead h) | starters | starters w/ projection | lineup-complete")
for wk in weeks:
    g = sched(SEASON, wk)
    if not g:
        print(f"  {wk:2d} | no schedule")
        continue
    ko = min(x["utc"] for x in g)
    ss = [s for s in snaps if s["week"] == wk]
    pre = [s for s in ss if snap_utc(s) < ko]
    post = len(ss) - len(pre)
    if pre:
        pick = pre[-1]
        pt = snap_utc(pick)
        lead_h = round((ko - pt).total_seconds() / 3600, 1)
        st = week_starters(SEASON, wk)
        proj = {r["id"]: r["score"] for r in q("SELECT id, score FROM core_mfl_projected_scores WHERE league_id=? AND season=? AND week=? AND snapshot_at=?",
                                               (LEAGUE, SEASON, wk, pick["snapshot_at"]))}
        have = sum(1 for s in st if proj.get(s["id"]) is not None)
        print(f"  {wk:2d} | {ko:%m-%d %H:%M} | {len(pre)}/{post} | {pick['snapshot_at']} ({lead_h}h) | {len(st)} | {have}"
              f" ({100.0 * have / max(len(st), 1):.1f}%) | rows in snapshot {pick['n']}")
    else:
        print(f"  {wk:2d} | {ko:%m-%d %H:%M} | 0/{post} | NONE before kickoff | - | -")
print("\n  Test-week starters with NO projection in the chosen pre-kickoff snapshot, by MFL position (display only):")
_g = sched(SEASON, TEST_WEEK)
_ko = min(x["utc"] for x in _g)
_pre = [s for s in snaps if s["week"] == TEST_WEEK and snap_utc(s) < _ko]
if _pre:
    _proj = {r["id"]: r["score"] for r in q("SELECT id, score FROM core_mfl_projected_scores WHERE league_id=? AND season=? AND week=? AND snapshot_at=?",
                                           (LEAGUE, SEASON, TEST_WEEK, _pre[-1]["snapshot_at"]))}
    _st = week_starters(SEASON, TEST_WEEK)
    _miss = collections.Counter(s["position"] for s in _st if _proj.get(s["id"]) is None)
    _all = collections.Counter(s["position"] for s in _st)
    print("   ", {k: f"{_miss[k]}/{_all[k]}" for k in sorted(_all, key=lambda x: str(x))})
    _mz = [s for s in _st if _proj.get(s["id"]) is None and (s["score"] or 0) != 0]
    print("    of the missing, with a non-zero reported score:", len(_mz), "of", sum(1 for s in _st if _proj.get(s["id"]) is None))
if chosen:
    wk = TEST_WEEK
    ko = min(x["utc"] for x in sched(SEASON, wk))
    ids = {s["id"] for f in (chosen["a"], chosen["b"]) for s in by_f[f]}
    ss = [s for s in snaps if s["week"] == wk]
    print(f"\n  chosen matchup {chosen['a']} v {chosen['b']} wk{wk}: starters with a pre-kickoff projection:")
    for s in ss:
        t = snap_utc(s)
        if t < ko:
            got = q("SELECT COUNT(*) n FROM core_mfl_projected_scores WHERE league_id=? AND season=? AND week=? AND snapshot_at=? AND score IS NOT NULL AND id IN (%s)"
                    % ",".join("?" * len(ids)), (LEAGUE, SEASON, wk, s["snapshot_at"], *ids))[0]["n"]
            print(f"     snapshot {s['snapshot_at']}: {got}/{len(ids)}")

print("\n  Week 17 (target) schedule windows, from core_schedule:")
w17 = sched(SEASON, TARGET_WEEK)
slots17 = collections.OrderedDict()
for g in w17:
    slots17.setdefault(slot_label(g), []).append(f"{g['away_team']}@{g['home_team']}")
for k, v in slots17.items():
    print(f"     {k}: {len(v)} game(s) {v}")
print("  week 17 first kickoff UTC:", min(g["utc"] for g in w17) if w17 else None,
      "| last kickoff UTC:", max(g["utc"] for g in w17) if w17 else None)
for wk in (15, 16, 17):
    gs = sched(SEASON, wk)
    xmas = [f"{g['away_team']}@{g['home_team']} {g['gameday']} {g['gametime']}" for g in gs if g["gameday"] == "2026-12-25"]
    print(f"  Christmas Day (2026-12-25) games in schedule week {wk}:", xmas or "none")
print("  Wednesday before wk17 first kickoff:",
      (min(g["utc"] for g in w17) - timedelta(days=1)).strftime("%a %Y-%m-%d") if w17 else None, "(spec says 'Wed 2026-12-23' - check)")

hdr("6c. Chosen test week + matchup")
if chosen:
    print(f"  CHOSEN: 2026 wk{TEST_WEEK}  franchise {chosen['a']} ({chosen['score_a']}) vs {chosen['b']} ({chosen['score_b']}); margin {chosen['margin']};"
          f" {chosen['windows']} windows; window-level lead changes {chosen['lead_changes']}")
    for s in chosen["seq"]:
        print("     cumulative by window:", s)
    for f in (chosen["a"], chosen["b"]):
        print(f"   franchise {f} starters by window:")
        cnt = collections.Counter(win[(f, s['id'])][0] for s in by_f[f])
        print("      ", dict(sorted(cnt.items())))
    colors = (ROOT / "config" / "franchise_colors.toml").read_text(encoding="utf-8")
    for f in (chosen["a"], chosen["b"]):
        m = re.search(r'league_id = "30590"\s*\nfranchise_id = "%s"\s*\ncolor = "(#\w+)"(?:\s*\nalt = "(#\w+)")?' % f, colors)
        print(f"   colour entry {f}:", m.groups() if m else "NONE")
    fr = {r["id"]: r["name"] for r in q("SELECT id, name FROM core_mfl_franchises WHERE league_id=? AND season=?", (LEAGUE, SEASON))}
    print("   franchise names (display only):", fr.get(chosen["a"]), "|", fr.get(chosen["b"]))
else:
    print("  NO candidate met the criteria")

# ---------------------------------------------------------------------------------------------- 7. tooling
hdr("7. Tooling")
ff = shutil.which("ffmpeg")
print("  ffmpeg on PATH:", ff)
if ff:
    out = subprocess.run([ff, "-version"], capture_output=True, text=True).stdout.splitlines()[0]
    print("  ", out)
    enc = subprocess.run([ff, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    print("   libx264 encoder:", "libx264" in enc)
print("  python:", sys.version.split()[0], sys.executable)
for mod in ("matplotlib", "PIL", "numpy", "pandas"):
    try:
        m = __import__(mod)
        print(f"   {mod}: {m.__version__}")
    except Exception as e:
        print(f"   {mod}: MISSING ({e})")
for fpath in (r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\bahnschrift.ttf"):
    print("   font", fpath, Path(fpath).exists())
print("\n  NFL_Elite_Video make_*.py (read-only scan):")
for f in sorted(VIDEO_DIR.glob("make_*.py")):
    t = f.read_text(encoding="utf-8", errors="replace")
    print(f"   {f.name}: size lines={len(t.splitlines())}")
    for pat in (r"^W, H, FPS.*$", r"^FFMPEG.*$", r"^FB = .*$", r"^ACC = .*$", r"^GOLD = .*$", r"-crf\W+\d+", r"libx264"):
        for m in re.finditer(pat, t, re.M):
            print("      ", m.group(0)[:150])
            break
    cols = collections.Counter(re.findall(r"\((\d{1,3}), (\d{1,3}), (\d{1,3})(?:, \d+)?\)", t))
    print("       most used RGB tuples:", [("%s,%s,%s" % k, n) for k, n in cols.most_common(8)])
logos = sorted(p.name for p in (VIDEO_DIR / "logos").glob("*"))
print(f"   logos dir: {len(logos)} files: {logos}")
print("   output dir exists / writable parent:", (ROOT / "output").exists(), "| output\\recap exists:", (ROOT / "output" / "recap").exists())
print("\nDONE (read-only; nothing written).")
