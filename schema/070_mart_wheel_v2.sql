-- IDP wheel version 2 (app/wheel2.py). Views only.
-- Tackles conceded by each offense from nflverse, which matches play-by-play (PFF, used by version 1, does not).
CREATE VIEW mart_wheel_tackles_week AS
SELECT s.season, s.week, o.team AS offense,
       CASE WHEN s.position IN ('DT','NT','DE','DL') THEN 'DL'
            WHEN s.position IN ('LB','ILB','MLB','OLB') THEN 'LB'
            WHEN s.position = 'CB' THEN 'CB' ELSE 'S' END AS position_group,
       COALESCE(s.def_tackles_solo,0) + COALESCE(s.def_tackles_with_assist,0) + COALESCE(s.def_tackle_assists,0) AS tackles
FROM core_player_stats s
JOIN team_aliases o ON o.abbr = s.opponent_team AND s.season BETWEEN o.season_from AND o.season_to
WHERE s.season_type = 'REG' AND s.position IN ('DT','NT','DE','DL','LB','ILB','MLB','OLB','CB','S','SS','FS','SAF');

-- The newest ESPN injury pull, one row per player, mapped to gsis by exact ESPN id (never by name).
CREATE VIEW mart_wheel_injury AS
SELECT pi.gsis_id, i.status, i.date, i.timestamp AS pulled_at, i.shortComment AS note
FROM core_espn_injuries i
JOIN player_ids pi ON pi.source = 'espn' AND pi.source_id = CAST(i.espn_player_id AS TEXT)
WHERE i.timestamp = (SELECT MAX(timestamp) FROM core_espn_injuries)
  AND i.date = (SELECT MAX(x.date) FROM core_espn_injuries x
                WHERE x.espn_player_id = i.espn_player_id AND x.timestamp = i.timestamp);
