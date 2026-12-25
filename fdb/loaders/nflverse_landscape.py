"""nflverse depth charts and OverTheCap contracts (depth chart landscape, Phase 2).

Depth charts (2025+ format): every snapshot of the season in one file, timestamped `dt`, no week column. Only each
team's LATEST snapshot is stored: this is current state, not a weekly fact. Ids are the source's own (gsis_id, espn_id);
nothing is matched here.
Contracts: the whole history, one row per contract with no key in the source, so `src_row` (position in the file) keys it.
History is kept because an extension is only visible against the deal it was signed over."""
import csv
import gzip
import io

from .csvbase import CsvLoader, SnapshotCsvLoader
from .. import schedule

NV = "https://github.com/nflverse/nflverse-data/releases/download"


class DepthChartsLoader(CsvLoader):
    id = "nflverse.depth_charts"
    source, endpoint, table = "nflverse", "depth_charts", "core_nflverse_depth_charts"
    grain = "season"
    season_range = (2026, 9999)   # 2025 and earlier: not in scope (and pre-2025 files are another format)
    ext = "csv.gz"
    url_template = NV + "/depth_charts/depth_charts_{season}.csv.gz"

    def parse(self, payload: bytes):
        """Latest snapshot per team only, picked while streaming (the season file is ~950k rows)."""
        if payload[:2] == b"\x1f\x8b":
            payload = gzip.decompress(payload)
        reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig")))
        latest = {}
        for r in reader:
            have = latest.get(r.get("team"))
            if have is None or r.get("dt", "") > have[0]:
                latest[r.get("team")] = (r.get("dt", ""), [r])
            elif r.get("dt", "") == have[0]:
                have[1].append(r)
        return list(reader.fieldnames or []), [r for _, rows in latest.values() for r in rows]

    def partition(self, scope):
        return str(scope.season)

    def scope_rows(self, rows, scope):
        return rows

    def derive(self, row):
        return {"season": self.scope.season}

    def scope_where(self, scope):
        return "season = ?", (scope.season,)

    def raw_is_final(self, conn, partition):
        return schedule.season_is_closed(conn, int(partition))

    def checks(self, conn, scope):
        s, fails = scope.season, []
        rows = conn.execute("""SELECT d.team, a.team franchise, COUNT(*) n, SUM(d.pos_abb = 'QB') qbs FROM core_nflverse_depth_charts d
                               LEFT JOIN team_aliases a ON a.abbr = d.team AND d.season BETWEEN a.season_from AND a.season_to
                               WHERE d.season = ? GROUP BY d.team""", (s,)).fetchall()
        if len({r["franchise"] for r in rows if r["franchise"]}) != 32 or len(rows) != 32:
            fails.append(f"{s}: expected 32 mapped teams, got {sorted(str(r['team']) for r in rows)}")
        odd = [(r["team"], r["n"]) for r in rows if not 40 <= r["n"] <= 200]   # off-season rosters run to 90 men
        if odd:
            fails.append(f"{s}: implausible rows per team (40-200): {odd}")
        noqb = [r["team"] for r in rows if not r["qbs"]]
        if noqb:
            fails.append(f"{s}: teams with no QB listed: {noqb}")
        return fails


class ContractsLoader(SnapshotCsvLoader):
    id = "nflverse.contracts"
    source, endpoint, table = "nflverse", "contracts", "core_nflverse_contracts"
    ext = "csv.gz"
    url_template = NV + "/contracts/historical_contracts.csv.gz"

    def parse(self, payload: bytes):
        fields, rows = super().parse(payload)
        for i, r in enumerate(rows):
            r["src_row"] = i
        return fields, rows

    def checks(self, conn, scope):
        n, active, no_otc = conn.execute("""SELECT COUNT(*), SUM(is_active = 'TRUE'), SUM(is_active = 'TRUE' AND otc_id IS NULL)
                                            FROM core_nflverse_contracts""").fetchone()
        fails = []
        if n < 45000 or not 1500 <= (active or 0) <= 5000:   # 54,325 rows / 2,582 active at first load
            fails.append(f"{n} contracts, {active} active: truncated download or changed is_active values")
        if no_otc:
            fails.append(f"{no_otc} active contracts without otc_id")
        return fails


LOADERS = (DepthChartsLoader, ContractsLoader)
