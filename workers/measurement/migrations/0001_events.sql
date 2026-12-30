CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  visitor_id TEXT NOT NULL,
  story_id INTEGER NOT NULL CHECK (story_id > 0),
  event_type TEXT NOT NULL CHECK (event_type IN ('impression', 'story_open')),
  event_day_ist TEXT NOT NULL,
  occurred_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS events_one_impression_per_visitor_story_day
  ON events (visitor_id, story_id, event_day_ist)
  WHERE event_type = 'impression';

CREATE INDEX IF NOT EXISTS events_visitor_day
  ON events (visitor_id, event_day_ist);

CREATE INDEX IF NOT EXISTS events_story_day_type
  ON events (story_id, event_day_ist, event_type);
