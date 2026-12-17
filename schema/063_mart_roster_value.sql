-- Phase 19: roster value (PHASE19_SPEC.md). Built by `roster_value.build` (fdb/roster_value.py) from core_mfl_lineups,
-- core_mfl_league (slot structure), core_mfl_players (position by exact MFL id) and core_mfl_weekly_results (opt_pts, a check only).
-- One league at a time, my franchises (my_franchises), REG weeks only, MFL devy ids 0800-0999 out, IDP in.
-- Counts and points only; every share, rate and verdict is computed at read time (rule 4).
--
-- lineup_impact(player, week) = best lineup score with him - best lineup score without him, where "best" is the highest-scoring
-- lineup the league's own slot rules allow from the franchise's rostered players that week. It is 0 for anyone the best lineup
-- never needed (a bench player, or a QB2 behind a starter) and positive only for a player in the best lineup.

-- One row per franchise-week: the best lineup, what was actually started, and MFL's own best-lineup points where reported.
CREATE TABLE mart_roster_value_lineup (
  season       INTEGER NOT NULL,
  season_type  TEXT    NOT NULL CHECK (season_type IN ('REG', 'POST')),
  week         INTEGER NOT NULL,
  league_id    TEXT    NOT NULL,
  franchise_id TEXT    NOT NULL,
  best_pts     REAL    NOT NULL,   -- best lineup from the franchise's rostered players that week
  actual_pts   REAL    NOT NULL,   -- the starters' scores (core_mfl_lineups status = 'starter')
  opt_pts      REAL,               -- core_mfl_weekly_results.opt_pts (MFL's best lineup); best_pts must equal it where reported
  n_rostered   INTEGER NOT NULL,
  PRIMARY KEY (season, league_id, franchise_id, week)
);

-- One row per rostered player-week.
CREATE TABLE mart_roster_value_week (
  season        INTEGER NOT NULL,
  season_type   TEXT    NOT NULL CHECK (season_type IN ('REG', 'POST')),
  week          INTEGER NOT NULL,
  league_id     TEXT    NOT NULL,
  franchise_id  TEXT    NOT NULL,
  mfl_id        TEXT    NOT NULL,   -- the MFL player id, copied from core_mfl_lineups
  position      TEXT    NOT NULL,   -- MFL's own position for that id (core_mfl_players)
  status        TEXT    NOT NULL,   -- starter | nonstarter, as MFL recorded it
  score         REAL    NOT NULL,   -- MFL's reported points for the player-week
  in_best       INTEGER NOT NULL CHECK (in_best IN (0, 1)),
  lineup_impact REAL    NOT NULL CHECK (lineup_impact >= 0),
  PRIMARY KEY (season, league_id, franchise_id, week, mfl_id)
);
CREATE INDEX ix_roster_value_week_player ON mart_roster_value_week (league_id, franchise_id, season, mfl_id);

-- Season counts per player (a view over the weekly facts, so the two can never disagree). gsis_id by exact MFL id through
-- player_ids; NULL where MFL has a player the id layer does not know (reported, never matched by name).
CREATE VIEW mart_roster_value AS
SELECT w.season, w.league_id, w.franchise_id, w.mfl_id,
       MAX(w.position)                                         AS position,
       pl.name                                                 AS mfl_name,
       pl.team                                                 AS mfl_team,
       pi.gsis_id,
       pr.birth_date, pr.draft_year, pr.draft_round,
       COUNT(*)                                                AS weeks_rostered,
       SUM(w.status = 'starter')                               AS weeks_started,
       SUM(w.in_best)                                          AS weeks_in_best,
       SUM(w.lineup_impact > 0)                                AS weeks_lineup_impact,
       SUM(w.status = 'starter' OR w.lineup_impact > 0)        AS weeks_active,
       SUM(CASE WHEN w.in_best = 1 AND w.status <> 'starter' THEN 1 ELSE 0 END) AS weeks_benched_in_best,
       SUM(w.score <> 0)                                       AS weeks_scored,
       SUM(w.lineup_impact)                                    AS sum_lineup_impact_pts,
       SUM(CASE WHEN w.status = 'starter' THEN w.score ELSE 0 END) AS sum_pts_started,
       SUM(CASE WHEN w.status = 'starter' THEN 0 ELSE w.score END) AS sum_pts_benched
FROM mart_roster_value_week w
LEFT JOIN core_mfl_players pl ON pl.season = w.season AND pl.league_id = w.league_id AND pl.id = w.mfl_id
LEFT JOIN player_ids pi ON pi.source = 'mfl' AND pi.source_id = w.mfl_id
LEFT JOIN players pr ON pr.gsis_id = pi.gsis_id
GROUP BY w.season, w.league_id, w.franchise_id, w.mfl_id;
