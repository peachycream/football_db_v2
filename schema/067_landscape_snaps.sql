-- Depth chart landscape, Phase 3: snap counts behind the trends. Counts only; percentages are computed by the view.
-- Built by `landscape.snaps` (fdb/landscape_snaps.py), one row per depth chart row. g3 = the team's latest loaded game.
-- g*_snaps NULL = did not play (DNP), or unknown when flags has 'no_pfr_id'.
CREATE TABLE mart_landscape_snap_counts (
  season INTEGER NOT NULL, as_of TEXT NOT NULL,
  team TEXT NOT NULL, side TEXT NOT NULL CHECK (side IN ('OFF', 'DEF')), position TEXT NOT NULL, slot INTEGER NOT NULL,
  player_key TEXT NOT NULL, gsis_id TEXT, player_name TEXT NOT NULL,
  g1_week INTEGER, g1_team TEXT, g1_snaps INTEGER, g1_team_snaps INTEGER, g1_st_snaps INTEGER,
  g2_week INTEGER, g2_team TEXT, g2_snaps INTEGER, g2_team_snaps INTEGER, g2_st_snaps INTEGER,
  g3_week INTEGER, g3_team TEXT, g3_snaps INTEGER, g3_team_snaps INTEGER, g3_st_snaps INTEGER,
  l3_games_played INTEGER,
  season_games INTEGER, season_snaps INTEGER, season_team_snaps INTEGER,   -- games with at least one snap on this side
  all_games INTEGER, all_team_snaps INTEGER,                               -- every game of the team he was on
  flags TEXT,
  PRIMARY KEY (team, side, player_key)
);

CREATE VIEW mart_landscape_snaps AS
WITH p AS (
  SELECT c.*,
         100.0 * g1_snaps / NULLIF(g1_team_snaps, 0) AS snap_pct_g1,
         100.0 * g2_snaps / NULLIF(g2_team_snaps, 0) AS snap_pct_g2,
         100.0 * g3_snaps / NULLIF(g3_team_snaps, 0) AS snap_pct_g3,
         CASE WHEN instr(COALESCE(flags, ''), 'no_pfr_id') = 0 THEN
           100.0 * (COALESCE(g1_snaps, 0) + COALESCE(g2_snaps, 0) + COALESCE(g3_snaps, 0))
           / NULLIF(COALESCE(g1_team_snaps, 0) + COALESCE(g2_team_snaps, 0) + COALESCE(g3_team_snaps, 0), 0) END AS snap_pct_l3,
         100.0 * season_snaps / NULLIF(season_team_snaps, 0) AS snap_pct_season,
         100.0 * season_snaps / NULLIF(all_team_snaps, 0) AS snap_pct_season_all
  FROM mart_landscape_snap_counts c
)
SELECT p.*,
       snap_pct_g3 - snap_pct_g1 AS trend_l3,
       snap_pct_l3 - snap_pct_season AS l3_vs_season,
       CASE WHEN snap_pct_g1 IS NULL OR snap_pct_g3 IS NULL THEN 'N/A'
            WHEN snap_pct_g3 - snap_pct_g1 >= 10 - 1e-9 THEN 'UP'
            WHEN snap_pct_g3 - snap_pct_g1 <= -10 + 1e-9 THEN 'DOWN'
            ELSE 'FLAT' END AS trend_label,
       CASE WHEN g1_snaps = 0 AND g1_st_snaps > 0 THEN 1 ELSE 0 END AS g1_st_only,
       CASE WHEN g2_snaps = 0 AND g2_st_snaps > 0 THEN 1 ELSE 0 END AS g2_st_only,
       CASE WHEN g3_snaps = 0 AND g3_st_snaps > 0 THEN 1 ELSE 0 END AS g3_st_only
FROM p;
