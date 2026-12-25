"""Builder `landscape.seed`: config/landscape_seed.csv -> core_landscape_image_seed.

The file is the approval: ids are copied, never looked up. A printed name may only REJECT an id (rule 1). With no file,
nothing is written (config/landscape_seed.proposed.csv is a proposal and is never read here)."""
import csv

from . import config
from .names import name_disagrees

SEED_PATH = config.ROOT / "config" / "landscape_seed.csv"
TABLE = "core_landscape_image_seed"
COLS = ("image_date", "position", "team", "slot", "slot_order", "player_name_raw", "flags", "gsis_id")
FLAGS = {"NEW", "ROOKIE", "UFA", "INJ", "NEED", "RISK"}


def read(path) -> list[tuple]:
    with open(path, newline="", encoding="utf-8") as f:
        return [(r["image_date"], r["position"], r["team"], int(r["slot"]), int(r["slot_order"]), r["player_name_raw"],
                 r["flags"] or None, r["gsis_id"] or None) for r in csv.DictReader(f)]


def validate(conn, rows) -> list[str]:
    teams = {r[0] for r in conn.execute("SELECT abbr FROM team_aliases")} | {r[0] for r in conn.execute("SELECT team FROM teams")}
    people = {r["gsis_id"]: dict(r) for r in conn.execute(
        "SELECT p.gsis_id, p.display_name, p.first_name, p.last_name, n.common_first_name, n.football_name "
        "FROM players p LEFT JOIN core_nflverse_players n ON n.gsis_id = p.gsis_id")}
    fails, seen = [], set()
    for image_date, position, team, slot, order, name, flags, gsis in rows:
        at = f"{position} {team} {slot}.{order} {name}"
        if team != "FA" and team not in teams:
            fails.append(f"{at}: unknown team")
        if flags and set(flags.split("|")) - FLAGS:
            fails.append(f"{at}: unknown flag in {flags}")
        if not gsis:
            continue
        if (position, gsis) in seen:
            fails.append(f"{at}: {gsis} appears twice")
        seen.add((position, gsis))
        if gsis not in people:
            fails.append(f"{at}: {gsis} is not in players")
        elif name_disagrees(name, people[gsis]):
            fails.append(f"{at}: name disagrees with {gsis} {people[gsis]['display_name']}")
    return fails


def build(conn, path=None) -> dict:
    path = path or SEED_PATH
    if not path.exists():
        return {"failures": [], "summary": "no approved seed file; nothing written"}
    rows = read(path)
    fails = validate(conn, rows) if rows else ["seed file is empty"]
    if fails:
        return {"failures": fails, "summary": "not written: " + "; ".join(fails)[:300]}
    conn.execute("BEGIN")
    try:
        conn.execute(f"DELETE FROM {TABLE}")
        conn.executemany(f"INSERT INTO {TABLE} ({', '.join(COLS)}) VALUES ({', '.join('?' * len(COLS))})", rows)
        n = conn.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
        if n != len(rows):
            raise RuntimeError(f"wrote {n} rows for {len(rows)}")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    unresolved = [f"{r[1]} {r[2]} {r[5]}" for r in rows if not r[7]]
    return {"failures": [], "summary": f"{len(rows)} seed rows, {len(unresolved)} without an id"
            + (f": {', '.join(unresolved)}" if unresolved else "")}
