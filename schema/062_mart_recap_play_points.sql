-- Phase 18c: fantasy points per play for each STARTER of one MFL league-week (championship recap video). Built by
-- recap_points.build from core_pbp + core_mfl_lineups + player_ids (exact MFL id -> gsis) under mart_mfl_rules.
-- Counts and points only; the sum per (franchise, mfl_id) reproduces MFL's reported score except where nflverse and MFL's
-- stat provider disagree (reported by the build, never adjusted). There are no GAME_FINAL rows: league 30590 has no team-defence
-- or kicker rule, and threshold bonuses post on the play that crosses them.
CREATE TABLE mart_recap_play_points (
  league_id   TEXT NOT NULL,
  season      INTEGER NOT NULL,
  season_type TEXT NOT NULL CHECK (season_type IN ('REG', 'POST')),
  week        INTEGER NOT NULL,
  franchise_id TEXT NOT NULL,
  mfl_id      TEXT NOT NULL,
  gsis_id     TEXT NOT NULL,
  game_id     TEXT NOT NULL,
  play_id     INTEGER NOT NULL,
  event       TEXT NOT NULL,         -- the MFL event code (PY, #P, TK, KY, ...)
  units       REAL NOT NULL,         -- yards / count the play added to that event
  points      REAL NOT NULL,         -- fantasy points the play added (threshold bonuses included)
  qtr         INTEGER,
  game_seconds_remaining REAL,
  time_of_day TEXT,
  "desc"      TEXT,
  PRIMARY KEY (league_id, season, week, franchise_id, mfl_id, game_id, play_id, event)
);
CREATE INDEX ix_recap_pp_game ON mart_recap_play_points (league_id, season, week, game_id, play_id);
