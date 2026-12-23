-- Phase 20a. MFL TYPE=draftResults -> draftResults.draftUnit[].draftPick[], one row per draft SLOT.
-- Pick fields keep MFL's names. `draftUnit` is the unit's own scalar attributes as canonical JSON text
-- (a division draft has several units). `player` is the MFL player id as served (blank until the pick is
-- made); it is mapped to gsis_id only in player_ids, never here. round/pick arrive as '01' text: a cast.
-- Key: a franchise holds at most one slot per (round, pick) and belongs to one unit.
CREATE TABLE core_mfl_draft_results (
  season     INTEGER NOT NULL,
  league_id  TEXT NOT NULL,
  franchise  TEXT NOT NULL,
  "round"    INTEGER NOT NULL,
  pick       INTEGER NOT NULL,
  player     TEXT,
  timestamp  INTEGER,
  comments   TEXT,
  draftUnit  TEXT NOT NULL,
  load_id INTEGER NOT NULL REFERENCES load_log(load_id),
  PRIMARY KEY (season, league_id, franchise, "round", pick)
);
CREATE INDEX idx_mfl_draft_results_player ON core_mfl_draft_results (season, league_id, player);
