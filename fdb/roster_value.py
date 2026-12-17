"""Phase 19 (PHASE19_SPEC.md): roster value. Builder `roster_value.build` -> mart_roster_value_week / _lineup (and the view mart_roster_value).

Question: did a player make my best lineup better, or just take a roster spot? For each franchise-week the best lineup the league's
own slot rules allow is solved from everyone rostered that week, then once more without each member of it:
    lineup_impact(player, week) = best(with him) - best(without him)       (0 for anyone the best lineup never needed)

Slot rules. MFL's `starters` JSON has no flex slot: a position's limit is "min-max" and `count` is the lineup size. Offense (QB RB WR TE)
and IDP (DT DE LB CB S) are filled as separate sides of `iop_starters` / `idp_starters` (iop = count - idp where MFL omits it). Every
position takes its `min` best players, then the remaining slots go to the best of what is left, no position above its `max`. That
greedy is optimal for these constraints (tests pin it to brute force) and reproduces MFL's own `opt_pts` on every reported week.

A lineup row with no score is a player with no stat line (MFL omits the attribute): it counts as 0, which is what MFL's own team
score and `opt_pts` assume (the post-write checks prove it on every week).

Scope: my franchises (my_franchises, MFL), REG weeks that `completed_weeks` calls final and that have lineup rows, MFL devy ids
0800-0999 left out (league-scoped placeholders, never the same player twice). Players are keyed by their MFL id; gsis_id is a join in
the view, by exact id through player_ids. Everything stored is a count or a score; shares, rates and verdicts are read-time (rule 4).
"""
import hashlib
import json
from collections import defaultdict
from datetime import date

from . import schedule

OFFENSE = ("QB", "RB", "WR", "TE")
IDP = ("DT", "DE", "LB", "CB", "S")
DEVY_LO, DEVY_HI = "0800", "0999"
TOL = 0.01                        # points: parity with MFL's own reported numbers
TABLES = ("mart_roster_value_lineup", "mart_roster_value_week")
STATUSES = ("starter", "nonstarter")

# read-time verdict settings (the page lets Turon edit them; one place defines the defaults)
DEFAULTS = {"core": 0.60, "situational": 0.15, "basis": "active", "min_weeks": 3, "hold_age": 24, "hold_years": 2}


# ---- slot rules (pure) ---------------------------------------------------------------------------------------------------
def parse_slots(starters_json: str) -> dict:
    """{'pos': {name: (min, max)}, 'off': n, 'idp': n} from core_mfl_league.starters."""
    s = json.loads(starters_json)
    pos = {}
    for p in s["position"]:
        lim = str(p["limit"])
        lo, hi = lim.split("-") if "-" in lim else (lim, lim)
        pos[p["name"]] = (int(lo), int(hi))
    count, idp = int(s["count"]), int(s["idp_starters"])
    off = int(s["iop_starters"]) if s.get("iop_starters") not in (None, "") else count - idp
    return {"pos": pos, "off": off, "idp": idp, "count": count}


def check_slots(slots: dict) -> list[str]:
    """Why a slot structure cannot be solved as written (empty list = fine)."""
    out = []
    for name in slots["pos"]:
        if name not in OFFENSE and name not in IDP:
            out.append(f"slot position {name!r} is neither offense nor IDP")
    if slots["off"] + slots["idp"] != slots["count"]:
        out.append(f"offense {slots['off']} + idp {slots['idp']} != count {slots['count']}")
    for side, names in (("off", OFFENSE), ("idp", IDP)):
        lo = sum(slots["pos"].get(n, (0, 0))[0] for n in names)
        hi = sum(slots["pos"].get(n, (0, 0))[1] for n in names)
        if lo > slots[side]:
            out.append(f"{side}: position minimums {lo} exceed the {slots[side]} starters")
        if hi < slots[side]:
            out.append(f"{side}: position maximums {hi} cannot fill the {slots[side]} starters")
    return out


def _side(pool, slots, names, total, skip=None):
    """Best players of one side: each position's minimum first, then the best of the rest under the position maximums.
    pool rows are (id, position, score); ties break on id so a re-run is identical."""
    by = defaultdict(list)
    for r in pool:
        if r[0] != skip and r[1] in names:
            by[r[1]].append(r)
    chosen, rest = [], []
    for n in names:
        lst = sorted(by.get(n, ()), key=lambda r: (-r[2], r[0]))
        lo, hi = slots["pos"].get(n, (0, 0))
        chosen += lst[:lo]
        rest += lst[lo:hi]
    rest.sort(key=lambda r: (-r[2], r[0]))
    chosen += rest[:max(0, total - len(chosen))]
    return chosen


