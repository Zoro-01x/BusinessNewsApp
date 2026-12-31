-- Batch 3 (AI categorization): multi-subcategory storage + AI business-impact
-- flag on stories.
--
-- subcategory_slugs: JSON array of 1-3 Batch 3 subcategory slugs assigned by
--   the combined classify+summarize LLM step (backend/ai_taxonomy.py), or
--   derived from the legacy keyword subcategory on the fallback path.
--   Existing rows default to '[]'; rss_subcategory_slug keeps its legacy
--   keyword meaning for the /industries endpoint.
-- business_impact: 1 when the AI classifier judged the story to have a
--   clear business/market/industry/policy consequence (keeps non-business
--   primaries like sports-business or pharma eligible for Relevant links).
--
-- Applied idempotently before every ingestion run by
-- scripts/apply_matchmaker_migration.py (PRAGMA-guarded); this file is the
-- reviewable record and a manual-run reference. The Pages read path
-- (functions/_lib/direct-turso.js) also self-heals both columns.
ALTER TABLE stories ADD COLUMN subcategory_slugs TEXT DEFAULT '[]';
ALTER TABLE stories ADD COLUMN business_impact INTEGER DEFAULT 0;
