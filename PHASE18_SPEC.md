# PHASE18_SPEC.md — Championship recap video: scoring timeline + win-probability ticker (DRAFT, awaiting Turon's approval; nothing below has been run)

**Status:** drafted 2026-11-28. `REBUILD_DESIGN.md` is the contract and `CLAUDE.md`'s 11 rules apply unchanged. One sub-phase per session; every gate is a clean stopping point. Log each sub-phase in `REBUILD_LOG.md` (`## Phase 18x - ...`).

## Goal
A **16:9 MP4 (1920x1080, 30 fps, H.264 yuv420p)** for the **TINO NFL Elite (MFL `30590`) 2026 Week 17 championship**, edited afterwards in CapCut. A long play-by-play walkthrough, built AFTER the games from nflverse pbp. Not a live app.

On screen: **race lines** (each finalist's cumulative points vs a compressed wall-clock timeline spanning every Week 17 game window, Christmas Day included — from `core_schedule`, never hardcoded) · **scorebug** (names, totals, window label) · **play callouts** (`Bijan Robinson 34-yd rush TD  +9.4`, lead changes ringed) · **win-probability ticker** in the scorebug (`NFL ELITE 62% ▲8 | OPP 38%`) · **stacked-build cutaways** at each window break (per-player contribution, both teams). Also a **voiceover cue sheet** (CSV + SRT) and a **draft narration script**.

Future (design for, build no UI): a **league dropdown** across the MFL leagues. Everything takes `--league --season --week`; the league list is `mart_mfl_leagues` (source: `config/my_franchises.toml`).

## What v2 already has (verified read-only 2026-11-28)
| Need | Source in v2 | State |
|---|---|---|
| Starters + each player's reported score | `core_mfl_lineups` (status, score) | 2026 through wk11 |
| Franchise final + pairings | `core_mfl_weekly_results` (**30590 plays TWO games a week**, one lineup) | 2026 through wk11 |
| Scoring rules | `mart_mfl_rules` / `core_mfl_rules` | 2025 + 2026 (93 rows) |
| Pregame projections | `core_mfl_projected_scores` (snapshots; **reader takes the last snapshot BEFORE the week's first kickoff**, per 026's header) | 30590 wk4–12, Wed 05:00 weekly-job snapshots |
| Plays | `core_pbp` (122 cols) | 2026 REG through wk11 |
| Team colours | `config/franchise_colors.toml` (30590, keyed by franchise id, `alt` for clashes) | done |
| Logos + prior video work | `C:\Users\k-ble\Desktop\NFL_Elite_Video\` (`make_cards.py`, `make_buildup.py`, `make_finale.py`, `make_grid.py`, `logos\`, `vo\`, `vo_hf\`) | reuse its look; read-only reference |

**Gaps this phase closes**
1. `core_pbp` lacks `time_of_day`, `desc`, `kicker_player_id`, `passing_yards`, `rushing_yards`, `receiving_yards`, `safety_player_id`, `fumble_lost_player_id`, `lateral_receiver_player_id` (all present in `data/raw/nflverse/pbp/*` — confirmed in the 2016 header). Add them the Phase 6 way (`013_pbp_env_columns.sql` precedent).
2. No mart turns plays into fantasy points per starter.
3. No win-probability or video renderer.

**Superseded:** `load_mfl_projections_v1.py` / `MFL_PROJECTIONS_SNAPSHOT.bat` written into v1 on 2026-11-28 duplicate `mfl.projected_scores` (rule 2: one owner per table). Not used, not scheduled; v1 is the archived oracle.

## Rules specific to this phase
- Apps read `mart_*` only (rule 10): the renderer reads the new marts, never `core_*`.
- Identity: pbp gsis ids ↔ MFL ids only through `player_ids` by exact key (rule 1). An unmapped starter is reported, never guessed.
- **Truth = MFL's reported score** (`core_mfl_lineups.score` / `mart_mfl_reported_week`). The video's final frame must equal MFL's official franchise score.
- Scoring resolution follows whatever `mart_mfl_rules` already does for `mart_matchups`/IDP marts (v1's catch-all lesson); do not invent a second interpretation.
- No network in any build step except the existing loaders; the DB stays rebuildable (rule 9). Render outputs go to `output\recap\` (not the DB).
- Week 17 scope comes from `completed_weeks()` (rule 5). The recap is not built until Week 17 is final + 24 h settled.

## 18a — Read-only diagnostics (GATE)
`tools\recap_phase18a_probe.py` (read-only, `?mode=ro`) → `REBUILD_LOG.md` section.
1. **Championship format.** From `core_mfl_league` + `core_mfl_weekly_results` (2025 wk17 and any playoff weeks): is the Week 17 final ONE matchup, or does the two-games-a-week format persist? How is the championship pairing identified (playoff bracket export? not yet loaded → say so and propose a loader, do not fetch)? If the final is not a single head-to-head, stop.
2. **Lineup slots** (`mart_mfl_position_slots`, `mart_mfl_lineup_size`) incl. IDP + superflex.
3. **Rules → pbp event map.** Every 30590 2026 event in `mart_mfl_rules`: the pbp column(s) that produce it, per-play vs threshold vs game-total, and composite IDP events (sack ⇒ SK+TKL+TK; INT ⇒ IC+PD per v1 OI-8). List any event with NO pbp source.
4. **Identity coverage.** For a test week: share of 30590 starters whose MFL id maps to a gsis id in `player_ids`; list the unmapped.
5. **Projections.** Per week: does a snapshot strictly before the first kickoff exist (`core_schedule`)? Coverage of starters.
6. **Test week.** Pick the most recent completed week (likely wk11) and one 30590 matchup whose starters span ≥2 game windows, ideally with a lead change. Say why.
7. **Tooling.** `ffmpeg -version` on PATH; matplotlib + Pillow under 3.13; what `NFL_Elite_Video\make_*.py` use (fonts, canvas size, palette) so 18e can match them.

**Gate 18a:** report all seven; stop.

## 18b — `core_pbp` columns (GATE)
- `schema/060_pbp_recap_columns.sql`: `ALTER TABLE core_pbp ADD COLUMN` for the nine verbatim columns. Update the nflverse pbp loader's expected-field list.
- Snapshot before the migration (§5 backups), then reload pbp from raw for 2016–2026 (offline). `fdb check --idempotent` passes; row counts unchanged; new columns non-null where they should be (`time_of_day` on every play with a snap; `desc` on every row).
- Joins `fdb weekly` (rule 11): the weekly reload carries the columns from now on.

**Gate 18b:** before/after row counts, null rates of the nine columns by season, idempotency hash.

## 18c — `mart_recap_play_points` + reconciliation (GATE — go/no-go)
View or built mart (`schema/061_mart_recap_play_points.sql`): one row per (league, season, week, franchise, MFL player id, game_id, play_id, event) with `points`, `time_of_day`, `qtr`, `game_seconds_remaining`, `desc`, plus synthetic `GAME_FINAL` rows for game-total events (team-defence points allowed, anything MFL scores on a game total). Threshold bonuses post on the play that crosses the threshold. Starters only, from `core_mfl_lineups`.

**Reconciliation** per starter, test week: Σ points vs `core_mfl_lineups.score`. EXACT ≤0.05 / CLOSE ≤0.5 / OFF. Then **Turon decides at the gate**:
- **A — fix the event map** until EXACT (preferred when a diff traces to a nameable event), or
- **B — anchor:** keep each player's per-play shape, scale to his reported score; a positive residual with no plays posts at GAME_FINAL.
Either way the franchise totals must end at MFL's reported franchise score.

**Gate 18c:** reconciliation table, EXACT/CLOSE/OFF by position, franchise totals vs MFL, recommendation A or B.

## 18d — Win probability (GATE)
`fdb\recap_wp.py`, stdlib + seeded RNG, output `mart_recap_wp` (or a file under `output\recap\` if Turon prefers no table).
- After every scoring event and at each window boundary: P(A finishes ahead).
- Remaining mean per starter = pregame projection × `game_seconds_remaining/3600` (1 before kickoff, 0 after final; OT handled from its own clock).
- Pregame projection = last `core_mfl_projected_scores` snapshot before that week's first kickoff. Missing → trailing mean of his last 4 reported scores, flagged.
- SD per position from reported weekly scores (30590, 2023–2026), × `sqrt(remaining)`. 10,000 draws, fixed seed. Ties reported separately.
- Also: biggest single-play swing, the eventual winner's minimum WP, WP at each window boundary.

**Gate 18d:** WP curve PNG, top 5 swing plays, sanity (100/0 after the last final; pre-kickoff WP matches the projection gap).

## 18e — Storyboard + render (GATE)
`fdb\recap_render.py`, CLI `python -m fdb recap --league 30590 --season 2026 --week 17 [--preview] [--minutes 6]`.
- **Time compression:** play windows linear; gaps (overnight, between windows) collapse to a 1.5 s labelled transition. Windows from `core_schedule` kickoffs.
- **Pacing:** each callout holds ≥3.0 s; plays under `--min-callout-pts` (2.0) fold into the line; consecutive small plays by one player within 90 s of game clock merge. WP swings ≥10 get emphasis. Final card shows MFL's official score.
- **Look:** match `NFL_Elite_Video\make_*.py` (fonts, palette, logos from `NFL_Elite_Video\logos\`), colours from `config/franchise_colors.toml` (use `alt` on clashes). Flat, phone-readable, 5% safe margins for CapCut overlays, tabular numerals.
- **Outputs (`output\recap\30590_2026_w17\`):** MP4 via ffmpeg (`-preset veryfast -crf 18 -pix_fmt yuv420p`), keyframe PNGs at each window break + final, `cues.csv` (video_ts, event, player, points, totals, wp), `cues.srt`, `narration_draft.md` (one broadcast line per callout/break, ~2.5 words/s of hold time).
- `--preview` renders keyframes only.

**Gate 18e:** Turon reviews keyframes on the test week; MP4 length matches the storyboard; final frame = MFL official.

## 18f — Week 17 runbook
`docs\RECAP_WEEK17_RUNBOOK.md`: confirm the Wed 2026-12-23 weekly job stored a wk17 projections snapshot before the Christmas kickoff (if Turon wants a fresher one, run `fdb update mfl.projected_scores --apply` Christmas morning — same owner, a new snapshot); after the Monday game + 24 h, the weekly job loads wk17 (pbp, lineups, results); run `fdb recap ... --preview`, review, render, hand off to CapCut.

**Out of scope unless Turon opts in at 18f:** ElevenLabs voice-clone narration (API key in `.env`, never logged), one clip per cue — its own spec.
