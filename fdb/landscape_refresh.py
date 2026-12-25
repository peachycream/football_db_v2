"""Depth chart landscape refresh (runbook Phase 5): Phases 2-4 in order.

Dry run by default: everything runs on a throwaway copy of the database and the report goes to a temporary folder.
(Source files are still downloaded into data/raw, as every dry-run load does.) With --apply the database is backed up
first, then written, and the report goes to reports/landscape/<chart date>/. Each load and build is its own
transaction; the run stops at the first failure.

Runs all year: in the off season it follows the next league year's depth chart. Snap counts, rosters and injuries come from `fdb weekly`; this command does not fetch them.

  python -m fdb.landscape_refresh [--apply]
"""
import argparse
import sqlite3
import tempfile
from datetime import date, datetime
from pathlib import Path

from fdb import config, db, landscape_report, loader as fw
from fdb.builders import BUILDERS
from fdb.loaders import get

BUILDS = ("landscape.seed", "landscape.live", "landscape.snaps")
PREFIX = "pre_landscape_refresh_"
KEEP = 2   # this command's own backups; each is a full copy of the database


def backup(source: Path, target: Path) -> None:
    src = sqlite3.connect(f"file:{source.resolve().as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError(f"backup failed quick_check: {target}")
    finally:
        dst.close()
        src.close()


def prune(folder: Path, keep: int = KEEP) -> list[str]:
    """Delete all but the newest `keep` backups made by this command. Other files are never touched."""
    old = sorted(folder.glob(f"{PREFIX}*.db"))[:-keep]
    for p in old:
        p.unlink()
    return [p.name for p in old]


def load_depth_charts(conn, today: date | None = None) -> None:
    """The newest published depth chart season. A league year starts in March, months before its schedule is loaded, and
    its file keeps changing, so it is always refetched. Before the new file exists, last season's is used."""
    ld = get("nflverse.depth_charts")
    today = today or date.today()
    year = today.year if today.month >= 3 else today.year - 1
    for season in (year, year - 1):
        try:
            fw.fetch(conn, ld, str(season), refetch=True)
        except fw.NotPublished:
            print(f"{ld.id} {season}: not published yet")
            continue
        res = fw.load(conn, ld, fw.Scope(season), apply=True)
        if res["failures"]:
            raise RuntimeError(f"{ld.id} {season}: {res['failures']}")
        print(f"{ld.id} season={season}: {res['rows']} rows")
        return
    raise RuntimeError(f"{ld.id}: no file for {year} or {year - 1}")


def load(conn, loader_id: str) -> None:
    ld = get(loader_id)
    for part in fw.fetch_partitions(conn, ld, None):
        fw.fetch(conn, ld, part)
    for scope in fw.scopes(conn, ld, None):
        if fw.raw_for(ld, scope) is None:
            raise RuntimeError(f"{loader_id} {scope.label}: no raw file")
        res = fw.load(conn, ld, scope, apply=True)
        if res["failures"]:
            raise RuntimeError(f"{loader_id} {scope.label}: {res['failures']}")
        print(f"{loader_id} {scope.label}: {res['rows']} rows")


def steps(path: Path, out: Path | None) -> None:
    conn = db.connect(path)
    try:
        db.apply_schema(conn)
        load_depth_charts(conn)
        load(conn, "nflverse.contracts")
        for name in BUILDS:
            res = BUILDERS[name](conn)
            if res["failures"]:
                raise RuntimeError(f"{name}: {res['failures']}")
            print(f"{name}: {res['summary']}")
    finally:
        conn.close()
    if landscape_report.main(["--db", str(path)] + (["--out", str(out)] if out else [])):
        raise RuntimeError("report not written")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="back up, then write the database and the report")
    a = ap.parse_args(argv)
    live = config.DB_PATH
    if not live.exists():
        print(f"no database at {live}")
        return 1
    try:
        if a.apply:
            target = live.parent / f"{PREFIX}{datetime.now():%Y%m%d_%H%M%S}.db"
            backup(live, target)
            print(f"backup {target}")
            steps(live, None)
            for name in prune(live.parent):
                print(f"removed old backup {name}")
        else:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                copy = Path(tmp) / "fdb.db"
                backup(live, copy)
                steps(copy, Path(tmp) / "report")
            print("(dry run: database and reports folder unchanged; pass --apply)")
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
