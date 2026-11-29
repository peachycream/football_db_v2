-- Phase 18c (option A, approved 2026-11-28): five more nflverse pbp columns so MFL's return-yard (KY, UY), blocked-kick
-- (BLF, BLP, BLE) and fumble-recovery (FC) events reconcile exactly. Source names verbatim; the loader fills them from the raw files.
-- fumbled_1_team vs fumble_recovery_1_team (already in core_pbp) tells an opponent recovery from a recovery by the fumbling team.
ALTER TABLE core_pbp ADD COLUMN return_yards INTEGER;
ALTER TABLE core_pbp ADD COLUMN kickoff_returner_player_id TEXT;
ALTER TABLE core_pbp ADD COLUMN punt_returner_player_id TEXT;
ALTER TABLE core_pbp ADD COLUMN blocked_player_id TEXT;
ALTER TABLE core_pbp ADD COLUMN fumbled_1_team TEXT;
