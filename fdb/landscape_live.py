"""Builder `landscape.live`: live depth slots and statuses -> mart_landscape_depth / mart_landscape_status.

Every join is by exact id (gsis, else espn / otc / pfr / mfl through player_ids). Nothing is matched by name. "Now" is
the depth chart's own dt, never the clock, so a rebuild gives the same rows.

Depth: offense position is the depth chart's; defense uses the MFL position (it sets IDP eligibility). One row per
player per side (best rank; other spots noted). Roster injured reserve players missing from the chart are added with
source_rank NULL. Slots: healthy by source rank, then injured; ties by the latest game's snaps, then printed name.
Statuses (runbook section 4):
  NEW     joined this team within 28 days (start of the current unbroken run of weekly roster rows)
  ROOKIE  rookie season = the season
  UFA     active contract ends this season (flagged when signed over an unexpired deal: the end year may be later)
  INJ     MFL injury designation, else roster IR/PUP/NFI
  PS      practice squad
  FA      in scope on a 2025/2026 roster, on no team and no depth chart now, not retired
  NEED, RISK  editorial, copied from the image seed with its date"""
from collections import defaultdict
from datetime import date, timedelta

OFF = ("QB", "RB", "FB", "WR", "TE")
DEF = ("DE", "DT", "LB", "CB", "S")
SOURCE_POS = {lab: pos for pos, labs in {
    "QB": "QB", "RB": "RB HB TB", "FB": "FB", "WR": "WR LWR RWR SWR", "TE": "TE",
    "DE": "DE LDE RDE EDGE", "DT": "DT LDT RDT NT", "LB": "LB MLB ILB LILB RILB OLB WLB SLB",
    "CB": "CB LCB RCB NB", "S": "S SS FS"}.items() for lab in labs.split()}
ROSTER_POS = {**SOURCE_POS, "SAF": "S"}
ON_TEAM = ("ACT", "INA", "RES", "DEV", "EXE")
RESERVE = {"R01": "IR", "R04": "PUP", "R05": "NFI", "R48": "IR"}   # status_description_abbr; MFL's designation wins
MFL_INJURED = ("Out", "Doubtful", "Questionable")                  # plus anything starting 'IR'
NEW_DAYS = 28
DEPTH_COLS = ("season", "as_of", "team", "side", "position", "slot", "source_rank", "player_key", "gsis_id", "player_name",
              "position_source", "position_mfl", "injury", "last_game_snaps", "other_spots")
STATUS_COLS = ("season", "as_of", "team", "position", "player_key", "gsis_id", "player_name", "status", "detail")


def _rows(conn, sql, *p):
    return [dict(r) for r in conn.execute(sql, p)]


def _ids(conn, source):
    """source_id -> gsis_id."""
    return {r["source_id"]: r["gsis_id"] for r in _rows(conn, "SELECT source_id, gsis_id FROM player_ids WHERE source = ?", source)}


