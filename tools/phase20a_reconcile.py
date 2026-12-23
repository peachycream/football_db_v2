"""Phase 20a read-only report on core_mfl_draft_results (PHASE20A_WINDOWS.md).

Opens the database with ?mode=ro and the raw store read-only; writes nothing, no network.
Usage:  python tools\\phase20a_reconcile.py [--league 30590] [--season 2026] [--round 1]
Names come from core_mfl_franchises (franchise) only for a human to read; nothing is matched by name.
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fdb import config  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--league", default="30590")
    ap.add_argument("--season", type=int, default=2026)
    ap.add_argument("--round", type=int, default=1)
    a = ap.parse_args(argv)
    conn = sqlite3.connect(f"file:{Path(config.DB_PATH).as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    q = (a.season, a.league)

    print(f"== raw files (mfl/draftResults/{a.season}/{a.league}) ==")
    d = Path(config.RAW_DIR) / "mfl" / "draftResults" / str(a.season) / a.league
    files = sorted(f for f in d.glob("*.json") if not f.name.endswith(".meta.json")) if d.is_dir() else []
    if not files:
        print("  none: run  fdb update mfl.draft_results --apply  first")
    else:
        newest = files[-1]
        data = json.loads(newest.read_bytes())
        units = (data.get("draftResults") or {}).get("draftUnit") or []
        units = units if isinstance(units, list) else [units]
        picks = [p for u in units for p in (u.get("draftPick") if isinstance(u.get("draftPick"), list) else [u.get("draftPick")] if u.get("draftPick") else [])]
        print(f"  {len(files)} file(s); newest {newest.name}; units {len(units)}; slots {len(picks)}")
        print("  unit attribute names:", sorted({k for u in units for k, v in u.items() if not isinstance(v, (dict, list))}))
        print("  pick field names:    ", sorted({k for p in picks for k in p}))

    print("\n== table ==")
    n = conn.execute("SELECT COUNT(*) FROM core_mfl_draft_results WHERE season=? AND league_id=?", q).fetchone()[0]
    print(f"  rows: {n}")
    if not n:
        return 1
    print("  slots per round / made per round:")
    for r in conn.execute("""SELECT round, COUNT(*) AS slots, SUM(player IS NOT NULL) AS made FROM core_mfl_draft_results
                             WHERE season=? AND league_id=? GROUP BY round ORDER BY round""", q):
        print(f"    round {r['round']}: {r['slots']} slots, {r['made']} made")
    print("  distinct draftUnit values:", [r[0] for r in conn.execute(
        "SELECT DISTINCT draftUnit FROM core_mfl_draft_results WHERE season=? AND league_id=?", q)])
    print("  franchises in the league:", conn.execute(
        "SELECT COUNT(*) FROM core_mfl_franchises WHERE season=? AND league_id=?", q).fetchone()[0])

    print(f"\n== round {a.round}, compare each line with MFL's draft page ==")
    print("  pick  franchise  team name                 MFL player id   made at (UTC)")
    for r in conn.execute("""SELECT d.pick, d.franchise, f.name, d.player, d.timestamp,
                                    datetime(d.timestamp, 'unixepoch') AS at
                             FROM core_mfl_draft_results d
                             LEFT JOIN core_mfl_franchises f ON f.season=d.season AND f.league_id=d.league_id AND f.id=d.franchise
                             WHERE d.season=? AND d.league_id=? AND d.round=? ORDER BY d.pick""", (*q, a.round)):
        print(f"  {r['pick']:>4}  {r['franchise']:<9}  {(r['name'] or '')[:24]:<24}  {r['player'] or '(open)':<14}  {r['at'] or ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
