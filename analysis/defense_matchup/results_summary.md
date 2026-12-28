# Defense Matchup Signal Tests: Results

## Verdict
- **Is defensive EPA stable?** Weak to no. Split-half r (odd/even, n=96 team-seasons): defense pass EPA **0.22**, defense rush EPA **0.14**, defense PROE faced **0.32** (but 0.12 on first/second half). Offense for comparison: pass **0.56**, rush **0.38**. Defense rush is mostly noise; defense pass is a weak trait (full-season reliability after Spearman-Brown ≈ 0.36).
- **Does it add predictive value beyond usage?** No, out of sample. Walk-forward OLS R² gain over usage-only (M1): WR **-0.001**, TE **-0.003**, RB **+0.003**, QB **+0.004**. No paired-MSE test is significant (all p > 0.15). Shrinking toward the league mean (M1s) and tier dummies (M2) change nothing. Full-sample coefficients look significant for TE (+0.38 pts per SD of pass EPA allowed, CI 0.19 to 0.57) and RB/QB, but that does not survive walk-forward, so treat it as in-sample fit, not usable signal. Ridge confirms. LightGBM is noisier and shows small gains for QB/WR, consistent with its worse M0 baseline.
- **Does it beat or add to Vegas implied totals?** No. Implied total (M3) beats usage-only for QB (R² +0.041, p=0.013) and RB (+0.009, p=0.03). Adding defensive EPA on top (M4 vs M3) is flat or worse everywhere (R² change: WR -0.001, TE -0.003, RB 0.000, QB -0.003; all p > 0.35). Defense-EPA coefficient in M4 drops to roughly zero for QB (-0.09 per SD) and WR.
- **Recommendation: use implied totals instead.** Do not build opponent defensive EPA tiers as a start/sit input. At best it is a coin-flip tiebreaker: in close calls (within 1.5 projected points) where M1 and M0 disagree, M1 picks the higher scorer 44% (WR), 50% (TE), 50% (RB), 52% (QB) of the time.

## Data and deviations from the runbook
- `football.db` does not exist at `C:\Users\k-ble\Desktop\football_db`. I used the v2 DB `database/fdb.db`, opened read-only (`mode=ro`). Tables: `core_pbp`, `core_schedule`, `core_player_stats`, `mart_player_week` (snap share). Nothing was written to any database.
- Regular season only, 2024, 2025 and 2026 through week 9. Win-probability filter 0.05 to 0.95 cut play-by-play from 117,548 to 80,026 plays (kneels, spikes, 2-pt tries, special teams, null EPA also removed).
- **Routes run added (re-run):** usage features now include trailing-3 and season-to-date PFF routes run and route share (routes / team dropbacks) from `mart_pff_receiving_week` (WR, TE, RB; absent row = 0 routes), for all three seasons. The first run without routes is kept in `noroutes/`.
- Drew's exact tier definitions were not available. Tiers here are the best 10 and worst 10 of 32 teams on to-date dropback EPA and rush EPA allowed (dummy per bucket). "Dead / Explosion / Funnel" labels were not recreated.
- Defense features use only weeks before w in the same season and require at least 4 prior games. Players need at least 2 prior games that season. Shrinkage priors: 300 dropbacks, 250 rushes.
- Walk-forward: train on all earlier weeks, predict week w. The first test week is when the position's training set passes a minimum size, so effectively 2025 week 5 through 2026 week 9 (WR n=2,031, TE 1,575, RB 1,666, QB 636). 2026 alone: n = 499 / 280 / 310 / 136 (below the 500-ish level where differences are detectable; all gains are within ±0.02 R² except QB).
- Spread sign verified: `spread_line` > 0 means the home team is favored (home implied total higher in all 5 sampled games; corr with home margin 0.49).
- Rush EPA excludes scrambles (qb_dropback = 0); dropback EPA includes them. Player team is the week's team, not the current team.

## Re-run with routes run (this version; OLS, 2025-26 walk-forward)
Verdict unchanged. Routes lift the usage-only baseline (WR R² 0.285 to 0.288, TE 0.277 to 0.284, RB 0.337 to 0.341) but defensive EPA still adds nothing on top.

| Pos | M0 R² | M1 ΔR² | M2 ΔR² | M3 ΔR² | M4 ΔR² | M4 minus M3 | paired p, M3 vs M4 |
|---|---|---|---|---|---|---|---|
| WR | 0.288 | -0.0010 | -0.0009 | +0.0011 | +0.0001 | -0.0010 | 0.34 |
| TE | 0.284 | -0.0032 | -0.0036 | +0.0007 | -0.0025 | -0.0032 | 0.40 |
| RB | 0.341 | +0.0028 | +0.0018 | +0.0077 | +0.0081 | +0.0004 | 0.70 |
| QB | 0.067 | +0.0038 | +0.0003 | +0.0412 | +0.0384 | -0.0028 | 0.46 |

