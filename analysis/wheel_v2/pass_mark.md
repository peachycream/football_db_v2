# IDP wheel v2: rules fixed before any result was seen (approved 2026-12-27)

## Pass mark (all four)
1. Adding the matchup stat cuts prediction error >= 2% vs the no-opponent baseline, pooled 2021-2025.
2. It improves >= 4 of those 5 seasons.
3. 95% bootstrap interval of the gain (resampling season-weeks) is above zero.
4. It still improves 2026 weeks 1-15 data (test weeks 5-15), looked at once.

## Test definitions
- Rows: defender-games with >= 3 earlier games that season and >= 50% mean snap share over the last 3. Weeks 5+.
- Truth: nflverse counts. Tackles = solo + with-assist + assists. Sacks for the two pass-rush stats.
- Groups: DL = DT/NT/DE/DL; LB = LB/ILB/MLB/OLB; CB; S = S/SS/FS/SAF. Position 'DB' left out.
- Baseline: least squares on last-4 average, season average, last-3 snap share.
- Candidate: baseline + the stat, both fitted only on earlier weeks (history from 2019).
- Tackle stats: opponent-adjusted (ridge, offense + defense effects, penalty set from 2019-2020 split-half
  reliability). Raw per-game average is reported but does not decide.
- Pass block: snap-weighted PFF grade to date. P2S: the listed starter's rate to date, shrunk toward league.
  Target sacks, rows DL and OLB.
- Error: mean absolute error for tackles. Root-mean-square for sacks (absolute error rewards predicting zero).
