# PHASE18_PROMPT.md — Claude Code kickoff (Phase 18a ONLY)

Paste into Claude Code from `C:\Users\k-ble\Desktop\Documents\GitHub\football_db_v2\`.

---

Read `CLAUDE.md`, `REBUILD_DESIGN.md`, the latest sections of `REBUILD_LOG.md`, then `PHASE18_SPEC.md` in full.

Execute **Phase 18a only** — read-only diagnostics. Every SQLite connection to `database\fdb.db` uses `?mode=ro`. No schema changes, no loader runs, no network calls. The only files you may create are `tools\recap_phase18a_probe.py` and a new `## Phase 18a` section in `REBUILD_LOG.md`. `C:\Users\k-ble\Desktop\NFL_Elite_Video\` is read-only reference. v1 (`C:\Users\k-ble\Desktop\football_db\`) is never a data source.

Ground rules:
- cmd.exe — no `&&`. Python: `"C:\Users\k-ble\AppData\Local\Programs\Python\Python313\python.exe"`. `py_compile` the probe before running it.
- No name-based matching anywhere; MFL ↔ gsis only through `player_ids` by exact key.
- Hardcode nothing from memory except league `30590`, season `2026`, week `17`.

Report, then STOP (clean stopping point):
1. Week 17 championship format — single head-to-head or two games a week — and how the pairing is identified (if it needs a loader not yet built, say so; do not fetch).
2. Lineup slots incl. IDP and superflex.
3. The full `mart_mfl_rules` → `core_pbp` event map for 30590 2026: per-play / threshold / game-total, composite IDP events, and every event with no pbp source.
4. Identity coverage of starters for the test week, with the unmapped listed.
5. Pregame projection coverage per week (snapshot strictly before first kickoff).
6. The chosen test week + matchup and why.
7. ffmpeg / matplotlib / Pillow status, and what `NFL_Elite_Video\make_*.py` use for fonts, canvas and palette.

Anything ambiguous → report it and stop. Do not start 18b.
