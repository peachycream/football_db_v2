"""Week-over-week snapshots: what every app's mart looked like at each weekly run.

The marts are rebuilt in place (and sources revise past weeks), so without this an earlier week's view is gone.
One folder per completed week, data/snapshots/<season>/<REG|...><week>/, one gzipped CSV per mart plus
manifest.json. A re-run in the same week replaces that folder; earlier weeks are never touched.
Reads the database only. These files are NOT rebuildable from data/raw: keep them.

By hand: python -m fdb.snapshot
"""
import csv
import gzip
import json
import shutil
import sqlite3

from . import config, schedule
from .timeutil import utcnow

SNAPSHOT_DIR = config.ROOT / "data" / "snapshots"
# Views that hold every retained roster snapshot: keep only the newest one per league.
LATEST_ONLY = {"mart_roster_ownership": "league_id"}


def _query(conn, name: str, season: int):
    cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{name}")')]
    where, args = [], []
    if "season" in cols:
        where.append("season = ?")
        args.append(season)
    key = LATEST_ONLY.get(name)
    if key:
        where.append(f'({key}, snapshot_at) IN (SELECT {key}, MAX(snapshot_at) FROM "{name}" WHERE season = ? GROUP BY {key})')
        args.append(season)
    sql = f'SELECT * FROM "{name}"' + (f" WHERE {' AND '.join(where)}" if where else "")
    return conn.execute(sql, args)


def write(conn: sqlite3.Connection, root=None):
    """(folder, {mart: rows}, [failures]), or None when no week of the current season is complete."""
    season = schedule.current_season(conn)
    done = schedule.completed_weeks(conn, season) if season else []
    if not done:
        return None
    season_type, week = done[-1]
    out = (root or SNAPSHOT_DIR) / str(season) / f"{season_type}{week:02d}"
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)

    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') "
        "AND (name LIKE 'mart!_%' ESCAPE '!' OR name = 'my_franchises') ORDER BY name")]
    rows, failures = {}, []
    for name in names:
        try:
            cur = _query(conn, name, season)
            n = 0
            with gzip.open(tmp / f"{name}.csv.gz", "wt", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow([d[0] for d in cur.description])
                for row in cur:
                    w.writerow(tuple(row))
                    n += 1
            rows[name] = n
        except Exception as e:      # one broken view must not cost the other snapshots
            (tmp / f"{name}.csv.gz").unlink(missing_ok=True)
            failures.append(f"{name}: {type(e).__name__}: {e}")

    (tmp / "manifest.json").write_text(json.dumps(
        {"taken_at": utcnow().isoformat(), "season": season, "season_type": season_type, "week": week,
         "rows": rows, "failures": failures}, indent=2))
    shutil.rmtree(out, ignore_errors=True)
    tmp.replace(out)
    return out, rows, failures


if __name__ == "__main__":
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row      # schedule.completed_weeks reads columns by name
    made = write(conn)
    conn.close()
    if not made:
        print("no completed week to snapshot")
    else:
        print(f"{made[0]}: {len(made[1])} marts, {sum(made[1].values())} rows")
        for f in made[2]:
            print("FAILED", f)
    raise SystemExit(1 if made and made[2] else 0)
