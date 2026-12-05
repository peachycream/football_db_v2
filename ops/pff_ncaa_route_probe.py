"""Probe: which PFF facets answer league=ncaa, and which carry route data. READ-ONLY: no DB, no data/raw.

Usage (cmd.exe, production Python):
    "C:\\Users\\k-ble\\AppData\\Local\\Programs\\Python\\Python313\\python.exe" ops\\pff_ncaa_route_probe.py [season] [out_dir]

Needs PFF_API_KEY (env or .env). Costs len(CANDIDATES) PFF reads (about 12 of the 100/min), one whole-season call each;
the same throttle as fdb/pff.py applies. Responses are saved verbatim to out_dir (default: the system temp dir) so the
result can be re-read without spending more reads; nothing under data/ or database/ is touched.

Per candidate it prints: HTTP status, top-level keys, every list key with its row count and column names, any
`restricted_columns` (the API withholds entitlement-limited columns silently; fdb/pff.get raises on them, this reports
them), the error code/message, and the columns that look route-related. Candidate names after the first two are GUESSES;
a 404/400 for one means "no such facet", not an outage. The last candidate is deliberately invalid: the error text of an
unknown facet may list the valid ones.
Interpretation: a facet is a route-TYPE source only if it returns rows with a route-type column (go, slant, corner, ...)
per player, not just `routes`/`slot_*`/`wide_*`, which `receiving/summary` already gives (schema/042).
"""
import json
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fdb import config, http, pff  # noqa: E402

SEASON = int(sys.argv[1]) if len(sys.argv) > 1 else 2025
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(tempfile.gettempdir()) / "pff_ncaa_route_probe"
SCHEMA = Path(__file__).resolve().parent.parent / "schema" / "042_core_pff_ncaa.sql"

CANDIDATES = [
    "receiving/summary",        # baseline: known to answer ncaa; diff its columns against schema/042
    "receiving/coverage",       # NFL facet; nests several row lists (defenders / receivers / ...)
    "receiving/route",          # guesses from here
    "receiving/routes",
    "receiving/route_type",
    "receiving/route_summary",
    "receiving/scheme",
    "receiving/depth",
    "receiving/alignment",
    "offense/route",
    "offense/receiving",
    "receiving/not_a_real_facet",   # deliberately invalid: does the error name the valid facets?
]
ROUTEISH = re.compile(r"route|slot|wide|inline|depth|scheme|man_|zone|coverage|screen|slant|post|corner|go_|out_|curl|flat|hitch|wheel|cross|angle|seam|drag|dig|comeback|release|separation", re.I)


def known_receiving_columns() -> set[str]:
    m = re.search(r"CREATE TABLE core_pff_ncaa_receiving_season \((.*?)\n\);", SCHEMA.read_text(encoding="utf-8"), re.S)
    return {ln.split()[0] for ln in m.group(1).splitlines() if ln.strip() and not ln.strip().startswith(("UNIQUE", "--"))} if m else set()


def fetch(facet: str):
    q = urllib.parse.urlencode({"league": "ncaa", "season": SEASON})
    url = f"{pff.API}/v1/facet/{facet}?{q}"
    headers = {"Authorization": f"Bearer {pff._key()}", "Accept": "application/json"}
    for attempt in range(4):
        pff._throttle()
        try:
            _, hdrs, body = http.request(url, headers=headers, timeout=120)
            status = 200
        except urllib.error.HTTPError as e:
            status, hdrs, body = e.code, dict(e.headers), e.read()
            if status in (429, 502, 503, 504) and attempt < 3:
                wait = float(hdrs.get("Retry-After") or 20 * (attempt + 1))
                print(f"  [HTTP {status}; retrying in {wait:.0f}s]")
                time.sleep(wait)
                continue
        rem, reset = hdrs.get("x-ratelimit-remaining"), hdrs.get("x-ratelimit-reset")
        pff._state["remaining"] = int(rem) if rem is not None else None
        pff._state["reset"] = float(reset) if reset is not None else None
        return status, body
    return 0, b""


def columns(rows: list) -> list[str]:
    return sorted({k for r in rows if isinstance(r, dict) for k in r})


def describe(facet: str, status: int, body: bytes, known: set[str]):
    safe = facet.replace("/", "__")
    (OUT / f"{safe}.json").write_bytes(body)
    print(f"\n=== {facet}  ->  HTTP {status}, {len(body):,} bytes  (saved {OUT / (safe + '.json')})")
    try:
        data = json.loads(body)
    except ValueError:
        print(f"  not JSON: {body[:200]!r}")
        return
    if not isinstance(data, dict):
        print(f"  top-level is {type(data).__name__}, not an object")
        return
    print(f"  top-level keys: {sorted(data)}")
    if data.get("error"):
        err = data["error"]
        print(f"  ERROR: {err.get('code') if isinstance(err, dict) else err}: {err.get('message') if isinstance(err, dict) else ''}")
    if data.get("restricted_columns"):
        print(f"  RESTRICTED COLUMNS (entitlement partial): {data['restricted_columns']}")
    for key, val in data.items():
        if key == "restricted_columns" or not isinstance(val, list):
            continue
        cols = columns(val)
        print(f"  list {key!r}: {len(val):,} rows, {len(cols)} columns")
        if not val:
            print("    (empty: normal for an unsupported league/season, so inconclusive on its own)")
            continue
        print(f"    columns: {cols}")
        hits = [c for c in cols if ROUTEISH.search(c)]
        print(f"    route-ish columns: {hits or 'none'}")
        nested = {c for r in val[:50] if isinstance(r, dict) for c, v in r.items() if isinstance(v, (dict, list))}
        if nested:
            print(f"    NESTED values (look inside, route types may live here): {sorted(nested)}")
        if facet == "receiving/summary":
            print(f"    columns not in schema/042: {sorted(set(cols) - known) or 'none'}")
            print(f"    schema/042 columns absent from payload: {sorted(known - set(cols) - {'season', 'load_id'}) or 'none'}")
        print(f"    first row: {json.dumps(val[0], default=str)[:600]}")


def main():
    if not config.env("PFF_API_KEY"):
        sys.exit("PFF_API_KEY missing from the environment/.env")
    OUT.mkdir(parents=True, exist_ok=True)
    known = known_receiving_columns()
    print(f"PFF ncaa route probe, season {SEASON}, {len(CANDIDATES)} reads, out {OUT}")
    summary = []
    for facet in CANDIDATES:
        status, body = fetch(facet)
        describe(facet, status, body, known)
        try:
            d = json.loads(body)
            n = sum(len(v) for k, v in d.items() if isinstance(v, list) and k != "restricted_columns") if isinstance(d, dict) else 0
        except ValueError:
            n = 0
        summary.append((facet, status, n))
    print("\n--- summary (facet, HTTP status, total rows in all lists) ---")
    for facet, status, n in summary:
        print(f"  {facet:32s} {status}  {n:,}")
    print(f"\nreads left in window: {pff._state['remaining']}. Paste this whole output back.")


if __name__ == "__main__":
    main()
