-- Phase 18b: eight more nflverse pbp columns for the championship recap (PHASE18_SPEC.md), source names verbatim.
-- time_of_day / desc place and describe each play; passing/rushing/receiving_yards are the source's own yardage
-- (sacks and kneels follow nflverse); safety_player_id credits MFL's SF event; kicker_player_id is the kicker;
-- lateral_receiver_player_id is the lateral's receiver. The loader fills them on the next load from the raw files
-- already on disk. The spec also listed fumble_lost_player_id: it is NOT in any 2016-2026 raw pbp file (372
-- columns each), so it is not added; fumbled_1_player_id + fumble_lost already identify a lost fumble.
ALTER TABLE core_pbp ADD COLUMN time_of_day TEXT;
ALTER TABLE core_pbp ADD COLUMN "desc" TEXT;
ALTER TABLE core_pbp ADD COLUMN kicker_player_id TEXT;
ALTER TABLE core_pbp ADD COLUMN passing_yards INTEGER;
ALTER TABLE core_pbp ADD COLUMN rushing_yards INTEGER;
ALTER TABLE core_pbp ADD COLUMN receiving_yards INTEGER;
ALTER TABLE core_pbp ADD COLUMN safety_player_id TEXT;
ALTER TABLE core_pbp ADD COLUMN lateral_receiver_player_id TEXT;
