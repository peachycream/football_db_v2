-- Inputs for the IDP matchup wheel (fdb/wheel.py, app/wheel.py) that no mart carried per week. Views only.
-- Counts only (rule 4): the grade is carried as grade x snaps so it is re-weighted at read time, and
-- pressure-to-sack is sacks / pressures. Tackles come from mart_player_allowed_week.
CREATE VIEW mart_wheel_passblock_week AS
SELECT b.season, b.week, t.team,
       SUM(b.grades_pass_block * b.snap_counts_pass_block) AS grade_x_snaps,
       SUM(b.snap_counts_pass_block) AS pass_block_snaps
FROM core_pff_blocking_week b
JOIN team_aliases t ON t.abbr = b.team_name AND b.season BETWEEN t.season_from AND t.season_to
WHERE b.season_type = 'REG' AND b.grades_pass_block IS NOT NULL AND b.snap_counts_pass_block > 0
GROUP BY b.season, b.week, t.team;

CREATE VIEW mart_wheel_qb_week AS
SELECT q.season, q.week, t.team, q.player_id, q.player,
       q.dropbacks, q.sacks, q.def_gen_pressures AS pressures
FROM core_pff_passing_week q
JOIN team_aliases t ON t.abbr = q.team_name AND q.season BETWEEN t.season_from AND t.season_to
WHERE q.season_type = 'REG';
