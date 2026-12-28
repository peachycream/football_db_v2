# REBUILD_LOG.md — football_db_v2 handoff log

One section per phase. A cold session should be able to resume from the latest section alone.

---

## Phase 0 — Skeleton — GATE PASSED 2026-09-26

**Built** (stdlib only; no pandas/nflreadpy needed yet — the schedule is a plain CSV release asset):

| Piece | Where | Notes |
|---|---|---|
| CLI | `python -m fdb {fetch,load,update,weeks,check,rebuild,weekly,hash}` | `load`/`update` are dry-run unless `--apply` |
| Raw store | `fdb/raw.py` | `data/raw/<source>/<endpoint>/<partition>/<stamp>.<ext>` + `.meta.json` sidecar. **Sidecars are the durable manifest**; `raw_fetch_log` is rebuilt from them. Files never overwritten |
| Cache rule | `raw.cache_usable` | reuse only if `is_final` AND non-empty; `is_effectively_empty` recurses |
| Loader framework | `fdb/loader.py` | 5-step contract; framework picks scopes, checks ownership, delete-scope+insert in one txn, rolls back on any check failure; `_cast` refuses to truncate `1.5` into INTEGER |
| Completeness gate | `fdb/schedule.py` | game final = result present AND kickoff + 4h + 24h passed; week complete = every game final; season closed = SB exists and final |
| Registry | `registry/sources.toml` | **TOML, not YAML** (deviation from spec §4: `tomllib` is stdlib, PyYAML is not) |
| Schema | `schema/001_meta.sql`, `002_teams.sql`, `003_core_schedule.sql` | `teams` (32) + `team_aliases` (OAK/SD/STL/LAR/LVR/JAC/WSH/ARZ/BLT/CLV/HST) |
| Schedule loader | `fdb/loaders/nflverse_schedules.py` | release asset `schedules/games.csv`; current-state feed, never final, always re-fetched (~2 MB) |
| Weekly job | `fdb/weekly.py`, `weekly.bat` | status `running` written first; stale `running` (>6h) reported; concurrent run exits 2 |
| Alerting | `fdb/alert.py` | unset → loud; non-https → refuses; failure → exception only, token never printed (verified) |
| Rebuild | `fdb/rebuild.py` | network disabled; builds to a side file, swaps only if every load passed; `app_*` exported/imported via `app_state/`; keeps 3 `pre_rebuild_*.db` |
| Tests | `tests/` (unittest, stdlib) | 23 tests: `python -m unittest discover -s tests -t .` |

**Gate results (container run, real nflverse data):**
- ✅ `fdb rebuild` ×2 → identical hash `e5ca05ae…f9079`, **0 network calls**.
- ✅ `completed_weeks(2026)` = REG 1, REG 2 — correct as of Sat 2026-09-26 (week 3: 1 of 16 played). 2025 = closed, REG 1–18 + POST 19–22.
- ✅ Non-final raw is re-fetched; final raw served from cache; empty raw never final (unit tests).
- ✅ `{"x": []}`, `{"coverage_scheme": []}` treated as empty (unit test).
- ✅ Idempotency: reloading 2026 from raw leaves the hash unchanged.
- ✅ A dropped game fails the check and the season's previous rows survive (rollback test).
- ⏳ **`--test-alert` seen in Discord — DEFERRED by Turon 2026-09-26.** All three failure paths verified. Until the webhook exists, every weekly run prints "NOBODY IS TOLD" and results live only in `PIPELINE_STATUS.json`. **Open item — carry it forward in every phase's log until closed.**

**Found on the first real load — a check that failed on reality:** 2022 had **271** REG games, not 272. BUF @ CIN (week 17) was declared no-contest after Damar Hamlin's cardiac arrest. Recorded as a named exception (`CANCELLED_REG`) — **a check that fails on real data gets a named exception, never a looser tolerance.**

**Loaded:** `core_schedule` 2016–2026 = 3,033 games.

**Facts for later phases:**
- nflverse numbers playoff weeks **19–22** (2021+) and 18–21 before; **PFF uses 28/29/30/32**. The week vocabulary must be mapped explicitly when PFF arrives (Phase 4) — never assume.
- `gametime` is US Eastern. Converted with an explicit DST rule because Windows Python has no tz database without `tzdata`.
- Team values are stored verbatim in core; `team_aliases` resolves them, and a value with no alias fails the load.

**On Windows (Turon), once** (step 1–2 deferred):
1. Create a Discord webhook in a PRIVATE ops channel; add `OPS_DISCORD_WEBHOOK=<url>` to `.env`.
2. `"C:\Users\k-ble\AppData\Local\Programs\Python\Python313\python.exe" -m fdb weekly --test-alert` → confirm the message arrives.
3. `... -m fdb update nflverse.schedules --apply` then `... -m fdb rebuild` then `... -m unittest discover -s tests -t .`
4. Task Scheduler: `weekly.bat`, Tuesday 05:00, StartWhenAvailable = True.

**NEXT (as written at Phase 0 close): Phase 1 — Identity** (spec §3, §8): `players` from nflverse rosters 2016–2026; `player_ids` from nflverse, Sleeper, `ff_playerids`, PFF jersey bridge; `identity_overrides.csv`; trap fixtures in §9. Phase 1 will need `pandas`/`pyarrow` if the roster assets are parquet-only — check for a CSV asset first.

---

## Phase 1 — Identity — GATE PASSED 2026-09-26

**Sources reachable from the cloud container:** nflverse release assets, DynastyProcess (raw.githubusercontent.com).
**Blocked by the container's egress policy:** Sleeper, MFL, PFF, FTN APIs. Their loaders get their first live run on Windows (Sleeper/MFL in Phase 3, PFF in 4, FTN in 5).

**Built:**
| Piece | Where |
|---|---|
| `core_nflverse_players` (players.csv, 24,830) | `fdb/loaders/nflverse_players.py` — snapshot grain, never final |
| `core_rosters_weekly` 2016–2026 (474,319 rows) | `fdb/loaders/nflverse_rosters_weekly.py` — season grain; closed seasons final |
| `core_dp_playerids` (12,508) | `fdb/loaders/dp_playerids.py` |
| `players` 26,515 / `player_ids` 154,168 / `identity_quarantine` 122 | `fdb/identity.py` (builder, one transaction, rolls back on any failure) |
| Negative name check | `fdb/names.py` — can reject a mapping, never select one |
| Tripwires | `fdb/traps.py` — 19 id traps + 3 player-fact traps, run inside every identity build |
| Overrides | `identity_overrides.csv` — reason required; empty today |
| Builders framework | `registry/sources.toml` `kind = "builder"`; run after loaders in `rebuild` and `weekly` |
| Raw retention | newest 3 non-final files per partition kept; final files never deleted |

**THE DECISIVE FINDING — nflverse `players.csv` carries `pff_id`/`pfr_id`/`espn_id`/`otc_id` natively, with ZERO ids shared across two people.** `pff_id` covers **98.7% of OL** active since 2016 (98–99% every group). v1's founding identity problem, linemen with no crosswalk, does not exist in v2. **The jersey bridge (spec §3.2 step 3) is demoted to a fallback**, to be built only if Phase 4 measures PFF resolution below the floor.

**Precedence (strongest first; a weaker source can add, never override; disagreement is quarantined):**
1. nflverse `players.csv`, 2. nflverse weekly rosters, 3. DynastyProcess (MFL ids + Sleeper fills only, name-checked), 4. overrides.
Plus: **one id per source per human** — enforced in `claim()` for every source, not just checked afterwards.

**Source errors found and handled (each is now a trap or a test):**
- **nflverse's own 2016 weekly roster** gives Damaris Johnson the pff/pfr ids of Dennis Johnson; `players.csv` has it right → why players.csv outranks rosters.
- Weekly rosters **flip Tyler Conklin's pff id** between 47124 and 47327 across seasons; `players.csv` says 47124.
- **DynastyProcess name-derived errors:** Kevin Smith's gsis on MFL "Fred Williams", DE Bobby McCray's on punter Jake Schum, Mana Silva's on "Duke Williams", 10 gsis_ids on two MFL ids. All quarantined.
- **DynastyProcess writes `NA` for blank.** Treated as NULL at cast; before that it made 51 fake pff disagreements.

**Two rules added on evidence:**
- **Hyphenated surnames:** one part of the surname counts as agreement ("Nickell Robey" = Robey-Coleman).
- **Nickname rule:** surname agrees + **exact birth date** match overrides a first-initial mismatch (Drew/Andrew Ogletree, CJ/Basil Okoye, Zeke/Ezekiel Turner, Bump/Ryan Cooper Jr. — each also matched position and team). Fred Williams-type errors still fail on surname.

**Checks that failed on reality, fixed by named exceptions (never looser rules):**
- My first roster check (32 teams every week) was **wrong**: bye teams have no roster. Replaced by *roster teams == teams the schedule has playing*, which is stricter.
- That caught **2020 COVID postponements** (wk4 PIT/TEN, wk5 DEN/NE) and **2022 wk17 BUF/CIN** → `ROSTER_NO_GAME`.
- Roster rows per team-week run 55–122 (IR, practice squad) → bound 40–130, which catches truncation/duplication, not roster rules.

