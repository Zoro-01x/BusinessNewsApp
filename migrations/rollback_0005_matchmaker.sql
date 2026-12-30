-- Matchmaker v1 rollback. Run only after restoring the prior app deployment.
DROP TABLE IF EXISTS story_connection_notes;
DROP TABLE IF EXISTS story_index_notes;
