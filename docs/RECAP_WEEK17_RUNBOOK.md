# Week 17 championship recap: runbook (2026 season, league 30590)

Everything below uses the **2026 `core_schedule`** (Turon's decision 2026-11-28; `PHASE18_SPEC.md` still describes 2025's Christmas-in-week-17 shape). Times are US Eastern (the machine's clock). Commands are for `cmd.exe`; `PY` means `"C:\Users\k-ble\AppData\Local\Programs\Python\Python313\python.exe"` (bare `python` is 3.14 with no Flask/pandas). Run from `C:\Users\k-ble\Desktop\Documents\GitHub\football_db_v2`.

## The calendar (from `core_schedule`, week 17 = REG week 17)
| When | What |
|---|---|
| Mon 2026-12-28 20:15 | last week 16 kickoff; week 16 is final (kickoff + 4 h + 24 h) Wed 2026-12-30 00:15 |
| **Wed 2026-12-30 05:00** | weekly job (Task `FootballDB v2 Weekly`): loads week 16, fetches the week 17 projections snapshot and the week 17 pairings |
| Thu 2026-12-31 20:15 | first week 17 kickoff (BAL@CIN) = projection deadline (snapshot must be **strictly before**; stamp is UTC, kickoff is 2027-01-01 01:15 UTC) |
| Sun 2027-01-03 | three windows: early (11 games, 1:00 PM), late (2 games), night (PHI@SF) |
| Mon 2027-01-04 20:15 | last kickoff (HOU@GB); week 17 is final Wed 2027-01-06 00:15 |
| **Wed 2027-01-06 05:00** | weekly job loads week 17 (pbp, lineups, results) and builds `mart_recap_play_points` for it |
| Wed 2027-01-06, after the job | run `fdb recap`, review, render, hand off |

Five windows, so the storyboard is about 4:57 with the default `--minutes 6` (play time runs 1.25x faster than `--minutes` implies; `--minutes` is the length before that speed-up), plus a few seconds per window that needs a hold for a late big play (the last window always holds 5 s). Christmas Day games are in week 16 and are not in this video.

## A. Wednesday 2026-12-30 (after the 05:00 job)
1. **Job health.** Open `PIPELINE_STATUS.json` (state `ok`, no failed step) and the tail of `data\logs\weekly.log`. If the machine was off at 05:00 the task catches up when it wakes; run it by hand if it has not: `PY -m fdb weekly`.
2. **Week 16 is in.** All three must be non-empty for week 16:
   ```
   PY -m fdb weeks --season 2026
   ```
   (shows `REG 16` completed) and, in the database, `core_pbp`, `core_mfl_lineups` and `core_mfl_weekly_results` rows for season 2026 week 16.
3. **A projections snapshot exists before kickoff.** In a `sqlite3` shell or a read-only script (`file:database/fdb.db?mode=ro`):
   ```
   SELECT snapshot_at, COUNT(*), COUNT(score) FROM core_mfl_projected_scores
   WHERE league_id='30590' AND season=2026 AND week=17 GROUP BY snapshot_at;
   ```
   You want one stamp earlier than `20270101T011500Z` (the Wednesday stamp will look like `20261230T10....Z`, about 39 h before kickoff, as every week since week 5 did). About 80-88% of starters get a projection; the rest use the flagged last-4 mean. **If there is none**, the recap still renders (every projection becomes the trailing mean, listed under `projection_flags` in `wp_summary.json`), but the pregame win probability is weak: fix it with step 5.
4. **The two finalists.** The week 17 pairing comes from `core_mfl_upcoming_games` once the job has stored it:
   ```
   SELECT id, opponent_id FROM core_mfl_upcoming_games
   WHERE league_id='30590' AND season=2026 AND week=17 ORDER BY snapshot_at DESC;
   ```
   Expect exactly two franchises (one row each). It has not been seen for a playoff week before (2026 weeks 12-17 were not loaded when this was written): **if the table is empty or lists 12 franchises, the bracket is not published to that endpoint; wait for Friday's data or read the pairing off MFL's playoff page and pass `--a`/`--b` later.**
5. **Optional fresher snapshot** (only if step 3 failed or you want one nearer kickoff). Thursday 2026-12-31 morning, any time before 20:15:
   ```
   PY -m fdb update mfl.projected_scores --apply
   ```
   Same owner, a new snapshot; MFL may answer 429, which the fetcher backs off from; do not loop it. Re-run the query in step 3.

## B. Wednesday 2027-01-06 (after the 05:00 job)
1. **Job health** as in A1. The job takes about an hour; wait for `state: ok`.
2. **Week 17 is final and loaded**:
   ```
   PY -m fdb weeks --season 2026
   ```
   must list `REG 17`. In the database: `core_pbp` has 16 week 17 games (about 2,200-2,800 plays for the week; 120-260 per game is the loader's own gate), `core_mfl_lineups` has 56 starter rows for the two finalists, and `core_mfl_weekly_results` has exactly **two rows** for week 17 (that is the championship).
3. **Points mart built and reconciled.**
   ```
   SELECT COUNT(*) FROM mart_recap_play_points WHERE league_id='30590' AND season=2026 AND week=17;
   ```
   must be non-zero. Reconcile the week against MFL (read-only):
   ```
   PY tools\recap_phase18c_recon.py 2026 17
   ```
   Expect the finalists' franchise totals within about 11 points of MFL's (the largest miss seen on a championship, 2025 week 17, was 10.9, from nflverse vs MFL stat-provider disagreement); the build itself refuses a franchise total more than 25 points off. 53 of 55 non-zero starters were exact in that rehearsal.
4. **Preview first** (about 3 seconds, no MP4):
   ```
   PY -m fdb recap --league 30590 --season 2026 --week 17 --preview
   ```
   No `--a`/`--b` needed: the two franchises of a single-game week are used. Output: `output\recap\30590_2026_w17\keyframes\*.png`, `cues.csv`, `cues.srt`, `narration_draft.md`, `wp.csv`, `wp_summary.json`, `wp_curve.png`. The command returns non-zero if the rebuilt totals differ from MFL's official scores by more than 0.05 (the final frame always prints MFL's number).
5. **Review the keyframes** against this list:
   - Five windows (THU NIGHT, SUN EARLY, SUN LATE, SUN NIGHT, MON NIGHT) and a `CHAMPIONSHIP` title (week 17 equals the league's end week).
   - Final card equals MFL's official scores and the right winner.
   - Colours: the second team switches to its `alt` colour when the primaries are close; only STL has no logo and shows a colour chip with the abbreviation (put a missing PNG in `C:\Users\k-ble\Desktop\NFL_Elite_Video\logos\<abbr>.png`, lowercase, to fix that).
   - Callout density: if a window is too busy, re-run with `--min-callout-pts 5`.
   - `wp_summary.json`: `calibrated` is true, `projection_flags` is short, `unplaced_starters` is empty.
6. **Render** (about 6 minutes). The first mp3 or wav in `output\recap\music\` becomes the soundtrack, repeated with crossfades and faded out; with none there the video is silent:
   ```
   PY -m fdb recap --league 30590 --season 2026 --week 17
   ```
   Add `--minutes 8` for a longer cut. Check the length with `ffprobe` (about 350 s at the default, including the turning-point animations and the opening and closing cards; the report's `total_s` is the exact length).
7. **Fact-check, then share.** After the render (and again if MFL posts a score correction, i.e. after a later weekly job, followed by a fresh render):
   ```
   PY tools\recap_check.py 2026 17 output\recap\30590_2026_w17
   ```
   Exit 0 and no `FAIL` line. It recounts from the raw MFL and nflverse snapshots without the renderer's code.
8. **The same run from the app.** `/recap/` (`PY -m app`, restart it if it was already running) does steps 4 and 6 with buttons; its output folder is `output\recap\app\30590_2026_w17_<away>_<home>\`, so pass that folder to the check.
9. **Hand off to CapCut.** From the run's output folder: `recap_30590_2026_w17.mp4` (1920x1080, 30 fps, H.264), `cues.srt` (import as captions/markers: one cue per callout), `cues.csv` (video time, player, points, running totals, win probability), `narration_draft.md` (template lines at about 2.5 words per second of on-screen hold, a starting point not a script), `keyframes\*.png` (thumbnails), `wp_curve.png`. Leave 5% margins free for overlays (the render keeps them).

## If something is wrong
| Symptom | Cause | Action |
|---|---|---|
| `week has N franchises, not a single head-to-head` | week 17 results not loaded, or the bracket is wider | wait for the job, or pass `--a`/`--b` |
| `mart_recap_play_points` has no week 17 rows | the builder refused the week (see `PIPELINE_STATUS.json`, step `recap_points.build`: franchise total more than 25 off, an unmapped starter, NULL points) | read the failure; an unmapped starter means a new MFL id not yet in `player_ids` (run `PY -m fdb identity --apply` after the next `players` load, never match by name) |
| `final_matches_mfl: false`, exit 1 | rebuilt totals differ from MFL by more than 0.05 | normal for a few starters (provider disagreement); the video still shows MFL's number; if the gap is more than 11, stop and look at `recap_phase18c_recon.py` output |
| Pregame win probability about 50/50 for everyone | no pre-kickoff projection snapshot | A5, then re-run; or accept the flagged fallback |
| ffmpeg error | `ffmpeg` not on PATH | `where ffmpeg`; the WinGet build is at `C:\Users\k-ble\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_...\bin` |
| MFL answers 429 on a fetch | rate limit | wait; never script retries in a loop |

## Rules this runbook keeps
No network is used by `fdb recap` (it reads the database). The only network steps are the existing weekly loaders and the optional A5 fetch. MFL ids reach gsis ids only through `player_ids` by exact key; nothing is matched by name. v1 is never a source. Render output stays under `output\recap\` and is not committed; the database is unchanged by a render.

## Not in scope here
Voice-clone narration (ElevenLabs, one clip per cue, API key in `.env`, never logged) is its own spec; do it only if Turon opts in. A league dropdown across the MFL leagues is future work (`--league` already parameterises everything, but colours and the points mart are 30590-only).

## Rehearsal evidence
The same commands (preview, render, ffprobe, last-frame check) were run on 2026 week 11 (0013 v 0014): 360.00 s, 10,800 frames, last frame equals MFL's 634.35 / 643.75. A real single-game final was reconciled on 2025 week 17 (0015 v 0032). Neither has the week 17 data yet: sections A4 and B2-B3 are the first real check of the playoff pairing and of the single-game week through the whole pipeline.
