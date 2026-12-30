-- Matchmaker v1: site-owned index notes and judged connection notes.
-- Additive only. No existing story rows are updated or deleted.
CREATE TABLE IF NOT EXISTS story_index_notes (
  story_id INTEGER PRIMARY KEY,
  force_type TEXT NOT NULL,
  force_direction TEXT NOT NULL,
  directly_affected_json TEXT NOT NULL DEFAULT '[]',
  unstated_affected_json TEXT NOT NULL DEFAULT '[]',
  founder_decisions_json TEXT NOT NULL DEFAULT '[]',
  hedge_level TEXT NOT NULL DEFAULT 'possible',
  story_date TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (story_id) REFERENCES stories(id)
);
CREATE INDEX IF NOT EXISTS idx_story_index_force_date
  ON story_index_notes(force_type, force_direction, story_date DESC);
CREATE TABLE IF NOT EXISTS story_connection_notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  from_story_id INTEGER NOT NULL,
  to_story_id INTEGER NOT NULL,
  why_it_matters TEXT NOT NULL,
  shared_force TEXT NOT NULL,
  founder_decision TEXT NOT NULL,
  evidence_from_quote TEXT NOT NULL,
  evidence_to_quote TEXT NOT NULL,
  claim_label TEXT NOT NULL CHECK (claim_label IN ('stated','implied','possible')),
  shown_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  clicked_at TEXT,
  UNIQUE(from_story_id, to_story_id),
  FOREIGN KEY (from_story_id) REFERENCES stories(id),
  FOREIGN KEY (to_story_id) REFERENCES stories(id)
);
CREATE INDEX IF NOT EXISTS idx_story_connections_from
  ON story_connection_notes(from_story_id);
CREATE INDEX IF NOT EXISTS idx_story_connections_to
  ON story_connection_notes(to_story_id);
