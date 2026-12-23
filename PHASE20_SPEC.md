# Phase 20 — Rookie draft video, Round 1 (league 30590 "TINO NFL Elite")

Status: SPEC ONLY, 2026-12-19. Nothing built. Gate: Turon approves this spec (and answers the open items) before 20a starts.

## Decisions of record (Turon, 2026-12-19)
- Deliverable: auto-rendered MP4 (same approach as Phase 18: `fdb draft-video`, then polish in CapCut). Not an asset pack.
- Logo on each pick card: the **fantasy franchise** that made the pick (MFL logo). No NFL-team or college logo.
- Film: Turon builds a list of the players most likely to be drafted and a **clip repository**. The renderer never fetches film.
- The draft is August 2027; the 2027 rookies do not exist as NFL players until the April 2027 NFL draft. Build and prove on the **August 2026 draft of 30590**, re-run on the real order in August 2027.
- The inspiration video (youtu.be/Kv0UV2ZXAdY) could not be opened from the cloud container (host not allowlisted). Its look is **unspecified**: Turon to list what he wants copied (see Open items).

- Time per pick: 12 s default (3 s card, 8 s film, 1 s transition) — Turon 2026-12-23.
- Headshots: a silhouette placeholder is acceptable until nflverse publishes the rookie's photo; no extra headshot source — Turon 2026-12-23.
- Pool: **all rookies** (NFL-drafted players), not devy/college placeholders — Turon 2026-12-23. Picks map MFL id -> `gsis_id` through `player_ids`; devy ids 0800-0999 are out of scope.
- Commentary: **wanted** — Turon 2026-12-23. Form (on-screen text, voiceover, or both) not yet stated; `fdb/matchup_commentary.py` is the existing precedent to check before designing.
- Commentary form: **on-screen text AND voiceover** — Turon 2026-12-23. This reverses Phase 18's "voiceover out of scope" for this video only.

## Commentary design (proposed, not built)
- One script per pick, generated from `mart_draft_pick_card` facts only (counts, draft slot, college line, combine). No claim that is not in a table; a sentence with no backing field is not written. Turon edits the script before audio is made.
- Budget: about 2.5 words per second (Phase 18e figure), so a 12 s pick holds roughly 25-30 words of voiceover; the on-screen text is a shorter 1-2 line version of the same facts.
- **Voice plan (Turon 2026-12-23): scratch track first, then his own recorded voice. No cloning, no paid service.**
  1. Scratch: a stock synthetic voice reads the approved scripts, only to lock wording and 12 s timing. Proposed source: the Windows built-in speech engine or a local open-source voice, so no key, no cost, no network. Scratch audio is never published.
  2. Final: Turon records one clip per pick; files go in `NFL_Elite_Video\draft\voice\<season>_r<round>_p<pick>.wav` with a `voice.csv` manifest (`pick, file, script_hash`). The renderer reads the manifest only.
  3. A recording whose `script_hash` no longer matches the current script is flagged stale, not used silently.
  4. Loudness is conformed the same way for every clip (two-pass `loudnorm`), so scratch and final behave identically.
- If a voice clip is longer than its segment, the build fails loudly rather than trimming speech.
- Pronunciation: a `config/pronunciations.csv` keyed by `gsis_id` for names the voice gets wrong; checked by ear in review.

## Scope
One video per round; this phase = Round 1 (16 picks: 30590 has 16 franchises). Round 2+ is the same code with `--round N`.

Per pick: pick number (1.01 style), franchise logo + name, player headshot, name, position, school, a short stat line, then film. Opening title card with the draft order; closing board of the whole round. Reuses `fdb/recap_render.py` fonts, palette, 1920x1080 / 30 fps / ffmpeg settings.

## Data (all exact ids, rule 1)
| Need | Source | Key |
|---|---|---|
| Pick order, franchise, round/pick, player picked | MFL `draftResults` (raw store; **loader to be written**, no table today) | MFL player id -> `player_ids` -> `gsis_id` |
| Franchise name / logo / colours | `core_mfl_*` franchise rows, `config/franchise_colors.toml` | franchise id; logo cached like Phase 11 (`fdb/card_render.fetch_logo`) |
| Headshot | `players.headshot_url` (nflverse), cached, magic-byte checked | `gsis_id` |
| Position, school, age, draft slot | `core_nflverse_draft_picks`, `players` | `gsis_id` |
| College stat line | PFF NCAA / CFBD rows already loaded (counts only) | `pff_id` / `cfbd_id` |

A pick with no headshot renders a silhouette card; it is never filled by name search.

## Watch list and clip repository (Turon-owned inputs)
- `config/draft_watchlist.csv`: `pff_id, cfbd_id, note, reason` — one row per likely first-round prospect. **Keyed on the source's own college id**, because before April there is no `gsis_id`. Names shown on screen come from the source rows, never used to key.
- After the NFL draft, `core_nflverse_draft_picks` carries `cfb_player_id` / `gsis_id`; the bridge to the watch list is that exact id, with `identity_overrides.csv` and a reason for any gap.
- Clips: `NFL_Elite_Video\draft\clips\<pff_id>\*.mp4` plus `clips.csv` (`pff_id, file, start_s, end_s, credit, source_url`). The renderer reads the manifest only. A pick with no clip gets a labelled placeholder slot of the same length, so the video's duration does not change when a clip is added.
- Clips and renders stay out of git (under `NFL_Elite_Video\` / `output\`). Clip rights are Turon's responsibility.

## Sub-phases (one per session; each stops at its gate)
- **20a — draft results loader. BUILT 2026-12-23 (cloud); gate = first Windows load + reconcile, see REBUILD_LOG.** `mfl.draft_results` loader + `core_mfl_draft_results`, registry owner, contract recorded from the live file, joins `fdb weekly` (rule 11). Checks: picks = rounds x franchises, no pick twice, every drafted id maps to `gsis_id` or is listed as unmapped. Gate: 2026 Round 1 reconciles to MFL's draft page, idempotent re-run.
- **20b — `mart_draft_pick_card`** view (rule 10: apps read marts only): pick, franchise, player, headshot URL, stat counts. Rates computed at read time.
- **20c — watch list + clip manifest validators** (`fdb draft-clips --check`): every clip file exists, probes with ffprobe, duration within bounds, every `pff_id` is a loaded NCAA id; reports prospects with no clip.
- **20d — storyboard + render** (`fdb draft-video --league 30590 --season 2026 --round 1 [--preview]`): keyframes first for Turon's review, then MP4. Gate: duration equals storyboard to the frame, as in 18e.
- **20e — rehearsal on 2026 Round 1**, then the August 2027 runbook (like `docs/RECAP_WEEK17_RUNBOOK.md`).

## Open items for Turon
1. What from the inspiration video must be copied (pick-clock countdown, split-screen, music, lower-thirds, sound stings)? A list or screenshots, since I cannot open YouTube.
2. ~~Time per pick~~ SETTLED: 12 s. SETTLED: on-screen text and voiceover, scratch track then Turon's own recording. No TTS service or key needed.
3. ~~Headshot fallback~~ SETTLED: silhouette.
4. ~~Pool~~ SETTLED: all rookies.

## Not in scope
Fetching or downloading film, any name-based matching, other leagues, a job queue, voiceover.
