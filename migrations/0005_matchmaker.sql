-- Wordds Matchmaker additive migration.
-- Safe to re-run. Existing stories and existing analysis data are untouched.
CREATE TABLE IF NOT EXISTS story_index_notes (
    story_id INTEGER PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'complete')),
    publish_after_matchmaker INTEGER NOT NULL DEFAULT 0,
    force_changed TEXT,
    directly_affected TEXT,
    unstated_affected TEXT,
    founder_decision_touched TEXT,
    hedge_level TEXT,
    note_date TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (story_id) REFERENCES stories(id)
);
CREATE TABLE IF NOT EXISTS story_connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_story_id INTEGER NOT NULL,
    to_story_id INTEGER NOT NULL,
    why_it_matters_hook TEXT NOT NULL,
    shared_force TEXT NOT NULL,
    relationship_type TEXT NOT NULL CHECK (relationship_type IN ('stated', 'implied', 'possible')),
    evidence_from_story TEXT NOT NULL,
    evidence_to_story TEXT NOT NULL,
    founder_decision_touched TEXT NOT NULL,
    hedge_level TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (from_story_id, to_story_id),
    FOREIGN KEY (from_story_id) REFERENCES stories(id),
    FOREIGN KEY (to_story_id) REFERENCES stories(id)
);
CREATE INDEX IF NOT EXISTS idx_story_index_notes_status_date ON story_index_notes(status, note_date DESC, story_id DESC);
CREATE INDEX IF NOT EXISTS idx_story_connections_to_story ON story_connections(to_story_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_story_connections_from_story ON story_connections(from_story_id, created_at DESC);