def best_lineup(pool, slots, skip=None):
    """-> (members, total) of the best lineup from pool [(id, position, score)], leaving `skip` out."""
    members = _side(pool, slots, OFFENSE, slots["off"], skip) + _side(pool, slots, IDP, slots["idp"], skip)
    return members, round(sum(r[2] for r in members), 4)


def evaluate(pool, slots):
    """-> (best_ids, best_total, impacts {id: impact}) for one franchise-week. Only members of the best lineup can have impact."""
    members, total = best_lineup(pool, slots)
    impacts = {}
    for r in members:
        side = OFFENSE if r[1] in OFFENSE else IDP
        other = [m for m in members if (m[1] in OFFENSE) != (side is OFFENSE)]
        without = _side(pool, slots, side, slots["off" if side is OFFENSE else "idp"], skip=r[0])
        impacts[r[0]] = max(0.0, round(total - (sum(m[2] for m in other) + sum(m[2] for m in without)), 4))
    return {m[0] for m in members}, total, impacts


# ---- build ---------------------------------------------------------------------------------------------------------------
def scopes(conn):
    return [tuple(r) for r in conn.execute("""SELECT DISTINCT league_id, season, my_franchise FROM my_franchises
                                              WHERE platform = 'mfl' ORDER BY league_id, season""")]


def compute(conn):
    """The rows for every (league, season, my franchise) with lineups. -> (week_rows, lineup_rows, failures, notes). Reads only."""
    weeks_rows, lineup_rows, fails, notes = [], [], [], []
    final = {}
    for league, season, fr in scopes(conn):
        tag = f"{league} {season} franchise {fr}"
        lg = conn.execute("SELECT starters FROM core_mfl_league WHERE league_id = ? AND season = ?", (league, season)).fetchone()
        if not lg or not lg[0]:
            notes.append(f"{tag}: no league slot rules loaded")
            continue
        slots = parse_slots(lg[0])
        bad = check_slots(slots)
        if bad:
            fails += [f"{tag}: {b}" for b in bad]
            continue
        src = conn.execute("""SELECT l.week, l.id, l.status, l.score, p.position
                              FROM core_mfl_lineups l
                              LEFT JOIN core_mfl_players p ON p.season = l.season AND p.league_id = l.league_id AND p.id = l.id
                              WHERE l.league_id = ? AND l.season = ? AND l.franchise_id = ? AND l.season_type = 'REG'
                                AND NOT (l.id BETWEEN ? AND ?)""", (league, season, fr, DEVY_LO, DEVY_HI)).fetchall()
        if not src:
            notes.append(f"{tag}: no lineups loaded")
            continue
        if season not in final:
            final[season] = {w for t, w in schedule.completed_weeks(conn, season) if t == "REG"}
        by_week, skipped = defaultdict(list), set()
        for r in src:
            if r[0] in final[season]:
                by_week[r[0]].append(r)
            else:
                skipped.add(r[0])
        if skipped:
            notes.append(f"{tag}: weeks {sorted(skipped)} have lineups but are not final; left out")
        probs = defaultdict(int)
        for rows in by_week.values():
            for _, mid, status, score, position in rows:
                if position is None:
                    probs["no core_mfl_players row (position unknown)"] += 1
                elif position not in OFFENSE and position not in IDP:
                    probs[f"position {position}"] += 1
                if status not in STATUSES:
                    probs[f"status {status!r}"] += 1
        if probs:
            fails.append(f"{tag}: " + "; ".join(f"{n} rows: {k}" for k, n in probs.items()))
            continue
        opt = {w: v for w, v in conn.execute("""SELECT week, MAX(opt_pts) FROM core_mfl_weekly_results
                                                 WHERE league_id = ? AND season = ? AND id = ? GROUP BY week""", (league, season, fr))}
        for week in sorted(by_week):
            rows = by_week[week]
            pool = [(r[1], r[4], float(r[3] or 0.0)) for r in rows]   # MFL omits the score of a player with no stat line: 0
            best_ids, best_total, impacts = evaluate(pool, slots)
            actual = round(sum(float(r[3] or 0.0) for r in rows if r[2] == "starter"), 4)
            lineup_rows.append((season, "REG", week, league, fr, best_total, actual, opt.get(week), len(rows)))
            for _, mid, status, score, position in rows:
                weeks_rows.append((season, "REG", week, league, fr, mid, position, status, float(score or 0.0),
                                   1 if mid in best_ids else 0, impacts.get(mid, 0.0)))
    weeks_rows.sort()
    lineup_rows.sort()
    return weeks_rows, lineup_rows, fails, notes