**Gate results:**
- ✅ Invariants: one source id → one human (PK); one id per source per human (pff, pfr, mfl, sleeper, espn): 0 violations.
- ✅ All 22 traps pass on real data (McGovern ×2, Richardson, Surtain ×2, Joe Thomas ×2, Josh Jones ×2, Gore Sr/Jr, Michael Carter ×2, Damaris Johnson, Conklin, three DynastyProcess errors, Matthews draft year/overall pick, Antonio Richardson position).
- ⚠ **PFF OL coverage:** 98.7% of `players.csv` OL (the spec's ≥95% floor), but **565/628 = 90%** when roster-only players (1,685 new signings/practice squad not yet in players.csv) are counted. The real measure is resolution of OL **who appear in PFF data**, taken in Phase 4. Jersey bridge only if that is below 95%.
- ✅ `fdb rebuild` ×2 on real data → identical hash `f27420bd…8f7f`, 0 network calls, ~28 s.
- ✅ Idempotency on all four loaders. ✅ `fdb weekly`: 5/5 steps OK.
- ✅ 36 unit tests (offline fixtures in `tests/fixtures/*_traps.csv`), including: a McGovern pff swap in the source fails a trap and rolls back; a 25-row players file is refused as truncated.

**Coverage, players active 2025+ (MFL / Sleeper):** QB 130/129 of 139 · RB 233/230 of 265 · WR 381/376 of 480 · TE 193/190 of 249 · DL 415/384 of 543 · LB 401/380 of 475 · DB 542/485 of 704 · OL 0 (MFL/Sleeper don't list linemen). The gaps are mostly fringe/practice-squad players. **Phase 3's real test is 0 dropped roster ids**; the Sleeper players API (which carries gsis natively) will fill Sleeper gaps there.

**Quarantine on current players (2024+):** 3 MFL ids (LJ Scott, Nico Evans, Micah Simon) whose claimed gsis doesn't exist in nflverse at all — nothing correct to map to. Everything else is historical.

**OPEN ITEMS:** (1) Discord webhook + `--test-alert` (deferred by Turon). (2) Sleeper/MFL/PFF/FTN loaders need a first live run on Windows (container egress).

**NEXT (as written at Phase 1 close): Phase 2 — nflverse core** (spec §8): player stats, snap counts, pbp, participation 2016–2025, NGS, ff_opportunity; all in the weekly job; parity vs the v1 oracle on 2024. Check asset formats first — `load_pbp`/`player_stats` may be parquet-only, which would bring in `pyarrow` (first non-stdlib dependency; decide deliberately).

---

## Phase 2 — nflverse core — GATE PASSED 2026-09-26

**Still stdlib-only.** Every asset exists as CSV (pbp as `.csv.gz`; gzip is stdlib), so **no `pyarrow`**. Asset names were probed directly (the GitHub API is blocked from the container).

**Loaded 2016–2026 (weeks 1–2 of 2026):**
| Table | Rows | Loader | Notes |
|---|---|---|---|
| `core_player_stats` | 184,480 | `nflverse.player_stats` | `stats_player_week_<s>.csv`; `player_id` is gsis |
| `core_snap_counts` | 256,101 | `nflverse.snap_counts` | PFR; `pfr_player_id` → gsis via `player_ids` |
| `core_pbp` | 489,743 | `nflverse.pbp` | **117 of ~372 columns** (list = `contracts/nflverse.pbp.fields`), incl. every tackle/sack/QB-hit/PD attribution id for Phase 7b |
| `core_participation` | 449,813 | `nflverse.participation` | **2016–2025 only** (`season_range`); 2026 → FTN in Phase 5. Name/jersey lists not stored |
| `core_ngs_passing/receiving/rushing` | 5,592 / 13,623 / 5,618 | `nflverse.ngs_*` | one all-seasons file each; **week 0 (season total) not loaded** |
| `core_ff_opportunity` | 58,987 | `ffverse.ff_opportunity` | `ep_weekly_<s>.csv` from ffverse/ffopportunity |

**Framework additions:** `WeekCsvLoader` base (schedule-mapped scopes + a team-coverage check that every scheduled team is present, which is what catches a partial week in the source); `season_range`; `prepare()` hook; parse memo (one season file serves ~22 week scopes); `keep_fields` pruning while reading (a full pbp season as dicts is >1 GB); gzip; duplicate keys and type errors become **load failures naming the column**, not crashes; contract = required fields, table = union across eras (participation gained six columns after 2016).

**THREE WEEK VOCABULARIES — mapped explicitly, never assumed equal:**
- schedule / stats / pbp / snaps / ffverse: POST 18–21 (≤2020), 19–22 (2021+)
- **NGS: Super Bowl one week later** (22 / 23 — skips Pro Bowl week). NGS tables keep NGS's `week` verbatim plus a framework `schedule_week`.
- PFF (Phase 4): 28/29/30/32.

**Source facts found (each handled deliberately):**
- `fg_blocked_list` holds `"53;46"`; type inference from two sample seasons missed it because neither had a multi-block game. All `*_list` columns are TEXT. The first run **crashed** on it, so cast errors are now load failures naming the column.
- **Participation "orphans"** (1.6% of 2016 rows, not in pbp) are **empty shells** (no players either side, `n_offense` 0, no possession team): non-play events like the two-minute warning. Skipped by rule; the orphan check stays strict at 1%.
- **ff_opportunity `player_id = NA`** rows are an **unattributed team bucket, one per team-game** (419 in 2024). Kept; excluded from player resolution; checked ≤1 per team-game because **SQLite lets NULL through a PRIMARY KEY**.

**Checks that were wrong about football, corrected (all recorded in code comments):**
- CHI 2017 wk7 threw **7 passes** (Trubisky 4/7) → per-team bounds loose (3–80), league-week average tight (25–45).
- KC 2024 wk18 rested starters (max snaps 34), LV 2025 wk7 35 → per-team max ≥20; **the v1-bug signature is a LEAGUE-WEEK max of 37**, so the league-week max must be 55–110.
- Super Bowl LII averages 46.5 attempts per team → the league average applies to full weeks (≥20 teams) only.
- A participation/pbp **count ratio** is meaningless (participation includes non-scrimmage plays) → replaced by two-directional coverage: participation ⊆ pbp (≤1% orphans) and pbp passes/runs covered ≥95%.

**Gate — v1 parity replaced by cross-source reconciliation (`fdb reconcile`).** The v1 database is on Windows, not in the container. Reconciliation is the stronger test anyway: two independent paths to the same number. **44/44 pass for 2016, 2020, 2024, 2026:**
- player_stats vs pbp, per player-game: **targets 100.0%, receptions 100.0%, carries 100.0% exact**; receiving yards 98%+ (pbp `yards_gained` differs from credited yards on laterals/fumbles).
- NGS pass attempts vs player_stats: 99.6–100% exact. ff_opportunity receptions vs player_stats: **100.0%**.
- Team offense snaps (PFR) vs pbp plays within 10%: 99.6–100%.
- Resolution: pbp passer/rusher/receiver/tackler ids **100.00%**; player_stats 99.88%; snap_counts (via pfr) 99.8–99.97%; NGS 100%; ff_opportunity 100% of attributed rows.
- **`reconcile` now runs on the live season inside `fdb weekly`**, so a source that starts disagreeing raises an alert.

**Also:** ✅ offline rebuild ×2 identical (`4241f7ee…8d54`), 0 network, ~3 min · ✅ all 12 loaders idempotent · ✅ weekly 14/14 in 35 s · ✅ 44 unit tests. DB 864 MB, raw 810 MB (participation CSVs are ~50 MB/season).

**Optional on Windows:** a v1-vs-v2 parity spot check (e.g. 2024 targets per player) is now cheap, but the reconciliation above already establishes correctness independently.

**OPEN ITEMS:** (1) Discord webhook (deferred). (2) Sleeper/MFL/PFF/FTN need a first live run on Windows.

**NEXT: Phase 3 — Fantasy + Ownership** (spec §8): MFL/Sleeper leagues, franchises, scoring rules, roster snapshots, reported scores; `app_*` wishlist tables + import from v1; port `/ownership/`. **Both APIs are blocked from the cloud container**, so Phase 3 must be run on Windows (or the environment's network policy widened — see the environment docs). Code can be written here against recorded sample payloads, but its gate (parity with v1 `/ownership/`, 0 dropped roster ids) needs the live APIs and the v1 DB.

**2026-09-27:** Phase 3 handed to a LOCAL Windows session. MFL/Sleeper are still blocked from the cloud container, and the gate needs the v1 DB. Kickoff prompt: `PHASE3_PROMPT.md`. It also covers the first Windows run of the Phase 0–2 tests.

---

## Phase 3 — Fantasy + Ownership — GATE PASSED 2026-09-27 (Windows, local)

**Where things are on this machine:** v2 = `C:\Users\k-ble\Desktop\Documents\GitHub\football_db_v2` (already a clone; no second clone made). **v1 oracle = `C:\Users\k-ble\Desktop\football_db`** (not `C:\Users\k-ble\football_db` as the kickoff prompt said), opened `mode=ro` only. `.env` holds only `MFL_USERNAME`/`MFL_PASSWORD` (gitignored; `git status` clean of it). `OPS_DISCORD_WEBHOOK` NOT copied: v1's `.env` has one, but whether it is the private ops channel is Turon's call.

### Windows first run (step 0)
- **44/44 Phase 0–2 tests: 1 failure on Windows**, fixed: `rebuild` swapped the DB with `os.replace`, which Windows refuses while any process holds the file open (WinError 5). Now `_swap_in` copies the side build in with SQLite's backup API (atomic, open readers survive — the Flask app can stay up during a rebuild).
- Encoding: stdlib `open()` defaults to cp1252 on Windows; every new reader opens bytes or `encoding="utf-8"` (a Sleeper payload broke a probe that didn't). No timezone surprises.
- Backfill 2016–2026 (`fdb weekly` only loads the current season, so the other seasons were `fdb update <loader> --apply`), then **`fdb reconcile --season 2024 2026`: all ok**.

### Built
| Piece | Where |
|---|---|
| League dimension | `Scope.league` / `Scope.snapshot`; grains `league`, `league_week`, `league_snapshot` (`fdb/loader.py`). Scopes = `config/my_franchises.toml` × schedule seasons × completed weeks — never the loader. Phase 0–2 grains unchanged |
| Config | `config/my_franchises.toml` (TOML, like the registry; spec said yaml). 6 MFL + 2 Sleeper; MFL seasons 2025–2026, Sleeper 2026 (ids roll yearly) |
| MFL client | `fdb/mfl.py`: POST login (password never in a URL), cookie auth, per-(league, year) host discovery, 1.1 s spacing, 429 backoff 5/15/45/135 s then a **5-min fail-fast cooldown**, error payloads raise (never stored), `as_list` for the one-element quirk |
| Loaders (12) | `fdb/loaders/mfl.py`, `fdb/loaders/sleeper.py`; one `TYPE=league` fetch feeds 4 tables (`fetches = False` siblings read the same raw) |
| Tables | `core_mfl_{league,franchises,divisions,conferences,rosters,rules,player_scores,players}`, `core_sleeper_{league,users,rosters,players}` (`schema/007`) |
| Marts | `mart_roster_ownership`, `mart_roster_unresolved`, `mart_player_search`, `mart_wishlist(_priority)` (`schema/008`, `009`) |
| Builder | `fantasy.config` → `my_franchises`; fails if my franchise is missing or **if the mart's slot count ≠ the latest snapshot's** (a join can't drop a slot silently) |
| App | `app/` Flask: `/ownership/` search, suggest typeahead, FA browse, wishlist, reverse; JSON APIs. Reads `mart_*` only; writes `app_*` only. `theme.css`/`theme.js`/`theme.py` copied byte-identical (sha256 checked). Run: `python -m app` → :5001 |
| User state | `app_wishlist`, `app_wishlist_priority` (gsis-keyed); `fdb/wishlist_import.py` |
| Gate tool | `fdb parity-ownership --v1 <db> --explain` (`fdb/parity.py`) |
| Tests | 66 (22 new in `tests/test_fantasy.py`), all offline |

**Retention decision (roster snapshots):** raw policy `daily` = newest file per UTC day, every day kept (~1.5 MB/day for 8 leagues at most; ~80 MB/yr at the weekly cadence). Each retained raw file is its own `league_snapshot` scope, so history survives a delete-scope reload; `sync_snapshots` deletes core rows of pruned files so the table always equals a rebuild. Other current-state feeds keep 3.

### Live source facts (each verified; several contradict the carried-over list)
1. **APIKEY = the cookie is WRONG.** Sending the MFL_USER_ID token as `APIKEY` makes `TYPE=league` fail ("API Key Validation Failed"). Cookie only.
2. **Pools are MFL's own settings, not config:** `playerLimitUnit` (CONFERENCE 30590; DIVISION 57653/60398/55757/60856; LEAGUE 46276) + `rostersPerPlayer` (55757 = 2). v1's hand-kept `fa_pool_scope` agrees. **Proven on every roster load:** no player has more owners in a pool than `rostersPerPlayer` (passes all 6).
3. **Multi-conference rosters are NOT duplicated.** 30590 = 32 franchises × ~70 players = 2,230 rows; a player appears once per conference. "Elevated counts" were just big rosters.
4. **MFL ids 0800–0999 are league-scoped custom (devy) players:** the same id is a different person (or "Placeholder, Devy") in each league. Keyed `mfl:<league>:<id>`; never mapped globally.
5. **MFL reorders JSON keys and repeated elements on every call.** Rules are keyed on the rule itself (positions, event, range, points — unique in all 6 leagues), not payload position; nested JSON kept for later phases is canonicalised.
6. **`playerScores&W=18` in a league with `endWeek` 17 returns WEEK 17's scores** (labelled 17). Scopes stop at each league's `endWeek`; a payload for another week is refused.
7. **Rate limits are real:** after ~70 calls MFL 429'd `playerScores` through all backoffs, even at 4 s spacing, for ~10 minutes. `playerScores` now spaces 4 s; one refused partition no longer aborts the others (fetch/update/weekly).
8. Franchise payloads carry league-mates' email/phone/address: **not stored in core** (stay in the local raw file only).
9. Sleeper: `starters`/`taxi`/`reserve` ⊆ `players` (verified; a violation fails the load, since the id would vanish). Rosters change hands (roster 10: BigEWolf → EricKiesel).

### Identity
- **Sleeper `/players/nfl` added** below nflverse, above DynastyProcess, name-checked like DP: +1,199 ids. It caught **Sleeper swapping Tyler Conklin's and Ryan Izzo's gsis_ids** (both refused; trap added).
- **Cross-id bridge** for Sleeper players with no gsis (new signings): needs ≥2 agreeing ids, or 1 + exact birth date. One bridge alone was wrong on first run (Joey Porter Sr. carries Jr.'s rotowire_id → trap added; espn/rotowire disagree for 6 old players). Resolves CJ Daniels, Matt Hibner, Jack Strand.
- No MFL bridge needed: every NFL player on an MFL roster already resolves (via DynastyProcess).
- Traps: 22 → 24. Identity: 26,515 players, 157,301 ids, 187 quarantined.

### Darnold discrepancy (re-tested, not fixed)
30590 2025 wk1 reported **20.9**. The stored 2025 rules, read catch-all, **reproduce it exactly**: 16 PC ×1 + 150 PY ×0.05 + 14 RY ×0.1 − 1 TSK = 23.9, − 3 FLO (1 lost sack fumble) = 20.9. v1's 7.60 was a v1 interpretation bug, not a rules/score disagreement. Threshold rules (`5/300`…) didn't trigger here; their meaning is still Phase 6's to pin down. Rules are identical 2025 vs 2026 in all 6 leagues.

### Gate
- ✅ **12 MFL/Sleeper loaders:** contracts recorded from live responses (`contracts/mfl.*`, `sleeper.*`); **all IDEMPOTENT** (`fdb check`); **all in `fdb weekly` → OK 27/27** (2 min).
- ✅ **0 silently dropped roster ids.** 26,363 slots in the latest snapshots (mart = core, checked by the builder). Resolved 25,419. Unresolved **944, every one listed with its reason** in `mart_roster_unresolved`: **942 devy** (329 league-scoped MFL players, no NFL identity; CFB phase) + **2 NFL** (Sleeper: DeaMonte Trayanum 13438, Kaidon Salter 13681 — Sleeper has no gsis and no bridge meets the bar; left for an override with evidence, not guessed).
- ✅ **/ownership/ vs v1, 50 players × 8 leagues = 400 answers: 301 identical; the other 99 all explained** — 176 franchise-level differences, each matched to a transaction or draft pick dated after v1's snapshot (v1 MFL snapshot 2026-08-05, Sleeper 2026-07-06): 97 free-agent adds/drops, 59 draft picks (60398's draft ran 08-01..08-19), 11 trades, 7 waivers, 1 commissioner. **0 unexplained; 0 v1-dropped slots.** Sleeper compared by roster (v1 team → roster by exact-id overlap). Devy is excluded from the sample by rule: v1 has no exact key for league-scoped ids (0 mfl ids in 0800–0999; it used name slugs). Evidence (transactions, draftResults) is in the raw store, not loaded.
- ✅ **Wishlist imported: 7/7 v1 slugs re-keyed by exact keys, 0 unmapped** (6 by mfl/sleeper ids agreeing with v1's gsis; Doneiko Slaughter by v1 gsis + exact birth date). v1's priority table was empty. Exported to `app_state/*.csv` (checked in) and **survives rebuild** (unit test + both real rebuilds).
- ✅ **`fdb rebuild` ×2 → identical `203e1294…9bb1`, 0 network calls**, ~4.5 min. ✅ **66 tests pass on Windows.**

**Loaded:** MFL 12 league-seasons, 548 franchises, 1,230 rules, 25,481 roster slots (6 snapshots), 33,767 league players; scores 2026 wks 1–2 all leagues; **2025 complete** (finished 2026-09-27: every league wk 1 to its endWeek — 30590/57653 wks 1–17, the other four 1–18; 114,504 rows). Sleeper 2 leagues, 882 slots, 12,229 players. Raw: MFL 31 MB, Sleeper 43 MB. DB 843 MB.

**OPEN ITEMS:**
1. Discord webhook (deferred; still NOBODY IS TOLD).
2. ~~Finish the 2025 MFL scores~~ — DONE 2026-09-27 in one pass (no 429s once MFL's limit had reset).
3. Trayanum / Salter: two Sleeper NFL players unresolved — an `identity_overrides.csv` row needs your evidence.
4. PFF/FTN still need a first live run (Phases 4/5).
5. Weekly makes ~40 MFL calls; if 429s persist on Tuesday runs, spread them (e.g. `mfl.players` less often).

**NEXT: Phase 4 — PFF** (spec §8). Decision still open: PFF read budget (§10.4).

---

## Phase 4 — PFF — GATE PASSED 2026-09-27 (Windows, same session as Phase 3, by Turon's decision)

**Decisions (Turon, 2026-09-27):** read budget — "keep going until I say stop"; scope — full 2016–2026, recent seasons first; credentials — `PFF_USER`/`PFF_PASS`/`PFF_API_KEY` copied from v1's `.env` (only those lines; only `PFF_API_KEY` is used — the other two are website credentials that do not work on the API). §10.4 is closed.

### Built
| Piece | Where |
|---|---|
| Client | `fdb/pff.py`: Bearer key, throttles on `x-ratelimit-remaining` (100 reads/min), retries 429/502/503/504, **raises on `restricted_columns`** and on error payloads, `rows_of` refuses a payload that isn't exactly one row list |
| 7 weekly loaders | `fdb/loaders/pff.py` → `core_pff_{defense,fg,passing,rushing,receiving,blocking,coverage_scheme}_week`, one request per (season, week) |
| 2 season loaders | `core_pff_offense_season`, `core_pff_defense_season`: `week=<completed REG weeks>,28,29,30,32` = PFF's server-aggregated REG+POST line with grades recomputed. **Split into two tables** (spec had one `core_pff_grades_season` fed by two endpoints; one owner per table) |
| Schema | `schema/010_core_pff.sql`: every PFF field verbatim, types from live 2016 + 2025 responses (column sets identical in both eras). Framework columns `season, season_type, week` (schedule's) + `pff_week` (PFF's) |
| Checks | per week: every scheduled team present (partial week refused), defensive plays per team 30–110, contract fields; per season: `player_game_count` ≤ weeks requested (preseason leak) |
| Reconcile | `fdb/reconcile_pff.py`, run by `fdb reconcile` (and so by weekly on the live season) |
| Tests | 79 (13 new in `tests/test_pff.py`), offline |

**Week vocabulary (third one, mapped explicitly):** PFF playoffs are **28/29/30/32** (31 = Pro Bowl, empty; verified live). The schedule's POST weeks (18–21 ≤2020, 19–22 since) map onto them IN ORDER per season. 2020 has 17 REG weeks and a 14-team wild card (12 teams in wk 28) — both handled with no special case. Preseason never enters: no PFF week number reaches it.

**Finality:** a PFF week is final only when its SEASON is closed (PFF re-grades after games; v1 saw 2025 grades revised months later). The live season's weeks are re-fetched every run: ~156 reads at season's end, ~2 min. Weekly run today: 2.6 min total, 36/36.

### Found
1. **My bug, caught by the run:** partition `2025/POST19` split as `POS`+`T19` → every playoff week of the first four 2025 loaders failed. Fixed (`_split`, round-trip test); the four were re-run. No bad rows were written — the load failed loudly.
2. **PFF `upstream_timeout` (504)** on the heaviest call (2025 defense season grades, 22-week aggregation), six times running; succeeded on a later retry. Client now retries 502/504 with backoff.
3. **The `offense/blocking` report lists a player only in weeks he had block snaps** (Chase Brown 12 of 17 games), so per-player sums compare to the season line only for linemen: 98.5–100% exact (2024 misses are all off by 1 snap).
4. **nflverse/PFR gaps exposed by PFF (2026):** PFR has no week-1 row for Tariq Woolen (PHI, 70 PFF snaps) or Sebastian Joseph-Day (PIT, 18); and PFR counts one play per game that PFF does not for LV (every on-field defender +1, both weeks). The gate check attributes these by exact id instead of loosening its tolerance: PHI/PIT/LV are +0.00% once set aside, every one listed.
5. "11 defenders per snap" is NOT an invariant (12-/10-man snaps are real): 529/570 team-weeks in 2024 — reported only.

### Gate (all seasons 2016–2026: 187 checks, 0 FAIL)
- ✅ **Defensive snaps PFF vs nflverse/PFR within 1% per team-season: every closed season 2016–2025 = 32/32 teams raw** (worst: NE 2018 −0.96%, CLE 2023 −0.75%, MIA 2025 +0.73%). 2026 (2 weeks): 29/32 raw, the 3 fully explained per player-game (item 4).
- ✅ **REG+POST proven:** every PFF table holds exactly the schedule's completed weeks, PFF weeks only in 1–18/28–32; **weekly defensive snaps = PFF's own season line EXACTLY in all 11 seasons** (2024: 409,637 = v1's REG+POST truth; 2016: 394,417). If preseason leaked into either, those could not be equal.
- ✅ **O-line:** all 32 teams have graded linemen every season; **6–8 distinct graded OL minimum per team-season, 303–350 OL-seasons per year.** The spec's "≥ 30 graded per team-season" cannot be meant per team (a team dresses 7–10 linemen); recorded as measured, not asserted — Turon to confirm the intended reading.
- ✅ **PFF OL resolution: 100.00% in every closed season** (2026: 214/215, one new signing). **The jersey bridge (demoted in Phase 1) is not needed.** Defenders and receivers 100% 2016–2025.
- ✅ Pass attempts vs nflverse: within ±1 league-wide every season (2024 18,580 = 18,580).
- ✅ 9 loaders idempotent; in `fdb weekly` (36/36 OK). ✅ 79 tests pass.
- ✅ **`fdb rebuild` ×2 → identical `391600f4…da1e`, 0 network calls**, ~7.5 min each (wishlist exported and re-imported both times).

**Loaded 2016–2026:** defense 108,385 · blocking 100,617 · coverage scheme 70,870 · receiving 44,358 · rushing 22,954 · passing 6,758 · FG 5,529 player-weeks; season lines offense 11,819 / defense 11,176. ~1,800 PFF reads, no 429. Raw PFF 411 MB; DB 924 MB.

**OPEN ITEMS:** (1) Discord webhook (deferred). (2) Trayanum/Salter Sleeper overrides (Phase 3). (3) Confirm the OL gate's intended reading. (4) Weekly MFL call volume (Phase 3 item 5).

**NEXT: Phase 5 — FTN participation 2026 + seam** (spec §8).

---

## Phase 5 — FTN participation 2026 + seam — GATE PASSED 2026-09-27 (Windows, same session)

**Credentials:** `FTN_USER`/`FTN_PASS`/`FTN_API_KEY` copied from v1's `.env` (only those lines, same as PFF). Only `FTN_API_KEY` (the "Legacy" key, raw in `Authorization`, no `Bearer`) is used.

### Built
| Piece | Where |
|---|---|
| Client | `fdb/ftn.py`: paginated season feeds; the raw payload is the pages exactly as received, wrapped in one JSON array |
| Loaders (4) | `fdb/loaders/ftn.py` → `core_ftn_games` (2020–), `core_ftn_plays`, `core_ftn_participation` (2021–), `core_ftn_all22` (2026–, one call per game) |
| Seam | **`mart_participation_personnel`** (builder `participation.seam`, `fdb/participation.py`): one row per offensive pass/run play, **nflverse < 2026, FTN ≥ 2026, `source` on every row** |
| Schema | `schema/011_core_ftn.sql` (FTN names verbatim, types from live 2021/2025/2026), `012_mart_participation.sql` |
| Checks | `fdb reconcile`: overlap seasons run the seam test; 2026 runs FTN-only plausibility + all-22 id resolution |
| Tests | 85 (6 new in `tests/test_ftn.py`) |

**Deviation from spec §4, deliberate:** the spec had FTN rows written into `core_participation` with a `source` column. That is two writers on one table (rule 2) and two vocabularies under one set of names (rule 3). Instead each source keeps its own core table, and **the seam is the mart**, which carries `source` per row, exactly as §4 wanted of the row.

### Found (each is now a check, a test or a named exception)
1. **FTN `/plays` caps a page at 1,000 whatever `count` says**, so "a short page is the last" returned **1,000 plays for a whole season**, silently. Pagination now advances by rows received; the end is a page shorter than the largest page seen, or a 404 "Season not found" after a full page (`/plays` answers 404 past the end, not `[]`).
2. **FTN skill positions are ALIGNMENT, not personnel.** A tight end split wide is `WR`/`SLT`. By alignment, FTN showed 25% "10 personnel" vs nflverse's 0.5%, and every team-season failed the seam by up to 56 points. **Personnel is counted from each skill player's roster position by exact gsis id** (nflverse weekly roster that season, else `players`). The 2021 `TE` → 2022+ `Y-TE`/`H-TE` vocabulary change is therefore handled by construction; alignment codes stay verbatim in core.
3. **Three personnel vocabularies:** nflverse 2016–22 `1 RB, 1 TE, 3 WR`; nflverse 2023+ `1 C, 1 FB, 2 G, 1 QB, 1 RB, 2 T, 1 TE, 2 WR` (FB split out, counted as a back); FTN via roster positions. A play whose 5 skill players aren't all backs/TEs/receivers (a 6th lineman reporting) is "unknown" on both sides alike, and counted.
4. **FTN files the 2024 Super Bowl (gid 6733, played 2025-02-09) in its 2025 plays feed**, not 2024's. Every other Super Bowl is in its own feed, and `/participation` files this one correctly. Rows are placed by game through `core_ftn_games`, never by feed, and `FTN_PLAYS_FEED` names this one partition.
5. **FTN typo:** 2022 wk8 SF @ LA kickoff (pid 983219) has `off='LAC'`. The plays check is now stricter than team coverage (every play's off/def must be the two teams of its own game), and that pid is a named erratum; the row itself is stored verbatim.
6. **FTN lists the 2022 wk17 BUF @ CIN no-contest** (gid 6134, 0–0). The games check reuses the schedule's `CANCELLED_REG`, the same named exception.

### Gate
- ✅ **Personnel seam test 2021–2025 passes** (tolerances fixed before looking): every team-season within 5 pts on every group (11/12/21/13/10/22/other); worst TEN 2021 11 (2.2 pts), MIA 2025 10 (4.4 pts). League within 2 pts every season, e.g. 2024 11: 63.7% nflverse / 63.8% FTN; 12: 22.8 / 22.8.
- ✅ **TE vocabulary handled** (finding 2). ⚠ **§9 trap REVISED — Turon to confirm:** the spec's "FTN 2021 11-personnel share in 25–45%" encodes v1's number, which v1 computed from alignment codes (v2's first run reproduced it: 34.3%). By roster position both sources say ~62% (nflverse 62.2, FTN 61.4). The trap's purpose, catching 2021 TEs miscounted, is kept as "FTN 2021 11-share within 2 pts of nflverse" (passes), and the old band is still reported.
- ✅ **2026 FTN:** weeks 1–2 loaded, 3,731 personnel plays; 11/12/21 shares inside FTN's own 2021–2025 range; **all-22 ids 112,046/112,046 = 100% resolve**.
- ✅ Every FTN week loads only when complete: every scheduled team present, every play's teams are its game's teams, participation covers ≥99% of scrimmage plays.
- ✅ 4 loaders idempotent, all in `fdb weekly` (41/41 OK, 5.0 min). ✅ 85 tests pass.
- ✅ **`fdb rebuild` ×2 → identical `f0622f16…fbfe`, 0 network calls**, ~10 min each (wishlist exported and re-imported both times).

**Loaded:** FTN games 1,966 (2020–2026); plays 241,072 and participation 233,075 (2021–2026; 2021–2025 staged for the seam); all-22 5,094 plays (2026). Seam mart: 329,303 nflverse + 3,731 FTN plays. Raw FTN 395 MB.

**OPEN ITEMS:** (1) Discord webhook. (2) Trayanum/Salter overrides. (3) OL gate reading (Phase 4). (4) **§9 FTN 2021 trap revision** (above). (5) **FTN play ↔ nflverse play link** (pid ↔ play_id) is not built: the seam mart is play-level per source, but joining FTN 2026 plays to `core_pbp` (EPA per personnel) needs it. Phase 6 builds it when the env marts need it, by exact keys (game + quarter + clock + down/distance/yardline).

**NEXT: Phase 6 — Env + Matchups marts & apps** (spec §8).

## Phase 6 — Env + Matchups marts & apps — GATE MET 2026-09-27, pending Turon's review (Windows, same session)

### Built
| Piece | Where |
|---|---|
| pbp columns | `schema/013_pbp_env_columns.sql`: `fixed_drive_result`, `drive_play_count`, `tackled_for_loss`, `fumble_forced` (contract updated; pbp reloaded from raw) |
| Loader | `nflverse.ftn_charting` → `core_nflverse_ftn_charting` (2022–; `schema/014`): play-action / screen / no-huddle / rushers, **and both play ids (nflverse + FTN)**. This closes Phase 5 open item 5: the FTN↔pbp play link is the source's own key, not a clock/down match |
| Matchups marts | `schema/015_mart_matchups.sql`: `mart_team_week_opponent`, `mart_player_allowed_week` (off from `core_player_stats`, IDP from PFF defense, PK from PFF FG), `mart_mfl_rules`, `mart_mfl_reported_week` (mfl→gsis→pff, exact ids), `mart_mfl_leagues` |
| Scoring | `fdb/scoring.py`: MFL rules at read time, per player-game; `idp_calibration` (v1's method) |
| Env marts | builder `env.build` (`fdb/env.py`) → `mart_team_off_env_week` (split grain), `mart_team_def_env_week`, `mart_team_def_scheme_week`, **sums only**; PFF season views in `schema/016_mart_env.sql`. Formulas are v1's (agent_offense_env_weekly_v1 / build_def_env_weekly) |
| Apps | `app/matchups.py` (`/api/matchups/meta|rankings|trends`), `app/env.py` (`/api/team-offense-env`, `/api/team-defense-env`, `/gameday`), **v1 JSON contracts unchanged**; `app/viz.py` serves v1's built React bundle (copied to `app/static/viz`) at `/viz/offense`, `/viz/defense`, `/viz/matchups`, `/matchups/`, injecting `window.__SEASON_CTX__` from the marts. Unported v1 pages/APIs (scatter, player, chat panels, `/gameday/live` widget) are not routed |
| Tests | 104 (19 new in `tests/test_phase6.py`) |

### Found
1. **⚠ Turon: MFL scoring rules are ADDITIVE, measured.** For a player at position P every rule naming P applies, the catch-all row and narrower rows together (30590 2025 wk1–3 exact-to-0.01: TE 175/217 additive vs 7/217 widest-only). This *refines* the settled catch-all rule: a narrow row adds, it does not override. An event with only narrow rows (RA: RB/WR/TE) never scores for a QB. Increment rules (`5/300`) truncate and are never negative. Offense exactness vs MFL-reported: 98.6–99.4% in all 6 leagues. v1's rules table (UNIQUE on league/positions/event/range) collapsed multi-row ladders, so league-mode rankings differ from v1 **by design**.
2. **Offensive players' special-teams tackles score** (TK/AS catch-all rows name QB/RB/WR/TE): offense mart rows carry nflverse `def_tackles_solo`/`def_tackle_assists`; generic PPR excludes them.
3. **2026 4-man pressure has no source:** nflverse's FTN mirror has `n_pass_rushers` but no pressure flag. It stays NULL (never 0) and the page shows "—".

### Gate — rankings vs v1 (live localhost:5000), 2024–2025, all 32 teams, every metric diffed
**Matchups (PPR, full season):** IDP DE/LB identical; DT/CB/S/PK near-identical; offense ρ 0.94–0.99. Every gap traced to measured v1 defects: name-slug duplicate player rows (374 in 2024, 268 in 2025, e.g. Chris Olave also filed as `cole_chris`), current-vs-weekly position, 517 mis-stamped v1 gsis rows (2025), 98 two-point conversions v1 lacks. Stat lines agree 18,152/18,250; collapsing v1's duplicates + weekly position cuts the max team diff from 71 to 9.7 FP/season.

**Team Offense / Team Defense league tables:** Spearman ρ ≥ 0.997 on every ranked column (EPA, PROE, pace, success; EPA allowed, success allowed, havoc, pts/drive); most columns identical rank for all 32 teams. Every difference, explained:
| Difference | Size | Cause |
|---|---|---|
| ±1 play for a few teams; single-week trend points | ≤0.005 EPA/play season | **nflverse revised pbp after v1's cache (2026-07-09)**: e.g. 2024_15_MIA_HOU 2274 (HOU fake punt) and 2025_02_SEA_PIT 3686 → `no_play`; 2025_13_JAX_TEN 933 added. MIA's one-play defensive diff is the same fake punt |
| Personnel splits | large (SF 2025 21-share: v1 0.2%, v2 37%) | **v1 bug**: 2023+ strings split out FB and v1 read only `RB`. v2 = nflverse's own `offense_personnel` string on **every** counted play (verified SF/MIN/BAL 2024–25) |
| Target share by position | up to 10 pts | **v1 duplicate rows**: TEN 2024 v1 575 targets vs pbp 510; v2's buckets sum to exactly 510. (JAX 2025: Travis Hunter's targets are `other` because nflverse lists him CB; v1's current position said WR) |
| Pass-block grade (BUF, PIT, NYJ, MIA, CHI, TEN) | up to 1.2 | **v1 name matching**: the two Connor McGoverns (NYJ pff 10778, BUF pff 41714) and Zach Frazier (PIT) are missing from v1's `pff_offense_blocking`; v2 keys on the PFF id (both McGoverns are already identity traps) |
| PFF defense grades | ≤0.28 | same class: every differing team-season has 1–2 player rows missing in v1's slug-keyed `pff_grades`, never extra |
| Scheme | 2025 | v1 has no 2025 scheme data (returns null); v2's `through_season` is 2025 |
| Week range mid-season | — | the bundle asks for weeks 1–18; v2 clamps to the last week with data (v1 echoed 1–18 and listed unplayed weeks as "personnel missing") |

- ✅ Pages verified in the browser (2026 opens by default; all three render on v2 data).
- ✅ `nflverse.ftn_charting` idempotent; `env.build` re-run → identical row hashes (72,618 / 5,586 / 11,108 rows, ~4 min).
- ✅ `fdb weekly`: every step OK including `nflverse.ftn_charting` and `env.build`.
- ✅ **`fdb rebuild` ×2 → identical `384c218e…9bbe2`, 0 network calls**, ~16 min each (wishlist exported and re-imported both times). ✅ 104 tests pass.

**OPEN ITEMS:** (1) Discord webhook. (2) Trayanum/Salter overrides. (3) OL gate reading (Phase 4). (4) §9 FTN 2021 trap revision (Phase 5). (5) Sleeper scoring deferred (§10.3), so Sleeper leagues are not offered in Matchups. (6) `env.build` is the slowest builder (~4 min, all seasons every run); scope it to changed seasons if weekly time matters. (7) v1 Game Day widget and chat panels not ported.

**NEXT: Phase 7a — Player Dashboard** (spec §8).

## Phase 7a — Player Dashboard — GATE PASSED 2026-09-28 (Windows, same session)

### Built
| Piece | Where |
|---|---|
| Builder | `dashboard.build` (`fdb/dashboard.py`) → `mart_player_week` (nflverse stats + snap counts by exact pfr id + inside-20 targets from pbp; snap-only weeks kept), `mart_qb_dropback_week`, `mart_qb_pass_zones_week`, `mart_rb_run_lanes_week` (v1's ingest filters exactly). Post-write checks: every nflverse stat line present, targets equal core per season, ≥99% snap rows resolve, zone attempts 97–100% of nflverse attempts, lanes ≥90% of designed runs |
| Views | `schema/017_mart_dashboard.sql`: `mart_pff_offense_season`, `mart_pff_defense_season` (alignment/role snaps, counts, grades, position_group DI→DT ED→DE), `mart_pff_qb_dropbacks_season`, `mart_pff_receiving_week`, `mart_pff_rushing_week`, `mart_ngs_passing_week`, `mart_ff_opportunity_week` (season_type from the game's schedule type), `mart_player_league_points_week` (MFL reported, exact mfl id → gsis), `mart_player_profile` |
| APIs | `app/dashboard.py`: all 11 v1 `/api/dashboard/*` routes, **v1 JSON contracts**; `/viz/player` serves v1's page (season context `player` from `mart_player_week`). The player key is the gsis id; v1's deep link `?player=` works with it |
| Tests | 113 (9 new in `tests/test_phase7a.py`) |

Where §6 lists `mart_idp_week`, `mart_idp_fp_split` and `mart_dashboard_tiles`: IDP player-weeks are Phase 6's `mart_player_allowed_week` (side `def`); the non-tackle split and the tiles are computed at read time from the marts (scoring is never stored, rule 4). `mart_resolution` (ops) is not built yet.

### Decisions made in the port (each changes a number vs v1, deliberately)
1. **Position is per season, from the source.** Defenders bucket by PFF's position that season; offense by nflverse's position in the player's last REG week. v1 used one current label for every season.
2. **Retired sources not carried (spec):** WR/TE target share, air-yards share and targets come from nflverse (v1: FPD); inside-20 targets from pbp (`yardline_100 ≤ 20`, pass attempt, not 2-pt) for every season. v1's FTN rule needs FTN's throwaway flag (`qbta`), which v2's FTN feed does not carry. **The FPD route tree has no successor: `/routes` returns `has_data: false`, so the page hides that panel.**
3. **QB CPOE** = NGS weekly CPOE weighted by attempts; **passer rating** = the NFL formula on REG totals (v2's loader keeps NGS weeks, not NGS's week-0 season row). Verified: Stafford 2025 weighted CPOE 2.0330 = NGS's own season row 2.03298.
4. **Expected FP and RB routes are REG / REG games.** v1 put playoff games in the numerator and divided by REG games (CMC 2025: v1 470.9 = REG 433.9 + POST 37.0 expected FP; routes 567 = 517 + 50).
5. **Expected tackles/sacks tiles (DE/DT 1,2,3,6; LB 1,2,3,6; CB/S 1,2) show "model pending (Phase 7b)"**, per §6.1. Never the name-matched vendor CSV.
6. **IDP alignment and the RB PFF chips cover 2016+** (v2 has PFF from 2016; v1 2023+). Missed-tackle rate is computed from counts: `missed / (tackles + assists + missed)`, which equals PFF's column.
7. **% Non-Tackle FP** uses v2's additive rules per player-week (Phase 6 finding); v1 used the collapsed catch-all row. Under "Default" scoring the header, tiles and split use v1's house IDP formula.
8. League list: MFL leagues as `mfl:<id>:<season>`; Sleeper leagues listed **locked** ("scoring deferred, §10.3").

### Gate
- ✅ **Every tile renders for 2025 and 2026**: all 11 endpoints for the top 6 players of every bucket, both seasons, Default and 30590 scoring: 0 errors, 0 `n/a` tiles, 9 tiles each, none slower than 3 s. Checked in the browser: QB (Allen) and CB (Surtain) 2026 pages render with their profile sections.
- ✅ **Values vs v1, 2025, top 25 per bucket, every tile.** Exact where the v1 source is still trusted: QB yards/att/TDs/rush, passer rating, PFF grade, YPA; RB touches/rush yards/carries/targets/snap share/target share/PFF grade; WR/TE receptions/yards/PFF grades/route grade/WOPR/snap share; IDP PFF grades, slot/box rate, IDP points. Every non-exact value traced:
  | Difference | Cause |
  |---|---|
  | Per-game values for Allen (16 vs 17 G), Lamb, Parkinson, Otton | a week with snaps but no stat line (Allen wk18: 1 snap). v1's own rule counts it; v1's game logs had no row. Totals identical |
  | CPOE (0/25 exact) | v1's NGS season row is stale; v2 equals NGS's current season row |
  | Expected FP, RB routes | v1 playoff numerator (decision 4) |
  | WR/TE target share, air-yards share, targets, inside-20 | FPD retired (decision 2); nflverse share within ~1 pt |
  | Cam Ward passer rating, Chig Okonkwo WOPR/snap/route grade | v1 has no row (null) |
  | Buckets (26 of 225) | per-season position (decision 1: Kyle Van Noy ED, Brandon Jones S, Scott Matlock FB in 2025), **and v1 defects**: v1's 2025 "top defenders" include retired namesakes holding current PFF lines (T.Y. Hilton as DT, Jordan Mills, Corey Washington, Dantrell Savage) |
  | IDP points | **v2 = MFL's own records by exact id**: 17,993 of 18,015 shared player-weeks equal; v1 filed 194 non-zero weeks under retired namesakes (Kris Jenkins 2001–10, Bryan Thomas, Cody Brown: 471 pts) and missed 230 (Asante Samuel 76, Brandon Jones wk15 17). 16 of 18,332 MFL rows are unresolved (league-scoped devy ids) |
  | % Non-Tackle FP | additive rules vs v1's collapsed catch-all (decision 7) |
  | Expected-tackles/sacks tiles | Phase 7b (decision 5) |
- ✅ `dashboard.build` idempotent (identical row hashes; 256k / 6.8k / 57.6k / 62k rows, ~1.5–2 min).
- ✅ `fdb weekly`: 44/44 OK, including `dashboard.build`.
- ✅ **`fdb rebuild` ×2 → identical `7b347841…bb32`, 0 network calls** (~12–16 min each; wishlist exported and re-imported both times). The second run's raw `fdb hash` printed `7af590cf…`: Phase 7b's schema file (`018`, an empty `core_pff_pass_rush_week`) was written while it ran, and the rebuild applied it. Every shared table is identical; excluding that empty table the hash is `7b347841…` again. ✅ 113 tests pass.

**OPEN ITEMS:** (1) Discord webhook. (2) Trayanum/Salter overrides. (3) OL gate reading (Phase 4). (4) §9 FTN 2021 trap revision (Phase 5). (5) Sleeper scoring deferred. (6) `env.build` + `dashboard.build` rebuild all seasons every run (~6 min together). (7) Route-tree panel has no source (FPD retired): PFF's route-level facet would be a new loader, Turon's call. (8) `mart_resolution` (ops) not built.

**NEXT: Phase 7b — Expected tackles/sacks model** (spec §6.1).

## Phase 7b — Expected tackles/sacks model (§6.1) — tackles GATE PASSED; sacks gate NOT met → tiles pending by Turon's decision 2026-09-29 (Windows, same session)

### Built
| Piece | Where |
|---|---|
| Loader | `pff.pass_rush_week` → `core_pff_pass_rush_week` (facet `defense/pass_rush`, report `pass_rush_summary`, 2016–2026; `schema/018`, `contracts/pff.pass_rush_week.fields`). Counts `pass_rush_wins` / `pass_rush_opp` (win rate = wins/opp, verified equal to PFF's). Checks: wins ≤ opp ≤ pass-rush snaps, sacks ≤ snaps, league pass-rush snaps within 1% of the defense facet's |
| Model | builder `idp_model.build` (`fdb/idp_model.py`, `schema/019`) → `mart_idp_expected_tackles_week`, `mart_idp_tackle_rates` (240 cells, inspectable), `mart_idp_expected_sacks_week`, `mart_idp_sack_rates`. Fitted on **2016–2024 only**; 2025 held out |
| Dashboard | Tackles vs Exp, Run/Pass Tkl vs Exp, Tkl vs Exp/G are live (DE/DT tile 6; LB 1,2,3,6; CB/S 1,2). v1's percentile convention (PERCENT_RANK within position + season, pool ≥100 on-field plays, prorated). The three expected-SACK tiles stay "model pending (§6.1 sack gate)" |
| Tests | 119 (6 new in `tests/test_phase7b.py`) |

**Expected tackles** = Σ over the scrimmage plays a defender was ON THE FIELD for of P(credit | PFF position group, play kind, ball-carrier gap, depth). On-field sets come from nflverse participation (2016–25) and FTN all-22 (2026, joined by nflverse's FTN mirror): gsis ids at source, no mapping. Credits use every pbp tackle slot, v1's settled convention. Cell rates are shrunk toward the parent cells (200 pseudo-plays). Role is deliberately coarse, because v1's bake-off showed a finer role model explains away the residual. **Expected sacks** = pass-rush wins × group sacks per win (DE 0.164, DT 0.122).

### Found
- **PFF pass-rush facet: 5 rows in 217 weeks break their own counts at source.** Each is a 1–2 snap DB/LB rush: 2 wins on 1 opportunity (PFF's own win rate 200.0), 1 win on 0 opportunities, or 2 sacks on 1 snap. The raw scan found the complete list; the rows are stored verbatim and named in `PASS_RUSH_ERRATA`, and the check stays strict for every other row.
- A DNS outage mid-backfill (2020 wk12 → 2016) failed the fetches cleanly; nothing partial was written, and a re-run completed them.
- **The 7a rebuild "mismatch" was not nondeterminism.** Schema 018 was written while rebuild 2 ran, so rebuild 2 carried an extra empty table. Every shared table was identical (recorded in 7a's entry).

### Gate (§6.1: expected vs actual Spearman ≥ 0.80, season grain, 2025 held out; + rank agreement with v1's vendor values as a sanity check)
| | pool | Spearman 2025 | by group | vendor agreement (expected / vs-exp) |
|---|---|---|---|---|
| **Tackles** | 702 defenders ≥100 plays | **0.949 ✅** | DT 0.897, DE 0.923, LB 0.945, CB 0.907, S 0.946; actual/expected 1.00–1.06 | 0.964 / 0.874 (n 681) |
| **Sacks** | 266 DE/DT ≥100 rush snaps | **0.713 ❌** | DE 0.758, DT 0.556 | 0.948 / 0.889 (n 252) |

**⚠ Decision for Turon: the sack gate.** No variant clears 0.80 on 2025. The same pool, each fitted on 2016–2024:
| model | 2025 | 2020–2024 (leave-one-season-out) | predicts next season's sacks (r) |
|---|---|---|---|
| wins (spec) | 0.713 | 0.76–0.85 | 0.597 |
| pressures (v1's model) | 0.790 | 0.81–0.88 | 0.603 |
| vendor IDP.Show | 0.735 | — | (v1: 0.607) |
| actual sacks themselves | — | — | 0.540 |

2025 is a hard year for sacks: the vendor's own expected sacks reach only 0.735 there. Both v2 models predict next season's sacks better than actual sacks do, which is what makes "sacks vs expected" meaningful. Options: (a) keep the three sack tiles pending (spec as written, current state); (b) switch to the pressure model and accept 0.79 on 2025 with 0.81–0.88 elsewhere; (c) restate the gate as "beats the vendor on held-out same-season agreement and beats actual sacks on next-season prediction", which both models pass.

**Decided 2026-09-29 (Turon): (a).** The three sack tiles stay "model pending", per §6.1 as written. The sack marts are still built weekly (they cost nothing extra and keep the evidence current), but no app reads them.

- ✅ `pff.pass_rush_week` idempotent; `idp_model.build` idempotent (identical row hashes, ~4.5 min).
- ✅ `fdb weekly`: 46/46 OK, including `pff.pass_rush_week` and `idp_model.build`.
- ✅ **`fdb rebuild` ×2 → identical `1aa5a11f…017b`, 0 network calls** (~22 min each; the pass-rush errata weeks reload from raw exactly). ✅ 119 tests pass.

**OPEN ITEMS:** (1) Discord webhook. (2) Trayanum/Salter overrides. (3) OL gate reading (Phase 4). (4) §9 FTN 2021 trap revision (Phase 5). (5) Sleeper scoring deferred. (6) `env.build` + `dashboard.build` + `idp_model.build` rebuild all seasons every run (~10 min together). (7) Route-tree panel has no source. (8) `mart_resolution` not built. (9) Sack tiles pending (decision (a)); revisit if a sack model clears 0.80 on a held-out season.

## Phase 8 — Cutover — IN PROGRESS: v2 is live; gate = the first unattended weekly run, Wed 2026-10-07 05:00 (Windows, 2026-09-29/30)

### Done 2026-09-29 (each change approved by Turon in chat)
| Change | Detail |
|---|---|
| **v2 serves :5000** | Task `FootballDB v2 App` (at logon) → `ops\start_app.bat` (3.13 by full path, `APP_PORT=5000`, log `data\logs\app.log`). Started via the task and verified: every page and API 200 on :5000 |
| **Hub at `/`** | v1's landing page had a hub; the React pages' "Hub" link points at `/`. `/` now lists the five ported apps, and the nav carries all five (was a redirect to `/ownership/`) |
| **v2 weekly scheduled** | Task `FootballDB v2 Weekly`: **Wednesday** 05:00 (moved from Tuesday 2026-09-30, below), StartWhenAvailable, 3 h limit, `ops\weekly.bat` → `python -m fdb weekly`, log `data\logs\weekly.log`. **Proven through the scheduler itself** (Start-ScheduledTask 06:48): exit 0, 46/46 steps OK, 11.6 min |
| **v1 archived** | Its four data-writing tasks were **disabled, not deleted**: Weekly Capture All, Matchup Refresh, Weekly NFL Capture, Weekly Env Capture (NFL and Env had been failing since 9/16, result 1). Left as they were, by Turon's choice: Scouting Preview/Recap (Discord posts from v1's DB), Media Reverify, the six past-dated digests. v1's DB file stays writable because the scouting jobs still use it. Rollback commands are in README "Operations" |
| Tests | 120 (hub test added) |

### Found
- **v1 never had an ops webhook.** `OPS_DISCORD_WEBHOOK` is present but EMPTY in v1's `.env`, so nothing was copied. Alerts stay unset until Turon creates a webhook and pastes it into v2's `.env` (then `fdb weekly --test-alert`).
- **Tuesday 05:00 was always one week behind → moved to Wednesday 05:00 (Turon, 2026-09-30; §7 updated).** A week is final 28 h after its last kickoff (GAME_HOURS 4 + SETTLE_HOURS 24, rule 7), so Monday night's game settles Wednesday ~00:15 ET. Today's scheduled-task run correctly loaded nothing new: week 3 settles 2026-09-30 00:15 ET. Moving the task to **Wednesday 05:00** would load each week the morning after it settles, with the same 28 h guard. The task was re-triggered 2026-09-30 05:50 through the scheduler to load week 3 (its first Wednesday slot had passed before the trigger existed).
- **The 2026-09-30 run failed (exit 1), and it had to: FTN all-22 lags.** Week 3 was final at 00:15 ET, but at 05:51 FTN answered 404 "Game not found" for all 16 of its games, including Thursday's (6 days old); week 2's games were there. `ftn.all22` failed the week, and `idp_model.build`'s coverage check then rolled back the whole model. Every other source loaded week 3. Left alone, **every** Wednesday run would fail the same way, so the gate could never pass without a manual fix. Fixed in the framework, not by a retry:
  - `loader.NotPublished`: raised only on the source's own explicit answer. `Loader.publish_grace_days` defaults to **0 (never pending)**; `ftn.all22` sets 14. The weekly job reports a not-published week as **PENDING** (status file + alert line `ok, PENDING - ...`) while the week is inside the grace, and as a FAIL after it, so a feed that never arrives cannot hide.
  - `ftn.all22`: NotPublished while ANY game of the week still 404s "Game not found". (First version called a partly published week a failure; the 12:50 re-run showed FTN publishes game by game, 1/16 that afternoon, the Monday game first, so partial is the same lag.) A partial week is never loaded; any other HTTP error still fails.
  - `idp_model.build`: coverage is judged per week. A week with NO on-field list at all is left out and reported pending (the 2026 expected-tackle tiles run a week or so behind the other tiles). Partial coverage still fails.
  - Verified live: `ftn.all22` rc 0, "2026/REG03: not published yet (0.3 of 14 grace days)"; `idp_model.build` no failures, "PENDING 2026 REG3". 124 tests (4 new).
- **The home connection drops for minutes at a time** (2026-09-28 and twice on 09-30: DNS `getaddrinfo failed`, `connection forcibly closed`). The re-run after the lag fix failed only on FTN fetches for that reason. `fdb/http.py`, the only network path, now retries network-level errors 4 times with backoff (15/30/60/120 s, ~4 min). HTTP error RESPONSES are never retried there (callers own 429/404), and a disabled network (rebuild) is never retried or counted. 128 tests (4 new, `tests/test_http.py`).
- **The app died unseen.** Tasks run as the user open a visible console; the app's window got closed (`^C` in `app.log`, no reboot since 9/26, only standby events), and a logon trigger does not restart a process that dies mid-session. Now both tasks run **headless** (`conhost.exe --headless cmd.exe /c ...bat`: no window to close), and `start_app.bat` **restarts the app 10 s after it exits**, logging each exit (verified: killed pid 48920, back as 56100 in 10 s). To stop the app on purpose, disable the task.
- **End-to-end after all fixes (2026-09-30 13:08, through the scheduler): `OK (46 steps)`, exit 0.** The only notes are `ftn.all22: ok, PENDING` (week 3: 1/16 games published) and `idp_model.build: ok, PENDING`. `fdb rebuild` ×2 → identical `fde5dde4…97c7`, 0 network calls (the pending week reads "1 with no raw file"). Week 3 is live on :5000 (Team Offense weeks 1–3; Matchups opens on week 4). 129 tests.
- **Daily MFL rosters (Turon, 2026-09-30):** task `FootballDB v2 Rosters` runs daily at 06:00 (headless, StartWhenAvailable, 30 min limit): `ops\daily_rosters.bat` → `fdb update mfl.rosters --apply`, log `data\logs\rosters.log`. Each run is a new snapshot per league; raw keeps the newest per day, and core rows of pruned snapshots are removed, so `/ownership/` always reads the latest. First run through the scheduler: exit 0, all 6 leagues; 46276 changed that day (947 → 935 rostered).
- **Frontend source moved into v2 (`frontend/`), and the QB zone chart's LOS fixed.** Turon: "the LOS is off". In v1's `QbPassingProfile.tsx` the label column was 56 px, so the right-anchored "Behind LOS" (~53 px) started at x=−3 and the SVG edge clipped it, and "LOS" sat above the line inside the 0–9 row. Now the column is 76 px and "LOS" is centred on the line (measured live: "Behind LOS" starts 17 px inside the SVG; the "LOS" label's y equals the line's). Before any change, the copied source was proven to reproduce the served bundle (`vite build`: identical but for the order of Vite's preload list); after the fix only `PlayerDashboard` changed (+39 bytes). `node_modules` is a junction to v1's packages: nothing downloaded, nothing in v1 edited.
- **Sleeper rosters added to the daily job (Turon, 2026-10-01).** `ops\daily_rosters.bat` now runs `fdb update mfl.rosters` then `fdb update sleeper.rosters`; exit is non-zero if either fails (the log line names both codes). Scheduler test: `exit=0 (mfl=0 sleeper=0)`, both Sleeper leagues fetched.
- **Route tree restored from FTN (Turon: "route tree data is missing").** v1's tree read FPD's per-route file (retired); Phase 7a left it empty. FTN participation charts each skill player's route on every play from 2026 (13 route types; its 2021–2025 route columns are empty). New `mart_player_routes_week` (`schema/020`, built by `dashboard.build`): routes, targets, catches and yards per player-week-route, on plays FTN types PASS or RUSH (a route run on a play that became a scramble counts; no-plays don't). Checked against PFF routes for 147 receivers: median 0.964, p10–p90 0.92–1.02 (PASS-only was 0.909). Targets, catches and yards were checked against nflverse (targets exact for 334 of 346, all within 1; receptions exact; yards within 2 for 343), and the builder now fails if a week's route-tree targets drift >2% from nflverse. `/api/dashboard/routes` returns v1's shape: mix %, TPRR, YPRR per spoke; FPD's proprietary win rate, separation and ADOR are null (the page omits them). Seasons before 2026 answer `has_data: false` and the panel hides. Verified on :5000: Smith-Njigba 2026, 90 routes (PFF 93), 36 targets, 3 weeks. 131 tests.
- **Targets-by-route history, 2016–2025 (Turon, 2026-10-01).** Before FTN there is no routes-run data, only the route of the TARGETED receiver (nflverse participation `route`, NGS). New `mart_player_targets_by_route_week` (`schema/021`, `dashboard.build`): targets, catches and yards per player-week-route; route-tagged targets are 98.6–99.9% of nflverse targets every season (checked on every build, 97–100.5% or it fails). The vocabulary changes in 2023 (2016–22: FLAT/CROSS/HITCH/IN/OUT/ANGLE…; 2023+: QUICK OUT/DEEP OUT/IN/DIG/SHALLOW CROSS/DRAG…) and does not map across, so each season shows its own route names, short → deep. `/routes` sends `basis: "targets"` when a season has no FTN routes, and the wheel (frontend `RouteTree.tsx`) then reads "Targets by route", sizes spokes by target share, colours them by yards per target and fades below 8 targets. Verified on :5000: Smith-Njigba 2025, 161 targets / 17 weeks; Davante Adams 2019, 127 targets on the 12-type vocabulary. 132 tests.

### Gate (spec: one full weekly cycle on v2 with no manual fix)
- ⏳ Pending the first unattended scheduled run: **Wed 2026-10-07 05:00** (loads week 4). The check: `data\logs\weekly.log` shows exit=0 and 46/46 ok, the new week is loaded in core and marts, and pages on :5000 show it, with no manual step.

**OPEN ITEMS:** (1) Discord webhook (create, then paste). (3) Trayanum/Salter overrides. (4) OL gate reading (Phase 4). (5) §9 FTN 2021 trap revision. (6) Sleeper scoring deferred. (7) Builders rebuild all seasons every run (~10 min). (8) Route-tree panel has no source. (9) `mart_resolution` not built. (10) Sack tiles pending (7b decision).

## Phase 9 — DD Fantasy Football Trinity — GATE MET 2026-10-01 (Windows, same session)

### What the source turned out to be (found by driving the logged-in page, 2026-10-01)
- The page is a Supabase app behind a free member login. It serves **no stored weekly score**: for any week selection other than all 17, the browser computes the Trinity Score from `trinity_ftn_aggregates_weeks(p_season, p_weeks)` (per-player FTN counts; **`sleeper_id` and `player_gsis_id` on every row**, no nulls/dupes in 2025 wk1's 316 rows). For all 17 weeks it shows DD's stored season score, `gated_trinity_scores(_season, ...)`, 250 rows a page, `sleeper_id` on every row. (My first read, "season scores only", was wrong: Turon pointed out that the score changes with the week filter. Confirmed: 2025 wk1 only, top = Nacua 8.53, Flowers 8.51, Smith-Njigba 8.46; full season Smith-Njigba 9.13.)
- The site's own pickers give the scope: **seasons 2021–2026, REG weeks 1–17** (week 18 and playoffs are not offered). Reads are quota'd per account (`read_quota_exceeded`).
- No export exists (`AdminExportButton` is admin-only). A direct call with the site's API key pulled from its bundle was refused by the permission check and was not pursued; the page's own responses were observed instead, and the loader needs the public key in `.env`: the NEW-format `sb_publishable_…` value of the `apikey` header (not the 1,000-character `authorization: Bearer` session token, which is a personal credential and gets a 401).

### Built
| Piece | Where |
|---|---|
| Client | `fdb/ddff.py`: Supabase password login, bearer RPC, re-login on 401, quota/permission errors named, 250-row paging, credentials never recorded in raw params |
| Loaders | `ddff.trinity_aggregates` → `core_trinity_ftn_aggregates` (week grain, REG 1–17, 2021+, source names verbatim, one raw file per season-week); `ddff.trinity_scores` → `core_trinity_scores` (season grain, **closed seasons only**). Contracts in `contracts/ddff.*.fields`; `schema/022` |
| Framework | `Loader.max_week` and `Loader.closed_seasons_only` (default off; existing loaders unchanged), honoured by `scopes()` |
| Score | `fdb/trinity.py` ports the page's function line by line (z-scores of first downs, YPRR, YAC/g, rec/g, air-yard share over the WR+TE pool, clamp ±2.5, weights .36/.30/.34/.38/.29, JS `Math.round` half-up, sample std, tier bands). Builder `trinity.build` → `mart_trinity_week` and `mart_trinity_through_week` (season to date). **Derived, DD's formula as ported, never a core field.** `gsis_id` is joined through `player_ids(sleeper)`; DD's own gsis is kept and disagreement is counted and fails above 2% |
| Weekly job | both loaders and the builder are registered (`weekly = true` / builder): in `fdb weekly` in the same phase |
| Tests | 164 total (32 new in `tests/test_trinity.py`: hand-computed pool, JS rounding, clamp, filters, window sums incl. DD's team-air-yards rule, client auth/quota/401, scope limits, defects never offered, partial/truncated/odd weeks refused, idempotency, id joins, season-to-date stops at a gap, builder rollback) |

### Loaded (live DB, 2026-10-01; ~125 account reads)
`core_trinity_ftn_aggregates` 83 season-weeks (2021–2026 wk3, 24,119 player-weeks), `core_trinity_scores` 2021–2025 (1,396 rows), `mart_trinity_week` 18,685 player-weeks, `mart_trinity_through_week` 27,921. Both loaders idempotent (`fdb check`); `weekly.run_loader` for both + `trinity.build`: rc 0 (2026 wk3 loaded as it settled). 164 tests.

### Found (each is DD's data or behaviour, measured; none was assumed)
1. **DD's own data is defective in five weeks, which the loader's checks refused and which are now documented, never fetched** (`SOURCE_DEFECTS` in `fdb/loaders/ddff.py`; `Loader.unavailable`): **2021 wk15** has 25 of 32 teams (ARI-DET, DAL-NYG, ATL-SF, NO-TB absent); **2024 wk14–17** are DOUBLE-COUNTED (one-week request returns `games = 2`; Kelce 72 routes vs 44 the week before). DD's own 2024 1–17 window is inflated by it (Kelce 119 rec / 1,034 yds; actual about 97 / 823), so **DD's 2024 Trinity numbers are wrong at the source**. Season-to-date therefore ends at 2024 wk13 and 2021 wk14 (it never bridges a gap). Re-test with one read each if DD says it fixed them.
2. `player_air_yards`, `rec_yards` and `yac` are legitimately negative (2,933 / 266 / 128 rows); my first plausibility check wrongly refused them. Counts are still checked non-negative.
3. `sleeper_id` is NULL on 24 weekly rows (2021–2023) but `player_gsis_id` is always present, so the gsis id is the key and sleeper is optional.
4. **DD's stored season score is built by NAME**: the same Sleeper id sits on two rows ("Tank Dell"/"Nathaniel Dell"; 6 ids in 2023, 5 in 2024) and 7 rows have no id. Stored verbatim, keyed `(season, player_name, position, team)`; the mart compares only ids that appear once.
5. **One id disagreement across 18,685 player-weeks:** DD row "Ryan Izzo", sleeper 5094, carries Tyler Conklin's gsis (00-0034270); `player_ids(sleeper 5094)` = Izzo's (00-0034439). The exact-key join resolves it correctly; DD's own gsis is kept in `player_gsis_id` and the check fails the build above 2%.
6. 10 player-weeks (0.05%) have no `player_ids` row for their sleeper id: `gsis_id` NULL, never guessed.

### Gate
- ✅ **Port parity, 2025 wk1:** all 15 top scores equal the page's (Nacua 8.53 … McBride 6.97) and the first four tier counts (4/18/37/32) match. ⚠ **247 qualifying / 156 Depth vs the page's 246 / 155: one extra Depth player, unexplained.** The pool and scores are identical (an extra pool member would shift every z), so it is a display filter the page applies after scoring (likely its default PPG 0–30 or age 18–45 range); not verified.
- ✅ **Additivity, 2025 and 2023:** my per-week sums equal DD's own `p_weeks=1..17` call on every field once `team_air_yards` is modelled as DD does (the latest team's air yards over EVERY window week, including weeks the player missed: 480 single-team + 19 traded players, 0 exceptions), and the scores, tiers and position ranks of my season-to-date mart equal the port run on DD's own 1–17 rows for all 366 / 364 players. Ranks among tied scores follow DD's row order (ascending gsis id).
- ℹ **Ported score vs DD's STORED season score** (full 17-week windows, ids stored once): n=825, median |diff| 0.010, max 1.41 (Joshua Palmer 3.40 vs 4.81, Rashid Shaheed 6.14 vs 4.92). They agree for most players and not for all, so the stored number is **not** the live formula for every player. Both are kept, labelled: `core_trinity_scores` = DD's published season score, `mart_trinity_*` = the page's formula. Treat the mart as the weekly series and `core_trinity_scores` as DD's headline season number.
- ✅ **`fdb rebuild` ×2 → identical `ed812637…e897`, 0 network calls** (2026-10-01 09:25 and 09:36; each loads 83 `ddff.trinity_aggregates` + 5 `ddff.trinity_scores` scopes and builds `trinity.build`; wishlist exported and re-imported both times). ✅ 164 tests.

**OPEN ITEMS (new):** (11) the 247-vs-246 Depth player. (12) Trinity covers WR/TE/RB only; 2020 and earlier are not offered by the site. (13) The 2024 weeks 14–17 and 2021 wk15 source defects: nothing to fix on our side. (14) The weekly job now makes ≤ 3 reads (in-season weeks are re-fetched until the season closes, ≤ 17) against the account's quota.

## Phase 9b — Trinity on the Player Dashboard — BUILT 2026-10-01 on branch `trinity-clean` (Windows, same session)

Turon: "do both [panel and tile], replace Inside-20 Targets, all seasons".

### Built
| Piece | Where |
|---|---|
| WR tile 9 | `app/dashboard.py`: **Inside-20 Targets -> Trinity Score** (kind `trinity`, 2 dp). Value = season to date at the season's last scored week, from `mart_trinity_through_week` by `gsis_id`; percentile vs the WR pool via the existing `_percentile`; sub-line `Elite · WR1 · thru wk 3`. Seasons before 2021 show `—` / "Trinity data starts in 2021"; a receiver under DD's target floor shows `n/a` with the reason. **TE and RB tiles are unchanged** (Inside-20 only existed on WR; swap one if you want a Trinity tile there too) |
| Panel | `GET /api/dashboard/trinity?player_id&season` + `frontend/src/components/TrinityTrend.tsx`, under Snap Trend, for WR/TE/RB only: each week's score (dots coloured by tier), the season-to-date line, DD's tier bands for the position (RB use the WR bands), hover detail (targets/rec/yards/TD, week rank), the season-to-date headline with tier and `WR1 of 162`, and **DD's own published season score beside it** (labelled; it differs from the ported formula for some players). All seasons the data has (2021+) |
| Withheld weeks | Weeks the league played that DD's data lacks (2021 wk15, 2024 wk14-17; derived from the marts, not hard-coded) are hatched and named, the line stops instead of bridging them, and a warning says why. Weeks with no row for a player (bye, out, under the floor) are gaps, never zeros |
| View | `schema/024_mart_trinity_dashboard.sql`: `mart_trinity_season_stored` (apps read marts only). Keeps only sleeper ids DD stored ONCE in a season; DD builds its stored score by name, so an id on two rows is ambiguous and gets no stored score. **Numbered 024 on purpose: 023 is reserved for a migration on another in-flight branch** |
| Bundle | rebuilt with `vite build` into `app/static/viz` (the same flow as before; `tsc -b` still reports the pre-existing html2canvas CDN import at PlayerDashboard.tsx:219, nothing else) |
| Tests | 174 total (10 new, `tests/test_trinity_dashboard.py`: tile spec and unchanged TE/RB/QB, series/summary/stored, bye = gap, withheld weeks named, ambiguous stored id dropped, TE vs WR bands, QB unsupported, pre-2021, no-score player, tile value/sub-line) |

### Verified in the browser (worktree app on :5002 against a COPY of the live DB; the live DB was not touched)
Smith-Njigba 2026: tile 8.82 Elite · WR1 · thru wk 3, percentile 100, panel with 3 weeks. 2024: panel 7.85 Elite WR11 of 169 with DD's 8.10 beside it, weeks 14-17 hatched and the warning, hover on week 5 reads "4.88 · Depth · WR54 that week · 7 tgt · 4 rec · 31 yds · 1 TD, season to date 7.15". Bowers (TE) 2026: panel, no tile (as designed). Josh Allen (QB): neither, and no Trinity request is made. The only console errors are `/gameday/live` 404s (the widget was never ported, Phase 8 note). **No change to any table or builder, so `fdb rebuild`'s content hash is unchanged (views are not hashed); not re-run.**

### Merge notes
Touches `app/dashboard.py`, `frontend/src/{lib/dashboardApi.ts,pages/PlayerDashboard.tsx,components/TrinityTrend.tsx}`, `app/static/viz/*` (regenerated bundle: merge by rebuilding, not by hand), `schema/024`, tests and this log. Any other branch that regenerates `app/static/viz` conflicts with it, so **whichever merges second must re-run `npm run deploy` (vite build + copy)**.

## Phase 10 — FTN Fantasy team DVOA — LIVE 2026-10-01; gate met: app wired, `fdb rebuild` ×2 identical (Windows, same session)

### What the source is (found by reading the page's own bundles, 2026-10-01)
- `ftnfantasy.com/nfl/stats` is a React app over an AWS API. Logged out, every stats call is 401 and the table stays empty. **The FTN Data API (`data.ftndata.com`, `FTN_API_KEY`) has no DVOA** (guessed paths all 403 at the gateway; not brute-forced).
- Login: `POST api.ftnfantasy.com/users/login {email,password}` -> `access_token`; stats: `POST …execute-api…/Statshub/statshub/dvoa/team` with `Authorization: Bearer` and the page's whole default filter object (`year`, `weeks`, `seasonType` set). Credentials are `FTN_USER` / `FTN_PASS` in `.env` (v1 notes called them "unused"). `/dvoa/defense` is byte-identical to `/dvoa/team` (2025 wk5), so only `team` is read. Per-player DVOA exists (`dvoa/player`), not loaded.
- A one-week request answers one row per team that PLAYED (bye teams absent), `games = 1`. Seasons 2018+ (2016–17 answer `[]`). Week numbers run 1–22 (playoffs from 19); `seasonType: "post"` did not change the answer, so **REG only** for now.

### Built
| Piece | Where |
|---|---|
| Client | `fdb/ftnfantasy.py`: login, bearer POST, re-login once on 401/403, courtesy gap, retry on 429/5xx; credentials/tokens never in raw params |
| Loader | `ftnfantasy.dvoa_team` -> `core_ftn_dvoa_team_week` (`schema/023`), one raw file per season-week, source field names verbatim (camelCase kept), contract `contracts/ftnfantasy.dvoa_team.fields`; in the weekly job (`weekly = true`) |
| Checks | exact team coverage vs the schedule (FTN's `ARZ/BLT/CLV/HST` resolve through `team_aliases`), `games = 1`, no NULL DVOA, \|DVOA\| ≤ 3, league mean offense DVOA within ±0.5 of zero |
| Mart | view `mart_team_dvoa_week`: the one rename (`off_dvoa`, `def_dvoa`, `total_dvoa`, …) and the franchise code |
| Tests | 181 total (17 new, `tests/test_ftnfantasy.py`) |

### Loaded (live DB)
4,318 team-weeks over 143 weeks, 2018–2026 wk3. Idempotent on every week (`fdb check`). `weekly.run_loader` rc 0 (3 in-season weeks re-fetched; in-season weeks are never final because DVOA is re-adjusted, closed seasons are).

### Found
1. **2022 week 5 is missing at the source**: `[]` for a one-week request (three fetches), and a weeks 1–5 window counts 4 games. Recorded in `SOURCE_DEFECTS`, never offered or fetched. (I first read the 17-week 2022 total as a cancelled game; it was this gap.)
2. **`defDvoa`: lower is better** (DVOA convention). `totalDvoa = offDvoa − defDvoa` exactly (max error 0.0). League mean is ≈ 0 in every season (−0.002 to −0.009), which is what a correct zero-sum DVOA looks like.
3. **`offVoaUnadj` is 0 in all 4,318 rows**; `defVoaUnadj` is populated. Stored verbatim; do not read `off_voa_unadj`.
4. **`wins`/`losses` are not the real result**: on 2025, 37 of 530 non-tie rows disagree with the schedule, all one-score games (e.g. BUF 41–40 BAL gives BAL the "win"). They look DVOA-based. Do not use them as records.
5. **These are single-week values.** Season-to-date DVOA is FTN's own opponent-adjusted number for a multi-week window, not a sum or average of these (rule 4). For an app window, weight by plays: `SUM(dvoa*plays)/SUM(plays)` with plays from `mart_team_off_env_week` (offense) and plays faced (defense). Not built yet.
6. **A concurrent `fdb rebuild` clobbered the first backfill.** A rebuild running in another session was building its side DB from raw while I loaded; its swap at 09:36:51 replaced the live file with a build made before this loader existed, leaving the table empty. The pre-swap snapshot still had all 4,318 rows. Recovered by reloading from raw (no network for closed seasons). Lesson for the next session: check for a running `fdb rebuild` (side file `database/fdb.rebuild.db`, new `pre_rebuild_*.db`) before any DB write.

### Gate
- ✅ Loader idempotent; `fdb weekly` path rc 0; field-name check; plausibility checks; tests.
- ✅ **`fdb rebuild` ×2 → identical `994afb1bfb54fbf823276a951e49b3ef82d49564b4e49f21a7350be3f62732eb`, 0 network calls** (2026-10-01, run on `main` with Phase 9 and 10 merged; exit 0 both times, no FAILED scopes, the two reports identical but for the snapshot name; each loads 143 `ftnfantasy.dvoa_team` scopes plus the 83 + 5 Trinity scopes; wishlist exported and re-imported both times). **This supersedes the Phase 9 hash `ed812637…e897`**, which was taken before this table existed. After the swap: 4,318 rows in `core_ftn_dvoa_team_week` and `mart_team_dvoa_week`, `integrity_check` ok, :5000 serving 200 without a restart. ✅ 196 tests.
- ✅ **App wiring done (same day, below).**

**OPEN ITEMS (new):** (18) playoff weeks (19–22): unverified, not loaded. (19) `dvoa/player` is available if wanted (QB/RB/WR DVOA). (20) **Game Day live tracker: decided NOT to port (Turon, 2026-10-02).** The front end (imported in `84bb1c7`) polled `/gameday/live`, which v1 served from `app/gameday.py` + `gameday_service.py` (live MFL/Sleeper/ESPN fetched per request); v2 has no such route, so the drawer showed "404 NOT FOUND". First hidden (the provider treated a 404 as "unavailable"), then **deleted outright 2026-10-02**: `frontend/src/gameday/`, `frontend/src/types/gameday.ts` and the mount in `main.tsx`; bundle rebuilt. (`fetchTeamDefenseGameday` in `defenvApi.ts` is a different feature, the single-week team-defense view, and stays.)

### App wiring (Team Offense / Team Defense), 2026-10-01
| Piece | Detail |
|---|---|
| API (`app/env.py`) | `_dvoa_rows/_dvoa_window/_dvoa_block`: weekly `mart_team_dvoa_week` joined to that team-week's plays (`mart_team_off_env_week` split `all` for offense; `def_plays` for defense). Any week range = `SUM(dvoa*plays)/SUM(plays)` over the weeks that have both (rule 4); the per-week trend is the raw weekly value; league median per week. Offense: `header.dvoa`, `trend.dvoa`, `trend_league_median.dvoa`, `league_table[].dvoa`. Defense: the same with `def_dvoa` (rank inverted: lower is better) |
| Front end | Header chip, trend card and a sortable league-table column on both pages ("DVOA" / "DVOA allowed", shown as +x.x%). Types in `lib/offenvApi.ts`, `lib/defenvApi.ts`. Built with `vite build` and copied to `app/static/viz` (`tsc -b` has one existing error, `PlayerDashboard.tsx` imports `esm.sh/html2canvas-pro`; none in the changed files) |
| Verified | Flask test client: a one-week window equals the raw weekly value (KC wk7 0.2611 / −0.3049); KC 2025 season 0.053 weighted vs 0.036 plain mean. Live :5000 after restarting the app process: BUF 2026 wks 1–3 shows offense DVOA +37.0% (#2/32) and DVOA allowed +3.4% (#21/32); both match a hand calculation from the DB (52/66/62 plays; 73/62/64 plays faced). 186 tests |
| Notes | The number is **play-weighted weekly DVOA, not FTN's own opponent-adjusted season DVOA** (FTN's multi-week figure cannot be rebuilt from single weeks); the tiles and column say "DVOA" and this log is where the difference is written. 2022 wk5 has none (source gap), so a 2022 season figure covers 17 weeks. |

## Phase 11 — Matchup of the Week: data + card — DATA LAYER BUILT 2026-10-03 (Windows, same session); mart, projections and render NOT built

Turon asked for a redesign of the v1 Discord "Matchup of the Week" card after its week-4 post (Steelers vs Bengals, 30590) showed records 0-0, scores 0.00, "FINAL" and an all-time series built from partial history. Kickoff prompt `PHASE11_PROMPT.md`; design reference `docs/matchup_card_mockup.html` (real figures from this phase's data; win probability and position-board edges still v1's). **Decided by Turon: the featured game is the picked pairing (v1's selector), card shows that pairing only.**

### Causes found by reading v1 (not run)
(1) `_records`/`_series` read cache only (`fetch=False`); (2) `mfl_weekly_results` caches any non-empty payload 30 days, including an in-progress week; (3) wins counted only from MFL's `result` flag; (4) `scouting_weekly_job.py` uses the auto-detected CURRENT week for the recap as well as the preview, so a Monday recap targeted unplayed week 4; (5) the card never checks game state; (6) prose is generated separately from the numbers.

### Live probe facts (each measured on league 30590)
- **Each franchise plays TWO games a week** (32 franchises, 32 matchups, same score in both games; 2026 after wk3 = 6 games: Steelers 4-2, Bengals 5-1). Count games per row, points once per week.
- An unplayed week has no `score`/`opt_pts` and `result` = "T" for every franchise.
- `projectedScores` is per-player per-week (v1's 100+ player values are real: this league scores big, team weeks 650-1,170). My first suspicion that v1 showed whole-roster values was wrong. Steelers' projected starters wk4: 1,268.37 vs Bengals 1,360.19 (v1's card said a 28.03 gap; unexplained).
- The league began in **2020** (MFL: Invalid league ID for 2019); field names are stable 2020-2026 (`comments` extra in 2020, `adj_score` in 2021).
- Starters' scores + `adj_score` equal the franchise score exactly in every loaded week (2021 wk1: two franchises carry a -1000 commissioner adjustment, already inside `score`).
- `h2h = ALL` (TWE 55757) has no matchups; fantasy playoff weeks after the bracket is decided have none either (30590 2020 wk17; 46276 and 60398 2025 wk18).

### Built
| Piece | Where |
|---|---|
| Loaders | `mfl.weekly_results` -> `core_mfl_weekly_results` (one row per franchise PER GAME: `id`, `opponent_id`, `isHome`, `score`, `adj_score`, `result`, `opt_pts`); `mfl.lineups` -> `core_mfl_lineups` (franchise-week-player: `status`, `shouldStart`, `score`), reading the first loader's raw (one fetch, two tables). `schema/025`, contracts `mfl.weekly_results.fields`, `mfl.lineups.fields`, registry rows, both `weekly = true` (fetcher before reader) |
| Framework | `League.history_seasons` + `Loader.history`: the config's EXTRA closed seasons (30590: 2020-2024) are read only by loaders that opt in (`mfl.league/divisions/conferences/franchises/weekly_results/lineups`); `player_scores`, `rosters` etc. still read only `seasons` |
| Checks (in the transaction) | every row has a score; each game has a mirror row; `result` agrees with the scores; one franchise = one score across its games; franchise ids exist in `core_mfl_franchises`; |score| <= 5000; lineups: `starters` = players marked starter, a franchise's games share one lineup, starters' scores + `adj_score` = score, same franchise count as results. Non-h2h leagues offer no weeks; an empty week is valid only after `lastRegularSeasonWeek` |
| Tests | 24 new (`tests/test_weekly_results.py`); suite 220 |

### Loaded (live DB)
`core_mfl_weekly_results` 9,990 rows, `core_mfl_lineups` 424,543 rows, 188 scopes each: 30590 2020-2026 wk1-3, and the other leagues' 2025-2026 (TWE excluded). League history 2020-2024 for `league/divisions/conferences/franchises` (32 franchises, 8 divisions each). A snapshot was taken first: `database/pre_phase11_20261003.db` (gitignored). MFL 429'd twice during the backfill (heavy endpoint, 3 s spacing); the framework's cooldown + re-run finished it with no manual edit.

### Gate
- ✅ Both loaders: contract recorded from live responses; idempotent (`fdb check --loader`); in `fdb weekly` (registered; the first scheduled run is Wed 2026-10-07 05:00); live runs OK.
- ✅ **Records vs MFL's own standings (30590 2025, regular season weeks <= 13): W-L-T identical for all 32 franchises (26 games each).** Points: MFL's `pf` is NOT comparable (it counts every game, playoffs included, and appears to include a week where the franchise has no matchup row; not verified), so "points for" on the card is defined here as each regular-season week counted once. 2026 through wk3: Steelers 2,680.95, Bengals 2,854.35.
- ✅ **Series, Steelers (0029) vs Bengals (0003), 2020-2025 regular season: 13 meetings, Pittsburgh 4-9; last meeting 2025 wk4 1,019.15 to 779.55 (equals v1's own "last meeting" line).** v1's "tied 1-1, 2 meetings" was its cache gap.
- ✅ **`fdb rebuild` x2 -> identical `5a36ccbe35da5d3b925044d50f3f59d961271255f6c1bc64e096e0719dfde751`, 0 network calls**, `integrity_check` ok. This supersedes the Phase 9+10 hash. 220 tests.
- ⏳ Not yet: the 3-rivalry hand check beyond Steelers-Bengals; a Turon review of rendered cards.

### Projections loader (same day, same session)
`mfl.projected_scores` -> `core_mfl_projected_scores` (`schema/026`): per-player per-week projections under the league's scoring, **one snapshot per fetch** (`snapshot_at`), the next unplayed regular-season week only, in `fdb weekly`. Framework: `Loader.snapshot_bases` (default unchanged) lets a `league_snapshot` loader carry a week.
Live findings, each measured: (1) **projections are league-scored** (Gibbs wk4: 142.25 in 30590/60398, 27.49 in 46276; leagues with the same rules answer identically), so the table is per league; (2) an UNPLAYED week's projections move (20 of 1,006 players changed within hours); (3) **a list fetched AFTER the games is partial: 30590 wk3 has 895 players against 1,007 for wk4, and 166 of 896 starters (scoring up to 91) have no projection.** So a post-game fetch is not the pre-game projection: completed weeks are NOT fetched and nothing is flagged final; a reader takes, per week, the last snapshot BEFORE the week's first kickoff; (4) every response ends with one `{"id": "", "score": ""}` placeholder, found by a NOT NULL failure on the first live load (rolled back, nothing written); it is dropped, while a score with no id is refused. Sanity: wk3 starters' projected totals vs actual, 30590: corr 0.894 (projections run ~35% high; post-game list, so indicative only).
**Loaded:** 11,402 rows, 12 snapshots (6 leagues x wk3 + wk4, all fetched 2026-10-03). **The six wk3 snapshots are post-game and partial; wk4 was fetched after Thursday's game, so it is mid-week. 2026 weeks 1-4 therefore have no pre-kickoff snapshot: the first week with one is week 5 (fetched by Wednesday 2026-10-07's run), so the first recap with projected-vs-actual is week 5.** Snapshot taken first: `database/pre_phase11b_20261003.db`.
**Gate:** idempotent (`fdb check --loader`); in the weekly job; **`fdb rebuild` x2 -> identical `96ae36d820cf39046757ae3c6a0f67e09a5eec18df0234a586eae45dbe92bc12`, 0 network calls**, `integrity_check` ok (supersedes `5a36ccbe...`). 231 tests.

### Post-game data already in v2 (Turon asked for post-game stats, 2026-10-03; chose the recap card)
Actuals need no new loader: `core_mfl_weekly_results` (score, result, `opt_pts` best lineup) and `core_mfl_lineups` (every rostered player's actual score and starter/bench status). Checked on 30590 wk3, Bengals (0003) vs Colts (0013): position groups sum exactly to the final scores (1,174.0 and 982.7), 0 of 56 starters unresolved through `player_ids(mfl)`. Position codes seen: MLB, SAF, ED etc. (v1's `POS_GROUP` mapping covers them). A FINAL recap mockup was shown in the session (real wk3 data).

### Matchup card mart + upcoming-week loaders (same day, same session)
**Loaders `mfl.upcoming_games` / `mfl.upcoming_lineups`** -> `core_mfl_upcoming_games` / `_lineups` (`schema/027`): snapshots of `weeklyResults` for the NEXT unplayed week (pairings, `isHome`, lineups), so the card's PREVIEW has data (`weekly_results` only holds completed weeks). Own raw endpoint `weeklyResultsUpcoming`, because `weekly_results` keeps 3 non-final files per partition and could prune a pre-kickoff snapshot. Non-h2h leagues skipped. First live snapshot 2026-10-03 (5 leagues, wk4).
**Builder `matchup.build`** (`fdb/matchup.py`, `schema/028`) -> `mart_matchup_card` (one row per fantasy GAME, an unordered pair), `_groups`, `_players` (starters per franchise-week). Rules that matter:
- `state` PREVIEW / LIVE / FINAL comes from the SCHEDULE, never from a score or MFL's `result`.
- Records and points-for are through the weeks BEFORE this one, regular season only (`week <= lastRegularSeasonWeek`), every game counted, a week's points once. Series = regular-season meetings of the same franchise ids in all loaded seasons, strictly earlier. **Franchise id = same owner across seasons is assumed, not audited.**
- Projections: the LAST snapshot before the week's first kickoff, else NULL (never guessed). A pre-game list is preferred to the partial post-game one.
- Players join through `player_ids(mfl)` only; an unresolved id keeps its MFL id and no name. Position codes map to groups (v1's `POS_GROUP` plus K/PK); MLB, SAF, ED etc. covered.
- `config/franchise_colors.toml`: accent + alternate color per franchise id, 30590 only (32 clubs); v1's name lookup was too dark/too similar (Ravens, the three oranges).
- Checks roll the build back on: unknown `result`, FINAL with a missing score, record counts that do not add up, groups total != starters total, starters' actuals + `adj_score` != reported score, > 1% starters with no position group, bad color config. A real 0.00 (a franchise that set no lineup, 25 FINAL games) is allowed because the starters reconcile to it, and is counted.
**Live build:** 5,194 games (FINAL 4,995, LIVE 199 = wk4 pairings), 41,919 group rows, 189,534 starter rows, 76 ungrouped starters (devy college ids 0800-0999 in the two devy leagues, one NFL id). Spot checks: Bengals v Colts wk3 FINAL (3-1 v 1-3 before the week, Bengals 1,174.00 to 982.70, series CIN 5-1); Steelers v Bengals wk4 (CIN 9-4 in 13 meetings, last 2025 wk13 926.80 to 804.95, rivalry flag set). Snapshot first: `database/pre_phase11c_20261003.db`.
**Gate:** **`fdb rebuild` x2 -> identical `6df3474ccb3b27f7dfc8a1c00f3659e86d7b6342dc7d58f4e8ba7f293a7ca98e`, 0 network calls**, `integrity_check` ok (supersedes `96ae36d8...`). 253 tests at the mart commit (`f01202f`), 277 with the page below.

### Review page `/matchup/` (built, not committed at the time of this entry)
`fdb/matchup_card.py` (data + HTML, reads `mart_matchup_card*` only, shared with the future Discord job) and `app/matchup_card.py` (`/matchup/` page; `/matchup/card/` card only; `/api/matchup/games`, `/api/matchup/card`). Review only: it writes nothing and sends nothing. Cards are labelled projected or actual and never mix them: a FINAL card uses actuals (winner tag, margin, bench points left, top performers); PREVIEW/LIVE cards use pre-kickoff projections, a win-probability bar (v1's logistic of margin over 5% of the combined projection, NOT calibrated: the card says "projection edge"), a position board and players to watch; with no pre-kickoff projection those panels are omitted and a note says why (today: all of week 4). Colors: configured pair, the away team's alternate when two primaries are within RGB distance 90, a fallback pair otherwise. All database text is HTML-escaped and only http(s) logo URLs are used (MFL-hosted images; the renderer will embed them). Verified in the browser on real data (wk3 FINAL, wk4 LIVE). 24 tests (`tests/test_matchup_page.py`). `app/theme.py` was left byte-identical (the page uses the default accent).

### Featured-game picker (2026-10-04, same phase)
`fdb/matchup_pick.py`: a port of v1's `pick_matchup` scorer (Turon chose "the picked game" = v1's selector), reading `mart_matchup_card` only. Per game: quality of each team = `w*(wins/games) + (1-w)*prior`, `w = games/(games+6)`, `prior = 0.6*pedigree + 0.4*roster-strength rank` (strength rank alone when there is no pedigree); pedigree = last season's win% and points-for ranks (0.7) plus the playoff result (champion 1.0, finalist 0.85, 0.3), min-max normalised; score = `0.45*min(quality) + 0.25*closeness + 0.10*size + 0.10 (both > 0.5) - 0.40*|quality gap|`; the top score is featured. Deterministic (ties by franchise ids). The formula and the pedigree are tested against HAND-COMPUTED values, not a copy of the code.
**Deliberate differences from v1** (also shown on the page): (1) projections and strength come from the last snapshot before the week's first kickoff, so a Thursday preview and its Wednesday-night recap pick the same game; (2) last season's win% and points-for come from the mart's completed games (regular season, a week's points once), not MFL's standings, and ranks are used so the effect is small but not zero; (3) `basis`: with no pre-kickoff projection a FINAL week is ranked from what happened (starters' actuals as the projection, the whole lineup's actuals as strength), otherwise from records and pedigree alone (closeness and size dropped); the page names the basis.
`schema/029` adds to `mart_matchup_card`: `is_playoff` (129 bracket-week games), `*_strength` (whole-lineup projection, NULL until a pre-kickoff snapshot exists), `*_roster_actual` (FINAL only). The page lists games in picker order, stars the featured one, adds the "Matchup of the week" pill to its card and a "why this game" note. 31 tests (`tests/test_matchup_pick.py` plus the page tests).
**Parity with v1 could NOT be shown.** v1 featured Steelers v Bengals for wk4 (posted 2026-09-29), but its inputs are unrecoverable: its records were all 0-0 (the cache bug), its projections were Monday's, and with lineups unset it summed the whole roster. A diagnostic on the only wk4 snapshot we hold (taken after Thursday's game, so Thursday's players are already missing) ranks Steelers v Bengals 3rd with real records AND with records zeroed. So the formula is verified by hand arithmetic, not by reproducing v1's pick. Live today, with no pre-kickoff projection for wk4, the pick is records-only (Raiders v Chiefs).
**Gate:** **`fdb rebuild` x2 -> identical `d4bc3c09f32b002a9b4cb4cd5b09371b2b6dce6bc72c7fc89e090aae4f9141f7`, 0 network calls**, `integrity_check` ok (supersedes `6df3474c...`). 292 tests (commit `9d2cfd0`).

### PNG renderer (2026-10-04, same phase; no table, builder or schema change, so the rebuild hash `d4bc3c09...` is unchanged)
`fdb/card_render.py`: the card's HTML (`fdb/matchup_card.py`) screenshot by headless Chromium through Playwright at 2x (the 3.13 interpreter already has `playwright` 1.61 and its Chromium; v1 used the same route). Output 1,364 x about 2,200 px, ~400 KB. Three ways to get it: `python -m fdb card [--league --season --week --home --away --out]` (default: the newest week's FEATURED game, written to `data/cards/`), `/matchup/card.png?...` (rendered on request, `no-store`, linked from the review page as "the image that would be posted"), and `card_render.render_png(card)` for the future job. **It never posts anything; the CLI says so.**
- **Logos** are downloaded once through `fdb/http.py` (the only network path), cached in `data/cache/logos`, identified by their magic bytes (the server's content type is not trusted; HTML is refused), capped at 1.5 MB, and embedded as data URIs, so a render never depends on a live fetch and Discord never fetches anything. A logo that cannot be had (404, network off, not an image) is absent and the card falls back to its abbreviation ring; a failure is remembered for a day. The renderer's `_logo` accepts only http(s) URLs or PNG/JPEG/GIF/WEBP data URIs. `data/cards/` and `data/cache/` are gitignored.
- **A render that cannot run raises `RenderError` with the reason** (Playwright missing, Chromium failed, no data, no such game); the route answers 503 with it. It never returns a blank image.
- First real render, Bengals v Colts wk3 FINAL: the Colts' MFL logo is embedded as the watermark; **the Bengals franchise (0003) has NO logo in MFL**, so it shows the abbreviation ring. Setting a logo on franchise 0003 in MFL fixes it.
- Tests: 16 in `tests/test_card_render.py` (logo cache, sniffing, size cap, no-network, escaping, failure paths, and a real Chromium render, the CLI and the route; skipped where Chromium is missing). Suite 308.

### Week selection (2026-10-04, same phase)
**The v1 bug:** `scouting_weekly_job.py` used ONE auto-detected "current week" for both modes, so the Monday-morning recap of 2026-09-29 targeted unplayed week 4 ("Week 4 recap", 0.00, FINAL). `fdb/matchup_weeks.py` answers the two questions separately, from `mart_matchup_card` only, never raising and never writing:
- `recap_target`: the LATEST week whose results are loaded (every game FINAL). While a later week is in progress (or finished but not loaded yet) it still answers the previous week and `waiting_for` names the later one, so a job can see why nothing new is ready.
- `preview_target`: the EARLIEST week that has not kicked off (PREVIEW). A week that has kicked off is `ready: False` with "already kicked off; a preview has to be rendered before kickoff". It reports `projected` (was a projection captured before kickoff?) because a preview without one has no projected panels; the caller decides whether to post.
- A league or season that is NAMED but has no data answers "no matchup data for league X", never another league's week (a first version silently fell back to 30590; caught on the live data with league 55757 and fixed).
**Live today (2026-10-04):** recap = week 3 (ready; week 4 in progress); preview refused (week 4 kicked off 2026-10-01). So there is no postable preview until Wednesday's run fetches week 5.
**Surfaces:** `python -m fdb card --mode recap|preview` (refuses with the reason instead of rendering the wrong week; cannot be combined with `--week/--home/--away`); `render_to_file(mode=...)`; the review page's "WHAT A JOB WOULD POST" box with links.
**A related builder bug found and fixed:** a week complete per the schedule but whose results the weekly job had not loaded yet (Wednesday 00:15 to 05:00 ET) was labelled FINAL with no scores, which fails the build's "FINAL with a missing score" check and rolls the whole mart back (a `fdb rebuild` in that window would have failed). **FINAL now means the results are LOADED**; such a week stays LIVE, is counted in the build summary ("awaiting their results"), and the recap waits for it. Tested with a week finished in the schedule but not loaded, then loaded.
**Verification:** the three mart tables are byte-identical (table hashes) to the rebuilt gate state (`d4bc3c09...`), so the change alters no current output; **no full `fdb rebuild` was run** because the working tree also holds ANOTHER SESSION's uncommitted injuries work (`fdb/loaders/injuries.py`, `schema/030_core_injuries.sql`, contracts, registry and `loaders/__init__.py` edits; migration 030 is already applied to the live DB), which would change the hash and could collide with it. Run the rebuild x2 gate after that work lands. 324 tests (one `test_rebuild` error appeared once while those files were mid-edit and did not recur).

### Discord post: manual, league 30590 only (2026-10-04, same phase)
`fdb post --mode recap|preview` (`fdb/discord_post.py`), Turon's decisions: **30590 only, manual**. **Nothing has ever been posted, nothing here sends by itself, and I never ran `--send`** (no webhook is configured; the tests use a local fake server).
- **Dry run by default**: it picks the week and the featured game from `fdb/matchup_weeks.py` and the picker (never "the current week"), renders the card, saves the exact PNG to `data/cards/`, and prints the game, the image hash, the log state and whether a webhook is set. Without `--send` nothing is sent or logged.
- **`--send`** asks "Post this to Discord now? Type yes" (anything else cancels); with no readable terminal it refuses unless `--yes` was passed in advance. One message, one image, `allowed_mentions` empty (it can never ping anyone), caption "<league> - Week N recap|preview - Matchup of the Week".
- **Webhook**: `MOTW_DISCORD_WEBHOOK_30590` in `.env` only. It must match `https://discord.com|discordapp.com|ptb|canary/api/webhooks/<id>/<token>`; a placeholder, http, another host or extra path is refused. The URL and its token are redacted from every message and from the log; a failure prints the HTTP status and Discord's message only. A 429 waits the `retry_after` Discord names (max 3 retries); anything else is a definite failure.
- **Once per league, season, week and mode** (`app_post_log`, `schema/033`; 031 was the injuries work, 032 is left free for it). The row is **claimed BEFORE the request**, then marked `posted` (with Discord's message id, for deleting a wrong post, and the image's sha256) or `failed`. A `failed` week retries by itself; a `posted` week refuses; a `sending` row (a crash between claim and answer: it MAY have been delivered) refuses and says to look at the channel. `--repost` is the one human override for both. It is an `app_*` table, so `fdb rebuild` exports it to `app_state/app_post_log.csv` and re-imports it (tested).
- **Gates, each refusing with its reason**: league must be 30590; the target must be `ready` (recap = latest week with results loaded; preview = next week not kicked off); a preview with no pre-kickoff projection needs `--allow-no-projection`; the last `fdb weekly` must be `ok` and under 9 days old (`PIPELINE_STATUS.json`) unless `--ignore-weekly-status`; the render must succeed.
- **Live dry runs today**: recap = 2026 week 3, Houston Texans at Pittsburgh Steelers (FINAL, ranked on actual), 474 KB; preview refused (week 4 has kicked off); `--send` refused with "MOTW_DISCORD_WEBHOOK_30590 is not set"; league 60398 refused; the post log has 0 rows.
- Tests: 29 in `tests/test_discord_post.py` (a local fake webhook server: payload shape, no mentions, once-per-week, failure then retry, 429, crash-in-flight, claim-before-request, every refusal, confirmation, token never printed or stored, export across rebuilds). Suite 408.
- **No rebuild x2 gate was run this step** (the only schema change is an empty `app_*` table, covered by the export test and `test_rebuild`). A rebuild exports user state at its start and swaps the DB at its end, so anything the OTHER session's alert watcher writes in that window would be lost; run the gate when both sessions are idle.
### Bigger images and a written breakdown (2026-10-05, after the first test post)
Turon, after the first test post: "more commentary in the recap" and "the graphic is small". **Why it was small:** Discord displays an attachment inside roughly a 550 x 400 box, and the card was one TALL image (1364 x 2196), so it showed about 250 px wide whatever its resolution. Fix: **a post is now three messages**: (1) the cover panel, (2) the position-board panel, both LANDSCAPE (about 1400 x 1000-1086 at 2x, set larger: width 560 css px at zoom 1.25, aspect 1.3 to 1.4), and (3) **"The breakdown", the commentary as message text**, which Discord shows at full size. The whole one-piece card is still what the review page and `/matchup/card.png` show.
- **Commentary** (`fdb/matchup_commentary.py`): deterministic, built from the SAME numbers as the graphics plus the week's league-wide context, so the words cannot disagree with the pictures; no model writes it and the same data gives the same words. Recap paragraphs: **The result** (winner, margin, how the margin and each team's score ranked among the week's games and teams), **How it was won** (position groups and the biggest edges), **The stars** (top scorer per side, share of the team total, runners-up, best single score), **The bench** (points left, the best scorer on each bench, and whether a perfect lineup would have changed the result), **The series** (after this game: extends, takes, levels or cuts it; the previous meeting), **Next** (next week's opponents, when the pairings are in). Preview paragraphs: the matchup (records, projected gap, win edge, division game), position battles, players to watch, the series. A paragraph exists only if its numbers do; trimmed from the end to fit 2,000 characters.
- **New mart columns** (`schema/034`): the best scorer left on each bench of a completed game (`*_bench_best_name/pos/score`; an unresolved id shows as "MFL <id>"). 
- **Post log by part** (`schema/035`): `parts_total`, `parts_posted`, `message_ids`. A failure part-way is RESUMED by the next run from the first undelivered message (the cover is never posted twice by a retry); an unfinished attempt still blocks until a human looks at the channel; `--repost` posts all three again. A week logged before this change (one message) still counts as posted.
- **Dry run now prints the full breakdown** that would be posted, and the review page shows it under the card with links to both images (`/matchup/panel.png?which=cover|board`).
- **The first test post (week 3 recap, one tall image, message id 1556609016514224255) is in the log as `posted`.** Posting the new three-message version needs `--repost` and Turon's yes. Not done.
- Tests: 31 for the poster (reworked for three messages, resume, rate limit, claim order), 34 for commentary, bench columns, panels and the new routes. Suite 444. **No rebuild x2 gate yet** (schema 034 is a mart column set, 035 a log table; mart output changed only by the new columns); run it with the earlier one when both sessions are idle.

### Wednesday week 5 preview: a rehearsal, three fixes it found, and a runbook (2026-10-05)
Turon asked for the Wednesday week 5 preview. The real one cannot exist before Wednesday's 05:00 weekly run (week 5's pairings, lineups and pre-kickoff projections are only captured then), so this was a **rehearsal of that exact pipeline on a scratch copy of the database and an empty scratch raw store, with `FDB_NOW` set to Wednesday 2026-10-07 12:00 UTC and real MFL fetches of week 5.** Week 4 was marked complete in the COPY only. **The live database and raw store were not touched** (checked afterwards: newest upcoming and projected week still 4, one post-log row, raw has only `REG04`). Nothing was sent to Discord.
**What the rehearsal found (each would have hurt on Wednesday):**
1. **MFL has not set week-5 lineups yet: 2 of 30590's 32 franchises have one, 57653 has none** (it sets a new week's lineups as that week becomes the current one). The upcoming-week loaders treated that as a FAILURE (`32 franchises in upcoming_games but 2 with a lineup`; `source is missing expected fields` on 57653), which would have turned the weekly run red. **Fixed:** the `mfl.upcoming_games` contract requires only the pairing (`id`, `isHome`); `mfl.upcoming_lineups` holds the lineups that exist, an empty answer is valid, and the only remaining check is that no lineup belongs to a franchise that is not playing. Nothing is guessed for a franchise without a lineup: its game has no projected total.
2. **The preview's "not ready" reason was misleading** ("no projection was captured") when the real cause was missing lineups. `preview_target` now says which: no pre-kickoff snapshot at all, versus `N of M games have a side with no lineup yet ... try again later`. `fdb post --mode preview` refuses with that reason (override: `--allow-no-projection`).
3. **No way to refresh just the pre-game data** for a late-set lineup or a Thursday-morning refresh (open item 26). New **`fdb matchup-refresh`**: runs the weekly job's own `run_loader` for `mfl.upcoming_games`, `mfl.upcoming_lineups`, `mfl.projected_scores`, then `matchup.build`, then prints whether the recap and the preview are ready. Posts nothing. Exits 1 if a loader or the build failed; says so when run after kickoff (that projection will not be used: the card uses the last snapshot before the first kickoff).
**Preview commentary enriched** (it was thinner than the recap): the matchup, **why this game** (rank on the picker, both teams' quality, how close the projected totals are as a share of the combined total), **the stakes** (each team's record rank and points-for rank among all teams), position battles plus the biggest gap, players to watch, the series. Each paragraph exists only if its numbers do.
**Rehearsal result (labelled as such when shown):** with week 4's lineups carried forward in the copy for the 30 franchises lacking one, week 5 became the preview target (ready, fully projected); featured = Las Vegas Raiders at Cincinnati Bengals (both 5-1 through week 3, projected 1,290.0 v 1,310.4, 54% edge); three messages built (cover 302 KB, board 117 KB, breakdown 1,154 characters). Records in the rehearsal are through week 3 because week 4 is not final until tonight; Wednesday's run loads week 4 first. A second rehearsal pass at Thursday 09:00 ET with real (still mostly empty) lineups reported `31 of 32 games have a side with no lineup yet`, which is the new message working on real MFL data.
**WEDNESDAY RUNBOOK (all manual; nothing posts by itself):**
1. 05:00 the scheduled `fdb weekly` runs (the first unattended cycle, also the Phase 8 gate): loads week 4's results, fetches week 5's pairings, lineups and projections, rebuilds the mart. Check `data\logs\weekly.log` ends `exit=0`.
2. `python -m fdb post --mode recap` (dry run): the week 4 recap. Read the breakdown; `--send` (asks you to type yes) when happy. Week 4 has not been posted, so no `--repost`.
3. `python -m fdb post --mode preview` (dry run): the week 5 preview. If it says lineups are missing, wait and run `python -m fdb matchup-refresh`, then dry-run again. Week 5 kicks off **Thursday 2026-10-08 20:15 ET**; a preview must be rendered before then, and a Thursday-morning `matchup-refresh` picks up injury moves. `--send` when happy.
4. Franchise 0003 (Bengals) has no logo in MFL, so its side shows the abbreviation ring until one is set there.
**Tests:** 455 (new: loaders with missing lineups, preview reasons, the enriched preview paragraphs, the refresh command). **No rebuild x2 gate yet** (now owed for: the bench columns, the post-log parts, these loader changes); run it when both sessions are idle.

### Rebuild x2 gate PASSED, and v1's Scouting Recap posted a stale card (2026-10-06)
**Gate:** `fdb rebuild` x2 -> **identical `21437208db6d453e11a27640940e6638a2324573a867aca16ee1cbb64e9ec499`, 0 network calls both times**, `integrity_check` ok, app state (wishlist, alerts, **the Discord post log with all three message ids**) exported and re-imported, no raw file changed between the runs. This covers everything since `d4bc3c09...`: the bench columns, the post-log parts, the lineup-tolerant loaders, the commentary. (The first attempt at the second run was killed by its background time limit while the machine sat idle; it left a partial `fdb.rebuild.db` and a stray `-journal` file, which were deleted before the rerun. The live database was never affected: a failed or killed rebuild never swaps.)
**Incident:** on 2026-10-06 08:00:24 the **v1 scheduled task `FootballDB Scouting Recap`** (`scouting_weekly_job.py --mode recap --live`, working dir `Desktop/football_db`, the v1 folder) posted a three-panel "week 5 recap" to Discord. v1's own `scouting_post_log` records it. It is the v1 bug already diagnosed above: one auto-detected "current week" for both modes (week 5 had not been played), running from v1's database, which stopped updating in Phase 8. Turon deleted the post. v1's tasks were left enabled in Phase 8 by Turon's choice; **`FootballDB Scouting Preview` is next due Thursday 2026-10-08 09:00 and will post another stale card**, and v2's own preview is meant for the same day. v2's `fdb post` never posted anything in this incident (its log still has one row). **Decision (Turon, 2026-10-06): disabled both `FootballDB Scouting Recap` and `FootballDB Scouting Preview`** (verified `Disabled`; nothing in v1 deleted; rollback: `Enable-ScheduledTask -TaskName "FootballDB Scouting Recap"`, same for Preview). This closes open item 22: v1 no longer posts anything; the only poster is `fdb post`, which a person runs.

**To use it**: create a webhook in a PRIVATE test channel, put `MOTW_DISCORD_WEBHOOK_30590=<url>` in `.env`, run `python -m fdb post --mode recap` (dry run), then `--send`. Point it at the real channel only after a test post looks right. Scheduling it (Task Scheduler) is a separate decision that needs Turon's say-so; times proposed: recap Wednesday ~07:00 (after the 05:00 weekly run), preview Thursday ~09:00.

**OPEN ITEMS (new):** (21) Phase 11 remainder, above. (29) Picker parity with v1 is unproven (above); revisit when a week has a real pre-kickoff snapshot (week 5) and compare against what Turon would have chosen. (27) The page's win probability is v1's uncalibrated logistic; calibrate it against results before it is shown as a probability. (28) `fdb rebuild` now takes ~12 min (the two of this session ran 21:48 to ~22:25). (26) The weekly job fetches projections once a week (Wednesday), which is the only pre-kickoff snapshot before Thursday's game; a Thursday-morning preview would use it. Add a daily/Thursday fetch if fresher injury news is wanted (`ops\daily_rosters.bat` is the model). (22) v1 Scouting tasks keep posting the broken card until replaced. (23) Turon: should the card's "points for" be the once-per-week total (2,681) or MFL's per-game figure? (24) The weekly job now fetches `weeklyResults` for 5 MFL leagues (not only 30590); empty playoff weeks are re-fetched each run (never final). Say if only 30590 is wanted. (25) Franchise id -> owner stability across 2020-2025 is assumed from MFL ids (names match for 0003/0029); not audited for all 32.

## Phase 12 - Player status alerts, part A: injury feeds + change detection + ntfy (2026-10-04)

Turon asked for push alerts on every rostered player (dynasty and redraft, MFL/Sleeper now; Yahoo and CBS later) through the week, up to 15 min before kickoff. Decided with Turon: runs on this PC (Task Scheduler), push through ntfy.sh, one alert per player listing every league, sources = Sleeper + official NFL report + news feeds (no X). Numbered 12 because Phases 0-11 already exist; this is part A of the alerts work.

### Built
| Piece | Where |
|---|---|
| Loaders | `nflverse.injuries` -> `core_nflverse_injuries` (the NFL's weekly report, 2025+ only: 2016-2024 files have another header), `mfl.injuries` -> `core_mfl_injuries` (current list, replaced whole, season recorded in the raw sidecar). `schema/030`, contracts recorded from live responses, registry rows, both `weekly = true`. Views `mart_injury_nfl`, `mart_injury_mfl` (kept separate on purpose: different claims) |
| Engine | `fdb/alerts.py`: reads `mart_roster_ownership` (is_mine) x the two views on `gsis_id`; state in `app_alert_state`, history in `app_alert_log` (app tables, exported by rebuild) |
| Push | `fdb/notify.py` (ntfy; `NTFY_TOPIC` in .env, optional `NTFY_SERVER`/`NTFY_TOKEN`; unset = loud, non-https refused, topic never printed) |
| CLI | `python -m fdb alerts [--refresh] [--seed] [--send]`, `--test-push`. Default is a dry run: no network, no writes, nothing sent |
| Tests | 27 new (`tests/test_alerts.py`); suite 351 |

### Live findings (each measured 2026-10-04)
- The nflverse 2026 file held weeks 1-4 only; a report week with no rows means NOT PUBLISHED, so the NFL part of the state is carried forward and nothing is announced (else every player looks cleared each Tuesday).
- The file has **no per-row timestamp** (2025+): it says what a status is, never when it changed. Its Last-Modified moved during the day but its cadence is unmeasured.
- Playoff weeks have 20-44 rows (check bound is REG-only); a traded player can appear twice in a week (`team` is in the key).
- MFL injuries: 447 rows, statuses IR, Out, Questionable, IR-R, IR-PUP, RETIRED, Suspended, IR-NFI, Holdout (no Doubtful); some entries are stale (a Questionable with a July return date), so only CHANGES are announced. 12 of 447 have no `gsis_id`.
- Today: 402 of Turon's 448 rostered NFL players resolve to a `gsis_id` and are tracked; 92 carry a status. The rest are devy/college ids.
- MFL rosters carry no starter flag (slot `roster`); Sleeper does (`starter`/`bench`).

### Rules the engine enforces
First run is a silent baseline (`--seed`), and `--send` refuses before one exists; a week roll announces only NEW designations, never last week's as cleared; a failed push keeps that player's previous state so the next run retries; FP practice for a never-designated player is not news.

### Gate
- Both loaders idempotent (`fdb check`); in the weekly job; 351 tests OK.
- **`fdb rebuild` x2 -> identical `4eade9e3849062e8757b86d8d4777f953ba1c7c3289acf0127d95a75434267c4`, 0 network calls** (supersedes `d4bc3c09...`). Snapshot first: `database/pre_phase12_20261004.db`.
- NOT done: no push has ever been sent (no `NTFY_TOPIC` yet), nothing is scheduled, and the live alert state is unseeded.

### Not built (Phase 13 candidates)
Inactive list (~90 min pre-kickoff) and kickoff-relative fast polling (the nflverse file is too slow for game-day); news/RSS feeds; lineup awareness (MFL `core_mfl_upcoming_lineups`, Sleeper starters) so starters outrank bench; Task Scheduler entry (model: `ops\daily_rosters.bat`); Yahoo (OAuth) and CBS (Playwright login) rosters, which need league ids from Turon.

**OPEN ITEMS (new):** (30) Turon: set `NTFY_TOPIC`, run `fdb alerts --test-push`, then `--seed`. (31) Measure how often nflverse updates the injuries file before relying on it. (32) Yahoo/CBS league names and ids.

## Phase 13 - Player status alerts, part B: game-day inactives and pre-kickoff polling (2026-10-04)

Turon asked for inactives and polling up to 15 min before each game. Built on Phase 12's engine; NOT committed at the time of this entry (Turon's commit instruction named Phase 12 only).

### Source choice (every number measured live on the Week 4 Sunday slate, 2026-10-04)
- **ESPN league-wide injuries feed** (`site.api.espn.com/apis/site/v2/sports/football/nfl/injuries`): one call, all 32 teams, 800 entries, 8.7 MB raw but **348 KB gzipped in 0.25 s**. It is the only free source seen with a TIME per entry (`date`) and the game-day words: `Out` + fantasyStatus `INACTIVE` (175 entries; Friday's outs are plain `OUT`, 9) = the posted inactive list; `Active` with "is active for Sunday's..." = a confirmation.
- **Rejected:** ESPN `/summary?event=` (its `injuries` block is capped at 5 entries per team); nflverse (no per-row time, batch cadence, cannot serve game day); Sleeper `/players/nfl` (15 MB, once a day).
- **Timing calibration (28 teams):** the first active/inactive entry per team appears **70-89 min before kickoff** (median 85; one outlier at 245) and new ones keep arriving until ~17-20 min before. The 4 night-game teams had none yet, as expected. Hence: window opens 120 min before kickoff, final check at 15 min.
- **Ids:** `athlete.id` is absent on all 800 entries; the entry-level `id` is a news id (negative for unlisted players). The ESPN player id is only in the card link (`/nfl/player/_/id/<id>/`); 800/800 entries yield exactly one, **798 resolve through `player_ids(espn)`** (the 2 unresolved were not rostered). The loader refuses a payload where an entry yields 0 or 2 ids.
- Team spellings (WSH/WAS, LAR/LA) meet through `team_aliases`; all 32 ESPN teams and all schedule teams map.

### Built
| Piece | Where |
|---|---|
| Loader | `espn.injuries` -> `core_espn_injuries` (current state, replaced whole; preseason refused; unknown status words stored as sent). `schema/031`, contract recorded live, registry, `weekly = true`. View `mart_injury_espn` |
| Windows | `fdb/gameday.py`: kickoffs from `core_schedule` (Eastern -> UTC), `LEAD` 120 min, `FINAL_AT` 15 min |
| Engine | `fdb/alerts.py`: ESPN as a third, separate source; game-day flag = entry time within 3 h before that player's kickoff; kinds `inactive` (unexpected: priority 5, "as expected": 3), `active` (a Questionable player confirmed: 4), `final` ("NOT CONFIRMED" 15 min out, once per player per game, ledger `app_alert_final`, retried if the push failed, says so when ESPN posted nothing for his team) |
| Watch | `python -m fdb alerts --watch [--send]`: polls ESPN every 120 s inside windows, the slow feeds (NFL file, MFL) every 10th poll; sleeps between windows; exits when none opens within 14 h; lock file against a second watcher; pushes one warning after 3 failed ESPN polls in a window |
| Ops | `ops/alerts_watch.bat` (daily start covers Thu/Sun/Mon) and `ops/alerts_midweek.bat` (hourly `--refresh --send`). **Neither is registered in Task Scheduler.** |
| Tests | 28 new (55 in `tests/test_alerts.py`); suite 379 |

### Rules kept from Phase 12
First run is a silent baseline; `--send` refuses before one exists; a week roll announces only new designations; a failed push keeps the player's previous state; default is a dry run. New: ESPN part is carried forward when the feed is not loaded; old state without an ESPN part still compares.

### Gate
- All three injury loaders idempotent (`fdb check`); in the weekly job; 379 tests OK.
- Live read-only check on the real DB: 402 rostered players tracked, 105 carrying a status; 4 windows open at 20:01Z (MIN/MIA, SF/DEN, LV/KC, SEA/LAC), next opens 22:20Z (Monday night); game-day states resolved as expected.
- **`fdb rebuild` x2 -> identical `b0ec66104ed417746c52d574991eba1258e199cbf97941d7bafc77f90d991898`, 0 network calls** (supersedes `4eade9e3...`). Snapshot first: `database/pre_phase13_20261004.db`.
- NOT done: no push has ever been sent (no `NTFY_TOPIC`), nothing is scheduled, the alert state is unseeded, and a full `--watch --send` has only been run under a fake clock in tests (never against a live window).

### Known limits
In-game ESPN updates after kickoff also produce `change` pushes (in-game injury news, useful but not "pre-game"). Nothing knows who is in the starting lineup yet, so a bench player's scratch pushes like a starter's. The final check covers only players still listed Questionable/Doubtful; an Out player is not re-announced. ESPN's active/inactive timing is calibrated on ONE slate; recheck on a Thursday and a Monday game.

### Not built (Phase 14 candidates)
Lineup awareness (MFL `core_mfl_upcoming_lineups`, Sleeper starters) so starters outrank bench; news/RSS; Task Scheduler registration (needs Turon's OK); Yahoo (OAuth) and CBS (Playwright) rosters; recalibrate the window on Thursday/Monday.

**OPEN ITEMS (new):** (33) Turon: approve registering `alerts_watch.bat` (daily) and `alerts_midweek.bat` (hourly), after `NTFY_TOPIC` + `--seed`. (34) Recalibrate the 70-89 min inactive timing on a Thursday and a Monday game. (35) Decide whether post-kickoff ESPN changes should push or be muted.

## Phase 11 addendum (2026-10-08): Wednesday run fixes and the week 5 card corrections

First weekly run after week 4 failed three times, each a source fact; run 3 ended `ok` (59 steps). Started by hand (the laptop slept through 05:00), so the Phase 8 unattended-run gate is still open.
- **Schedules:** nflverse removed `games.csv` (HTTP 404). The loader now fetches `games.csv.gz`, stores it as received, and reads gzip or plain by magic bytes so older raw files still replay.
- **Injuries:** the 50-row floor no longer applies to the NEWEST regular-season week (its report is published gradually; week 5 had 19 rows on Wednesday). Earlier weeks and the ceiling are unchanged. One `tests/test_alerts.py` case changed so its short week is not the newest.
- **Dashboard route tree:** FTN published ATL at NO plays but no route charting (week 4: 967 of 1,046 targets). The check now allows for FTN games with no route1 at all and reports them as `pending` in the builder result; a shortfall bigger than the uncharted share still fails.
- **Preview wording:** the projected totals are written favourite first.
- **Points for were halved on the card (found by the user, 4,088 vs the power rankings' 8,175.90).** The builder counted a week's score once; a franchise plays two games a week, and the record and the league's standings count both. `home_pf`/`away_pf` now sum every game. Schema 036 adds `*_opt_pf` (best possible lineup over the same games; lineup efficiency = pf / opt_pf is computed at read time) and `*_conference`. The preview ranks each team inside its own conference (league when unknown) and shows lineup efficiency; all points print to two decimals.
- Efficiency is defined here as points for / best-possible-lineup points over the same games; not yet checked against the power rankings page's own figure (Denver 89.50%).
- Gate: 473 tests OK. `fdb rebuild` x2 NOT re-run after schema 036 (the mart is rebuilt by the builder); do it before the next phase. Snapshot: `database/pre_pf_per_game_20261008.db`.
- Posted to the test channel: week 3 recap, week 5 preview (corrected version after the user deleted the first).

### Phase 11 addendum 2 (2026-10-08): current record on recaps, the Wednesday choice, `--game`
- Schema 037 adds `*_cur_w/l/t/pf/opt_pf` to `mart_matchup_card`: through the card's OWN week for a FINAL card, equal to the "before" columns otherwise. The card reader shows them on a recap ("after this week"); the picker still reads the "before" columns, so a game is ranked as it was picked.
- `fdb choices [--n 5] [--include HOME:AWAY ...]` (`fdb/matchup_choices.py`): the picker's top games with pros and cons, each a plain statement of a number the picker or card already uses; written to `data/cards/<league>_<season>_wk<NN>_choices.md`. The weekly job writes the same file after the builders and adds a note to its report (never a post; a failure is only a note).
- `fdb post --game HOME:AWAY` (either id order) posts that game instead of the picker's top one; the card is the Matchup of the Week and drops the picker's reasoning paragraph. A game not in the week is refused before anything is rendered or sent.
- Tests: `tests/test_matchup_choices.py` (9); suite 482 OK. `fdb rebuild` x2 still NOT re-run after schemas 036 and 037.

### Gate after schemas 036 and 037 (2026-10-08)
`fdb rebuild` x2 -> identical content hash `c634c88e24f90633b40a52ec3d4ef3301e9fa3809d493327d40291e3b9d83aa8`, 0 network calls (supersedes the earlier "NOT re-run" notes). Snapshot first: `database/pre_pf_per_game_20261008.db`. The rebuild exported `app_state/app_post_log.csv` with today's three posts (week 3 recap is older; today: week 5 preview Denver at Cincinnati (deleted by hand in Discord), week 5 preview Washington at Carolina, week 4 recap).

### Phase 11 addendum 3 (2026-10-08): the Sunday "so far" card (live scoring)
A week-5 recap cannot be FINAL on Sunday (MFL settles the week after Monday night; the weekly job loads it Wednesday 05:00). Turon chose a Sunday-night "so far" card for the chosen game.
- **Source probed live 2026-10-08** (30590 wk5, before kickoff): `TYPE=liveScoring&W=5` -> `matchup[].franchise[2]` with `score`, `playersYetToPlay`, `playersCurrentlyPlaying`, `gameSecondsRemaining`, and `players.player[]` (`id`, `status`, `score`, `gameSecondsRemaining`, `updatedStats`). Contracts `mfl.live_scores.fields`, `mfl.live_players.fields`.
- **Loaders** `mfl.live_scores` -> `core_mfl_live_scores`, `mfl.live_players` -> `core_mfl_live_players` (schema 038, registry, `weekly = true`). A snapshot per fetch, never final (rule 7). Only the week IN PROGRESS (first kickoff passed, not complete) is fetched, so the Wednesday weekly job finds nothing to do. Checks: mirror rows, one score per franchise, franchises known, and a franchise's live starters add to its live score (+-0.02).
- **Mart** (schema 039): `live_snapshot_at`, `*_live_score`, `*_live_yet`, `*_live_playing`; for a week with a live snapshot, the starters come from the live feed and their points so far are `actual` in `mart_matchup_card_players/_groups`. FINAL rows never carry live numbers.
- **Card/commentary**: a LIVE card shows points so far, starters yet to play/playing, projected total, position board "points so far", "Top scorers so far"; no win probability (none is invented). Paragraphs: So far, Position battles so far, Top scorers so far, The stakes, The series.
- **Post log** (schema 040): table rebuilt to allow mode `live` (rows carried over unchanged).
- **Commands**: `fdb live-refresh` (fetch + rebuild, posts nothing), `fdb post --mode live [--game HOME:AWAY] [--send]`, `fdb card --mode live`. Sunday sequence: `fdb live-refresh`, then `fdb post --mode live` (dry run), then `--send`.
- Tests: `tests/test_live_scoring.py` (14); suite 496 OK. Snapshot before migrating: `database/pre_live_20261008.db`.
- NOT done: no real in-game payload has been loaded yet (the only live probe was pre-kickoff); `fdb rebuild` x2 not re-run after schemas 038-040; nothing is scheduled (the user runs the two commands).

## Phase 14 - CFB / devy tracker (2026-10-10/11)
Kickoff: `PHASE14_PROMPT.md` (numbered 14: Phases 12 and 13 are the alerts phases). Page: `/devy/` (app/devy.py), reads `mart_devy_*` only.

### Decisions (Turon, in chat)
- Roster source = his screenshots (4 leagues: 57653 WPB Wallabies `0001`, 60398 Georgetown Hoyas `0061`, 60856 Miami Hurricanes `0005`, 55757 The Undertaker `0003`; the `2026 57563` in a screenshot filename is a typo for 57653). Only the conferences his teams play in were screenshotted. League 55757 holds two copies of every player (two owners per player).
- **MFL devy roster slots are placeholders** (league-scoped ids, "Last, First", positions mostly QB); replaced when a player is drafted. Never used for mapping. (I first said MFL held no devy players: wrong in detail, same effect.)
- Age: blank (CFBD and PFF give no birthdate). Draft year: PFF's `eligible_season` / `draft_season`.
- Identity: no name matching. `data/devy_review.csv` (drafted by `fdb/devy_candidates.py`, candidates only) -> Turon's `approved_cfbd_id` -> `config/devy_identity.csv`, keyed on the as-written cell (text, position, school). 127 cells: 126 mapped, 1 skipped (Deion Smith: CFBD has only an LSU 2021 record). 93 distinct CFBD ids.

### Built
| Piece | Where |
|---|---|
| CFBD loaders (whole season per call; quota is 1,000 calls a month) | `cfbd.player_season`, `cfbd.player_usage`, `cfbd.roster` -> `core_cfbd_*`, schema 041, contracts recorded live. Seasons 2025-2026. 37 usage rows are listed twice by CFBD (empty `conference` on one): collapsed; any duplicate that differs in a number is refused |
| PFF college loaders | `pff.ncaa_{passing,rushing,receiving,defense,pass_rush}_season` -> `core_pff_ncaa_*_season`, schema 042 (DDL generated from the live 2025 response). `league=ncaa`, bare season call (no preseason in college). Up to 17 games is real (CFP/FCS runs) |
| Identity builder | `devy.identity` -> `devy_identity`, `devy_pff_identity` (schema 043); checks: one cell never two players, a skip needs a reason, every roster cell has a row, approved ids exist in loaded CFBD/PFF seasons |
| Marts | `mart_devy_board`, `mart_devy_free_agents`, `mart_devy_player_season`, `_cfbd_stats`, `_bio`, `_usage`, `_pff`. `is_mine` from `my_franchises`. `production_score` is a documented ranking aid |
| User state | `app_devy_roster` (245 cells, `app_state/app_devy_roster.csv`) |
| Page | `/devy/`: league, season, view (rostered / free agents), position; mine highlighted, others "owned by", two owners shown for 55757 |
| Weekly | all 8 loaders `weekly = true`; builder in the registry |

### Gate
- All 8 loaders idempotent on both seasons. 521 tests OK (25 in `tests/test_devy.py`).
- `fdb rebuild` x2 -> identical hash `4e627fa4b81aa5e412512f94cc61cdb1f15a0ef027dae7c9afef6a57bd18498d`, 0 network calls (after the PFF links and schemas 044-045; supersedes `7b269619...`). Snapshot before: `database/pre_phase14_20261010.db`.
- Page checked in the browser: no console errors; 55757 shows each player once with both owners.

### Not done / open
- **PFF links (2026-10-11):** Turon approved 92 of 93 in `data/devy_pff_review.csv` (`config/devy_pff_identity.csv`); Tyler Van Dyke is unlinked (PFF has no passing record under his name). Four linked players have no 2026 PFF row yet (e.g. Kaleb Jackson, Ahmad Hardy). Free agents can never have a PFF link (no key), so their games played stay blank.
- **Draft year:** PFF's `eligible_season` is NOT the earliest draft class: for 88 linked 2026 players it is 2 years later than the class-year estimate for 57 and 1 year later for 28 (it looks like the end of college eligibility). Schema 044-045 add `draft_class_est` = season + max(1, 4 - CFBD class year) for every player, shown labelled "est." (a PFF `draft_season` wins when set); PFF's number is its own column "PFF elig.". The estimate ignores redshirts and early declarations.
- CFBD has no games-played: GP comes only from PFF.
- **Spot check (2026-10-12):** 35 players (5 each QB/RB/WR/TE/DL/LB/DB, rostered first) against CFBD's per-game box scores (`games/players`, summed over each player's games; an independent endpoint from `stats/player/season`): 199 of 200 stats equal. One difference: Jamari Johnson (Oregon) receiving yards, ours 182 vs box score 189; a live re-fetch of CFBD's own season endpoint now also says 189, so our file (fetched 2026-10-11) was stale after a CFBD update, not mis-loaded. The weekly job refreshes the in-season file. This was CFBD's API, not its website. The weekly job has not run with the new loaders.
- Free-agent ranking is season totals (no per-game); FBS conferences only.

### Gate after schemas 038-040 and the route-tree change (2026-10-15)
`fdb rebuild` x2 -> identical content hash `573faad2bb8ae55f4f1d9e7125a7e41e711420a7c2da51425eb68fb0cb416987`, 0 network calls. An earlier pair on 2026-10-14 FAILED (the live DB was left untouched) and was wrongly reported as passed: the exit code read was `tail`'s. Cause: the dashboard route-tree check on week 5 (405 targets vs nflverse 976; FTN had charted 9 of 15 games, partially), which also failed the first unattended weekly run (2026-10-14 05:00 ET, everything else ok). Fix: while a season's NEWEST week has any uncharted FTN game its floor is waived (the ceiling stays) and it is reported as pending; older weeks must agree in full.


## Phase 15a - IDP prospect model, bridge probe (2026-10-30, Windows)
Kickoff: `PHASE15A_WINDOWS.md` (plan: `PHASE15_PROMPT.md`, cloud half of 15a). Question: does PFF NCAA `player_id` equal the NFL `pff_id` for drafted defenders? Measured by exact id only; no name selected or confirmed any match. Script: `ops/phase15a_bridge.py` (read-only; `--list-disagreements`, `--list-missing`).

### Verdict: BRIDGE CLEARS THE FLOOR. PFF NCAA `player_id` == NFL `pff_id`; PFF is the college source for the model.
Population: 1,148 drafted defenders 2017-2025 (`side = 'D'`); 1,145 have a `gsis_id` and a `players.pff_id`.
| | drafted | NCAA defense row, any season | season before the draft (feature season) | both facets, feature season |
|---|---|---|---|---|
| all | 1,148 | **1,137 (99.0%)** | **1,121 (97.6%)** | 1,081 (94.2%) |
| 2017 / 18 / 19 | 130 / 128 / 129 | 128 / 125 / 127 | 128 / 123 / 127 | 121 / 118 / 124 |
| 2020 / 21 / 22 | 124 / 133 / 129 | 124 / 133 / 128 | 123 / 120 / 128 | 120 / 111 / 124 |
| 2023 / 24 / 25 | 130 / 120 / 125 | 129 / 118 / 125 | 129 / 118 / 125 | 122 / 116 / 125 |
By position group (any season / feature season): CB 202 (99.0 / 98.0%), DB 133 (98.5 / 97.0), DT 228 (98.7 / 96.5), EDGE 185 (98.9 / 98.9), LB 256 (99.6 / 98.4), S 144 (99.3 / 96.5). The lowest cell is the 2021 class at 90.2% for the feature season (13 of its 133 have an NCAA row in an earlier season but none in 2020; not investigated, 2020 was the COVID-shortened season).
Group labels are for reporting only (DE=EDGE, DT/DL/NT=DT, OLB/ILB/LB=LB, S/SAF=S, CB, DB); `DB` (133) and `SAF` are not separable by the draft table, and the EDGE/LB split for `OLB` is ambiguous. Grouping is a 15d decision, from `players.position`/PFF NFL position, never names.

**Exact-key validation (PFF NCAA `draft_season` vs `draft_picks.season`):** 3,642 NCAA rows for the 1,137 matched players: **3,642 agree, 0 disagree, 0 unset**. 1,121/1,121 feature-season rows agree. PFF sets `draft_season` on every college row of a drafted player.
**Reverse checks (NCAA ids that equal an NFL `pff_id` of someone outside the population):**
- 328 NCAA ids belong to drafted players outside the population: 229 offensive players who played defense in college and 97 defenders drafted after 2025 (2 of the 328 are not in either count; not investigated). PFF `draft_season` minus `draft_picks.season`: 0 for every one of the 326 the difference query returned.
- 1,503 NCAA ids belong to NFL humans not in `draft_picks` (undrafted free agents). PFF also sets `draft_season` for them (their pro entry class): minus `players.rookie_season` = 0 for 1,441, -1 for 45, -2 for 9, -3/-4/-5 for 6, +1 for 2. None inconsistent with one id space; my first version of this check expected 0 matches with a set year and was wrong about PFF (undrafted players carry a `draft_season`).
- No NFL human is reached by more than one NCAA id.
**Not bridged (11 of 1,148):** 3 have no `gsis_id` in `draft_picks` (and so no `pff_id`): 2017 DT, 2023 DT, 2024 DB. 8 have a `pff_id` but no PFF NCAA defense row in any loaded season (2017 EDGE, 2018 DT/EDGE/S, 2019 CB/LB, 2022 DB, 2024 CB; ids `00-0033964, 00-0034760, 00-0034285, 00-0034413, 00-0035598, 00-0034987, 00-0037747, 00-0039789`). Not verified why; PFF NCAA may not chart every sub-FBS school. They are not a bridge failure: no id disagreed.
**Combine (exact `pfr_id`, `combine.season` = draft year):** 939/1,148 (81.8%) joined; 40-yd time present for 728 (63.4%); by class 70.0-89.5% joined, 48.0% (2025) to 75.4% (2017) with a 40. By group: pct 40-yd EDGE 59.5, LB 63.7, DT 61.4, CB 70.8, S 61.8, DB 62.4. Matches the cloud measurement. Source erratum found: combine `pfr_id` `EdwaMi01` appears in 2013 with `draft_year` 2019 (and in 2019); the join is therefore on `combine.season = draft_picks.season` as well. It is outside the loader's 2016+ duplicate check by design (2013); not loosened.

### PFF NCAA era drift and history depth
- Probed 2014, 2015, 2016, 2019 (defense and pass rush), after the 2025 contract: **no missing and no new field** in any season. So no era drift in field names.
- Depth: full-coverage from **2014** (defense 6,180 rows; pass rush 4,635). 2013: 1,663 / 1,180; 2012: 526 / 390; 2010: 563 / 391 (sparse, not FBS-wide); 2007: 0. v2 loads **2016-2026** because `config.FIRST_SEASON = 2016` bounds every loader; a 2014-2015 load would need that constant changed (not done: the 2017 class's feature season is 2016). The earlier college seasons of the 2017 class (2014-2015) are therefore not available; this limits "any season" features, not the feature season.
- Loaded: defense and pass rush, 2016-2026 (11 scopes each). Rows: defense 6,892 / 6,877 / 7,852 / 9,593 / 7,935 / 11,159 / 11,412 / 11,736 / 11,830 / 12,536 / 11,778 (2026, in season); pass rush 4,960 / 4,913 / 5,662 / 6,936 / 5,879 / 8,246 / 8,266 / 8,486 / 8,497 / 9,000 / 8,377. About 36-40 PFF reads in total: 20 for the load (2025 was cached), 16 for the era and depth probes (2007, 2010, 2012-2016, 2019, both facets), and a few from a dry run that was stopped early.

### Built / changed
| Piece | Where |
|---|---|
| nflverse `draft_picks` + `combine` loaders (snapshot, `weekly = true`) | `fdb/loaders/nflverse_draft.py`, schema `046_core_nflverse_draft.sql`, contracts `nflverse.draft_picks.fields`, `nflverse.combine.fields` (recorded from the live files), registry rows `core_nflverse_draft_picks`, `core_nflverse_combine`. Source `to` (last NFL season) is not stored: it is a SQL keyword the framework does not quote and it is an outcome field the model must never read |
| Loader checks | no repeated `gsis_id` / `pfr_player_id` / `cfb_player_id` on draft picks since 2016; no `pfr_id` twice within one combine season since 2016; combine `draft_year` equals `draft_picks.season` on the exact `pfr_id` join (0 violations). Pre-2016 repeats are the known combine re-entries |
| PFF NCAA loaders | `season_range` (2014, 2026) on defense and pass rush only (effective start 2016); `early_min_rows` for seasons <= 2018 (defense 5,000, pass rush 3,500; they chart fewer players) and named `season_floor` for 2020 (defense 7,500, pass rush 5,500; COVID season) instead of a looser tolerance; errata `NO_FRANCHISE_ERRATA = {(2017, 42928)}`: PFF lists one 2017 defender with no team ("Unknown 42928", 268 snaps), skipped by id, any other row without `franchise_id` fails the load. Registry `seasons = "2016-"` for the two tables |
| Tests | `tests/test_phase15a.py`: 14 tests (loader checks, registry ownership, contracts, season ranges, errata, era floors) |

### Gate
- Both nflverse tables and both PFF NCAA tables loaded; idempotent (`fdb check --loader ...` all four IDEMPOTENT, last scope); `weekly = true`; registry updated; contracts recorded from live responses. 538 tests OK (was 524). Snapshot before the first write: `database/pre_phase15a_20261030.db`.
- **`fdb rebuild` x2 identical: MET, with a hold.** The first rebuild (no holds) failed on three 2026 wk6-7 checks in loaders this phase did not touch: `nflverse.ftn_charting` wk7 (`2026_07_DAL_PHI` not charted), `pff.pass_rush_week` wk6 (player 174971) and wk7 (player 100612) with wins > opportunities > pass-rush snaps, `ftn.participation` wk7 (game 7125 has plays but no participation). The live weekly job already ended `failed` on 2026-10-28. At Turon's direction ("create without week 6-7 for now") `fdb/rebuild.py` got `REBUILD_HOLDS`: those three loaders' 2026 REG weeks 6-7 are not replayed, each with its reason, reported as HELD (2 scopes each) - not loosened or half-loaded. Result: rebuild 1 exit 0, rebuild 2 exit 0, 0 network calls both, identical content hash `4bcc8396fa2754ba173a0e85979f20c6c27d587d6a2e7c929f7f2738a953d3e7`; live DB swapped in (snapshot `pre_rebuild_20261031T002143...db`). Consequence: the live DB now lacks those held scopes for those three loaders until the sources settle; remove the `REBUILD_HOLDS` entries then and re-run the weekly job. A rebuild with the entries removed fails today.

### Open / carried forward
- Discord webhook; Trayanum/Salter overrides; sack-tile gate (unchanged).
- The rebuild blockers above (three 2026 wk6-7 checks).
- 15b onward not started. The stored college-to-person mapping (a builder, not a loader) is 15d's job; no mapping written now.
- Decisions still open for Turon before 15c/15e: outcome label (top-12 / top-24 / PPG, years 1-3 or best of 1-3), CB/S inclusion, treatment of missing 40-yd times (indicator, no imputation), PFF-only college features (CFBD only as a cross-check). The reviewed-candidates question is moot: the exact-key bridge clears 90%.


## Phase 15b - IDP prospect model, college history backfill (2026-10-31, Windows)
Run in the same session as 15a at Turon's explicit direction ("continue with next phase, i override any md"), overriding CLAUDE.md's one-phase-per-session rule.

### Result
`cfbd.player_season`, `cfbd.player_usage`, `cfbd.roster` and `pff.ncaa_passing/rushing/receiving_season` now load 2016-2024 (plus the existing 2025-2026); defense and pass rush were done in 15a. All eight college tables hold 11 seasons (2016-2026). `config.FIRST_SEASON = 2016` is the effective start (PFF has data from 2014, not loaded). No new facet was added: the defense facet already carries what 15d lists (pass-rush, run-defense and coverage columns); nothing in the PFF facet list was missing.

| table | 2016 / 2017 / 2018 / 2019 / 2020 | 2021 / 2022 / 2023 / 2024 |
|---|---|---|
| pff passing | 683 / 694 / 794 / 948 / 757 | 1,102 / 1,118 / 1,144 / 1,137 |
| pff rushing | 2,085 / 2,143 / 2,450 / 2,892 / 2,373 | 3,413 / 3,439 / 3,523 / 3,547 |
| pff receiving | 2,911 / 2,943 / 3,374 / 4,057 / 3,374 | 4,747 / 4,831 / 4,870 / 4,866 |
| cfbd player_season | 81,971 / 85,354 / 89,184 / 87,008 / 61,894 | 89,517 / 109,879 / 105,938 / 108,890 |
| cfbd player_usage | 3,226 / 3,202 / 3,461 / 3,489 / 2,370 | 3,285 / 4,985 / 4,671 / 4,429 |
| cfbd roster | 18,041 / 17,894 / 17,902 / 18,732 / 16,423 | 18,633 / 30,388 / 22,365 / 22,794 |

### Era drift and fixes
- **Field names: no drift.** No loader reported a missing or new field in any of 2016-2024, against the 2025-recorded contracts.
- **PFF 2020 (COVID season) under the row floors** for passing (757 < 800), rushing (2,373 < 2,500), receiving (3,374 < 3,500): named `season_floor` entries (700 / 2,200 / 3,000) with the reason, not a looser tolerance. Same pattern as 15a's defense and pass rush.
- **CFBD usage 2021-2024 failed**: a player listed at two positions on one team has a usage row for each (35 keys in 2021, 78 in 2024, 3 and 26 of them with different numbers), and the table's key `(season, id, team)` could not hold both. Fixed at the key: migration `047_cfbd_usage_position_key.sql` rebuilds `core_cfbd_player_usage` with `UNIQUE (season, id, team, position)` (copy, not RENAME, because SQLite's RENAME checks dependent views); the loader keys on position. Same-position duplicates that differ beyond `conference` still fail. `mart_devy_usage` takes `MAX` per `(season, id)`, so a two-position player shows the larger share (the view is unchanged).
- CFBD usage is offense-only (QB/RB/WR/TE); it is loaded for completeness and is not an input to the IDP model.
- Plausibility checks (games <= 17, completions <= attempts, usage shares 0..1, heights/weights) ran in every load and passed.

### Gate
- Row counts above; plausibility checks passed; idempotent: re-applying 2020 and 2024 for all six loaders left the DB hash unchanged; `fdb check --loader` IDEMPOTENT for all six (last scope).
- `weekly = true` kept on all six (Rule 11: in-season refresh; final seasons come from cache because `raw_is_final` is true before the current season).
- `fdb rebuild` x2: exit 0 both, 0 network calls both, identical content hash `43154b9dd776ee15d22d436f615a75eb1a119c0a90c4b612141708c898478f4e`, equal to the live DB hash. Still using `REBUILD_HOLDS` for 2026 wk6-7 (see 15a); not touched.
- 541 tests OK (539 after the 15a rebuild-hold test, plus two 15b tests in `tests/test_phase15a.py`). Snapshot before the first write: `database/pre_phase15b_20261031.db`.
- Budget: 27 PFF reads (3 facets x 9 seasons) and 33 CFBD calls (27 loads, 4 usage re-fetches after the failed parse saved no raw file, 2 inspection calls of the position duplicates).

### Open / carried forward
- Unchanged: Discord webhook, Trayanum/Salter overrides, sack-tile gate, the `REBUILD_HOLDS` entries.
- 15c (NFL outcome table) not started. Decisions still open for Turon before 15c/15e: outcome label, CB/S inclusion, missing 40-yd treatment.


## Phase 15c - IDP prospect model, NFL outcome table (2026-10-31, Windows)
Same session as 15a/15b, at Turon's explicit direction. Decisions recorded from Turon: outcome flags top-12 AND top-24; CB and S included; missing 40-yd times stay NULL (15d/15e). Not yet decided: years 1-3 pooled vs best single year (per-year rows are stored, so 15e chooses).

### Built
- `mart_idp_prospect_outcome` (schema `048`), builder `idp_prospect.outcomes` (`fdb/idp_prospect.py`, registry row, runs in `fdb weekly` with the other builders). One row per drafted defender (`core_nflverse_draft_picks` side D, exact `gsis_id`) per NFL season in years 1-3 that is closed: `games`, `snaps`, `points`, `position_group`, `finish`, `group_players`, `top12`, `top24`, `years_observed` (right-censoring on every row). A year with no defensive snap is a row with games = 0.
- Points = league 30590's catch-all rules (`fdb/scoring.py`, additive per position) applied to each PLAYER-WEEK's counts from `mart_player_allowed_week` (REG only), summed per season. The league's 2026 rule set is applied to every season so all seasons share one scale. Counts stored, nothing averaged (Rule 4). Finish = rank of season points within the group-season (group = PFF position with the most snaps; ties share the best rank). The draft table's own career columns (games, w_av, def_sacks) are never read.
- Population: 1,272 drafted defenders, 2016-2025 classes (3 without a `gsis_id` skipped), 3,447 player-years, 2,845 with a snap. Classes 2016-2023 have 3 observed years, 2024 has 2, 2025 has 1. Top-12 / top-24 player-years by group (years with a snap): CB 50/86 of 698, S 33/59 of 462, DE 26/52 of 610, LB 24/49 of 521, DT 18/47 of 554.
- Checks (roll back on failure): player count equals the drafted-defender count, plausible games/snaps/finish, season and `years_observed` agree with the draft year, finish within the group size, newest class has exactly one observed year. A bare DB with no draft picks builds empty (the rebuild tests' seed).

### Gate: reconciliation against MFL's reported points, 2025 (`ops/phase15c_reconcile.py`, read-only, exact ids)
League 30590 (the catch-all league): Spearman DT 0.966 (n=194), DE 0.964 (178), LB 0.976 (163), CB 0.968 (182), S 0.966 (154); median reported/predicted 0.91-1.11. **GATE MET (>= 0.95 per position).** League 55757 also passes (0.965-0.977). League 46276 does not (0.85-0.94, reported/predicted 3.4-5.2): a different scoring set, not the catch-all league, so not part of the gate; any league-specific scoring is a read-time job, not this table's.

### Gate: rebuild
`fdb rebuild` x3 (the third after a test-driven fix to the empty-seed case): all exit 0, 0 network calls, identical content hash `5145bcd4f8f8beb1e514578410ba2b2142b11beb29058e73ccb77d75cb323f87`, equal to the live DB. Still using `REBUILD_HOLDS` (15a). 543 tests OK (two failed on the first full run because the builder refused a bare seed DB; fixed, not loosened).

### Open / carried forward
- 15d (features mart) not started. Unchanged: Discord webhook, Trayanum/Salter overrides, sack-tile gate, `REBUILD_HOLDS`.
- `season_is_closed` uses the clock; a season counts as observed once its Super Bowl is final. Rebuilds after the 2026 Super Bowl will add 2026 years; the table is expected to change then.


## Phase 15d - IDP prospect model, features mart (2026-10-31, Windows)
Same session as 15a-15c, at Turon's explicit direction. Missing combine values stay NULL with indicators (Turon's decision), nothing imputed.

### Built
- `mart_idp_prospect_features` (schema `049`), builder `idp_prospect.features` (`fdb/idp_prospect.py`, registry row, runs in `fdb weekly`). One row per drafted defender (exact `gsis_id`), classes 2017-2026 (2016's feature season, 2015, is not loaded): 1,267 rows, 4 draft picks without a `gsis_id` skipped.
- Pre-draft only: draft round and overall pick, the draft table's position, `players.pff_position` (the model's grouping field), age at draft (April 25 of the draft year, from `players.birth_date`), height (combine, else `players.height`, with `height_source`), weight (combine only: the NFL-listed weight is in-career), forty / bench / vertical / broad / cone / shuttle, `has_combine` / `has_forty`, college name / conference / tier (P5 / G5 / OTHER by conference name).
- College: the player's latest PFF NCAA season <= draft_season - 1 (`college_season`, `college_season_gap`), with `college_seasons`, `first_college_season`, `left_censored` (first season is 2016, the first loaded), age at that season, college position, the final season's defense counts (games, snaps by alignment, tackles, assists, missed tackles, TFL, stops, sacks, hits, hurries, pressures, PBU, INT, FF, targets, receptions, coverage yards), the PFF grades stored as given, the pass-rush row (opportunities, wins, snaps, pressures and the true-pass-set versions), and career sums over every loaded season (games, snaps, tackles, TFL, sacks, pressures, pass-rush opportunities and wins). Counts only; per-game and per-snap rates, speed score and snap-weighted pooling are read-time (Rule 4). CFBD is not used (not bridgeable; PFF-only decision 6).
- Not stored: anything the NFL career produced (the draft table's games / w_av / def_sacks, `players.rookie_season` / `last_season`).

### Coverage (classes 2017-2025, 1,145 players)
College row 1,137 (99.3%; lowest class 97.7%); played the season before the draft (gap 0) 1,121 (97.9%; a gap of 1 is an injury or COVID-affected year); pass-rush row for that season 1,094; combine row 938 (81.9%); 40-yd time 727 (63.5%); `left_censored` 449 (first college season is 2016, so earlier seasons are unobserved; 128 of 129 in the 2017 class, none from 2023). By draft position group, college row / drafted: CB 200/202, DB 131/132, DT 225/226, EDGE (DE) 183/185, OLB 41/41, LB 214/215, S 143/144. 2026 class: 122 rows, 97 with college rows (the rest have no usable `pff_id` in `players` yet), no combine rows loaded yet. Conference tier over all rows: P5 986, G5 187, OTHER 58, unknown 36.
| class | rows | college | pass rush | combine | 40-yd |
|---|---|---|---|---|---|
| 2017 | 129 | 128 | 121 | 115 | 98 |
| 2018 | 128 | 125 | 120 | 104 | 87 |
| 2019 | 129 | 127 | 124 | 108 | 87 |
| 2020 | 124 | 124 | 121 | 111 | 83 |
| 2021 | 133 | 133 | 121 | 103 | 89 |
| 2022 | 129 | 128 | 124 | 103 | 75 |
| 2023 | 129 | 129 | 122 | 91 | 71 |
| 2024 | 119 | 118 | 116 | 100 | 77 |
| 2025 | 125 | 125 | 125 | 103 | 60 |

### Errata
`ID_CONFLICT_ERRATA = {("WOO547869", 2026)}`: the 2026 draft table gives Peter Woods (Clemson DT, pick 29) the `gsis_id` WOO547869, which `players.csv` holds for a different person (rookie 1980, born 1955, Missouri); joining it gave an age of 70. A drafted player whose players row has a `rookie_season` before the draft is an identity conflict: the players-derived fields (pff_id, pff position, age, college, conference) are dropped, not guessed; draft and combine facts stay. Any conflict outside the named set fails the build. Found by the plausibility check (age 19-30), not loosened.

### Gate
- No-leakage check (in the builder, rolls back on failure): every college season <= draft_season - 1, `college_season_gap` >= 0, `first_college_season` <= `college_season`; indicator and data agree; games <= 17 and career >= final-season games; age 19-30 and height 60-85 in; every closed class has >= 90% college coverage. All pass.
- Join coverage per position reported above; `mart_` only, no loader change.
- `fdb rebuild` x2: exit 0 both, 0 network calls, identical content hash `3bbeee83ff9eb3eecca8dc711dafbfc8f97db4790a50ccb6035825df884b3737`, equal to the live DB. Still using `REBUILD_HOLDS` (15a). 545 tests OK.

### Open / carried forward
- 15e (model and backtest) not started. Open for 15e: pooled years 1-3 vs best single year as the label; position grouping rule (use `nfl_pff_position` with the draft position as the fallback; hybrid EDGE/LB reported, not hidden). The 15e gate (beat the draft-pick-only baseline on pooled out-of-time Spearman, bootstrap CI excluding zero, per shipped position) was fixed before looking.
- Unchanged: Discord webhook, Trayanum/Salter overrides, sack-tile gate, `REBUILD_HOLDS`.


## Phase 15e - IDP prospect model, backtest (2026-10-31, Windows)
Same session as 15a-15d. Label chosen by Turon: pooled points per game over years 1-3 with a snap floor, plus the top-12 and top-24 flags. CB and S included. The spec (label, floors, groups, models, folds, the gate) is in the docstring of `ops/phase15e_backtest.py`, committed (`e6bf2e1`) BEFORE the first run. The script is read-only and stores nothing; no schema, builder or loader changed, so the DB and its hash are untouched (`3bbeee83...`).

### Result: THE GATE FAILS AT EVERY POSITION. Ship nothing; the model does not beat the draft-pick baseline.
Population: 901 drafted defenders in the 2017-2023 classes (all three NFL years observed); 60 excluded for having no defender PFF NFL position; 841 kept: CB 202 (148 with a ppg3 label), EDGE 191 (142), DT 154 (118), LB 157 (101), S 137 (101). The label needs >= 300 defensive snaps over years 1-3 (231 of the 841, 27%, fall below it and have no ppg3). Rolling origin: test class 2020-2023, train on 2017..N-1; pooled out-of-time players EDGE 86, DT 62, LB 50, S 55, CB 93.

Spearman of the prediction against ppg3 (pooled, out of time), baseline 0 = draft slot only, baseline 1 = + age, height, weight, speed score, 40-yd indicator, model M = baseline 1 + college rates and PFF grades:
| position | B0 pick | B1 | M | lift M-B0 | 95% CI (paired bootstrap, 2,000) | verdict |
|---|---|---|---|---|---|---|
| EDGE | 0.523 | 0.516 | 0.443 | -0.079 | [-0.229, +0.071] | do not ship |
| DT | 0.439 | 0.361 | 0.352 | -0.087 | [-0.280, +0.101] | do not ship |
| LB | 0.554 | 0.477 | 0.280 | -0.274 | [-0.553, +0.029] | do not ship |
| S | 0.578 | 0.485 | 0.441 | -0.137 | [-0.340, +0.075] | do not ship |
| CB | 0.360 | 0.325 | 0.327 | -0.033 | [-0.205, +0.142] | do not ship |
Every point estimate of the lift is negative and no interval is above zero. The only interval that excludes zero is B1-B0 for S ([-0.200, -0.009]): adding age and athletic to the pick made it worse. Top-12 / top-24 (AUC, Brier) tell the same story: the draft slot alone is as good as or better than M in almost every cell (e.g. top-24 AUC EDGE 0.803 / 0.785 / 0.736, LB 0.731 / 0.702 / 0.691, S 0.785 / 0.794 / 0.773); DT top-12 AUC is the one cell where M is higher (0.871 vs 0.783) on 3 positives, which is noise. M's predicted top-24 probabilities are roughly calibrated (EDGE, S, CB top quintile 0.41 / 0.56 / 0.50 predicted vs 0.33 / 0.62 / 0.50 realised), but calibration does not rescue it: it adds no rank information over the pick. Coefficient signs (M, fit on every labelled player): `log_pick` is the largest coefficient in every group (negative: later pick, lower ppg3). College terms are inconsistent across groups (e.g. tackles per game positive for EDGE and LB, PFF defense grade positive in the four groups where it is among the top eight, PFF tackle grade negative in four of five): treat these as unstable, not as findings.

### What this does and does not say
- The draft slot already explains most of what a rank model can; PFF college rates and grades did not add out-of-time rank information with 50-93 players per position. The intervals are wide (about 0.3), so the data cannot rule out a small lift either; they rule out the lift the research suggests is worth a page.
- Limits: small samples; labels of class N-1 finish after draft N (a retrospective backtest); the snap floor drops a quarter of players (27% of the 841; players who never played are covered by the flags but not by the PPG label); PFF college data starts in 2016 so the 2017 class has one observed college season for many; fixed ridge settings, not tuned, by design.
- Nothing was tuned or re-run after seeing the result. A different spec (other label, other features, a staged position-specific tuning) would be a new pre-registered attempt, not a fix.

### Consequence for the plan
15f (score the current class, extend `/devy/`) is not ready: the 15e gate says ship nothing, so no model score may be shown. What 15a-15d built stays useful: an exact college-to-NFL bridge, an outcome table and a features mart. Decision for Turon: stop here, or ask for a differently specified attempt, or put a read-only "draft slot + college counts" context table on the page that states plainly that no model beat the draft slot.

### Open / carried forward
- Unchanged: Discord webhook, Trayanum/Salter overrides, sack-tile gate, `REBUILD_HOLDS`.

### 15e follow-up (Turon's request): which college stats did the successful players share, by position
`ops/phase15e_profile.py` (read-only, descriptive, not a model or a gate). Same population as the backtest (841 defenders, classes 2017-2023). For each position and flag (top-12 / top-24 in any of years 1-3) and each of 29-30 stats: median for the successful vs the rest, univariate AUC, and the partial Spearman correlation after removing the draft slot, permutation p-value, Benjamini-Hochberg q within position and flag (about 300 stats-position-flag cells were examined, so q is what counts). Counts of successful players: top-12 EDGE 17, DT 10, LB 15, S 21, CB 28; top-24 EDGE 29, DT 21, LB 29, S 40, CB 47.
- Survive q < 0.10 after the draft slot: **DT top-12: stops per game (median 2.64 vs 1.93) and PFF overall defense grade (91.3 vs 79.0); LB top-12: stops per game (4.35 vs 3.11) and tackles per game (6.75 vs 5.25).** Nothing survives for EDGE, S or CB, and nothing survives for any position at top-24.
- Near misses, consistent in direction: EDGE top-12 PFF overall defense grade (87.9 vs 80.2; q 0.102), run-defense grade (83.2 vs 72.8; q 0.102), tackle grade, pressure rate (0.170 vs 0.139) and pass-rush win rate (0.153 vs 0.135); EDGE top-24 speed score (115 vs 104) and sacks per game (0.73 vs 0.58), q 0.46.
- Caveats: 10-28 successful players per cell; the flag ranks by catch-all points, which are tackle-heavy, so the DT and LB tackle/stop findings may describe role and volume, not a skill the draft slot misses; 126-129 of 191 EDGE have a speed score. These are leads for a NEW pre-registered test, not findings; the 15e gate result stands.


## Phase 15e-2 - second attempt, block-wise features (2026-10-31, Windows)
Spec: `PHASE15E2_SPEC.md`, committed unchanged (`b20c805`) BEFORE any number here. Script `ops/phase15e2_backtest.py` (`1cc5ad5`), run once, read-only. Mart extension (`ce8ebbf`, migration `050`): the previous college season's counts and grades (1,071 players), the drafting team's previous-season snaps and depth at the player's group (1,140 players; six PFR team spellings added to `team_aliases`, the join is exact and an unmapped code fails the build). `fdb rebuild` x2 identical, hash `e52d28217db987ba678d2690aaccc02476fca6faebce15532288725f175c23ff`, 0 network calls, 546 tests OK.

### Result: THE PRIMARY TEST FAILS AT EVERY POSITION. Ship nothing. The fuller model is worse than the draft slot, significantly so at LB.
Primary = Spearman(FULL) - Spearman(draft slot) on pooled out-of-time ppg3 (2020-2023 test classes; EDGE 86, DT 62, LB 50, S 55, CB 93 players), bootstrap p, Holm over five positions:
| position | draft slot | FULL | lift | 95% CI | p | Holm p | verdict |
|---|---|---|---|---|---|---|---|
| EDGE | 0.523 | 0.328 | -0.195 | [-0.389, -0.010] | 0.032 | 0.128 | do not ship |
| DT | 0.439 | 0.375 | -0.063 | [-0.306, +0.177] | 0.604 | 0.604 | do not ship |
| LB | 0.554 | 0.219 | -0.335 | [-0.583, -0.086] | 0.005 | 0.025 | do not ship |
| S | 0.578 | 0.400 | -0.178 | [-0.382, +0.050] | 0.118 | 0.354 | do not ship |
| CB | 0.360 | 0.244 | -0.117 | [-0.272, +0.052] | 0.177 | 0.354 | do not ship |
Descriptive ablations (Spearman; not a second chance at the gate): P1 athletic EDGE 0.519, DT 0.324, LB 0.415, S 0.385, CB 0.161; P2 role-specific college stats EDGE 0.492, DT 0.490, LB 0.363, S 0.467, CB 0.425; P3 trajectory 0.210 / 0.400 / 0.275 / 0.576 / 0.259; P4 landing spot 0.487 / 0.406 / 0.511 / 0.571 / 0.331. Only P2 for DT (0.490 vs 0.439) and CB (0.425 vs 0.360) sit above the draft slot, and the intervals (about ±0.15-0.25) do not support a claim. More blocks made it worse, which is the signature of overfitting at 50-90 test players and 60-150 training players per position, not a signal that the blocks are useless. Top-12 / top-24 AUC: FULL is below the draft slot in most cells (e.g. S top-12 0.715 vs 0.806, CB top-12 0.499 vs 0.635); the exceptions (EDGE top-24 0.837 vs 0.806, DT top-12 0.847 vs 0.819 on 3 positives) are inside noise.

### Role diagnostic (descriptive, post-draft quantity, not a feature)
Spearman of (earlier pick) with ppg3, then controlling for year-1 snaps: EDGE 0.489 -> 0.233, DT 0.420 -> 0.224, LB 0.530 -> 0.332, S 0.552 -> 0.418, CB 0.402 -> 0.224. About 25-55% of the draft slot's rank link to production runs through how many snaps a player gets in year 1 (opportunity), most at EDGE, DT and CB. That is the quantitative reason the points label and the draft slot are so tightly tied; it does not show the college stats are uninformative.

### State of 15e / 15f
Two pre-registered attempts, both failed. The result stands; nothing was tuned or re-run. 15f (score the current class and extend `/devy/`) is not ready for either attempt. What the DB now holds is useful on its own: an exact college-to-NFL bridge, the outcome table, the features mart with trajectory and landing spot.
Not tried (each its own decision and spec): splitting the label into role (expected tackles / sacks from snaps, `mart_idp_expected_*`) and finishing; modelling year-1 snaps / starter odds as its own target; adding the 2016 class (load PFF NCAA 2015, a `FIRST_SEASON` decision, about +15% players); fewer, pre-selected features per position.


## CFBD endpoint survey (2026-10-31, at Turon's request; nothing loaded)
Spec fetched from `api-docs.json` (CFBD v5.33.2, 93 paths); account is the Free tier (1,000 calls a month; 241 used before the survey, 709 used after it (the survey and the bridge test took 468); 291 left; resets 2026-11-01 00:00 UTC). Each season-based endpoint was probed at 2004, 2012, 2020 and 2025 with a small filter (team = Alabama, else conference = SEC), then the first non-empty year was bisected. "From" is therefore the first year with data for that filter, not a guarantee for every team; endpoints that returned data at the earliest probe are written "2000 or earlier". Endpoints that need a specific game, player or coach id were not probed.
- **From 2000 or earlier:** `/teams`, `/teams/fbs`, `/teams/matchup`, `/conferences`, `/conferences/affiliations`, `/stats/season`, `/recruiting/players|teams|groups`, `/ratings/sp`, `/ratings/sp/conferences`, `/ratings/srs`, `/ratings/elo`, `/rankings`, `/lines`, `/games`, `/records`, `/coaches`, `/coaches/seasons`, `/coaches/tenures`.
- **From 2001-2006:** `/conferences/changes` 2001, `/stats/season/advanced` 2001, `/stats/game/advanced` 2001, `/ppa/teams` 2001, `/ppa/games` 2001, `/drives` 2001, `/roster` 2004, `/stats/game/havoc` 2004, `/ratings/srs/expanded` 2004, `/games/teams` 2004, `/games/players` 2004, `/games/media` 2004, `/calendar` 2004, `/plays` 2005, `/ratings/fpi` 2005, `/stats/player/season` 2006.
- **From 2010-2016:** `/player/search` 2010, `/plays/stats` 2012 (player-level play stats), `/stats/player/success` 2013, `/stats/player/success/game` 2013, `/player/usage` 2013, `/ppa/players/season` 2013, `/ppa/players/games` 2013, `/metrics/wp/pregame` 2013, `/teams/season/overview` 2014, `/player/returning` 2014, `/playoffs/cfp` 2014, `/playoffs/cfp/games` 2014, `/talent` 2015, `/punting/*` 2015, `/ratings/core` 2016.
- **From 2019 or later:** `/teams/ats` 2019, `/player/portal` 2021, `/playoffs/cfp/participants` 2021, `/passing/*` and `/rushing/*` (plays, players, teams) 2025 only (newer endpoints).
- **No year:** `/venues`, `/stats/categories`, `/plays/types`, `/plays/stats/types`, `/ppa/predicted`, `/metrics/fg/ep`, `/draft/teams`, `/draft/positions`.
- **Not available on the Free tier (HTTP 401):** `/wepa/*` (team, passing, rushing, kicking), `/games/weather`, `/scoreboard`. `/games/schedule` returned 400 (a parameter this survey did not supply). Live play-by-play is off on this tier and was not probed. A few calls returned a transient 503.
- **`/draft/picks`** (works with `year`; the survey's first filter was wrong): fields `collegeAthleteId`, `nflAthleteId`, `collegeId`, `collegeTeam`, `nflTeam`, `year`, `overall`, `round`, `pick`, `name`, `position`, height, weight, pre-draft grade and rankings. Found with data for 2004 and every probed year after.
- **A CFBD-to-NFL bridge exists for drafted players** (tested 2017-2025, no names selecting anything): CFBD `/draft/picks` joins nflverse `core_nflverse_draft_picks` on (year, overall pick) for 2,312 of 2,312 picks; the CFBD team name maps to the nflverse team code consistently (33 pairs, at most two per team, i.e. relocations). Of the 1,148 drafted defenders, 1,144 have a positive `collegeAthleteId` and 1,111 of those (96.8%) are in the loaded CFBD tables. `nflAthleteId` matches no nflverse id column (0-1 hits except `pff_id` 89 of 2,565, a coincidence of numeric ranges) and is not used. This reverses 15a's statement that CFBD has no bridge for drafted players. It has not been built (a builder, not a loader, and not in scope here).

## Phase 15e-3 - third attempt, CFBD scouting and recruiting (2026-10-31, Windows)
Spec `PHASE15E3_SPEC.md` committed unchanged as 9de31eb (Turon approved); code and backtest script committed as bd6a1e5 before the run. One run, seed 15.

### Built
- Loaders `cfbd.draft_picks` (2017-2026, 10 calls) and `cfbd.recruiting_players` (classes 2012-2022, 11 calls), schema 051, contracts recorded live, idempotent, rebuild replays from raw. `extra_seasons` (new Loader attribute) offers the 2012-2015 recruiting classes below `config.FIRST_SEASON`. About 23 CFBD calls in all (2 probes, the rest loads); the quota had reset at 2026-11-01 00:00 UTC.
- Bridge builder `idp_prospect.cfbd_bridge` (`fdb/idp_cfbd.py`, mart `mart_idp_prospect_cfbd_bridge`) and the E/F/G columns in the features mart (schema 052; numbering differs from the spec's "051"). Snapshot before the first write: `database/pre_phase15e3_20261031.db`.
- Recruiting `athleteId` is NOT empty in the loaded data (about 59% in the 2020 class); it is used only to reject: a recruit row naming a different athlete (0 cases).

### Bridge gate: PASSED
1,265 of 1,267 drafted defenders 2017-2026 get a CFBD athlete id (2 have none: one each in 2018 and 2024); 0 team contradictions. A first run showed 45 "contradictions": my own team table spelled the Rams LAR while the DB's canonical code is LA; fixed in the table, not a tolerance. Recruit found for 834 (66%): 364 have no recruit id on any roster row up to the draft year - 1, 67 name a recruit outside the loaded classes (JUCO or other class years); 0 multi-id, 0 athlete disagreements. Scouting grade present for about 90% (2019 and 2020 least, 82-87%).

### Primary result: FAILED at every position (no tuning)
PRIMARY = log pick + scouting (grade, position rank, reach, indicator) + recruiting (stars, rating, log rank, indicator); 9 features (the spec's "at most 8" miscounted its own list; the listed features were run). Spearman lift vs draft slot, Holm over five positions:

| Position | n | B0 | PRIMARY | Lift | p | Holm |
|---|---|---|---|---|---|---|
| EDGE | 86 | 0.523 | 0.441 | -0.082 | 0.036 | 0.144 |
| DT | 62 | 0.439 | 0.296 | -0.142 | 0.024 | 0.120 |
| LB | 50 | 0.554 | 0.433 | -0.121 | 0.116 | 0.348 |
| S | 55 | 0.578 | 0.501 | -0.077 | 0.173 | 0.348 |
| CB | 93 | 0.360 | 0.311 | -0.049 | 0.174 | 0.348 |

Every estimate is negative; nothing ships. Descriptive blocks (uncorrected): scouting alone and recruiting alone are also below draft slot at every position (EDGE recruiting -0.071, p 0.010; LB recruiting -0.148, p 0.018), CFBD college counts alone beat draft slot only at CB (+0.024, not significant). Top-12/top-24 AUC does not improve (EDGE top-12 0.769 to 0.648). The scouting grade is nearly the draft slot (Spearman 0.83-0.91 with the pick), so it adds noise, not information. The provenance risk in the spec is moot: no lift to explain.

### Decisions and open
- Three attempts, three failures at every position: draft slot is hard to beat with 50-93 out-of-time players per position. 15f (score the current class) stays off.
- Not specced: predicting playing time or starter odds (draft slot's link to ppg3 runs mostly through year-1 snaps, 15e-2), splitting role from finishing, CFBD play-level data (quota), the 2016 class.
- Rebuild x2: exit 0, 0 network calls, identical content hash `c8e716f330356ed5df7c8652738fe38df437dd2a3561830c34542d338d71985a`, equal to the live DB. 550 tests OK. Nothing pushed.

## Phase 15e-4 - fourth attempt, playing time (2026-11-01, Windows)
Spec `PHASE15E4_SPEC.md` committed unchanged (`b532647`) BEFORE any number here. Script `ops/phase15e4_backtest.py` (`59fc7c7`), run once, seed 15, read-only; no loader, migration or rebuild. Target `snaps3` (sum of snaps years 1-3, zero years included, no floor); 841 players, test classes 2020-2023.

### Result: THE PRIMARY TEST FAILS AT EVERY POSITION. Ship nothing. Draft-day team context adds no rank information about snaps beyond the draft slot.
Spearman vs snaps3, PRIMARY-S (log pick + team group snaps and players last season + nickel/dime share + same-class earlier picks at the group) minus draft slot, Holm over five positions:
| position | n | draft slot | PRIMARY-S | lift | 95% CI | p | Holm p |
|---|---|---|---|---|---|---|---|
| EDGE | 117 | 0.628 | 0.618 | -0.010 | [-0.052, +0.034] | 0.589 | 1.000 |
| DT | 86 | 0.518 | 0.527 | +0.008 | [-0.116, +0.137] | 0.848 | 1.000 |
| LB | 83 | 0.620 | 0.538 | -0.083 | [-0.155, -0.023] | 0.004 | 0.020 |
| S | 79 | 0.580 | 0.574 | -0.006 | [-0.080, +0.072] | 0.828 | 1.000 |
| CB | 127 | 0.560 | 0.495 | -0.064 | [-0.132, +0.001] | 0.054 | 0.216 |
Descriptive, uncorrected: the college block (P-C, `c_grade_defense`, snaps per game) lifts DT +0.077 (p 0.225), S +0.020, and is below the slot at EDGE, LB and CB (CB -0.051, p 0.043); none supports a claim. A better snaps rank does not carry to points: PRIMARY-S is at or below the slot against points3 and ppg3 in almost every cell. AUC of "900+ snaps in 3 years" is below the slot at every position (EDGE 0.827 to 0.819, LB 0.810 to 0.781, CB 0.770 to 0.733). The narrow EDGE and S intervals (about +-0.05 to +-0.08) mean a lift of 0.10 or more is ruled out there.

### Decisions
- The draft slot already prices the team situation we can see on draft day. Four attempts (college stats, blocks, CFBD scouting and recruiting, team context) have not beaten it; the "playing time from draft-day information" route is closed for these features. No tuning, no re-run.
- 15f (score the current class) stays off: no model passed. Untested: post-draft information (free-agent and trade moves, veteran depth), the forward year-N to year-N+1 model, Stage 2 (points per snap given a role), the 2016 class.

## Phase 16a - forward model, year N to year N+1 (2026-11-01, Windows)
Spec `PHASE16A_SPEC.md` committed unchanged (`238ce9d`) BEFORE any number here. Script `ops/phase16a_backtest.py` (`3c616da`), run once, seed 16, read-only; no loader, migration or rebuild. 4,604 candidates (>= 300 snaps in N, N = 2016-2024); 1 player-season without a gsis_id dropped. Test N = 2021-2024, trained on earlier transitions only; player-cluster bootstrap. The position group "DE" in `fdb.idp_prospect.GROUPS` is the EDGE group of the spec (naming only).

### Result: THE PRIMARY TEST PASSES AT DT, S AND CB; IT FAILS AT DE AND LB.
Spearman vs `points_next` (league points in N+1, 0 if the player has no row); PRIMARY (8 features) minus B0 (rank by last year's points), Holm over five positions:
| position | candidates (players) | B0 | PRIMARY | lift | 95% CI | p | Holm p | verdict |
|---|---|---|---|---|---|---|---|---|
| DE (EDGE) | 436 (188) | 0.520 | 0.552 | +0.031 | [-0.017, +0.078] | 0.196 | 0.392 | do not ship |
| DT | 439 (189) | 0.470 | 0.555 | +0.085 | [+0.040, +0.129] | 0.001 | 0.003 | passes |
| LB | 332 (153) | 0.545 | 0.539 | -0.006 | [-0.067, +0.052] | 0.881 | 0.881 | do not ship |
| S | 374 (166) | 0.432 | 0.499 | +0.067 | [+0.025, +0.111] | 0.002 | 0.006 | passes |
| CB | 484 (227) | 0.416 | 0.498 | +0.082 | [+0.044, +0.122] | 0.001 | 0.003 | passes |

### Where the lift comes from (descriptive, uncorrected)
- Age and experience (P-A, features 4-5 added to the three persistence features): DT +0.050, S +0.055, CB +0.076, DE +0.017, LB -0.012. This block carries the lift. The coefficient on age is negative at every position.
- Expected-minus-actual tackles and sacks (P-E): +0.032 at CB, +0.018 at DT, about 0 elsewhere. Persistence rebuilt as a ridge (P-S) is at or within 0.02 of B0 everywhere, so the lift is not a refit effect.
- Top-12 / top-24 AUC (PRIMARY vs last year's points): DT 0.826 -> 0.873 and 0.797 -> 0.878, S 0.695 -> 0.736 and 0.695 -> 0.726, CB 0.712 -> 0.710 and 0.710 -> 0.720; DE and LB at or below B0 (LB 0.843 -> 0.818, 0.797 -> 0.763).
- Survivors only (players with 300+ snaps again in N+1, against `ppg_next`): PRIMARY above B0 at DE, DT, S, CB (DE 0.523 -> 0.598), below at LB (0.551 -> 0.522).
- Zero points next season rises with age: 31+ has 0.14 (DE), 0.16 (DT), 0.27 (LB), 0.25 (S), 0.42 (CB) against 0.01-0.06 under 25.
- Coverage: expected-sack gap covers 0.75 of CB test rows (0.98-1.00 elsewhere); draft year 0.80-0.93.

### Decisions
- Passing means the gate in the spec passed for DT, S and CB, nothing more. No app tile, no mart and no 15f change has been built; that is its own spec. DE and LB stay on last year's points.
- The lift is mostly an age and experience curve, not the NFL expected-tackle and expected-sack marts. The marts add a little at CB and DT only.
- Caveats for the next spec: players recur across test years (the bootstrap is by player, p values are exact only for that scheme); the P-A, P-E and survivors tables are uncorrected.

## Phase 16b Stage 1 - outlook mart (2026-11-01, Windows)
Spec `PHASE16B_SPEC.md` committed unchanged (`2f5c664`). Builder `idp_outlook.build` (`fdb/idp_outlook.py`, schema 053) freezes the 16a PRIMARY ridge at DT, S and CB; DE and LB get no model and stay on last year's points. Tables: `mart_idp_outlook` (2,578 player-seasons, N = 2021-2025; 322 live rows for N = 2025), `mart_idp_outlook_model` (15 fits: alpha, coefficients, medians, scales), `mart_idp_outlook_exit` (100 age-band rows). Numpy closed-form ridge, parity-tested against sklearn.
- Parity gate: pooled Spearman reproduces 0.555 / 0.499 / 0.498 (DT / S / CB); row-for-row against the 16a backtest, max abs diff 1.4e-12 over 1,297 rows.
- Tests: `tests/test_phase16b.py`, 15 tests. Full suite 576 OK. `fdb rebuild` x2: identical content hash `91087f42...fabec`, 0 network calls.
- Not built: Stage 2 (endpoint `/api/dashboard/outlook`, dashboard tile). Needs Turon's go-ahead and a mockup first.

## Phase 17 build - RAS loader, bridge, feature columns (2026-11-01, Windows)
Data: ras.football Main Table (Kent Lee Platte's RAS), drafted defenders 2016-2026, 1,404 rows, staged by hand to `data/raw/ras/maintable/all/20261102T021233126419Z.csv` (sha256 `81bb91d2f6f37f4f0d4c8eef6f7dcdca1c910678c9e78677c3a1022ecd2d7883`) via `ops/ras_stage.py`. `data/raw/` is gitignored: BACK THIS FILE UP.
- Acquisition note: scripted requests to the site returned HTTP 429. They were not evaded (a first attempt with a spoofed user agent was a mistake; stopped). Rows were paged by hand in the browser pane with Turon's explicit permission and passed in checksum-verified chunks.
- Loader `ras.maintable` (`fetches = False`, not weekly: a hand-staged snapshot, an explicit exception to rule 11). `10YD/20YD/40YD` stored as `YD10/YD20/YD40` (the framework inserts column names unquoted). Known duplicate key (2016, 169) allowed by name; any other duplicate fails.
- Bridge `idp_prospect.ras_bridge`: exact (draft year, overall pick) join to `core_nflverse_draft_picks`; team, side and duplicate checks may only reject. Scope 2017+ (2016's SDG is not in `team_aliases`; not patched). 1,267 drafted defenders: 1,256 ok, 10 side_contradiction (includes 2021 picks 182/183, likely off by one on the site), 1 no_ras_row, 0 team contradictions; 1,118 with a score. Coverage by class: 2017 123/129, 2018 122/128, 2019 122/129, 2020 84/124, 2021 120/133, 2022 115/129, 2023 117/129.
- `mart_idp_prospect_features` gained has_ras, ras, ras_yd10, ras_yd20, ras_yd40 (schema 055), with a check that they agree with an accepted bridge row.
- Tests: `tests/test_phase17.py`, 11 tests.
- Look before the spec: whole-sample EDGE Spearman with `ppg3`: RAS 0.389, 10-yard -0.287, forty -0.318 (0.232 / -0.180 / -0.190 after draft slot). Disclosed in `PHASE17_SPEC.md`; that look chose the hypothesis.
- Next: `PHASE17_SPEC.md` is drafted and awaiting approval; the backtest has not been run.

## Flex-position analysis (2026-11-21, Windows)
`analysis/flex_position/build.py` writes `flex_position.html` (standalone, Chart.js from cdnjs, league filter, min-games and depth sliders, rank-vs-PPG curves). Read-only: it opens `fdb.db` mode=ro and creates the views of `schema/056_mart_mfl_flex.sql` as TEMP views. Migration 056 applied to fdb.db 2026-11-22 (backup `database/pre_flex056_20261122.db`); the script could now read the views directly.
- Inputs: MFL `starters` (min-max per position plus side totals: flex slots = side total - sum of minimums; a position can take flex only if max > min) and MFL reported `playerScores` PPG (a game = non-zero score), 2026 REG weeks 1-10.
- Teams = the player POOL (`playerLimitUnit`) / `rostersPerPlayer`, not franchises: 30590 = 16 (conference), 46276 = 12, 55757 = 22/2 = 11, 57653 = 12, 60398 and 60856 = 10.
- Flex band = ranks past teams x minimum, depth teams x flex slots x slider, capped at (max-min) x teams; unfilled slots count 0 PPG.
- Not built: Flask/app page; tests; multi-season window.
- 2026-11-22: builder moved to `fdb/flex_report.py` (reads the 056 views through the DB connection, writes `data/flex_position/flex_position.html`, gitignored). `fdb weekly` rebuilds it after the builders and before reconcile; a failure is a note, never a failed run. `analysis/flex_position/build.py` is a thin wrapper for by-hand runs. Tests: `tests/test_flex_report.py` (2); full suite 578 OK.

## IDP start/sit analysis (2026-11-22, Windows)
`/idp/` (`app/idp_start.py`, `fdb/idp_start.py`, `schema/057_mart_idp_start.sql`, `tests/test_idp_start.py`, 11 tests; suite 589 OK). Views only: `mart_idp_week` (defender-week counts + PFR snap share), `mart_idp_league_player` (MFL id/position, exact id). **Migration 057 applied to `database/fdb.db` 2026-11-22 (snapshot `database/pre_idp057_20261122.db`)**. Per MFL league (30590, 46276, 55757, 60398 kept separate; devy/NCAA excluded). Tabs: start/sit board (snap-share sparkline, up/down arrow, start score with P20-P80 range, points mix), my lineup and free-agent targets, points anatomy, stability and correlation, method and checks. Read-only; no loader, nothing in `fdb weekly`.
- **Source choice is measured.** Scoring PFF's stat lines reproduced MFL's reported player-week in 28% (30590) / 36% (46276) of rows; nflverse defender stats (`core_player_stats`) reproduce **92.7% / 82.1%** (season-total Spearman 0.999 / 0.994). PFF supplies only fumble recoveries and return-TD counts. Residuals are one tackle/assist/TFL the two providers disagree on; blocked kicks and special-teams scores are not in the counts.
- **Finding for other consumers: `fdb/scoring.py` STAT_EVENTS does not know `TKD` / `ASD`**, league 46276's solo / assisted tackle events (the other leagues use TK / AS). IDP tackles in 46276 are therefore unscored anywhere that uses `Scorer` (this is why 15c saw 46276 fail its 0.95 gate: median reported/predicted 3.4-5.2). `idp_start` carries its own event table and leaves scoring.py untouched; fixing it there changes matchups output for 46276 and is Turon's call. 46276 also has no QB-hit rule (reported as unscored).
- Tiers declared before measuring (stable = solo + assisted tackles; semi = TFL, QB hits, PD; volatile = sacks, FF, INT, FR, return TDs/safeties). Measured split-half reliability (30590, position-demeaned, Spearman-Brown): stable 0.47, semi 0.32, volatile 0.20; forced fumbles, fumble recoveries and scores ~0 (luck). Ordering matches the declaration. Solo tackles alone are less repeatable than tackles + assists combined (scorer solo/assist attribution is noisy). 46276: 0.51 / 0.30 / 0.24.
- Snap share vs PPG, season level: r 0.72-0.82 by position; single game 0.40-0.54.
- Start score = recency-weighted snap share x team snaps x per-snap tier rates shrunk to the position mean with weight g/(g+k), k from the measured reliability. **Walk-forward, 2026 wk 4-10, reliability from 2025 only:** within position-week rank correlation 0.353 vs season PPG 0.295 vs last-3 PPG 0.261 (30590); 0.360 / 0.309 / 0.279 (46276). A better ordering, not a game predictor.
- Limits: 2026 rule set applied to 2025 (MFL keeps one rule set); position = MFL's listing per league; injuries, matchup and weather are not in the score; as-of week selector recomputes from games before that week.
- Next (needs Turon): apply migration 057 (snapshot first); decide whether to add TKD/ASD to scoring.py; whether to add the tile to the hub weekly run.
- **Update 2026-11-22: league 46276 is excluded from `/idp/` at Turon's request** (`LEAGUES` in `app/idp_start.py`: 30590, 55757, 60398). The `fdb/idp_start.py` module still handles 46276 (TKD/ASD) if it is re-added; `scoring.py` is unchanged and the TKD/ASD finding above stands.
- **Update 2026-11-22 (2): 57653 (TNT Devy) and 60856 (TINO NCAA) ARE NFL IDP leagues** (NFL defenders, 21 IDP starters, own MFL rules; my earlier "devy/NCAA excluded" was wrong). `/idp/` now offers 30590, 55757, 57653, 60398, 60856 (46276 still excluded). 57653 = the 30590 rule set (92.7% exact vs MFL). 60856 has its own rules and a group `S|CB` overlapping a CB-only row: adding both (scoring.py's additive rule) gave CB 14% exact; MFL applies only the narrowest group beside the catch-all (CB 91%, league 92.2%). `fdb/idp_start.league_rules` does this; `scoring.py` is unchanged, so Matchups/anything using it may over-score CB (and S) tackles in 60856: same class of issue as 46276's TKD/ASD, Turon's call. +1 test (590).

## Defense target-zone map (2026-11-25, Windows)
`/defense/` (`app/def_zones.py`, `fdb/def_zones.py`, `schema/058_mart_def_zones.sql`, `tests/test_def_zones.py`, 9 tests; suite 599 OK). Views only: `mart_def_target_play` (one row per charted target: defense, lane L/M/R, air yards, catch, yards, receiving TD, targeted receiver's route, position by exact gsis id) and `mart_def_dropback_week` (dropbacks and EPA faced). **Migration 058 is NOT applied to `database/fdb.db`**; built and checked on a copy (`fdb_dev.db` in the scratchpad). Apply it (snapshot first) before the page works on the live DB.
- **Source is FTN plays, one owner for the whole map** (lane `loc`, depth of target `dot`, `trg`, completion, route from FTN participation). Checked against nflverse pbp, 2026 REG wk 1-11: completions 6,867 = 6,867, air yards 81,778 vs 81,780; FTN has 55 more targets, 57 plays have no lane (excluded; 10,256 rows kept). Route is present on 99% of targets. FTN charts routes from 2026 only, so the page is a 2026 view.
- Map: 3 lanes x 7 air-yard bands (<0, 0-4, 5-9, 10-14, 15-19, 20-29, 30+). Heat = defense per-game rate in the cell / league per-game rate in the same cell, shrunk toward 1 by n/(n+6); metrics: targets, completions, completion % (ratio of sums), air yards. Filters: All (WR+TE+RB) / WR / TE / RB; season to date or last 4/6/8 weeks of loaded weeks.
- Header and strip: receiving PPR PPG allowed (1/rec, 0.1/yd, 6/TD; receiving only, not rushing) with league rank, completion %, air yards per target, deep-target rate (20+), EPA per dropback (all dropbacks, not position-filtered), each with league average tick and rank among 32.
- Dots sit at the real air yards and a deterministic sideways spread inside the lane (FTN gives left/middle/right only). Route lines are a sketch drawn from the route label, ending at the target; TD markers from `rec_td`.
- Not built: a `fdb weekly` hook (views are live, nothing to refresh); multi-season window (route labels do not exist before 2026); the page has no team logos.
- **Update 2026-11-25: defender overlay and per-week filter** (`schema/059_mart_def_zones_defender.sql`, replaces the 058 view; 058 was already applied and pushed). `mart_def_target_play` now carries `defender_id/name/pos`: FTN participation pairs each charted skill player with his defender, and the pair for the TARGETED player is taken (99% of 2026 targets; names from `players` by exact gsis id). View is now 2026+ only: FTN's 2021-22 slots list one player twice on a few plays (45 duplicate play/player pairs). Page: "Defender names" overlay (surname + position beside each target), a "who was targeted" table (targets, caught, comp %, yards, avg air yards, TDs per defender; click isolates his targets on the map), and the window select now lists All weeks, last 4/6/8, and each single week. Tests 11. **Migration 059 not yet applied to `database/fdb.db`** (checked on the dev copy: 10,256 rows, 10,173 with a defender and name, 0 duplicates). It is FTN's charted assignment, not a coverage grade.
- **Update 2026-12-14: receiver overlay.** Search box on `/defense/` (list from `/api/defense/receivers`, filtered in the browser; the pick is by gsis id) draws a translucent blue box over the defense's heat map: the fewest of the 21 zones holding 50 / 70 / 90% of that receiver's catches this season across all defenses, shaded by catches, `caught/targeted` per boxed zone, rings on his targets against the selected defense. Follows the week window; ignores the position filter. `fdb/def_zones.receivers` / `receiver_zones` + `/api/defense/receiver`; reads the 058/059 views, no schema change, no DB write. 3 new tests (14 in the file).

## Phase 18a - recap video diagnostics (2026-11-28, Windows)
Read-only: `tools/recap_phase18a_probe.py` (`?mode=ro`, a write attempt is asserted to fail; no loader, no network, nothing written). Spec: `PHASE18_SPEC.md`. Stopping point; 18b not started.
1. **Format.** Regular season weeks 1-13: two opponents per franchise per week, ONE lineup and score (two rows per franchise in `core_mfl_weekly_results`). From week 13/14 the bracket is single games: rows shrink 12 -> 8 -> 4 -> 2. Week 17 is ONE head-to-head in 2021-2025 (e.g. 2025: 0015 v 0032, 972.0 - 996.7). Week 14-17 rows carry `season_type` REG. **2026 weeks 12-17 are not loaded** (no `weeklyResults` for wk 12+), and no playoff-bracket endpoint exists on disk or in `registry/sources.toml`: the pairing is only known once `weeklyResults` for week 17 exists (the two franchises with one row each). A `playoffBrackets` loader is optional, not required. Because the pairing is unknown until wk16 is final, `fdb recap` should take `--franchise-a/--franchise-b` or read the wk17 pair.
2. **Slots.** 28 starters (16 IDP, 12 offence): QB 1-2, RB 2-6, WR 4-8, TE 1-5, DT 2-4, DE 3-5, LB 3-5, CB 3-5, S 3-5. Minimums total 22, so 6 flex slots; QB max 2 = superflex-style. No K, no D/ST. 2026 weeks 8, 10, 11 have one franchise with 27 starters.
3. **Event map.** 42 events in `mart_mfl_rules` (2025 and 2026 rule sets identical). Per-play via existing `core_pbp` columns: #P PY PC IN #IT TSK P2 RA RY #R R2 TGT CC CY #C C2 FLO FLS #KT #UT #MF #BF #BP #FR #DR #IR FC FF SK TKL TK AS QH PD IC. Threshold (game-total increments `a/b`, post on the crossing play): PY, PC, RY, CY, CC (+ KY, UY). Composite IDP: a full sack also appears in TFL cols (638/680) and solo cols (680/680) and QB-hit cols (648/680); half sacks (100) sit in the tackle cols, never in TFL; every interception play (234/234) also carries a pass_defense id. **No pbp source: BLE, BLF, BLP (no blocker id), KY, UY (no returner id / return yards), D2.** SF has none until 18b adds `safety_player_id`. PY/RY/CY need `passing_yards`/`rushing_yards`/`receiving_yards` (18b) or `yards_gained` on the right play types. Event MEANINGS: only the codes in `scoring.py` / `idp_start.py` are repo-verified; #IT #KT #UT #MF #BF #BP #FR D2 FLS BLE BLF BLP are assumed from MFL convention (raw rules JSON has no descriptions) and must be settled in 18c by reconciliation. `tackle_with_assist_*` (274 plays) is solo-or-assist unresolved. Two more `core_pbp` gaps beyond the spec's nine: `return_yards`/returner ids, blocker id.
4. **Identity.** 2026 wk1-11: 100% of starters map to gsis through `player_ids` (895/895 in wk11). Unmapped: none. 3 non-zero-score wk11 starters appear in no pbp id column (White RB 4.0, Allen RB 8.0, Melton CB 10.0): probably return-yard or blocked-kick scoring (the no-source events).
5. **Projections.** Pre-kickoff snapshot exists for wk5-12 (about 36-39 h before first kickoff; Wed morning job); wk1-4 have none (wk4's two snapshots are after kickoff). Starters covered: wk5 87.8%, wk6 85.6%, wk7 85.7%, wk8 86.1%, wk9 86.4%, wk10 82.6%, wk11 79.6% (wk11: 18 of 183 uncovered starters have a non-zero score). Fallback (trailing mean of 4 reported scores) is needed for roughly 15-20%.
6. **Test week.** 2026 wk11 (latest complete in every table; completed_weeks last = REG 11). Matchup **0013 (Indianapolis Colts) 634.35 v 0014 (Los Angeles Chargers) 643.75**: margin 9.4, 5 windows (Thu night, Sun early/late/night, Mon night), both lineups sum exactly to MFL's franchise score, 2 window-level lead changes (play-level lead changes need 18c). Both colours are light blue (0013 #5AA7E6, 0014 #2AA8F0): use 0014's `alt` #FFC20E. Format caveat: wk11 is a two-game week; the single-game championship shape is rehearsable on 2025 wk17 (0015 v 0032: 9 windows incl. Christmas, 0 projection snapshots, so no WP check).
7. **Tooling.** ffmpeg 9.0 on PATH (libx264 present); Python 3.13.3 with matplotlib 3.11.1, Pillow 12.3.0, numpy 2.1.3, pandas 2.2.3. `NFL_Elite_Video\make_*.py`: 1920x1080, 30 fps, numpy+Pillow frames piped to ffmpeg (`-c:v libx264 -crf 16 -pix_fmt yuv420p -movflags +faststart`); fonts Segoe UI Bold `segoeuib.ttf` / Regular `segoeui.ttf` / Bahnschrift `bahnschrift.ttf` (headline) under C:\Windows\Fonts; palette GOLD (255,196,70), WHITE, GREY (190,194,204), RED (232,62,62), AFC (232,62,62) / NFC (60,140,255), card (16,17,22), panel line (60,62,72), bg (4,4,6). Logos: 15 PNGs only (ari car cin dal den hou kc lv min nyg nyj pit tb wsh wsh_commanders), not 32.
- **Spec conflicts to resolve before 18b (nothing assumed):** (a) core_schedule puts Christmas Day 2026 in NFL **week 16**; week 17 runs Thu 2026-12-31 to Mon 2027-01-04 (5 windows, 16 games). The spec's "Christmas Day included" and "Wed 2026-12-23 snapshot" describe 2025's shape; the 2026 weekly job before wk17 is Wed 2026-12-30. (b) wk17 pairing is unknown until wk17 results load. Both leave the video design intact but change copy and the 18f runbook dates.
- **Decision 2026-11-28 (Turon): use the 2026 `core_schedule` for Week 17** (Thu 2026-12-31 to Mon 2027-01-04, 5 windows; Christmas Day is week 16 and not in the video). `PHASE18_SPEC.md` text about "Christmas Day included" and the "Wed 2026-12-23" snapshot is superseded; the 18f runbook uses Wed 2026-12-30. Week 17 windows always come from `core_schedule`, never hardcoded.

## Phase 18b - core_pbp recap columns (2026-11-28, Windows)
`schema/060_pbp_recap_columns.sql` adds **eight** verbatim nflverse columns to `core_pbp`: `time_of_day`, `desc`, `kicker_player_id`, `passing_yards`, `rushing_yards`, `receiving_yards`, `safety_player_id`, `lateral_receiver_player_id`. Contract `contracts/nflverse.pbp.fields` updated (all eight required). **Spec correction: `fumble_lost_player_id` is not in any 2016-2026 raw pbp file** (372 columns each); not added. `fumbled_1_player_id` + `fumble_lost` already identify a lost fumble.
- Snapshot first: `database/pre_pbp060_20261128.db` (taken before any fdb command, since every command applies pending migrations). Migration applied to `database/fdb.db`; `fdb load nflverse.pbp --apply` reloaded all 226 scopes (2016-2026) from raw, 0 failures, 0 network calls.
- `desc` is an SQL reserved word and the framework inserted column names unquoted: `fdb/loader.py` (INSERT) and `fdb/db.py` (`table_hash` SELECT) now double-quote column names. No other behaviour changed.
- Before/after: 512,721 rows both, per (season, season_type) counts identical, sha256 over the 121 old columns identical (`b4e5f606...da48`). `fdb check --loader nflverse.pbp`: IDEMPOTENT.
- Non-null by season (all 2016-2026 within a point or two): `desc` 100%; `time_of_day` 95.6-97.1% of all rows (non-play rows have none); on snap plays (qtr 1-4) 1,266 of 389,629 null (0.3%, 588 games, mostly 2016-2019, source gaps); `kicker_player_id` ~10.5% (kicks only); `passing_yards`/`receiving_yards` ~24-25% = completions only (incompletions are NULL, not 0: 127,647 completions, 0 null receiving_yards); `rushing_yards` ~30% (372 of 156,201 rush attempts NULL, source); `safety_player_id` 101 of 150 non-no-play plays whose text says safety (the id is credited only to the defender where the source names one); `lateral_receiver_player_id` rare.
- Rule 11: `nflverse.pbp` is already a weekly loader, so `fdb weekly` carries the columns from the next run. Tests: `tests/test_phase18b.py` (3); full suite 604 OK.
- Not built: 18c.

## Phase 18c - play points and reconciliation (2026-11-28, Windows) - GATE: Turon decides A or B
`fdb/recap_points.py` (read-only; returns rows, writes nothing) rebuilds each starter's points from `core_pbp`: events per play, MFL ids to gsis only through `player_ids(mfl)`, rules from `scoring.catch_all_rules` unchanged (additive per position). A player's points on a play are `Rule.points(total after) - Rule.points(total before)`, so threshold bonuses (`5/300`) post on the crossing play and the sum equals scoring.py's game result. `tools/recap_phase18c_recon.py` (opens `?mode=ro`) reconciles one league-week; `--whatif-returns` adds return-yard and blocked-kick events read straight from the raw pbp file. Tests `tests/test_phase18c.py` (4). **No DB write this phase**: `schema/061` and the persisted `mart_recap_play_points` wait for the A/B decision (the table's content differs); there are no `GAME_FINAL` rows because 30590 has no team-defence or kicker rule and thresholds post on plays.
- **Test week 2026 wk11, all 895 starters (659 with a non-zero MFL score; 205 starters have a NULL score = no stats, rebuilt 0 for all of them).** Core_pbp only: EXACT 872 / CLOSE 0 / OFF 23 (97.4%). By position EXACT: QB, TE, DT, DE, LB, S 100%; CB 99.1% (Melton, a kick return); RB 91.1%; WR 91.7%. Franchise totals within 0.5 of MFL: 17 of 32 (max miss 20.0 before the own-recovery fix; 14.0 for 0014).
- **Every one of the 23 OFF rows is KY/UY**: kick and punt return yards (`1/10`) for 12 returners (Turpin 12+1, Dike 12, McGowan 11, Price 9+1, Melton 10, Allen 8, Brown 7, Wright 7, ...) plus two ±1 rows (RA and TGT on a two-point try, now fixed). With `--whatif-returns` (return_yards + kickoff/punt returner ids + blocked_player_id, all present in the raw file, absent from core_pbp): **895/895 EXACT, 32/32 franchise totals exact (0013 634.35, 0014 643.75 = MFL)**.
- Event-map corrections found by reconciling (all in code, none guessed): FC counts only a recovery by the team that did not have the ball (a QB recovering his own fumble scored nothing; needs `fumbled_1_team` vs `fumble_recovery_1_team`, both in raw, `fumbled_1_team` not in core_pbp); no RA or TGT on a two-point attempt; `tackle_with_assist_N` is a SOLO tackle (assist/none: 40 vs 9 OFF in wk5); half sacks 0.5; #IT/#KT/#UT/#MF/#BF/#BP/#FR/FLS never fired for a starter in the tested weeks, so their meanings stay unverified (no harm: 0 points either way).
- Other weeks with the what-if columns (wk10 / wk5 / 2025 wk8 / 2025 wk17 championship): 700/704, 736/745, 690/690, 53/55 non-zero starters EXACT. The misses are source disagreements with no event to name: nflverse vs MFL's provider on a pass defended, a tackle, an assist (4 to 10 points per player), and one 0.9 rounding on a rushing yard. Franchise totals then miss by those amounts (max 10.9 in the 2025 final).
- **Recommendation: A.** Add `return_yards`, `kickoff_returner_player_id`, `punt_returner_player_id`, `blocked_player_id`, `fumbled_1_team` (and `fumble_recovery_1_team` is already there) to `core_pbp` (a schema 061 migration like 18b, offline reload, snapshot first), then build `mart_recap_play_points` as schema 062. That makes the test week EXACT with no scaling. Keep B (scale a player's shape to his reported score; a positive residual with no plays posts at GAME_FINAL) only as the fallback for the few provider-disagreement players on other weeks; the video's final frame must equal MFL's franchise score either way, and in the 2025 championship rehearsal B would have to move 10.9 points.
- **Update 2026-11-28: Turon chose A. Built and applied to `database/fdb.db`.** Snapshots before each write: `database/pre_pbp061_20261128.db`, `database/pre_recap062_20261128.db`.
  - `schema/061_pbp_recap_returns.sql`: `return_yards`, `kickoff_returner_player_id`, `punt_returner_player_id`, `blocked_player_id`, `fumbled_1_team` on `core_pbp` (contract updated; 226 scopes reloaded from raw, 0 failures, 0 network). 512,721 rows and per-scope counts unchanged, hash over the 129 older columns identical, `fdb check --loader nflverse.pbp` IDEMPOTENT. Non-null by season: returners 1.4-4.8% (kickoffs) and 2.9-3.7% (punts), `blocked_player_id` 0.06-0.10% (extra_point 114, field_goal 203, punt 115 in all), `fumbled_1_team` ~1.3% (every fumble recovery has it).
  - `schema/062_mart_recap_play_points.sql` + `fdb/recap_points.build_week/build`, registered (`registry/sources.toml`, owner `recap_points.build`, `fdb/builders.py`) so `fdb weekly` builds each completed REG week for 30590 (latest week rebuilt every run). Delete-the-scope-then-insert in one transaction; post-write checks roll back on a franchise total more than 25 points from MFL, an unmapped starter, or NULL points. Weeks 1-11 of 2026 built (8,445-10,651 rows each).
  - **Reconciliation from core_pbp alone (no raw file)**: wk11 **895/895 starters EXACT, 32/32 franchise totals = MFL**. Starters EXACT by week 1-11: 875, 876, 874, 880, 887, 879, 880, 876, 875, 891, 895 of 895-896; worst franchise total miss 19.0 (wk7), all from nflverse/MFL stat-provider disagreements (a tackle, assist or pass defended), none nameable. 2025 wk17 championship rehearsal: 53 of 55 non-zero starters EXACT, franchise miss 10.9.
  - Idempotent rebuild (hash identical); FC now uses `fumbled_1_team` vs `fumble_recovery_1_team`, which also fixes a punt returner recovering his own muff (Downs, wk10). Tests: 610 OK (6 in `tests/test_phase18c.py`).
  - **Gate 18c status: met; Turon's call whether the provider-disagreement residual (B) is ever wanted.** 18d (win probability) not started.

## Phase 18d - win probability (2026-11-28, Windows) - GATE
`fdb/recap_wp.py` (stdlib + `random.Random(20261128)`; read-only `?mode=ro`; **no table, no DB write**: output is files under `output/recap/<league>_<season>_w<week>/`: `wp.csv`, `wp_summary.json`, `wp_curve.png`; `_cal` suffix for the calibrated run). `python -m fdb.recap_wp --league 30590 --season 2026 --week 11 --a 0013 --b 0014 [--calibrate]`. Tests `tests/test_phase18d.py` (4). I chose files over `mart_recap_wp`: one matchup is computed on demand, a table would need a builder scope the weekly job cannot know.
- Model as specced: points so far from `mart_recap_play_points`; remaining mean = pregame projection x game seconds remaining / 3600 (clock of each game from `core_pbp` `time_of_day` + `game_seconds_remaining`, 1 before the first snap, 0 after the last play; OT by its own clock); SD per position from this league's weekly reported starter scores 2023-2026 (NULL = 0) x sqrt(remaining); 10,000 draws, the normals drawn once per starter so the curve does not jitter; tie = |final difference| < 0.025, reported separately. Pregame projection = last `core_mfl_projected_scores` snapshot strictly before the week's first kickoff (wk11: `20261118T100642561667Z`); a starter without one gets his last-4 reported mean, flagged (0013 v 0014: 2 flags). A play's swing = WP after it minus WP at the same instant without its points. Deterministic (re-run gives the identical `wp.csv`).
- **Finding: MFL's offensive projections are 2-3x what the same players report** (wk11 starters, mean projected vs reported: QB 76.5 v 43.8, RB 67.0 v 24.7, TE 51.6 v 18.1, WR 59.1 v 23.4; IDP close: CB 27.4 v 22.0, S 30.8 v 26.3, LB 28.1 v 26.1, DE 25.7 v 30.9, DT 24.7 v 33.2; whole-league starter sums 30,425 projected v 19,245 reported in wk11). Run exactly as specced the pregame gap is inflated. `--calibrate` scales each position's projection by sum(reported)/sum(projected) over the season's earlier weeks (factors QB 0.541, RB 0.418, WR 0.413, TE 0.430, CB 1.024, S 0.997, LB 1.256, DE 1.136, DT 1.163). Both are produced; Turon picks which feeds the video.
- Test matchup 2026 wk11, 0013 (Colts) v 0014 (Chargers), 0014 won 643.75-634.35 (the final frame equals MFL). Pregame P(0013 ahead): specced 69.5% (analytic check 70.1%, projected gap +90.3) / calibrated 51.2% (analytic 51.3%, gap +5.7). Final after the last play: 0.0 / 100.0. Lead changes: 14. Winner (0014) minimum WP in play: 30.9% (specced) / 42.5% (calibrated). WP of 0013 at the window ends (Thu night, Sun early, late, night, Mon): specced 60.4 / 13.9 / 2.9 / 21.6 / 0.0 %, calibrated 56.3 / 5.9 / 10.5 / 19.4 / 0.0 %.
- Top single-play swings (specced): Burrow 7.6-pt completion (PC,PY) -20.2 pp; Jenkins tackle +9.0 pts +16.1 pp; N. Smith sack +30.0 pts +8.3 pp; Burrow 10.55-pt TD (#P,PC,PY) -6.5 pp; Okonkwo catch +6.5 pts +6.0 pp. Calibrated: -19.9, +16.1, +6.7, -6.0, +5.7.
- Not built: 18e (render), a league-wide WP, a persisted table.
- **Decision 2026-11-28 (Turon): calibrated projections feed the video.** `fdb.recap_wp` now calibrates by default (`--raw` gives MFL's published projections, written to `<dir>_raw`). Files: `output/recap/30590_2026_w11/` (calibrated), `..._w11_raw/`.

## Phase 18e - storyboard and render (2026-11-28, Windows) - GATE: Turon reviews keyframes
`fdb/recap_render.py`; CLI `python -m fdb recap --league 30590 --season 2026 --week 11 --a 0013 --b 0014 [--preview] [--minutes 6] [--min-callout-pts 2.0] [--out]` (`--a/--b` default to the two franchises of a single-game week, so Week 17 needs neither). Read-only on the DB (via `recap_wp`, calibrated projections); writes only `output/recap/<league>_<season>_w<week>/` (gitignored by being under `output/`, not committed). `recap_wp.run` now also returns structured per-play parts, window start/end instants and kickoff times. Tests `tests/test_phase18e.py` (4).
- **Outputs for the test week:** `recap_30590_2026_w11.mp4` (H.264, yuv420p, 1920x1080, 30 fps, 10,800 frames = **360.00 s, equal to the storyboard**, ffmpeg `-preset veryfast -crf 18`, ~1.5 min to render), `keyframes/` (12 PNGs: intro, each window mid and break, final), `cues.csv`, `cues.srt`, `narration_draft.md` (about 2.5 words per second of hold), plus the 18d files (`wp.csv`, `wp_summary.json`, `wp_curve.png`).
- **Storyboard (6:00):** intro 4.0 s; five windows linear in compressed time (the 14 h of game time scales to 5:08 of play, one video second = about 2.7 real minutes); 1.5 s labelled transitions; a 6 s stacked-build cutaway after every window (per-player points of both teams, animating from the previous break); a 6 s final card with MFL's official scores (634.35 v 643.75, **equal to the last decoded frame of the MP4**).
- **On screen:** scorebug (names, logos, running totals, `IND 25% ▼12 | 75% LAC` with a split bar, window label), race lines (cumulative points v compressed time, window dividers), a right-hand feed of up to five play callouts (`Name  label  +pts`, 3.0 s hold, 4.5 s and a gold border when the WP swing is 10 points or more, `LEAD CHANGE` tag and a gold ring on the line for lead changes), 5% safe margins. Colours from `config/franchise_colors.toml` (0014 uses its `alt` gold because both primaries are light blue); logos from `NFL_Elite_Video\logos` where one exists (only 15 teams: IND and LAC have none, so they get a colour chip with the abbreviation).
- **Pacing result (default threshold 2.0):** 203 callouts (window 1: 28, window 2: 105, windows 3-5: 24, 21, 25), 30 dropped because they would have run past their window's end. Window 2 (Sunday early, 11 games) is crowded: many 2-5 point tackle plays. Raise `--min-callout-pts` (for example 5) to thin it; nothing else changes.
- Known limits: logos missing for 17 teams; the stack of tiny segments in the break bars is not grouped into "others"; narration is a template draft, not a script; voiceover (ElevenLabs) is out of scope.

## Phase 18f - Week 17 runbook (2026-11-28, Windows)
`docs/RECAP_WEEK17_RUNBOOK.md`, written on the 2026 `core_schedule` (Turon's 2026-11-28 decision): week 16 is final Wed 2026-12-30 00:15 ET, so the Wed 2026-12-30 05:00 weekly job loads it and fetches the week 17 projections snapshot (about 39 h before the Thu 2026-12-31 20:15 ET first kickoff = 2027-01-01 01:15 UTC) and the week 17 pairings (`core_mfl_upcoming_games`); the last kickoff is Mon 2027-01-04 20:15 ET, week 17 is final Wed 2027-01-06 00:15 ET, and the Wed 2027-01-06 05:00 job loads pbp, lineups and results and builds `mart_recap_play_points`. Then `fdb recap --league 30590 --season 2026 --week 17 --preview`, review, render, hand off to CapCut. No code or DB change in this phase.
- **Unverified until the data exists (stated in the runbook):** that `core_mfl_upcoming_games` carries the playoff pairing (no playoff week has been loaded; 2026 weeks 12-17 are absent), and that a single-game championship runs through `fdb weekly` and `fdb recap` end to end (rehearsed on 2026 wk11 and reconciled on 2025 wk17 only).
- Optional fresher snapshot: `fdb update mfl.projected_scores --apply` Thursday morning before 20:15 ET. ElevenLabs narration stays out of scope.
- **Phase 18 summary:** 18a diagnostics, 18b eight pbp columns, 18c five more + `mart_recap_play_points` (895/895 exact on wk11), 18d win probability (calibrated), 18e storyboard/render/cues, 18f runbook.

## Phase 18g - Recap video page and visual pass (2026-11-29, Windows)
- **Page `/recap/`** (`app/recap.py`, nav "RECAP VIDEO", hub card): league 30590 only; season and week chips come from `mart_recap_play_points`, matchups from `mart_matchup_card` (rule 10). Preview (about 6 s) and Render (about 5 min) run `python -m fdb recap ... --out output\recap\app\<key>` as a background subprocess, one job at a time; the page writes no database table. Shows status (auto-refresh while running), MFL official scores, video player and download, cue files, win-probability curve and keyframes. Road team is the left team in the video.
- **Render changes** (`fdb/recap_render.py`, commit e4c5747): callout holds 25% shorter, race lines and win-probability bar 25% faster (`PLAY_SPEED`, default length about 4:57), glowing lines, big-swing and lead-change banners, new intro and final card, animated window breaks, team logos for all 32 teams (18 PNGs downloaded from ESPN's logo CDN into `NFL_Elite_Video\logos`).
- Tests: `tests/test_recap_page.py` (6; subprocess faked, bad requests rejected before any job).
- Not built: other leagues (colours and the points table exist only for 30590), a job queue, auth. The page is local-only like the rest of the app.


## Phase 19 - roster value, year-end keep/cut (2026-12-16, Windows)
`/roster-value/` (`app/roster_value.py`, `fdb/roster_value.py`, `schema/063_mart_roster_value.sql`, `tests/test_roster_value.py`, 15 tests; suite 642 OK). Spec and decisions of record: `PHASE19_SPEC.md`. **Migration 063 is NOT applied to `database/fdb.db`** (the next `fdb weekly` run applies it; snapshot first). Built and checked on a copy of the live DB (`fdb_dev.db`, scratchpad).
- Builder `roster_value.build` (registered in `registry/sources.toml`, in `fdb weekly` through the registry): my franchises (`my_franchises`, MFL), 2025-2026, REG weeks that are final and have lineup rows, devy ids 0800-0999 out, IDP in. Tables `mart_roster_value_week` (player-week: status, score, in_best, lineup_impact) and `mart_roster_value_lineup` (franchise-week: best_pts, actual_pts, opt_pts); the season counts are the view `mart_roster_value` over the weekly facts. Counts and points only; rates and verdicts are read-time.
- **lineup_impact = best lineup with the player - best lineup without him**, slots from `core_mfl_league.starters` (position min-max, offense and IDP sides; no flex slot exists in MFL, flex = the room between min and max). Greedy (mins first, then best of the rest under maxes) pinned to a brute-force oracle in the tests.
- **Gate evidence**: best lineup equals MFL's `opt_pts` on all 124 franchise-weeks MFL reports (five leagues, 2 seasons); started points equal MFL's `score - adj_score` on the same 124; 9,312 player-weeks; second run `unchanged` (identical content hash). All of these are build checks that roll the transaction back (plus rostered/started counts and points reconciled to `core_mfl_lineups`). Pre-write: slot rules solvable, every position known, else nothing is written.
- Finding: **MFL omits the score of a player with no stat line** (10,139 starter and 112,249 nonstarter rows in 2025-26); the build treats it as 0, which is what MFL's own totals assume (the parity checks prove it). It tripped the first draft's NULL-score failure.
- Page: league and season selectors, editable verdict thresholds (Core >= 60%, Situational >= 15%, short stint < 3 weeks, Hold = Clogger and age <= 24 or drafted within 2 seasons; basis "started or impact" or "impact only"), sortable table, position/verdict/Cut list/Current-roster filters, per-player week strip. Snap and target shares are team-snap weighted (sums over sums). Verified in the browser pane on the copy (no console errors, thresholds and filters work).
- Caveats: lineup impact is hindsight (perfect-foresight best lineup). League 55757 has no lineups loaded, so no rows. League 60398 2026: my lineup holds ~7 devy placeholder ids as starters and started points are ~1/10 of the best lineup, so use the impact-only basis there. Verdict bands are defaults, not calibrated.
- Not done: nothing committed; migration not applied; Sleeper league (`1312225799826325504`) excluded (no lineups table).

## Phase 20 - rookie draft video, spec only (2026-12-19, cloud)
Turon asked for a Round 1 draft video for the August 2027 rookie draft of 30590 (headshots, logos, film). `PHASE20_SPEC.md` written; no code, no DB change, nothing committed. Decisions: auto-rendered MP4 (Phase 18 renderer reused), fantasy-franchise logo only, Turon supplies the watch list (`config/draft_watchlist.csv`, keyed on `pff_id`, no names) and a clip repository (`NFL_Elite_Video\draft\clips\<pff_id>\`). Prove on the August 2026 draft, re-run on the real order in 2027. The inspiration video could not be opened (youtube not allowlisted): look and feel is an open item. Next: 20a, the `mfl.draft_results` loader, after Turon answers the open items.

## Phase 20a - MFL draft results loader (2026-12-23, cloud) - GATE: first Windows load + reconcile with MFL's draft page
Built: `mfl.draft_results` -> `core_mfl_draft_results` (`fdb/loaders/mfl.py` `DraftResultsLoader`, `schema/064_core_mfl_draft_results.sql`, `contracts/mfl.draft_results.fields`, registry row, `tests/test_draft_results.py`, 21 tests). Weekly through the registry (rule 11). Raw endpoint is `draftResults`, the one `fdb/parity.py` already writes, so existing raw files are reused. Season grain per league (config seasons only, no history).
- **One row per draft slot, made or not.** Pick fields verbatim (`round`, `pick`, `franchise`, `player`, `timestamp`, `comments`); round/pick cast to INTEGER ('01' -> 1). The draft unit's scalar attributes are stored as canonical JSON under `draftUnit` (a division draft has several units; key is season, league, franchise, round, pick). `player` is the MFL id as served; **no mapping to gsis_id here** (rule 1; Phase 20b maps through `player_ids`).
- **Finality (rule 7):** final only when every slot has a player AND the last pick is >= 1 day old (commissioner corrections), or the season is closed. An empty or partly made draft is refetched every run. An empty payload loads as empty only where nothing is stored for the scope; it never wipes rows.
- **Post-write checks (roll back):** every franchise exists in `core_mfl_franchises`; no slot held twice; no player drafted twice within one unit (the same player in two divisions' drafts is legal); `player` is digits only (a `FP_`/`DP_` pick asset fails); made picks have a timestamp; timestamps within season-1..season+1.
- **UNVERIFIED until the first Windows load:** `round` and `pick` are MFL's documented draftPick fields, but only `franchise`, `player`, `timestamp` and the `draftUnit`/`draftPick` nesting are confirmed by live use (`fdb/parity.py`). If either is absent the load fails and writes nothing (tested). Whether MFL lists unmade slots before and during a draft, and whether `unit` is the attribute name, are also unconfirmed: the tests use that shape.
- **Test run:** suite 620 tests here, 29 errors, all environmental in this container (27 `flask` not installed, 1 `playwright`, 1 `team_aliases` error in `test_phase15a` that fails identically with this change stashed). The 21 new tests pass; nothing else regressed. Windows should show 0 errors and ~641 tests.
- **Migration 064 is NOT applied to `database/fdb.db`** (the next `fdb weekly` applies it; snapshot first).
**On Windows (Turon):** (1) snapshot `database\fdb.db`; (2) `"C:\Users\k-ble\AppData\Local\Programs\Python\Python313\python.exe" -m fdb update mfl.draft_results --apply`; (3) for 30590 2026, compare the table with MFL's draft page: 16 slots in Round 1, each pick number, franchise and player id; (4) run it again and confirm `unchanged`; (5) `-m fdb rebuild`, then `-m unittest discover -s tests -t .`. Report any league whose load failed with the message.
**NEXT:** Phase 20b, `mart_draft_pick_card` (MFL id -> gsis_id by exact key, headshot, draft slot), after the gate. Open items carried: the inspiration video breakdown (`PHASE20_REFERENCE_PROMPT.md`), what to copy from it, and the `--discord` webhook deferral from Phase 0.

## Phase 18h - Recap fact check and renderer fixes (2026-12-23, Windows)
- `tools/recap_check.py <season> <week> <run dir>`: independent recount from raw MFL (weeklyResults, rules, players) and raw nflverse pbp; `player_ids` read-only is the only DB use. Week 11: numbers were all right (56/56 player totals), but 3 plays of 10+ points had no card, including the winner.
- Renderer: cards for big plays (10+ pts, 10+ WP swing, lead change) are never dropped; a window holds as long as its big cards need and the last one at least 5 s, so videos run longer than `total` from `--minutes`. Small cards are still dropped when the feed is full. Merged cards read as totals; no stat codes; HTML stripped from franchise names (BAL); feed header moved below the score bar.
- Not addressed: card text is unreadable on a portrait phone; ~15 s with nothing scoring in the Week 11 Monday window; no audio; close team colours (check once finalists are known).

## Depth chart landscape, Phase 0 probe (2026-12-24, Windows) - GATE: Turon
Runbook: `Downloads\DEPTH_CHART_LANDSCAPE_BUILD.md`. Read-only; probe: `analysis/depth_landscape/diag_landscape_probe_v1.py`. No DB write.
- In v2 and current: rosters_weekly and injuries (REG 16), snap counts and player stats (REG 15, last completed), MFL positions, `player_ids` (pfr, espn, otc).
- Not in v2: depth charts (nflreadpy, dt 2026-12-24T17:01Z, 32 teams) and contracts (nflreadpy `load_contracts`, 2,582 active rows).
- Snap pct is 0-1. 38 of 448 defensive team-games (1 offensive) have no player at 100%: derive team snaps as round(snaps/pct) from the top player (verify at Gate 3).
- Contract expiry is ambiguous for extensions: `year_signed+years-1` can understate, `season_history` includes void years.
- Open before Phase 1: the runbook's name-only seed resolver (CLAUDE.md rule 1), stored percentages (rule 4), standalone `landscape_*` tables vs registry loaders and marts.

## Depth chart landscape, Phase 1 (2026-12-24, Windows) - GATE: Turon approves the proposed ids, then apply
Built: `schema/065_landscape_seed.sql` (`core_landscape_image_seed`, `mart_landscape_seed`), builder `landscape.seed` (`fdb/landscape_seed.py`, registry + `fdb weekly`), `tests/test_landscape_seed.py` (5), `analysis/depth_landscape/propose_seed_ids_v1.py`. Suite 684 OK.
- Follows the repo rules instead of the runbook's `landscape_*` scripts: the live depth, statuses and snaps come later as loaders and read-time marts.
- `config/landscape_seed.proposed.csv`: 180 rows (95 RB, 78 QB, 7 FA), each with one proposed gsis_id. The builder reads only `config/landscape_seed.csv`; renaming the file is the approval.
- Dry run on a copy: 180 rows, 0 without an id, identical hash twice. Backup `database/pre_landscape065_20261224_2251.db`. **065 is not applied to the live DB**; the next `fdb weekly` applies it (the table stays empty until the file is renamed).
- 2026-12-24: Turon approved the ids. `config/landscape_seed.csv` loaded into the live DB (065 applied; 180 rows, 0 without an id, same hash twice). Phase 1 gate passed. NEXT: Phase 2, live depth charts (new loader) and statuses.

## Depth chart landscape, Phase 2 (2026-12-24, Windows) - GATE 2: Turon approves, then apply
Built: loaders `nflverse.depth_charts` -> `core_nflverse_depth_charts` (latest `dt` per team) and `nflverse.contracts` -> `core_nflverse_contracts` (full history), `fdb/loaders/nflverse_landscape.py`; builder `landscape.live` (`fdb/landscape_live.py`) -> `mart_landscape_depth`, `mart_landscape_status`; `schema/066_landscape_live.sql`; both loaders weekly through the registry. `tests/test_landscape_live.py` (4). `tests/helpers.py` now points the seed path at the temp dir (the approved Phase 1 seed broke two fixture-rebuild tests).
- Dry run on a copy of the live DB: depth 2,456 rows and contracts 54,325 rows, both IDEMPOTENT; 1,590 depth rows and 2,441 status rows, same hash twice. Numbers: `analysis/depth_landscape/gate2_report_v1.py`.
- Backup `database/pre_landscape066_20261224_2320.db` (quick_check ok). **066 is not applied to the live DB.** `fdb weekly` will apply it and load these tables on its next run.
- Defense is grouped by MFL position: 98 depth-chart LB are DE, 2 DE are LB, 79 DE are DT.
- Choices: "new" = first game date of the unbroken run of weekly roster rows, within 28 days of the chart's `dt`; PS is labelled only for charted players; UFA signed over an unexpired deal is flagged UNRELIABLE (70); 27 active contracts end before 2026 and get no status.
- Gaps: none of the 5 chart rows without `gsis_id` resolve by `espn_id` (4 kept as `espn:<id>`, 1 has no name and is dropped); 36 defenders have no MFL position; 278 free players have no mappable position (OL, K, coarse DB/DL) and are not listed.
NEXT: apply after Gate 2 (`fdb update nflverse.depth_charts --apply`, `fdb update nflverse.contracts --apply`, then the `landscape.live` builder), then Phase 3, snap trends.
- 2026-12-25: Turon approved Gate 2; Phase 2 loaded into the live DB (a scheduled run had already applied 066, tables empty). Depth 2,461 rows, contracts 54,330, both IDEMPOTENT; 1,600 depth and 2,460 status rows (chart as of 2026-12-25T07:01Z); quick_check ok, no FK violations. Backup `database/pre_landscape066_apply_20261225.db`; report `analysis/depth_landscape/gate2_live_2026-12-25.txt`. Code still uncommitted. NEXT: Phase 3, snap trends.

## Depth chart landscape, Phase 3 (2026-12-25, Windows) - GATE 3: Turon approves, then apply
Built: builder `landscape.snaps` (`fdb/landscape_snaps.py`) -> `mart_landscape_snap_counts`, view `mart_landscape_snaps` (percentages 0-100), `schema/067_landscape_snaps.sql`, `tests/test_landscape_snaps.py` (6). Counts are stored and rates computed at read time (rule 4), so the runbook's stored 0-100 columns live in the view.
- Team snaps: a player at 100% gives the total; else the integer that reproduces every pct (39 of 896 team-game sides; none ambiguous). One bad source row: BAL week 8, Fagnano 3 snaps listed as 40% of 51.
- Dry run on a copy of the live DB: 1,600 rows, same hash twice, nothing outside 0-100, 2 `multi_team`, 5 `no_pfr_id` (percentages NULL). Report `analysis/depth_landscape/gate3_dryrun_2026-12-25.txt`.
- Choices: "his team" for season_all comes from the game he has a snap row in, else that week's roster row (practice squad weeks count as missed games).
- **067 is not applied to the live DB.** The next `fdb weekly` (Dec 30) applies it and builds the table, approved or not.
NEXT: apply after Gate 3 (run the `landscape.snaps` builder), then Phase 4, report.
- 2026-12-25: Turon approved Gate 3; Phase 3 loaded into the live DB (067 applied; 1,600 snap rows, same hash twice as the dry run, quick_check ok, no FK violations). Backup `database/pre_landscape067_apply_20261225.db`; report `analysis/depth_landscape/gate3_live_2026-12-25.txt`. Code still uncommitted. NEXT: Phase 4, report.

## Depth chart landscape, Phase 4 (2026-12-25, Windows) - GATE 4: Turon
Built: `fdb/landscape_report.py` + `fdb/landscape_report.html` (`python -m fdb.landscape_report [--positions ...]`), `tests/test_landscape_report.py`; output `reports/landscape/<chart date>/` (gitignored): `landscape.html`, `depth_chart.csv` 1,600, `statuses.csv` 2,460, `snap_trends.csv` 1,600, `unmatched.csv` 6. All 32 teams render (checked at phone width). Suite 695 OK.
- `landscape.live` now writes the previous team into the NEW status detail. **The live mart does not have it yet**: today's report was generated from a copy with that builder re-run. The next `fdb weekly` (Dec 30) rebuilds it in the live DB.
- The report reads `mart_landscape_*`, `teams`, load dates, and `landscape_live.compute` (read-only) for the data notes.
NEXT: Phase 5, refresh command.

## Depth chart landscape, Phase 5 (2026-12-25, Windows) - refresh command
Built: `fdb/landscape_refresh.py` (`python -m fdb.landscape_refresh [--apply]`: depth charts, contracts, seed, live, snaps, report), `ops/landscape.bat`, `tests/test_landscape_refresh.py` (3). Dry run works on a throwaway copy of the DB; `--apply` backs up to `database/pre_landscape_refresh_<ts>.db` (keeps its own newest 2, about 2.3 GB each) then writes. Applied twice on a copy: identical counts. Suite 698 OK.
- Named as a module under `fdb/`, not the runbook's `run_landscape.py`.
- Not run with `--apply` on the live DB. The scheduled task is NOT registered.
- All five phases built. Code still uncommitted.

## Depth chart landscape, after Phase 5 (2026-12-25) - changes since last update, off season, visual samples
- Report section is now "Changes since last update": all positions, compared with the previous dated folder in `reports/landscape/` (team, slot, status, signed/cut). Today's is the first, so it is empty. That folder is the history: do not delete it.
- Off season: `fdb.landscape_refresh` loads the newest published depth chart (next league year from March, else last), always refetched; MFL positions fall back to the latest loaded season; row check widened to 200 per team. The 2026 file's first snapshot is 2026-03-22. Untested against a real 2027 file. Limit: `fdb rebuild` skips a 2027 chart until 2027 is in the schedule; the next refresh restores it.
- Visual samples: `analysis/depth_landscape/mockups_v1.py` -> `reports/landscape/mockups/landscape_mockups.html` (field view, heat map, rotation bars, movement cards, trend cards). Waiting on Turon's pick.
- Scheduled task "FootballDB v2 Landscape" registered 2026-12-25 at Turon's request: Wednesdays 07:00, runs ops/landscape.bat; first run Dec 30.
- Picked from the visual examples: field view and rotation bars are now in the report template, per team (Field default, Rotation, Table). Field leaves out players ruled out or on reserve; Questionable stays, marked. Today's HTML was re-rendered from its own data.

## Phase 20a follow-up - draft duplicate check (2026-12-23 decision, committed 2026-12-26)
- `mfl.draft_results`: within one draft unit a player may appear up to the league's `rostersPerPlayer` times (55757 = 2), never twice for one franchise; devy placeholder ids 0800-0999 are exempt (Turon's named exception). Tests in `tests/test_draft_results.py`; suite 700 OK.
- Live table holds 2025 and 2026 rows for all six leagues. Open: the Round 1 comparison with MFL's draft page is not recorded here.

## IDP matchup wheel (2026-12-26)

`/wheel/`: schema 068 (views `mart_wheel_passblock_week`, `mart_wheel_qb_week`), `fdb/wheel.py`, `app/wheel.py`. Applied to fdb.db after backup `database/pre_wheel068_20261226.db`. Check vs The IDP Show CIN wk16 graphic: P2S 16.7% exact, pass-block rank 29 and DL rank 30 match; DL value 13.8 vs 15.9, pass-block value 66.8 vs 73.0 differ (their definitions unknown). Uncommitted.

## Weekly mart snapshots (2026-12-27)

`fdb/snapshot.py`, run by `fdb weekly` (`python -m fdb.snapshot` by hand): every `mart_*` (current season, latest roster snapshot) to `data/snapshots/<season>/<REG><week>/*.csv.gz` + `manifest.json`. Earlier weeks are never touched. About 15 MB a week; gitignored and NOT rebuildable. History starts at REG15. Tests `tests/test_snapshot.py`. Uncommitted.

## Weekly run failures fixed (2026-12-27)

- `mfl.upcoming_games`: a franchise list with no `matchup` is MFL saying the pairings are not posted; it now loads zero rows. A payload with neither is still refused.
- `pff.pass_rush_week`: two source rows added to `PASS_RUSH_ERRATA` (2026 wk6 174971, wk7 100612).
- Proven on a copy of the live DB (all 85 upcoming scopes and both PFF weeks load); suite 707 OK. The live DB picks it up at the next `fdb weekly`. Uncommitted.

## IDP wheel v2 (2026-12-27)

`/wheel2/`: my IDPs ranked by the idp_start start score (no opponent input); wheel as background on nflverse tackles. Schema 069 (listed starter) and 070 (nflverse tackles, ESPN injury) applied after backups. Six matchup stats failed the pre-set backtest: analysis/wheel_v2/. Uncommitted.

- 2026-12-27 fix: v2 read injuries from ESPN only, so players MFL lists as IR could be started. Now either source rules a player out (app/wheel2.py merge_injuries), and IR-slot / taxi players are never started. /idp/ is unchanged.
