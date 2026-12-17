# Phase 19 — Roster Value (year-end keep/cut tool)

Status: BUILT 2026-12-16 (migration 063 NOT applied to `database/fdb.db`; built and checked on a copy). Decisions of record are in "Build decisions" below.

## Goal
For every player on my franchise in each league, answer: did he make my best lineup better (startable), or just take a roster spot (clogger)? Year-end tool to decide who to keep.

## Decisions (settled)
- Per league, never pooled (roster size and scoring differ).
- Regular season only (`season_type = 'REG'`).
- IDP included. Devy excluded (MFL ids 0800-0999; devy slots are placeholders).
- Replacement level = my best rostered player not already starting, via with/without lineup optimization (below).
- Output = a page with a sortable table and per-player drill-down, reading `mart_*` only.
- Naming: "lineup impact", not "marginal". "Marginal value" may appear only as a note here.

## Definition
For each franchise-week, with `S` = scores of everyone rostered that week (`core_mfl_lineups`, starters and nonstarters):
- `best(S)` = highest total lineup score using the league's slot structure (position slots plus flex and IDP flex; `mart_mfl_lineup_size` and the league's lineup config).
- `lineup_impact(p, week) = best(S) - best(S minus p)`. Zero for a player who never changes the best lineup.

## Stored counts
Per player-week facts in `mart_roster_value_week` and per franchise-week in `mart_roster_value_lineup`; the per-player season counts are the view `mart_roster_value` over the weekly facts (so they cannot disagree): `weeks_rostered`, `weeks_started`, `weeks_in_best`, `weeks_lineup_impact` (impact > 0), `weeks_active` (started or impact), `weeks_benched_in_best`, `weeks_scored`, `sum_lineup_impact_pts`, `sum_pts_started`, `sum_pts_benched`.
No rates or verdicts stored (rule 4).

## Read-time verdict (editable thresholds in one config place)
- Core: started or lineup impact in >= 60% of rostered weeks.
- Situational: 15-60%.
- Clogger: < 15%.
- Hold (forward value: age, draft pedigree): flagged separately, never mixed into the cut list.
- **Cutoffs are per league** (decided with the user): Core and Situational are keyed by `league_id`, defaults 0.60 / 0.15, persisted in the browser (`localStorage` key `rv_cutoffs_v1`) and sent as the `cutoffs` JSON query parameter. `fdb.roster_value.cutoffs(st, league)` resolves them (league entry, else the global value, else DEFAULTS; Situational is capped at Core) and `apply_settings` applies them, so the one verdict implementation stays `verdict` and the page only draws. `min_weeks`, basis and the hold settings stay global. The page shows the league's starter count (`payload()["starters"]`: count, offense, IDP from `core_mfl_league.starters`) next to the cutoffs. Nothing is stored in the DB.

## Page
Sortable table beside `/recap/`: player, position, weeks rostered, weeks started, weeks he made the lineup better, lineup impact pts, verdict, snap/target share trend (`mart_player_week`). Row click opens a per-week drill-down. League and season selectors.

## Build notes / rules
- Mart build from core only: no new source, no network (rules 1, 2, 9, 10).
- Joins `fdb weekly` in the phase it is written (rule 11).
- Loader checks before write: slot structure present and solvable for the league, every rostered player has a known offense/IDP position (a missing score is 0, see below); after write: counts reconcile (`weeks_started` equals started rows in `core_mfl_lineups`), re-run is idempotent. Delete scope then insert in one transaction (rule 6).
- A franchise can play two games in a week with the same lineup; count the week once (see `025_core_mfl_weekly_results.sql`).
- Parity check: `best(S)` for the full roster should match `opt_pts` in `core_mfl_weekly_results` where MFL reports it.

## Build decisions (open items resolved, 2026-12-16)
- **Flex and IDP-flex eligibility** come from `core_mfl_league.starters`, not from a flex slot (MFL has none). Each position has `limit` "min-max"; `count` is the lineup size, split into `iop_starters` (offense; `count - idp_starters` where MFL omits it: leagues 46276 and 60856) and `idp_starters`. A side takes each position's `min` best players, then the best of what is left with no position above its `max`. Any position with max > min can therefore fill the flex; offense never fills an IDP slot or the reverse. The greedy is pinned to a brute-force oracle in `tests/test_roster_value.py` (including negative scores).
- **Parity with MFL**: best lineup equals `core_mfl_weekly_results.opt_pts` on all 124 franchise-weeks where MFL reports it (2025-2026, five leagues), and the started players' points equal MFL's reported `score - adj_score` on the same 124. Both are build checks that roll the whole build back.
- **A lineup row with no score is 0** (MFL omits the attribute for a player with no stat line; 10,139 starters and 112,249 nonstarters in 2025-2026). The checks above prove it.
- **Mid-season adds and drops**: a player is evaluated only for weeks he is in the franchise's lineup rows; the page defaults to "Current roster only" using the live `mart_roster_ownership` slot (roster / taxi / ir) for seasons that have a snapshot, and the "Now" column shows `dropped` otherwise.
- **Weeks**: only weeks MFL reported a game for my franchise (`core_mfl_lineups` rows), REG, and final per `completed_weeks`. 60398 has 8 per season, 60856 ends at 12 plus a week-16 game in 2025.
- **Seasons**: the `seasons` in `my_franchises` (2025, 2026), not the 30590 history seasons (franchise ownership in 2020-2024 is not recorded).
- **Leagues**: every MFL league in `my_franchises` with lineups loaded. 55757 (TWE) has no lineups loaded, so it has no page rows (a note in the build summary).
- **Verdict basis** is the spec's "started or lineup impact" (`weeks_active`), with a page switch to "lineup impact only". Short stint (fewer than 3 rostered weeks) is its own label. Hold = Clogger and (age at 1 Sep <= 24 or drafted within 2 seasons), from `players` through `player_ids` (exact MFL id); all thresholds are page inputs.
- **Hold-flag inputs**: `birth_date`, `draft_year`, `draft_round` on `players` (the view carries them; `mart_player_profile` has no round).
- **Hindsight**: lineup impact is the best lineup with perfect foresight. A player who is only useful in one lucky week shows impact that week; read the weeks, not only the total.
- **Data caveat, 60398**: in 2026 my lineup carries about 7 devy placeholder ids as "starters" each week and the started points are about a tenth of the best lineup, so "started" is not trustworthy there; use the lineup-impact basis for that league.
