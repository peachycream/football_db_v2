-- The QB listed to start each team-week (nflverse schedules: the announced starter before a game, the actual one
-- after). pff_id is by exact id through player_ids, never by name. Used by fdb/wheel.py. View only.
CREATE VIEW mart_wheel_starter_week AS
SELECT x.season, x.week, x.team, x.gsis_id, x.player, pi.source_id AS pff_id
FROM (SELECT s.season, s.week, t.team, s.home_qb_id AS gsis_id, s.home_qb_name AS player
      FROM core_schedule s
      JOIN team_aliases t ON t.abbr = s.home_team AND s.season BETWEEN t.season_from AND t.season_to
      WHERE s.season_type = 'REG'
      UNION ALL
      SELECT s.season, s.week, t.team, s.away_qb_id, s.away_qb_name
      FROM core_schedule s
      JOIN team_aliases t ON t.abbr = s.away_team AND s.season BETWEEN t.season_from AND t.season_to
      WHERE s.season_type = 'REG') x
LEFT JOIN player_ids pi ON pi.source = 'pff' AND pi.gsis_id = x.gsis_id
WHERE x.gsis_id IS NOT NULL AND x.gsis_id <> '';