def fingerprint(conn) -> str:
    h = hashlib.sha256()
    for t in TABLES:
        h.update(t.encode())
        for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1, 4, 5, 3, 6" if t.endswith("week") else f"SELECT * FROM {t} ORDER BY 1, 4, 5, 3"):
            h.update(repr(tuple(r)).encode())
    return h.hexdigest()


def checks(conn) -> list[str]:
    """Post-write checks, run inside the transaction. Each reconciles the mart to core_mfl_lineups / core_mfl_weekly_results."""
    fails = []

    def one(label, sql):
        rows = conn.execute(sql).fetchall()
        if rows:
            fails.append(f"{label}: {len(rows)} franchise-weeks, first {[tuple(r) for r in rows[:3]]}")

    one("rostered rows or started rows or started points differ from core_mfl_lineups", f"""
        SELECT l.season, l.league_id, l.franchise_id, l.week, l.n_rostered, x.n, x.started, x.pts
        FROM mart_roster_value_lineup l
        LEFT JOIN (SELECT season, league_id, franchise_id, week, COUNT(*) n, SUM(status = 'starter') started,
                          SUM(CASE WHEN status = 'starter' THEN score ELSE 0 END) pts
                   FROM core_mfl_lineups WHERE season_type = 'REG' AND NOT (id BETWEEN '{DEVY_LO}' AND '{DEVY_HI}')
                   GROUP BY season, league_id, franchise_id, week) x
          ON x.season = l.season AND x.league_id = l.league_id AND x.franchise_id = l.franchise_id AND x.week = l.week
        LEFT JOIN (SELECT season, league_id, franchise_id, week, COUNT(*) n, SUM(status = 'starter') started,
                          SUM(CASE WHEN status = 'starter' THEN score ELSE 0 END) pts
                   FROM mart_roster_value_week GROUP BY season, league_id, franchise_id, week) w
          ON w.season = l.season AND w.league_id = l.league_id AND w.franchise_id = l.franchise_id AND w.week = l.week
        WHERE x.n IS NULL OR w.n IS NULL OR x.n <> l.n_rostered OR w.n <> x.n OR w.started <> x.started
           OR ABS(w.pts - x.pts) > {TOL} OR ABS(l.actual_pts - x.pts) > {TOL}""")
    one("best_pts differs from MFL's opt_pts", f"""
        SELECT season, league_id, franchise_id, week, best_pts, opt_pts FROM mart_roster_value_lineup
        WHERE opt_pts IS NOT NULL AND ABS(best_pts - opt_pts) > {TOL}""")
    one("actual_pts differs from MFL's reported score less adj_score", f"""
        SELECT l.season, l.league_id, l.franchise_id, l.week, l.actual_pts, r.score, r.adj_score
        FROM mart_roster_value_lineup l
        JOIN (SELECT season, league_id, id, week, MAX(score) score, MAX(COALESCE(adj_score, 0)) adj_score FROM core_mfl_weekly_results
              WHERE score IS NOT NULL GROUP BY season, league_id, id, week) r
          ON r.season = l.season AND r.league_id = l.league_id AND r.id = l.franchise_id AND r.week = l.week
        WHERE ABS(l.actual_pts - (r.score - r.adj_score)) > {TOL}""")
    one("best_pts is not the sum of the in_best players", f"""
        SELECT l.season, l.league_id, l.franchise_id, l.week, l.best_pts FROM mart_roster_value_lineup l
        WHERE ABS(l.best_pts - COALESCE((SELECT SUM(w.score) FROM mart_roster_value_week w WHERE w.season = l.season
              AND w.league_id = l.league_id AND w.franchise_id = l.franchise_id AND w.week = l.week AND w.in_best = 1), 0)) > {TOL}""")
    one("the lineup actually started scores more than the best lineup", f"""
        SELECT season, league_id, franchise_id, week, best_pts, actual_pts FROM mart_roster_value_lineup
        WHERE actual_pts > best_pts + {TOL}""")
    n = conn.execute("SELECT COUNT(*) FROM mart_roster_value_week WHERE lineup_impact > 0 AND in_best = 0").fetchone()[0]
    if n:
        fails.append(f"{n} player-weeks with lineup impact but not in the best lineup")
    return fails


