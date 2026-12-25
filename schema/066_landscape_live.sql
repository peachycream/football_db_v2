-- Depth chart landscape, Phase 2: live depth charts, contracts, and the derived slots and statuses.
CREATE TABLE core_nflverse_depth_charts (
  season      INTEGER NOT NULL,
  dt          TEXT    NOT NULL,   -- snapshot time; only each team's latest snapshot is stored
  team        TEXT    NOT NULL,
  player_name TEXT,
  espn_id     TEXT,
  gsis_id     TEXT,
  pos_grp_id  TEXT,
  pos_grp     TEXT    NOT NULL,
  pos_id      TEXT,
  pos_name    TEXT,
  pos_abb     TEXT    NOT NULL,
  pos_slot    INTEGER NOT NULL,
  pos_rank    INTEGER NOT NULL,
  load_id     INTEGER NOT NULL,
  PRIMARY KEY (season, team, pos_grp, pos_abb, pos_slot, pos_rank)
);

CREATE TABLE core_nflverse_contracts (
  src_row INTEGER PRIMARY KEY,   -- position in the file: the source has no key and repeats rows
  player TEXT, position TEXT, team TEXT, is_active TEXT, year_signed INTEGER, years INTEGER,
  value REAL, apy REAL, guaranteed REAL, apy_cap_pct REAL, inflated_value REAL, inflated_apy REAL, inflated_guaranteed REAL,
  player_page TEXT, otc_id TEXT, gsis_id TEXT, height TEXT, weight TEXT, college TEXT, draft_year INTEGER,
  draft_round INTEGER, draft_overall INTEGER, draft_team TEXT, date_of_birth TEXT,
  load_id INTEGER NOT NULL
);

-- Built by `landscape.live` (fdb/landscape_live.py). as_of = the depth chart's own dt.
CREATE TABLE mart_landscape_depth (
  season          INTEGER NOT NULL,
  as_of           TEXT    NOT NULL,
  team            TEXT    NOT NULL,
  side            TEXT    NOT NULL CHECK (side IN ('OFF', 'DEF')),
  position        TEXT    NOT NULL,   -- defense: MFL position when there is one, else the depth chart's
  slot            INTEGER NOT NULL,   -- healthy by source rank, then injured
  source_rank     INTEGER,            -- NULL = on the roster's injured reserve, not on the depth chart
  player_key      TEXT    NOT NULL,   -- gsis_id, else 'espn:<id>'
  gsis_id         TEXT,
  player_name     TEXT    NOT NULL,
  position_source TEXT    NOT NULL,
  position_mfl    TEXT,
  injury          TEXT,               -- the actual designation; NULL = healthy
  last_game_snaps INTEGER,            -- same side, team's latest loaded game; ordering tiebreak
  other_spots     TEXT,
  PRIMARY KEY (team, position, slot),
  UNIQUE (team, side, player_key)
);

CREATE TABLE mart_landscape_status (
  season      INTEGER NOT NULL,
  as_of       TEXT    NOT NULL,
  team        TEXT    NOT NULL,   -- 'FA' = free agent
  position    TEXT    NOT NULL,
  player_key  TEXT    NOT NULL,
  gsis_id     TEXT,
  player_name TEXT    NOT NULL,
  status      TEXT    NOT NULL CHECK (status IN ('NEW', 'ROOKIE', 'UFA', 'INJ', 'PS', 'FA', 'NEED', 'RISK')),
  detail      TEXT,
  PRIMARY KEY (team, position, player_key, status)
);
