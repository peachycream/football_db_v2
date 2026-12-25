"""Builder `landscape.snaps`: snap counts for every depth chart row -> mart_landscape_snap_counts.

Percentages live in the view mart_landscape_snaps (runbook section 5). Joins are by exact id (pfr -> gsis); nothing is
matched by name.

The source has no team total. A player at 100% gives it. Many defensive team-games have nobody at 100%: then the total
is the integer N that reproduces every listed player's two-decimal pct: |snaps / N - pct| <= 0.005. If several fit, the one closest to
top snaps / top pct is taken; if none fits, nothing is written.
"""
from collections import defaultdict

SIDES = (("OFF", "offense"), ("DEF", "defense"))
COLS = ("season", "as_of", "team", "side", "position", "slot", "player_key", "gsis_id", "player_name",
        *(f"g{i}_{f}" for i in (1, 2, 3) for f in ("week", "team", "snaps", "team_snaps", "st_snaps")),
        "l3_games_played", "season_games", "season_snaps", "season_team_snaps", "all_games", "all_team_snaps", "flags")


def team_total(rows) -> int | None:
    """Team snaps from (snaps, pct 0-1) pairs of one team-game side."""
    played = [(s, p) for s, p in rows if s and p]
    if not played:
        return None
    full = [s for s, p in played if p == 1]
    if full:
        return max(full)
    top, pct = max(played)
    guess = top / pct
    fits = [n for n in range(top, int(top / max(pct - 0.005, 0.005)) + 2)
            if all(abs(s / n - p) <= 0.005 + 1e-9 for s, p in played)]
    return min(fits, key=lambda n: abs(n - guess)) if fits else None


def compute(conn) -> tuple[list[dict], list[str]]:
    """(rows, failures)."""
    depth = [dict(r) for r in conn.execute("SELECT * FROM mart_landscape_depth")]
    if not depth:
        return [], []
    season = depth[0]["season"]
    team_of = {r["abbr"]: r["team"] for r in conn.execute(
        "SELECT abbr, team FROM team_aliases WHERE ? BETWEEN season_from AND season_to", (season,))}
    pfr = {r["source_id"]: r["gsis_id"] for r in conn.execute("SELECT source_id, gsis_id FROM player_ids WHERE source = 'pfr'")}
    has_pfr = set(pfr.values())

    games, pairs, played = defaultdict(set), defaultdict(list), {}
    for r in conn.execute("SELECT * FROM core_snap_counts WHERE season = ? AND season_type = 'REG'", (season,)):
        team, week = team_of.get(r["team"], r["team"]), r["week"]
        games[team].add(week)
        for side, col in SIDES:
            pairs[(team, week, side)].append((r[f"{col}_snaps"], r[f"{col}_pct"]))
        g = pfr.get(r["pfr_player_id"])
        if g:
            played[(g, week)] = (team, r)
    totals, failures = {}, []
    for key, rows in sorted(pairs.items()):
        totals[key] = team_total(rows)
        if totals[key] is None:
            failures.append(f"no team snap total fits {key}")

    roster = {}   # (gsis, week) -> team he was on
    for r in conn.execute("SELECT gsis_id, week, team FROM core_rosters_weekly WHERE season = ? AND game_type = 'REG' "
                          "AND gsis_id IS NOT NULL", (season,)):
        roster[(r["gsis_id"], r["week"])] = team_of.get(r["team"], r["team"])
    weeks = sorted({w for ws in games.values() for w in ws})

    out = []
    for d in depth:
        g, team, side = d["gsis_id"], d["team"], d["side"]
        col = dict(SIDES)[side]
        row = dict.fromkeys(COLS)
        row.update({k: d[k] for k in ("season", "as_of", "team", "side", "position", "slot", "player_key", "gsis_id",
                                      "player_name")})
        flags = []
        known = g in has_pfr
        if not known:
            flags.append("no_pfr_id")

        last3 = sorted(games[team])[-3:]
        for i, week in enumerate([None] * (3 - len(last3)) + last3, 1):
            if week is None:
                continue
            who, snap = played.get((g, week), (team, None))
            row.update({f"g{i}_week": week, f"g{i}_team": who, f"g{i}_team_snaps": totals.get((who, week, side))})
            if snap is not None:
                row.update({f"g{i}_snaps": snap[f"{col}_snaps"], f"g{i}_st_snaps": snap["st_snaps"]})
            if who != team and "multi_team" not in flags:
                flags.append("multi_team")

        if known:
            row["l3_games_played"] = sum(row[f"g{i}_snaps"] is not None for i in (1, 2, 3))
            acc = dict.fromkeys(("season_games", "season_snaps", "season_team_snaps", "all_games", "all_team_snaps"), 0)
            for week in weeks:
                who, snap = played.get((g, week), (roster.get((g, week)), None))
                if who is None or week not in games[who]:
                    continue   # not on a team that week, or its bye
                total = totals.get((who, week, side)) or 0
                acc["all_games"] += 1
                acc["all_team_snaps"] += total
                if snap is not None and snap[f"{col}_snaps"]:
                    acc["season_games"] += 1
                    acc["season_snaps"] += snap[f"{col}_snaps"]
                    acc["season_team_snaps"] += total
            row.update(acc)
        row["flags"] = "|".join(flags) or None
        out.append(row)
    return out, failures


def build(conn) -> dict:
    rows, fails = compute(conn)
    if not rows:
        return {"failures": [], "summary": "no depth rows or no snap counts; nothing written"}
    if fails:
        return {"failures": fails, "summary": "not written: " + "; ".join(fails[:5])}
    conn.execute("BEGIN")
    try:
        conn.execute("DELETE FROM mart_landscape_snap_counts")
        conn.executemany(f"INSERT INTO mart_landscape_snap_counts ({', '.join(COLS)}) VALUES ({', '.join('?' * len(COLS))})",
                         [tuple(r[c] for c in COLS) for r in rows])
        bad = conn.execute("""SELECT COUNT(*) FROM mart_landscape_snaps WHERE
            snap_pct_g1 NOT BETWEEN 0 AND 100 OR snap_pct_g2 NOT BETWEEN 0 AND 100 OR snap_pct_g3 NOT BETWEEN 0 AND 100
            OR snap_pct_l3 NOT BETWEEN 0 AND 100 OR snap_pct_season NOT BETWEEN 0 AND 100
            OR snap_pct_season_all NOT BETWEEN 0 AND 100""").fetchone()[0]
        if bad:
            conn.execute("ROLLBACK")
            return {"failures": [f"{bad} rows outside 0-100"], "summary": f"not written: {bad} rows outside 0-100"}
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    unknown = sum("no_pfr_id" in (r["flags"] or "") for r in rows)
    return {"failures": [], "summary": f"{len(rows)} snap rows, {unknown} with no pfr id"}