def compute(conn) -> tuple[list[dict], list[dict], dict]:
    season = conn.execute("SELECT MAX(season) FROM core_nflverse_depth_charts").fetchone()[0]
    as_of = conn.execute("SELECT MAX(dt) FROM core_nflverse_depth_charts WHERE season = ?", (season,)).fetchone()[0]
    today = date.fromisoformat(as_of[:10])
    team_of = {r["abbr"]: r["team"] for r in _rows(
        conn, "SELECT abbr, team FROM team_aliases WHERE ? BETWEEN season_from AND season_to", season)}
    people = {r["gsis_id"]: r for r in _rows(conn, "SELECT gsis_id, display_name, position, rookie_season FROM players")}

    # MFL: positions (ids below 1000 are devy placeholders and team units) and current injury designations
    mfl = _ids(conn, "mfl")
    mfl_pos = {}
    for r in _rows(conn, "SELECT id, MIN(position) position FROM core_mfl_players WHERE CAST(id AS INTEGER) >= 1000 AND season = "
                         "(SELECT MAX(season) FROM core_mfl_players WHERE season <= ?) GROUP BY id", season):
        g, pos = mfl.get(r["id"]), ROSTER_POS.get(r["position"])
        if g and pos:
            mfl_pos[g] = pos
    designation, retired = {}, set()
    for r in _rows(conn, "SELECT id, status FROM core_mfl_injuries WHERE season = ?", season):
        g, st = mfl.get(r["id"]), r["status"] or ""
        if g and (st in MFL_INJURED or st.startswith("IR")):
            designation[g] = st
        elif g and st == "RETIRED":
            retired.add(g)

    # weekly rosters: who is on a team now, how long they have been there
    rosters = _rows(conn, "SELECT season, week, team, gsis_id, status, status_description_abbr code, depth_chart_position dcp, "
                          "position, full_name, rookie_year FROM core_rosters_weekly WHERE season IN (?, ?) AND gsis_id IS NOT NULL "
                          "ORDER BY season, week", season - 1, season)
    team_weeks, members, last_row = defaultdict(set), defaultdict(set), {}
    stints = defaultdict(list)   # gsis -> teams in roster order
    for r in rosters:
        t = team_of.get(r["team"], r["team"])
        r["team"] = t
        last_row[r["gsis_id"]] = r
        stints[r["gsis_id"]].append(t)
        if r["season"] == season:
            team_weeks[t].add(r["week"])
            if r["status"] in ON_TEAM:
                members[(t, r["week"])].add(r["gsis_id"])
    now = {}   # gsis -> the roster row of his current team (that team's latest week)
    for r in rosters:
        if r["season"] == season and r["status"] in ON_TEAM and r["week"] == max(team_weeks[r["team"]]):
            now[r["gsis_id"]] = r
    week_date = {}
    for r in _rows(conn, "SELECT week, home_team, away_team, gameday FROM core_schedule WHERE season = ?", season):
        for t in (r["home_team"], r["away_team"]):
            week_date[(team_of.get(t, t), r["week"])] = date.fromisoformat(r["gameday"])

    def joined(g):
        """Game date of the first week of the current run on the team, or None if there since week 1."""
        t = now[g]["team"]
        weeks = sorted(team_weeks[t])
        start = len(weeks) - 1
        while start and g in members[(t, weeks[start - 1])]:
            start -= 1
        return week_date.get((t, weeks[start])) if start else None

    # snaps in each team's latest loaded game
    pfr = _ids(conn, "pfr")
    latest, snaps = {}, {}
    game_rows = _rows(conn, "SELECT team, week, pfr_player_id, offense_snaps, defense_snaps FROM core_snap_counts WHERE season = ?", season)
    for r in game_rows:
        t = team_of.get(r["team"], r["team"])
        latest[t] = max(latest.get(t, 0), r["week"])
    for r in game_rows:
        t = team_of.get(r["team"], r["team"])
        g = pfr.get(r["pfr_player_id"])
        if g and r["week"] == latest[t]:
            snaps[(t, "OFF", g)], snaps[(t, "DEF", g)] = r["offense_snaps"], r["defense_snaps"]

    # depth chart -> one candidate per (team, side, player)
    espn = _ids(conn, "espn")
    spots = defaultdict(list)
    unmapped, no_id = set(), []
    for r in _rows(conn, "SELECT * FROM core_nflverse_depth_charts WHERE season = ?", season):
        src = SOURCE_POS.get(r["pos_abb"])
        if not src:
            unmapped.add(r["pos_abb"])
            continue
        g = r["gsis_id"] or espn.get(r["espn_id"])
        key = g or (f"espn:{r['espn_id']}" if r["espn_id"] else None)
        name = (people.get(g) or {}).get("display_name") or r["player_name"]
        if not key or not name:
            no_id.append(f"{r['team']} {r['pos_abb']} espn={r['espn_id'] or '-'}")
            continue
        side = "OFF" if src in OFF else "DEF"
        spots[(team_of.get(r["team"], r["team"]), side, key)].append((r["pos_rank"], r["pos_slot"], r["pos_abb"], src, g, name))

    def position(g, src):
        m = mfl_pos.get(g)
        return m if src in DEF and m in DEF else src

    entries = []
    for (team, side, key), found in spots.items():
        found.sort()
        rank, _, abb, src, g, name = found[0]
        others = sorted({f[2] for f in found[1:]} - {abb})
        entries.append({"team": team, "side": side, "player_key": key, "gsis_id": g, "player_name": name, "source_rank": rank,
                        "position_source": src, "position_mfl": mfl_pos.get(g), "position": position(g, src),
                        "other_spots": ",".join(others) or None})

    # injured reserve players the chart no longer lists
    charted = {e["gsis_id"] for e in entries if e["gsis_id"]}
    for g, r in now.items():
        src = ROSTER_POS.get(r["dcp"]) or ROSTER_POS.get(r["position"]) or mfl_pos.get(g)
        if g in charted or r["code"] not in RESERVE or r["status"] != "RES" or not src:
            continue
        pos = position(g, src)
        entries.append({"team": r["team"], "side": "OFF" if pos in OFF else "DEF", "player_key": g, "gsis_id": g,
                        "player_name": (people.get(g) or {}).get("display_name") or r["full_name"], "source_rank": None,
                        "position_source": src, "position_mfl": mfl_pos.get(g), "position": pos, "other_spots": None})

    for e in entries:
        g = e["gsis_id"]
        r = now.get(g)
        reserve = RESERVE.get(r["code"]) if r and r["status"] == "RES" and r["team"] == e["team"] else None
        e.update(season=season, as_of=as_of, injury=designation.get(g) or reserve,
                 last_game_snaps=snaps.get((e["team"], e["side"], g)))
    groups = defaultdict(list)
    for e in entries:
        groups[(e["team"], e["position"])].append(e)
    for group in groups.values():
        group.sort(key=lambda e: (bool(e["injury"]), e["source_rank"] is None, e["source_rank"] or 0,
                                  -(e["last_game_snaps"] or 0), e["player_name"], e["player_key"]))
        for i, e in enumerate(group, 1):
            e["slot"] = i

    # contracts: the newest active deal per player
    otc = _ids(conn, "otc")
    active, history = {}, defaultdict(list)
    for r in _rows(conn, "SELECT otc_id, gsis_id, team, is_active, year_signed, years FROM core_nflverse_contracts"):
        if not r["year_signed"] or not r["years"]:
            continue
        history[r["otc_id"]].append(r)
        g = r["gsis_id"] or otc.get(r["otc_id"])
        if g and r["is_active"] == "TRUE" and (g not in active or r["year_signed"] > active[g]["year_signed"]):
            active[g] = r
    ufa, expired = {}, 0
    for g, c in active.items():
        end = c["year_signed"] + c["years"] - 1
        expired += end < season
        if end == season:
            over = any(p["team"] == c["team"] and p["year_signed"] < c["year_signed"] <= p["year_signed"] + p["years"] - 1
                       for p in history[c["otc_id"]])
            ufa[g] = f"signed {c['year_signed']}, {c['years']}y" + (
                "; UNRELIABLE: signed over an unexpired deal, may run later" if over else "")

    statuses = {}

    def add(team, pos, key, g, name, status, detail=None):
        statuses[(team, pos, key, status)] = dict(zip(STATUS_COLS, (season, as_of, team, pos, key, g, name, status, detail)))

    def rookie(g):
        return g and ((people.get(g) or {}).get("rookie_season") == season or (last_row.get(g) or {}).get("rookie_year") == season)

    for e in entries:
        g, who = e["gsis_id"], (e["team"], e["position"], e["player_key"], e["gsis_id"], e["player_name"])
        if rookie(g):
            add(*who, "ROOKIE")
        if e["injury"]:
            add(*who, "INJ", e["injury"])
        if g in ufa:
            add(*who, "UFA", ufa[g])
        r = now.get(g)
        if r and r["team"] == e["team"]:
            if r["status"] == "DEV":
                add(*who, "PS")
            when = joined(g)
            if when and when >= today - timedelta(days=NEW_DAYS):
                before = next((t for t in reversed(stints[g]) if t != e["team"]), None)
                add(*who, "NEW", f"first roster week {when.isoformat()}; " + (f"from {before}" if before else "no earlier team"))

    free_unplaced = 0
    for g, r in last_row.items():
        if g in now or g in charted or g in retired or r["status"] == "RET":
            continue
        p = people.get(g) or {}
        pos = mfl_pos.get(g) or ROSTER_POS.get(r["dcp"]) or ROSTER_POS.get(p.get("position"))
        if not pos:
            free_unplaced += 1   # offensive line, kickers, or a roster listing too coarse (DB, DL) with no MFL position
            continue
        who = ("FA", pos, g, g, p.get("display_name") or r["full_name"])
        add(*who, "FA", f"last {r['team']} {r['season']} week {r['week']} ({r['status']})")
        if rookie(g):
            add(*who, "ROOKIE")

    for r in _rows(conn, "SELECT image_date, position, team, gsis_id, player_name_raw, display_name, flags FROM mart_landscape_seed"):
        for flag in set((r["flags"] or "").split("|")) & {"NEED", "RISK"}:
            add(r["team"], r["position"], r["gsis_id"] or f"seed:{r['player_name_raw']}", r["gsis_id"],
                r["display_name"] or r["player_name_raw"], flag, f"image {r['image_date']}")

    notes = {"season": season, "as_of": as_of, "unmapped_labels": sorted(unmapped), "no_id": no_id,
             "active_contracts_ended_before_season": expired, "free_without_position": free_unplaced}
    return entries, list(statuses.values()), notes


