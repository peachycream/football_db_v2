# PHASE17_SPEC.md — fifth IDP prospect attempt: athletic testing (RAS and the 10-yard split) at EDGE (DRAFT, awaiting Turon's approval; nothing below has been run)

**Status:** drafted 2026-11-01 after Phase 17's loader and bridge were built (`core_ras_maintable`, `mart_idp_prospect_ras_bridge`, `ras`, `ras_yd10`, `ras_yd20`, `ras_yd40`, `has_ras` in `mart_idp_prospect_features`). Once approved this file is committed UNCHANGED before the backtest script is run. A failed result is reported as failed; no edits after the first run; another idea is another spec.

## What was looked at before this spec (disclosure)
On 2026-11-01, before this spec, bivariate Spearman correlations of RAS, the 10-yard split, the 20-yard split and the forty with `ppg3` were computed for EDGE on the whole 2017-2023 sample, which includes the 2020-2023 test classes below (RAS 0.389, 10-yard -0.287, forty -0.318; after removing draft slot 0.232, -0.180, -0.190). That look chose the hypothesis. The test below is out of time (each class is predicted by a model trained only on earlier classes), but the choice of RAS is not independent of the test sample. A pass is therefore a confirmation by a stricter method, not an untouched replication, and is reported as such.

## Question
At EDGE, do athletic testing results (RAS; the 10-yard split and forty) add out-of-time rank information about pooled points per game in years 1-3 beyond the draft slot?

## Data (all built, all exact-key)
- RAS Main Table extract (ras.football, Kent Lee Platte's score), drafted defenders 2016-2026, staged to `data/raw/ras/maintable/all/20261102T021233126419Z.csv` (sha256 `81bb91d2…d7883`, 1,404 rows) by `ops/ras_stage.py`, loaded by `ras.maintable`.
- Bridge: (draft year, overall pick) only; rejected pairs (duplicate pick on the site, team contradiction, secondary-versus-front-seven contradiction) carry no RAS value. 2017-2026: 1,256 of 1,267 accepted, 10 side contradictions, 1 with no RAS row.
- RAS scores a player 0-10 against every player at the position through the draft year, from the measurables he has (at least 6 of 10); the splits and the forty are combine, or pro day when there was no combine.

## Population, label, folds (as 15e, 15e-2, 15e-3)
EDGE = `nfl_pff_position = 'ED'`, drafted 2017-2023, `years_observed = 3` (191 players, 142 with `ppg3`). Label `ppg3` = pooled points per game, years 1-3, requiring at least 300 snaps. Rolling origin: test classes 2020-2023, each trained on earlier classes only; pooled out of time (about 86 players); ridge on standardised features, alpha by leave-one-class-out inside the training classes over {3, 10, 30, 100}, missing -> training median plus an indicator.

## Models
- **B0** = draft slot (earlier pick = higher).
- **PRIMARY** = log pick + `ras` + `has_ras` (`has_ras` = 1 where the pair was accepted and a score exists).
- **P-SPLIT** = log pick + `ras_yd10` + `ras_yd40` + their indicators (descriptive).
- **P-40** = log pick + the combine-only `forty` + `has_forty` (descriptive: does RAS beat what we already had).
- **P-ALL** = log pick + `ras`, `ras_yd10`, `ras_yd40` + indicators (descriptive).

## Primary test and ship rule
Spearman(PRIMARY) - Spearman(B0) against `ppg3` on pooled out-of-time EDGE players; paired bootstrap, 2,000 draws, seed 17, two-sided p. One test, so no multiplicity correction. EDGE ships only if the estimate is > 0 AND p < 0.05. Nothing is tuned and nothing is re-run.

## Reported descriptively (not gates)
- The same PRIMARY-minus-B0 test at DT, LB, S and CB (uncorrected; `ras` for the secondary and the other fronts is scored against their own position by the site).
- P-SPLIT, P-40 and P-ALL lifts with intervals, at EDGE.
- The same against `snaps3` (sum of snaps years 1-3, no floor; as 15e-4) and `points3` at EDGE, to separate "who plays" from "how well".
- Top-12 and top-24 AUC at EDGE (n of hits is small: about 17 and 29 over the whole sample).
- Standardised coefficients, and coverage of `ras`, `ras_yd10` and the combine forty in the test classes (RAS is present for 84 of 124 in the 2020 class and 123 of 129 in 2017; missingness is not random with draft slot, so the indicator is in every model).

## Risks stated now
1. **Power.** About 86 test players at EDGE; only a lift of roughly 0.15 or more is detectable. "Not significant" means no lift of that size.
2. **The look above.** See the disclosure.
3. **Pro day mixing.** RAS blends combine and pro day measurements (pro day times are often hand-timed and faster). A lift could be partly a "had a pro day" effect; `has_ras` and `has_forty` partly absorb it.
4. **Draft slot already prices athleticism.** RAS correlates 0.34 with draft slot at EDGE. A flat lift means the slot already holds it.
5. **A third-party source.** The extract is a snapshot of one site on 2026-11-01, obtained by paging its public table by hand; the site could change a score later. The raw file is immutable and the DB rebuilds from it.

## Not in this spec
Any position other than as a descriptive report; any model for the current class (15f stays off); more athletic metrics than RAS, the 10-yard split and the forty; any change to the prospect page.

## Work, if approved
1. Commit this spec unchanged. 2. `ops/phase17_backtest.py` (read-only), committed before it is run. 3. One run, seed 17. 4. Result and decisions in `REBUILD_LOG.md`. No loader, migration or rebuild is needed beyond what Phase 17 already did.
