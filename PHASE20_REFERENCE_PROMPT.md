# Phase 20 (reference breakdown) — run this in a NEW LOCAL chat on the desktop (TCaine)

Paste this whole file as the first message of a new Claude Code session opened in `football_db_v2` on the Windows PC. This is a LOCAL session: the reference video is in the Downloads folder, which the cloud session could not reach.

## Context
Turon wants a Round 1 rookie-draft video for league 30590 ("TINO NFL Elite"), rookie draft August 2027. Spec of record: `PHASE20_SPEC.md`. Decisions so far: auto-rendered MP4 reusing the Phase 18 renderer (`fdb/recap_render.py`), fantasy-franchise logo on each pick card, Turon supplies a watch list and a clip repository. The inspiration is https://youtu.be/Kv0UV2ZXAdY, saved as a file in `C:\Users\k-ble\Downloads` (name unknown: find it, see step 1).

**This session does ONE thing: turn the reference video into a measured shot table. It builds nothing else.** The data loader, watch list, clip conform, and render are later phases and need Turon's go-ahead.

## Read first
`CLAUDE.md` (rules are binding), `PHASE20_SPEC.md`, the Phase 20 entry at the end of `REBUILD_LOG.md`. Windows `cmd.exe`: no `&&`, no PowerShell operators. Python: `"C:\Users\k-ble\AppData\Local\Programs\Python\Python313\python.exe"` (bare `python` is 3.14 with no libraries). ffmpeg 9.0 is on PATH.

## Hard limits
- Read-only on the database. No migration, no loader, no `fdb` change, nothing in `data/`.
- No network except what Turon approves. Do not download anything, and do not fetch the video again.
- Do not copy the video into the repo and do not commit it. Working files go under `NFL_Elite_Video\reference\` (outside git).
- Installing a Python package (`scenedetect`, `librosa`) needs Turon's yes first. Without it, use ffmpeg's `select='gt(scene,0.3)'` filter for cut detection and say the tempo was not measured.

## Steps
1. **Find the file.** List video files in `C:\Users\k-ble\Downloads` (newest first, with size and date). If exactly one plausible match, say which and use it. If more than one, ask Turon. Do not guess.
2. **Probe.** `ffprobe` for duration, resolution, frame rate, codecs, audio channels, sample rate. Record them.
3. **Cuts.** Detect scene cuts, list timestamps, and extract one frame per shot plus the last frame of each shot's first second to `NFL_Elite_Video\reference\frames\`. Report the shot count and the median and range of shot length.
4. **Beat structure.** Label each shot from the frames (cold open, pick card, film, lower-third, transition, recap board, outro). For a repeating unit (one pick), report its length in seconds and what is in it, in order, with start/end times.
5. **Graphics measurements**, from the frames: title-safe margins, where the name, pick number, team logo and headshot sit (as fractions of 1920x1080), type size and style (describe; identify the typeface only if certain), 5 dominant colours with hex, and how elements animate in and out where visible across adjacent frames.
6. **Audio.** Loudness (`ffmpeg -af ebur128`), true peak, whether there is music, voiceover, or crowd, and tempo if `librosa` is approved.
7. **What it does NOT show.** List anything you cannot tell from the file (licensed fonts, music source, motion curves) instead of guessing.
8. **Write the table** to `docs\PHASE20_REFERENCE_SHOTS.md`: probe facts, the shot table (shot #, start, end, length, label, what is on screen), the pick unit, graphics measurements, audio, and "cannot tell". Keep it under 200 lines, with a few small keyframe PNGs only if Turon asks for them in the repo.
9. **Log it once.** Add one short section to `REBUILD_LOG.md` ("Phase 20 - reference breakdown") and commit only `docs\PHASE20_REFERENCE_SHOTS.md` and `REBUILD_LOG.md`. No video, no frames.

## Stop
Present the shot table summary and state plainly that this is a clean stopping point. Then ask Turon:
1. Which parts of the reference must be copied exactly, and which may differ?
2. Time per pick: the spec defaults to 12 s (3 s card, 8 s film, 1 s transition). Does the reference's pick unit change that?
3. Go-ahead for the next session: item 2 of the rewritten request, the `mfl.draft_results` loader (Phase 20a).

## Done means
- The shot table exists with real timestamps from the file, not estimates from memory.
- Every number in it can be re-measured by someone else with the commands used (list them in the file).
- Nothing outside `docs\`, `REBUILD_LOG.md` and `NFL_Elite_Video\reference\` was touched.
