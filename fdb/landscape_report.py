"""Depth chart landscape report (runbook Phase 4): one self-contained HTML page and four CSVs.

"Changes since last update" compares with the previous dated folder under reports/landscape/.

Reads the mart_landscape_* tables, the `teams` dimension and load dates; writes nothing to the database. Percentages
come from the view mart_landscape_snaps.

  python -m fdb.landscape_report [--positions QB,RB] [--db PATH] [--out DIR]
"""
import argparse
import csv
import json
import sqlite3
from collections import defaultdict
from pathlib import Path

from fdb import config, landscape_live

ORDER = ("QB", "RB", "FB", "WR", "TE", "DE", "DT", "LB", "CB", "S")
MOVER_GROUPS = (("QB", ("QB",)), ("RB", ("RB", "FB")), ("WR", ("WR",)), ("TE", ("TE",)), ("DL", ("DE", "DT")),
                ("LB", ("LB",)), ("DB", ("CB", "S")))
TEMPLATE = Path(__file__).with_name("landscape_report.html")


def _rows(conn, sql, *p):
    return [dict(r) for r in conn.execute(sql, p)]


def _pct(v):
    return None if v is None else round(v, 1)


def _game(s, i):
    if s is None or s["no_pfr"]:
        return "?"
    if s[f"g{i}_snaps"] is None:
        return "DNP"
    return "ST only" if s[f"g{i}_st_only"] else _pct(s[f"snap_pct_g{i}"])


