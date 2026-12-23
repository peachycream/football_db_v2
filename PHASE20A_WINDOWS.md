# Phase 20a — Windows gate: first live load of `mfl.draft_results`

Run in a NEW LOCAL Claude Code session on the Windows PC (TCaine), opened in `football_db_v2`. The cloud half is done and pushed on branch `claude/busy-cori-4wzz5u` (commit "Phase 20a: mfl.draft_results loader..."). This session proves it on real data. **One job: first live load, reconcile, report. No new features.**

## Read first
`CLAUDE.md` (rules binding), the "Phase 20a" section at the end of `REBUILD_LOG.md`, `PHASE20_SPEC.md`. Windows `cmd.exe`: no `&&`, no PowerShell operators. Python always `"C:\Users\k-ble\AppData\Local\Programs\Python\Python313\python.exe"` (written `PY` below).

## What was built (cloud, offline fixtures only)
Loader `mfl.draft_results` -> table `core_mfl_draft_results` (migration `064`), one row per draft slot (made or not), MFL field names verbatim, no player mapping. 21 tests in `tests/test_draft_results.py`.

**Unverified until this run:** `round` and `pick` field names (documented by MFL, never seen live here); whether MFL lists unmade slots; the `unit` attribute name. If a field is missing the load fails and writes nothing. Only `franchise`, `player`, `timestamp` and the `draftUnit`/`draftPick` nesting were confirmed (by `fdb/parity.py`).

## Rules for this session
- Snapshot the DB before any write. Do not touch `.env`; never print or commit it.
- **If the load or a check fails: do NOT loosen a check, delete a check, or edit the contract to make it pass.** A check that fails on reality gets a named exception, decided by Turon. Record what the live file actually contains (field names, shapes) and report it.
- Do not edit loader code unless Turon says so after seeing the report. This session fixes nothing silently.
- Leagues with no draft should load as empty, not fail. Report any league that fails, with its message.

## Steps
1. `git fetch origin claude/busy-cori-4wzz5u`, then `git checkout claude/busy-cori-4wzz5u`, then `git pull`. Confirm `schema\064_core_mfl_draft_results.sql` and `tools\phase20a_reconcile.py` exist.
2. Snapshot: copy `database\fdb.db` to `database\pre_phase20a_<YYYYMMDD>.db` (`copy`).
3. Tests: `PY -m unittest tests.test_draft_results`. Expect 21 OK.
4. Dry run first: `PY -m fdb update mfl.draft_results` (no `--apply`). Read the output per league and season: scopes found, any missing fields, any failures. Stop and report here if any league names `missing expected fields`.
5. Apply: `PY -m fdb update mfl.draft_results --apply`. Record rows per league-season.
6. Reconcile league 30590, 2026: `PY tools\phase20a_reconcile.py --league 30590 --season 2026 --round 1`. Then **Turon compares each Round 1 line with MFL's draft page** (pick number, franchise, player id). Do not mark this passed yourself; ask Turon to confirm all 16.
7. Idempotency: run step 5 again. Expect `unchanged` for every scope (identical content hash).
8. Rebuild: `PY -m fdb rebuild`, then `PY -m unittest discover -s tests -t .`. Record the test count and any failures (expected: 0 errors on Windows).
9. Also run the reconcile for the other configured MFL leagues with a 2026 draft and report slots per round and made counts (`--league 60398`, `--league 57653`, ...). Note any league whose draft units are more than one, and what the `draftUnit` values are.

## Report (paste back to Turon)
- Migration 064 applied? Rows per league-season. Anything that failed, with the message.
- The live field names printed by the reconcile script (`unit attribute names`, `pick field names`): confirm or refute `round`, `pick`, `unit`, `comments`.
- Did unmade slots appear? Did any league have more than one draft unit?
- Round 1 of 30590 2026: Turon's confirmation, 16 of 16 or the lines that differ.
- Idempotency result and rebuild hash; test count.

## Gate
Passed only when: every league loads or is a named empty; the 30590 Round 1 matches MFL's page line for line (Turon's confirmation); the second run is `unchanged`; rebuild and the full suite are green. Then add ONE short section to `REBUILD_LOG.md` ("Phase 20a - Windows gate"), commit only that file (and any contract change Turon approved), and push. State plainly that this is a clean stopping point. The next phase is 20b (`mart_draft_pick_card`), which needs Turon's go-ahead.

## If something is off
- `missing expected fields: ['round']` (or `pick`): copy the printed pick field names; do not edit `contracts\mfl.draft_results.fields` until Turon decides.
- A franchise-not-found check: the franchise loader may not have run for that season; run `PY -m fdb update mfl.franchises --apply` and retry once.
- HTTP 429 from MFL: the client backs off by itself; wait 5 minutes and retry once. Never hammer it.
