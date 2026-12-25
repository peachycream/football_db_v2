-- Depth chart landscape, Phase 1: the hand-transcribed Dynasty Landscape images (RB 2026-12-09, QB 2026-12-02).
-- A historical baseline, never the current depth chart. Built by `landscape.seed` (fdb/landscape_seed.py) from
-- config/landscape_seed.csv, where every id was approved by hand; the builder matches nothing by name.
CREATE TABLE core_landscape_image_seed (
  image_date      TEXT    NOT NULL,   -- the date printed on the image
  position        TEXT    NOT NULL CHECK (position IN ('QB', 'RB')),
  team            TEXT    NOT NULL,   -- as printed (LAR); 'FA' = the image's free agent list
  slot            INTEGER NOT NULL,   -- depth slot; for FA, the order listed
  slot_order      INTEGER NOT NULL,   -- 2 = second name in a shared slot
  player_name_raw TEXT    NOT NULL,   -- as printed
  flags           TEXT,               -- NEW | ROOKIE | UFA | INJ | NEED | RISK, '|' separated
  gsis_id         TEXT,               -- NULL = not approved yet (reported)
  PRIMARY KEY (image_date, position, team, slot, slot_order)
);

CREATE VIEW mart_landscape_seed AS
SELECT s.image_date, s.position, COALESCE(a.team, s.team) AS team, s.slot, s.slot_order, s.gsis_id,
       s.player_name_raw, p.display_name, s.flags
FROM core_landscape_image_seed s
LEFT JOIN team_aliases a ON a.abbr = s.team AND CAST(substr(s.image_date, 1, 4) AS INTEGER) BETWEEN a.season_from AND a.season_to
LEFT JOIN players p ON p.gsis_id = s.gsis_id;