def build(conn) -> dict:
    if not conn.execute("SELECT 1 FROM core_nflverse_depth_charts LIMIT 1").fetchone():
        return {"failures": [], "summary": "no depth charts loaded; nothing written"}
    entries, statuses, notes = compute(conn)
    conn.execute("BEGIN")
    try:
        for table, cols, rows in (("mart_landscape_depth", DEPTH_COLS, entries), ("mart_landscape_status", STATUS_COLS, statuses)):
            conn.execute(f"DELETE FROM {table}")
            conn.executemany(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                             [tuple(r[c] for c in cols) for r in rows])
        fails = []
        teams = conn.execute("SELECT COUNT(DISTINCT team) FROM mart_landscape_depth WHERE position = 'QB'").fetchone()[0]
        if teams != 32:
            fails.append(f"QB listed for {teams} teams, expected 32")
        both = conn.execute("""SELECT COUNT(*) FROM mart_landscape_status s JOIN mart_landscape_depth d ON d.player_key = s.player_key
                               WHERE s.status = 'FA'""").fetchone()[0]
        if both:
            fails.append(f"{both} players are both free agent and on a depth chart")
        if fails:
            conn.execute("ROLLBACK")
            return {"failures": fails, "summary": "not written: " + "; ".join(fails)}
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return {"failures": [], "summary": f"{len(entries)} depth rows, {len(statuses)} status rows as of {notes['as_of']}; "
                                       f"{len(notes['no_id'])} chart rows with no id or name"}
