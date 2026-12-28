"""IDP matchup wheel: how good each offense is to play IDPs against, on six measures.

The data weeks and the matchup week are chosen separately: any set of regular-season weeks can be measured, and
the matchup week only decides who plays whom. The subject of every number is the OFFENSE being faced.
Rank 1 is always the best matchup for the defender: most tackles allowed, the highest QB pressure-to-sack rate,
the worst pass blocking. Reads mart_* views only.
"""

METRICS = [  # outer ring first
    ("pass_block", "PASS BLOCK", "Snap-weighted PFF pass-block grade (rank 1 = worst blocking)"),
    ("p2s", "QB P2S %", "Listed starting QB's sacks as a share of pressures (rank 1 = highest)"),
    ("LB", "LB TKL", "Tackles + assists by opposing LBs per game"),
    ("S", "SAF TKL", "Tackles + assists by opposing safeties per game"),
    ("CB", "CB TKL", "Tackles + assists by opposing CBs per game"),
    ("DL", "DL TKL", "Tackles + assists by opposing DL (interior + edge) per game"),
]
_GROUP = {"DT": "DL", "DE": "DL", "LB": "LB", "CB": "CB", "S": "S"}


def seasons(conn):
    return [r[0] for r in conn.execute("SELECT DISTINCT season FROM mart_wheel_qb_week ORDER BY season DESC")]


def starters(conn, season, matchup):
    """{team: (name, pff ids, listed week)}: the QB listed for the matchup week, else the latest one listed
    before it (a bye, or a week with no starter announced yet)."""
    out = {}
    for team, week, gsis, name, pff in conn.execute(
            "SELECT team, week, gsis_id, player, pff_id FROM mart_wheel_starter_week "
            "WHERE season = ? AND week <= ? ORDER BY week", (season, matchup)):
        if team not in out or out[team][2] != week or out[team][3] != gsis:
            out[team] = (name, set(), week, gsis)
        if pff is not None:
            out[team][1].add(str(pff))
    return {t: v[:3] for t, v in out.items()}


def _measure(conn, season, weeks, qb, source="pff"):
    """{team: {metric: value}}, {team: starter dropbacks}, {team: games} over exactly these weeks. qb is
    starters(): pressure-to-sack follows that player, whichever team they played for in those weeks."""
    where = f"season = ? AND week IN ({','.join('?' * len(weeks))})"
    args = (season, *weeks)
    games, tackles = {}, {}
    if source == "nflverse":
        sql = ("SELECT offense, position_group, week, SUM(tackles) FROM mart_wheel_tackles_week "
               f"WHERE {where} GROUP BY offense, position_group, week")
    else:
        sql = ("SELECT allowing_team, position_group, week, "
               "SUM(COALESCE(def_tackles,0) + COALESCE(def_assists,0)) FROM mart_player_allowed_week "
               f"WHERE {where} AND season_type = 'REG' AND side = 'def' GROUP BY allowing_team, position_group, week")
    for team, pos, wk, n in conn.execute(sql, args):
        games.setdefault(team, set()).add(wk)
        key = (team, _GROUP.get(pos, pos))
        tackles[key] = tackles.get(key, 0) + n

    values = {t: {g: tackles.get((t, g), 0) / len(w) for g in ("LB", "S", "CB", "DL")} for t, w in games.items()}

    for team, num, den in conn.execute(
            "SELECT team, SUM(grade_x_snaps), SUM(pass_block_snaps) FROM mart_wheel_passblock_week "
            f"WHERE {where} GROUP BY team", args):
        if team in values and den:
            values[team]["pass_block"] = num / den

    by_player = {}
    for pid, dropbacks, sacks, pressures in conn.execute(
            "SELECT player_id, SUM(dropbacks), SUM(sacks), SUM(pressures) FROM mart_wheel_qb_week "
            f"WHERE {where} GROUP BY player_id", args):
        by_player[str(pid)] = (dropbacks or 0, sacks or 0, pressures or 0)
    dropbacks = {}
    for team, (_, ids, _) in qb.items():
        rows = [by_player[i] for i in ids if i in by_player]
        dropbacks[team] = sum(r[0] for r in rows)
        pressures = sum(r[2] for r in rows)
        if team in values and pressures:
            values[team]["p2s"] = 100.0 * sum(r[1] for r in rows) / pressures
    return values, dropbacks, {t: len(w) for t, w in games.items()}


def build(conn, season=None, weeks=None, matchup=None, source="pff"):
    years = seasons(conn)
    season = season if season in years else years[0]
    loaded = [r[0] for r in conn.execute(
        "SELECT DISTINCT week FROM mart_wheel_qb_week WHERE season = ? ORDER BY week", (season,))]
    weeks = [w for w in loaded if w in set(weeks or [])] or loaded
    last_week = conn.execute("SELECT MAX(week) FROM mart_team_week_opponent WHERE season = ? AND season_type = 'REG'",
                             (season,)).fetchone()[0]
    matchup = max(1, min(matchup or max(weeks) + 1, last_week))

    qb = starters(conn, season, matchup)
    values, dropbacks, games = _measure(conn, season, weeks, qb, source)
    by_week = [_measure(conn, season, [w], qb, source)[0] for w in weeks]

    ranks = {t: {} for t in values}
    for key, _, _ in METRICS:
        have = [(t, v[key]) for t, v in values.items() if key in v]
        for team, x in have:
            better = sum((y < x) if key == "pass_block" else (y > x) for _, y in have)
            ranks[team][key] = better + 1

    opponents = {t: o for t, o in conn.execute(
        "SELECT team, opponent FROM mart_team_week_opponent WHERE season = ? AND season_type = 'REG' AND week = ?",
        (season, matchup))}
    return {
        "season": season, "weeks": weeks, "loaded": loaded, "matchup": matchup, "last_week": last_week,
        "seasons": years,
        "metrics": [{"key": k, "label": lab, "help": h} for k, lab, h in METRICS],
        "teams": {t: {"values": v, "ranks": ranks[t], "qb": qb[t][0] if t in qb else None, "qb_dropbacks": dropbacks.get(t, 0), "games": games[t],
                      "trend": {k: [wk.get(t, {}).get(k) for wk in by_week] for k, _, _ in METRICS}}
                  for t, v in values.items()},
        "opponents": opponents,
    }