def read_previous(folder: Path, as_of: str) -> dict | None:
    """The newest earlier update under `folder` (one sub-folder per chart date), from its CSVs."""
    old = sorted(p for p in folder.glob("????-??-??") if p.name < as_of[:10]
                 and (p / "depth_chart.csv").exists() and (p / "statuses.csv").exists())
    if not old:
        return None

    def read(name):
        with open(old[-1] / name, newline="", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    return {"date": old[-1].name, "depth": read("depth_chart.csv"), "statuses": read("statuses.csv")}


def compare(previous, players, statuses, positions) -> list[tuple]:
    """(team, position, None, cells) for every player whose team, slot or status changed. Keyed by player and side."""
    now = {(p["key"], p["side"]): p for p in players}
    then = {(r["key"], r["side"]): r for r in previous["depth"] if r["pos"] in positions}
    free_now = {s["player_key"] for s in statuses if s["status"] == "FA"}
    free_then = {r["player_key"] for r in previous["statuses"] if r["status"] == "FA"}
    out = []

    def add(team, pos, name, what):
        out.append((team, pos, None, [team, name, pos, what]))

    for k, p in now.items():
        o = then.get(k)
        if o is None:
            add(p["team"], p["pos"], p["name"], "signed (was a free agent)" if k[0] in free_then else "added to the depth chart")
            continue
        bits = []
        if p["team"] != o["team"]:
            bits.append(f"moved from {o['team']} to {p['team']}")
        elif p["pos"] != o["pos"] or str(p["slot"]) != str(o["slot"]):
            bits.append(f"{o['pos']}{o['slot']} to {p['pos']}{p['slot']}")
        tags, before = set(p["tags"]), set(filter(None, (o["tags"] or "").split("|")))
        bits += [f"+{t}" for t in sorted(tags - before)] + [f"-{t}" for t in sorted(before - tags)]
        if bits:
            add(p["team"], p["pos"], p["name"], ", ".join(bits))
    for k, o in then.items():
        if k not in now:
            add(o["team"], o["pos"], o["name"], "now a free agent" if k[0] in free_now else "off the depth chart")
    return sorted(out, key=lambda c: (ORDER.index(c[1]), c[0], c[3][1]))


def collect(conn, positions=ORDER, history: Path | None = None) -> dict:
    depth = [r for r in _rows(conn, "SELECT * FROM mart_landscape_depth") if r["position"] in positions]
    statuses = [r for r in _rows(conn, "SELECT * FROM mart_landscape_status") if r["position"] in positions]
    snaps = {}
    for s in _rows(conn, "SELECT * FROM mart_landscape_snaps"):
        s["no_pfr"] = "no_pfr_id" in (s["flags"] or "")
        snaps[(s["team"], s["side"], s["player_key"])] = s
    conf = {r["team"]: r["conference"] for r in _rows(conn, "SELECT team, conference FROM teams")}
    depth.sort(key=lambda d: (d["team"], ORDER.index(d["position"]), d["slot"]))
    tags = defaultdict(set)
    for s in statuses:
        tags[(s["team"], s["position"], s["player_key"])].add(s["status"])

    players = []
    for d in depth:
        s = snaps.get((d["team"], d["side"], d["player_key"]))
        players.append({
            "team": d["team"], "conf": conf.get(d["team"]), "side": d["side"], "pos": d["position"], "slot": d["slot"],
            "key": d["player_key"], "name": d["player_name"], "injury": d["injury"], "source_rank": d["source_rank"],
            "tags": sorted(tags[(d["team"], d["position"], d["player_key"])]),
            "weeks": [s and s[f"g{i}_week"] for i in (1, 2, 3)], "g": [_game(s, i) for i in (1, 2, 3)],
            "l3": _pct(s and s["snap_pct_l3"]), "season": _pct(s and s["snap_pct_season"]),
            "season_all": _pct(s and s["snap_pct_season_all"]), "trend": _pct(s and s["trend_l3"]),
            "label": s["trend_label"] if s else "N/A", "flags": (s or {}).get("flags")})

    where = {(p["team"], p["pos"], p["key"]): p for p in players}
    group = defaultdict(list)
    for p in players:
        group[(p["team"], p["pos"])].append(p)

    def table(ident, title, cols, rows, note=None):
        return {"id": ident, "title": title, "cols": cols, "rows": rows, "note": note}

    def row(team, pos, status, cells):
        side = "OFF" if pos in landscape_live.OFF else "DEF"
        return {"team": team, "pos": pos, "side": side, "status": status, "cells": cells}

    by = defaultdict(list)
    for s in sorted(statuses, key=lambda s: (ORDER.index(s["position"]), s["team"], s["player_name"])):
        by[s["status"]].append(s)

    def next_healthy(s):
        me = where.get((s["team"], s["position"], s["player_key"]))
        after = [p for p in group[(s["team"], s["position"])] if not p["injury"] and p is not me]
        return after[0]["name"] if after else "none listed"

    new = []
    for s in by["NEW"]:
        when, _, before = (s["detail"] or "").partition("; ")
        new.append(row(s["team"], s["position"], "NEW", [s["team"], s["player_name"], when.replace("first roster week ", ""),
                                                        before.replace("from ", "") or "?"]))
    top_two = [row(t, pos, "UFA", [t, f"{g[0]['name']} and {g[1]['name']}"]) for (t, pos), g in
               sorted(group.items(), key=lambda kv: (ORDER.index(kv[0][1]), kv[0][0]))
               if len(g) > 1 and all("UFA" in p["tags"] for p in g[:2])]

    movers = []
    for name, members in MOVER_GROUPS:
        pool = []
        for p in players:
            s = snaps.get((p["team"], p["side"], p["key"]))
            if p["pos"] in members and p["trend"] is not None and max(s["g1_snaps"] or 0, s["g3_snaps"] or 0) >= 10:
                pool.append(p)
        for way, sign in (("Up", 1), ("Down", -1)):
            best = sorted((p for p in pool if sign * p["trend"] > 0), key=lambda p: (-sign * p["trend"], p["name"]))[:10]
            for p in best:
                r = row(p["team"], p["pos"], None, [p["team"], p["name"], p["g"][0], p["g"][2], p["trend"]])
                r["group"] = f"{name} {way.lower()}"
                movers.append(r)

    as_of = depth[0]["as_of"] if depth else None
    previous = read_previous(history, as_of) if history and as_of else None
    images = sorted({f"{r['position']} {r['image_date']}" for r in _rows(conn, "SELECT position, image_date FROM mart_landscape_seed")})
    changes = [row(*c) for c in compare(previous, players, statuses, positions)] if previous else []
    compared = (f"Compared with the update of {previous['date']}." if previous
                else "No earlier update to compare with; the next refresh will.")

    def stamp(table_name):
        return conn.execute(f"SELECT MAX(loaded_at) FROM load_log WHERE load_id IN (SELECT load_id FROM {table_name})").fetchone()[0]

    live = landscape_live.compute(conn)[2]
    weeks = max((s["g3_week"] or 0 for s in snaps.values()), default=None)
    fresh = [("Depth chart", f"chart dated {as_of}; loaded {stamp('core_nflverse_depth_charts')}"),
             ("Snap counts", f"through week {weeks}; loaded {stamp('core_snap_counts')}"),
             ("Weekly rosters", f"loaded {stamp('core_rosters_weekly')}"),
             ("Injuries (MFL)", f"loaded {stamp('core_mfl_injuries')}"),
             ("Contracts", f"loaded {stamp('core_nflverse_contracts')}"),
             ("Images (needs and at-risk marks only)", ", ".join(images) or "none")]
    unmatched = [{"team": p["team"], "position": p["pos"], "player_name": p["name"], "player_key": p["key"],
                  "problem": "no gsis_id" if p["key"].startswith("espn:") else "no PFR id, so no snap numbers"}
                 for p in players if p["key"].startswith("espn:") or "no_pfr_id" in (p["flags"] or "")]
    unmatched += [{"team": x.split()[0], "position": x.split()[1], "player_name": "", "player_key": x.split()[2],
                   "problem": "chart row with no id or name; dropped"} for x in live["no_id"]]
    notes = [row("", "", None, [k, v]) for k, v in fresh]
    notes += [row(u["team"], u["position"], None, [f"{u['team']} {u['position']} {u['player_name'] or u['player_key']}",
                                                   u["problem"]]) for u in unmatched]
    notes += [row("", "", None, [k, str(v)]) for k, v in (
        ("Chart labels with no position", ", ".join(live["unmapped_labels"]) or "none"),
        ("Free players with no usable position (not listed)", live["free_without_position"]),
        ("Active contracts that ended before this season (no status)", live["active_contracts_ended_before_season"]))]

    def simple(status, cells):
        return [row(s["team"], s["position"], status, cells(s)) for s in by[status]]

    sections = [
        table("fa", "Free agents", ["Player", "Last seen"], simple("FA", lambda s: [s["player_name"], s["detail"]])),
        table("inj", "Injured", ["Team", "Player", "Designation", "Next healthy"],
              simple("INJ", lambda s: [s["team"], s["player_name"], s["detail"], next_healthy(s)])),
        table("rookie", "Rookies", ["Team", "Player"], simple("ROOKIE", lambda s: [s["team"], s["player_name"]])),
        table("new", "New additions", ["Team", "Player", "First game week", "Previous team"], new),
        table("ufa", "Upcoming free agents", ["Team", "Player", "Contract"],
              simple("UFA", lambda s: [s["team"], s["player_name"], s["detail"]])),
        table("ufa2", "Top two both upcoming free agents", ["Team", "Players"], top_two),
        table("need", "Areas of need and at risk (from the images)", ["Team", "Player", "Mark", "Image"],
              [row(s["team"], s["position"], st, [s["team"], s["player_name"], st, s["detail"].replace("image ", "")])
               for st in ("NEED", "RISK") for s in by[st]]),
        table("movers", "Snap movers (last 3 games)", ["Team", "Player", "Oldest %", "Latest %", "Change"], movers,
              "Top 10 each way; at least 10 snaps in the oldest or latest game."),
        table("changes", "Changes since last update", ["Team", "Player", "Pos", "Change"], changes, compared),
        table("notes", "Data notes", ["Item", "Detail"], notes)]
    return {"as_of": as_of, "order": [p for p in ORDER if p in positions], "players": players, "sections": sections,
            "statuses": statuses, "snaps": [s for s in snaps.values() if s["position"] in positions], "unmatched": unmatched}


def _csv(path, rows, cols=None):
    cols = cols or (list(rows[0]) if rows else [])
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def write(data, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    page = {k: data[k] for k in ("as_of", "order", "players", "sections")}
    blob = json.dumps(page, ensure_ascii=False).replace("<", "\\u003c")
    (out / "landscape.html").write_text(TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", blob), encoding="utf-8")
    depth = [{**p, "tags": "|".join(p["tags"])} for p in data["players"]]
    _csv(out / "depth_chart.csv", depth, ["team", "side", "pos", "slot", "name", "key", "source_rank", "injury", "tags"])
    _csv(out / "statuses.csv", data["statuses"])
    _csv(out / "snap_trends.csv", [{k: v for k, v in s.items() if k != "no_pfr"} for s in data["snaps"]])
    _csv(out / "unmatched.csv", data["unmatched"], ["team", "position", "player_name", "player_key", "problem"])
    return {"depth_chart.csv": len(depth), "statuses.csv": len(data["statuses"]), "snap_trends.csv": len(data["snaps"]),
            "unmatched.csv": len(data["unmatched"])}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--positions", default=",".join(ORDER))
    ap.add_argument("--db", default=str(config.ROOT / "database" / "fdb.db"))
    ap.add_argument("--out", help="default reports/landscape/<chart date>")
    a = ap.parse_args(argv)
    positions = tuple(x.strip().upper() for x in a.positions.split(",") if x.strip())
    if not positions or set(positions) - set(ORDER):
        ap.error(f"positions must be from {','.join(ORDER)}")
    conn = sqlite3.connect(f"file:{Path(a.db).resolve().as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    data = collect(conn, positions, config.ROOT / "reports" / "landscape")
    conn.close()
    if not data["players"]:
        print("no depth rows; nothing written")
        return 1
    out = Path(a.out) if a.out else config.ROOT / "reports" / "landscape" / data["as_of"][:10]
    counts = write(data, out)
    print(f"wrote {out / 'landscape.html'}")
    for k, v in counts.items():
        print(f"  {k}: {v} rows")
    print(f"  teams with players: {len({p['team'] for p in data['players']})}")
    for s in data["sections"]:
        print(f"  {s['title']}: {len(s['rows'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
