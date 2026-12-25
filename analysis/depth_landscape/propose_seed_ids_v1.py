"""One-off: transcribe the runbook's image seed and PROPOSE a gsis_id per row for Turon to approve.

Writes config/landscape_seed.proposed.csv only; the DB is opened read-only. Candidates are 2025-2026 roster players at
the image's position whose name does not disagree. Nothing here is a mapping until Turon renames the file to
config/landscape_seed.csv (the builder reads only that name).

Run from the repo root:
  "C:\\Users\\k-ble\\AppData\\Local\\Programs\\Python\\Python313\\python.exe" -m analysis.depth_landscape.propose_seed_ids_v1 <runbook.md>
"""
import csv
import io
import re
import sqlite3
import sys

from fdb.names import name_disagrees, tokens

IMAGE_DATE = {"RB": "2026-12-09", "QB": "2026-12-02"}
POSITIONS = {"RB": ("RB", "FB", "HB"), "QB": ("QB",)}
FREE_AGENTS = {"RB": ["Trey Benson", "Jaydon Blue", "Phil Mafah", "Jaleel McLaughlin"],
               "QB": ["Tua Tagovailoa", "Teddy Bridgewater", "Desmond Ridder"]}
OUT = "config/landscape_seed.proposed.csv"
COLS = ["image_date", "position", "team", "slot", "slot_order", "player_name_raw", "flags", "gsis_id",
        "proposed_name", "proposed_team", "jersey", "roster_status", "evidence"]


def seed_rows(md: str):
    blocks = re.findall(r"```csv\n(.*?)```", md, re.S)
    if len(blocks) != 2:
        sys.exit(f"expected 2 csv blocks, found {len(blocks)}")
    for pos, block in zip(("RB", "QB"), blocks):
        for r in csv.DictReader(io.StringIO(block)):
            yield {"image_date": IMAGE_DATE[pos], "position": pos, "team": r["team"], "slot": r["slot"],
                   "slot_order": r["slot_order"], "player_name_raw": r["player"], "flags": r["flags"] or ""}
        for i, name in enumerate(FREE_AGENTS[pos], 1):
            yield {"image_date": IMAGE_DATE[pos], "position": pos, "team": "FA", "slot": i, "slot_order": 1,
                   "player_name_raw": name, "flags": ""}


def main(path):
    db = sqlite3.connect("file:database/fdb.db?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    alias = {r["abbr"]: r["team"] for r in db.execute("select abbr, team from team_aliases where season_to >= 2026")}
    latest = {}  # gsis_id -> most recent roster row, 2025-2026
    for r in db.execute("select gsis_id, season, week, team, position, jersey_number, status, full_name, football_name "
                        "from core_rosters_weekly where season >= 2025 and gsis_id <> '' order by season, week"):
        latest[r["gsis_id"]] = dict(r)
    people = {r["gsis_id"]: dict(r) for r in db.execute(
        "select gsis_id, display_name, first_name, last_name, common_first_name, football_name from core_nflverse_players")}

    out = []
    for row in seed_rows(open(path, encoding="utf-8").read()):
        name, pos = row["player_name_raw"], row["position"]
        team = alias.get(row["team"], row["team"])
        cands = []
        for g, ro in latest.items():
            p = people.get(g)
            if ro["position"] not in POSITIONS[pos] or not p or len(tokens(name)) < 2:
                continue
            forms = {**p, "football_name": p["football_name"] or ro["football_name"]}
            if not name_disagrees(name, forms):
                cands.append(g)
        here = [g for g in cands if alias.get(latest[g]["team"], latest[g]["team"]) == team]
        same_first = [g for g in (here or cands) if tokens(name)[0] in
                      {t for n in (latest[g]["full_name"], latest[g]["football_name"], people[g]["display_name"]) for t in tokens(n)[:1]}]
        pool = same_first or here or cands
        out.append(row | {k: "" for k in COLS if k not in row})
        if len(pool) != 1:
            out[-1]["evidence"] = f"UNRESOLVED: {len(pool)} candidates {','.join(pool[:5])}"
            continue
        g = pool[0]
        ro = latest[g]
        notes = ["team matches" if here else "free agent list" if team == "FA" else "TEAM DIFFERS",
                 "first name matches" if same_first else "FIRST NAME DIFFERS (initial only)"]
        out[-1].update(gsis_id=g, proposed_name=ro["full_name"], proposed_team=ro["team"],
                       jersey=ro["jersey_number"], roster_status=ro["status"], evidence="; ".join(notes))

    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, COLS)
        w.writeheader()
        w.writerows(out)
    print(f"{OUT}: {len(out)} rows, {sum(bool(r['gsis_id']) for r in out)} with a proposed id")
    for r in out:
        if not r["gsis_id"] or "DIFFERS" in r["evidence"]:
            print(f"  {r['position']} {r['team']} {r['player_name_raw']} -> {r['proposed_name']} {r['proposed_team']} | {r['evidence']}")


if __name__ == "__main__":
    main(sys.argv[1])