Ridge agrees. Close calls where M1 and M0 disagree: M1 right 47% (WR), 51% (TE), 50% (RB), 52% (QB). Implied total still helps only QB (p 0.013) and RB (p 0.038). The tables below are from the first run without routes; they differ by hundredths of R² at most (see `test2_models.csv` for the routes version).

## Test 1: Stability (`test1_stability.csv`)
| Metric | Split | n | Pearson | Spearman | Spearman-Brown |
|---|---|---|---|---|---|
| Defense pass EPA | odd/even | 96 | 0.217 | 0.230 | 0.357 |
| Defense pass EPA | first/second | 96 | 0.226 | 0.240 | 0.368 |
| Defense rush EPA | odd/even | 96 | 0.135 | 0.128 | 0.238 |
| Defense rush EPA | first/second | 96 | 0.115 | 0.094 | 0.207 |
| Defense PROE faced | odd/even | 96 | 0.315 | 0.290 | 0.479 |
| Defense PROE faced | first/second | 96 | 0.124 | 0.121 | 0.221 |
| Offense pass EPA | odd/even | 96 | 0.561 | 0.560 | 0.719 |
| Offense pass EPA | first/second | 96 | 0.485 | 0.471 | 0.654 |
| Offense rush EPA | odd/even | 96 | 0.376 | 0.401 | 0.546 |
| Offense rush EPA | first/second | 96 | 0.376 | 0.397 | 0.546 |

2026 only (n=32, below 50, flagged): defense pass EPA r = 0.31, defense rush EPA r = -0.20.

Chart: `chart_split_half_def_pass.png`.

## Test 2: Predictive value (`test2_models.csv`, `test2_coefficients.csv`)
OLS, 2025-26 walk-forward. M0 = usage; M1 = usage + raw def EPA; M1s = shrunk; M2 = tier dummies.

| Pos | n | M0 R² | M1 ΔR² | M1s ΔR² | M2 ΔR² | M1 ΔRMSE |
|---|---|---|---|---|---|---|
| WR | 2031 | 0.285 | -0.0012 | -0.0011 | -0.0012 | +0.005 |
| TE | 1575 | 0.277 | -0.0031 | -0.0038 | -0.0032 | +0.012 |
| RB | 1666 | 0.337 | +0.0025 | +0.0027 | +0.0013 | -0.013 |
| QB | 636 | 0.067 | +0.0038 | +0.0044 | +0.0003 | -0.017 |

Full-sample OLS coefficient, PPR points per 1 SD of opponent EPA allowed (cluster-robust 95% CI, M1): WR -0.03 (-0.28, 0.22); TE 0.38 (0.19, 0.57); RB pass 0.40 (0.08, 0.71), RB rush 0.10 (-0.19, 0.39); QB 0.57 (0.15, 1.00). In-sample only; M4 coefficients (with implied total in the model) shrink to WR -0.11, TE 0.29, RB pass 0.24, RB rush 0.01, QB -0.09.

Close calls (within 1.5 projected points under M0), hit rate of picking the higher scorer:

| Pos | Close pairs | M0 | M1 | Pairs where they disagree | M1 right when they disagree |
|---|---|---|---|---|---|
| WR | 20,898 | 53.3% | 52.6% | 1,313 | 44.2% |
| TE | 10,379 | 54.4% | 54.4% | 2,040 | 49.9% |
| RB | 10,225 | 54.8% | 54.9% | 1,376 | 50.3% |
| QB | 2,521 | 53.2% | 53.5% | 225 | 52.0% |

Ridge and LightGBM results are in `test2_models.csv` (kind = ridge / lgbm); ridge matches OLS, LightGBM has a weaker baseline and noisier gains.

## Test 3: Benchmark against Vegas (`test3_vegas.csv`)
OLS, 2025-26 walk-forward, R² change vs M0.

| Pos | M3 (usage + implied) | M4 (+ def EPA) | M4 minus M3 | Paired MSE p (M3 vs M4) |
|---|---|---|---|---|
| WR | +0.0013 | +0.0001 | -0.0012 | 0.36 |
| TE | +0.0016 | -0.0016 | -0.0032 | 0.35 |
| RB | +0.0087 | +0.0087 | 0.0000 | 0.99 |
| QB | +0.0412 | +0.0384 | -0.0028 | 0.46 |

M3 vs M0 paired MSE p-values: WR 0.24, TE 0.60, RB 0.03, QB 0.013. Close calls M4 vs M3 (disagreements): M4 picks the right player 47% (WR), 51% (TE), 50% (RB), 45% (QB) of the time. Chart: `chart_r2_gain.png`.

## Files
`run_tests.py` (reproduces everything), `console.txt` (full output), `test1_stability.csv`, `test2_models.csv`, `test2_coefficients.csv`, `test3_vegas.csv`, `test_close_calls.csv`, two PNG charts.