def build(conn) -> dict:
    weeks_rows, lineup_rows, fails, notes = compute(conn)
    if fails:
        return {"failures": fails, "summary": "not written: " + "; ".join(fails)[:300]}
    if not weeks_rows:
        return {"failures": [], "summary": "no lineups loaded for any franchise in my_franchises" + (f" ({'; '.join(notes)})" if notes else "")}
    before = fingerprint(conn)
    conn.execute("BEGIN")
    try:
        for t in TABLES:
            conn.execute(f"DELETE FROM {t}")
        conn.executemany("INSERT INTO mart_roster_value_lineup (season, season_type, week, league_id, franchise_id, best_pts, actual_pts, opt_pts, "
                         "n_rostered) VALUES (?,?,?,?,?,?,?,?,?)", lineup_rows)
        conn.executemany("INSERT INTO mart_roster_value_week (season, season_type, week, league_id, franchise_id, mfl_id, position, status, score, "
                         "in_best, lineup_impact) VALUES (?,?,?,?,?,?,?,?,?,?,?)", weeks_rows)
        n = conn.execute("SELECT COUNT(*) FROM mart_roster_value_week").fetchone()[0]
        if n != len(weeks_rows):
            fails.append(f"wrote {n} rows for {len(weeks_rows)}")
        fails += checks(conn)
        after = fingerprint(conn)
        conn.execute("ROLLBACK" if fails else "COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    n_fw = len(lineup_rows)
    opt_n = sum(1 for r in lineup_rows if r[7] is not None)
    state = "unchanged" if before == after else "updated"
    return {"failures": fails, "summary": f"{len(weeks_rows)} player-weeks, {n_fw} franchise-weeks ({opt_n} matched MFL opt_pts), {state}"
            + (f"; {'; '.join(notes)}" if notes else "")}


# ---- read time: the page's payload ---------------------------------------------------------------------------------------
def age_at(birth_date, season):
    if not birth_date:
        return None
    try:
        b = date.fromisoformat(birth_date[:10])
    except ValueError:
        return None
    return round((date(season, 9, 1) - b).days / 365.25, 1)


def verdict(p: dict, season: int, st: dict) -> dict:
    """Core / Situational / Clogger / Hold / Short stint, from the stored counts. A rate here is a count over a count of rostered weeks."""
    n = p["weeks_rostered"]
    num = p["weeks_active"] if st["basis"] == "active" else p["weeks_lineup_impact"]
    rate = num / n if n else 0.0
    hold = bool((p["age"] is not None and p["age"] <= st["hold_age"]) or
                (p["draft_year"] and season - p["draft_year"] < st["hold_years"]))
    if n < st["min_weeks"]:
        v = "Short stint"
    elif rate >= st["core"]:
        v = "Core"
    elif rate >= st["situational"]:
        v = "Situational"
    else:
        v = "Hold" if hold else "Clogger"
    return {"rate": round(rate, 4), "verdict": v, "hold": hold}


def seasons_and_leagues(conn):
    rows = conn.execute("""SELECT l.league_id, l.season, l.franchise_id, COALESCE(m.name, l.league_id) name, COUNT(DISTINCT l.week) weeks,
                                  MAX(l.week) last_week
                           FROM mart_roster_value_lineup l
                           LEFT JOIN my_franchises m ON m.platform = 'mfl' AND m.league_id = l.league_id AND m.season = l.season
                           GROUP BY l.league_id, l.season, l.franchise_id ORDER BY l.league_id, l.season DESC""").fetchall()
    return [dict(r) for r in rows]


def _share(rows, snaps, pct):
    num = den = 0.0
    for r in rows:
        if r[snaps] is not None and r[pct]:
            num += r[snaps]
            den += r[snaps] / r[pct]
    return round(num / den, 4) if den else None


def _trend(conn, gsis_ids, season, last_week):
    """gsis_id -> {snap_season, snap_l4, tgt_season, tgt_l4}: shares are sums over sums (team snaps = snaps / pct), never mean of pcts."""
    out = {}
    ids = sorted(set(g for g in gsis_ids if g))
    for i in range(0, len(ids), 200):
        part = ids[i:i + 200]
        q = ",".join("?" * len(part))
        by = defaultdict(list)
        for r in conn.execute(f"""SELECT gsis_id, week, position, offense_snaps, offense_pct, defense_snaps, defense_pct, targets, target_share
                                  FROM mart_player_week WHERE season = ? AND season_type = 'REG' AND week <= ? AND gsis_id IN ({q})""",
                              (season, last_week, *part)):
            by[r["gsis_id"]].append(r)
        for g, rows in by.items():
            idp = rows[-1]["position"] in IDP
            sn, pc = ("defense_snaps", "defense_pct") if idp else ("offense_snaps", "offense_pct")
            l4 = [r for r in rows if r["week"] > last_week - 4]
            out[g] = {"snap_season": _share(rows, sn, pc), "snap_l4": _share(l4, sn, pc),
                      "tgt_season": None if idp else _share(rows, "targets", "target_share"),
                      "tgt_l4": None if idp else _share(l4, "targets", "target_share")}
    return out


def payload(conn, league: str, season: int) -> dict:
    """Everything the page draws for one league-season (my franchise): stored counts, trend, week drill-downs, lineup summary."""
    fr = conn.execute("SELECT DISTINCT franchise_id FROM mart_roster_value_lineup WHERE league_id = ? AND season = ?", (league, season)).fetchone()
    if not fr:
        return {"error": f"no roster value rows for league {league} season {season} (run the roster_value.build step)"}
    fr = fr[0]
    lineups = [dict(r) for r in conn.execute("""SELECT week, best_pts, actual_pts, opt_pts, n_rostered FROM mart_roster_value_lineup
                                                WHERE league_id = ? AND season = ? AND franchise_id = ? ORDER BY week""", (league, season, fr))]
    last_week = lineups[-1]["week"]
    weeks = defaultdict(list)
    for r in conn.execute("""SELECT mfl_id, week, status, score, in_best, lineup_impact FROM mart_roster_value_week
                             WHERE league_id = ? AND season = ? AND franchise_id = ? ORDER BY week""", (league, season, fr)):
        weeks[r["mfl_id"]].append({"week": r["week"], "status": r["status"], "score": r["score"], "in_best": r["in_best"],
                                   "impact": r["lineup_impact"]})
    now = {r["source_player_id"]: r["slot"] for r in conn.execute(
        """SELECT source_player_id, slot FROM mart_roster_ownership WHERE platform = 'mfl' AND league_id = ? AND season = ? AND franchise_id = ?""",
        (league, season, fr))}
    players = [dict(r) for r in conn.execute("SELECT * FROM mart_roster_value WHERE league_id = ? AND season = ? AND franchise_id = ?",
                                             (league, season, fr))]
    trend = _trend(conn, [p["gsis_id"] for p in players], season, last_week)
    for p in players:
        p["age"] = age_at(p["birth_date"], season)
        p["weeks"] = weeks[p["mfl_id"]]
        p["slot_now"] = now.get(p["mfl_id"]) if now else None
        p.update(trend.get(p["gsis_id"], {"snap_season": None, "snap_l4": None, "tgt_season": None, "tgt_l4": None}))
    name = conn.execute("SELECT name FROM my_franchises WHERE platform = 'mfl' AND league_id = ? AND season = ?", (league, season)).fetchone()
    lg = conn.execute("SELECT starters FROM core_mfl_league WHERE league_id = ? AND season = ?", (league, season)).fetchone()
    try:
        sl = parse_slots(lg[0]) if lg and lg[0] else None
    except (ValueError, KeyError, TypeError):
        sl = None
    starters = {"count": sl["count"], "offense": sl["off"], "idp": sl["idp"]} if sl else None
    return {"league": league, "season": season, "franchise_id": fr, "starters": starters, "league_name": name[0] if name else league, "last_week": last_week,
            "lineups": lineups, "has_roster_now": bool(now), "players": players, "defaults": DEFAULTS,
            "totals": {"best": round(sum(x["best_pts"] for x in lineups), 2), "actual": round(sum(x["actual_pts"] for x in lineups), 2)}}


def cutoffs(st: dict, league: str) -> dict:
    """Core / Situational cutoffs for one league: st["by_league"][league_id] over the global st values (DEFAULTS when neither says).
    Situational never exceeds Core. min_weeks, basis and the hold settings stay global."""
    own = (st.get("by_league") or {}).get(str(league)) or {}
    core = own.get("core", st.get("core", DEFAULTS["core"]))
    sit = own.get("situational", st.get("situational", DEFAULTS["situational"]))
    return {"core": core, "situational": min(sit, core)}


def apply_settings(data: dict, st: dict) -> dict:
    out = dict(data)
    st = dict(st, **cutoffs(st, data["league"]))
    players = []
    tally = defaultdict(int)
    for p in data["players"]:
        q = dict(p)
        q.update(verdict(p, data["season"], st))
        tally[q["verdict"]] += 1
        players.append(q)
    out["players"], out["tally"], out["settings"] = players, dict(tally), st
    return out
