-- Wordds PRODUCTION measurement report (IST dates, inclusive).
-- 1) Change the two date literals below.
-- 2) Replace sentinel story ID 0 in confirmed_story_ids with IDs verified against the canonical production Wordds feed.
--    Never add unverified IDs; those remain raw and are excluded from story tap metrics.
-- 3) Run from the repository root:
--    npx wrangler d1 execute wordds-measurement-production --remote --config workers/measurement/wrangler.production.toml --file=workers/measurement/reporting/date-range.sql

WITH
params AS (
  SELECT '2026-12-30' AS start_day, '2026-12-30' AS end_day
),
confirmed_story_ids(story_id) AS (
  VALUES (0)
),
range_visitors AS (
  SELECT DISTINCT e.visitor_id
  FROM events e, params p
  WHERE e.event_day_ist BETWEEN p.start_day AND p.end_day
),
first_seen AS (
  SELECT visitor_id, MIN(event_day_ist) AS first_day
  FROM events
  GROUP BY visitor_id
),
cohort AS (
  SELECT f.visitor_id, f.first_day
  FROM first_seen f, params p
  WHERE f.first_day BETWEEN p.start_day AND p.end_day
),
returns AS (
  SELECT c.visitor_id,
    MAX(CASE WHEN e.event_day_ist = date(c.first_day, '+1 day') THEN 1 ELSE 0 END) AS d1,
    MAX(CASE WHEN e.event_day_ist = date(c.first_day, '+2 day') THEN 1 ELSE 0 END) AS d2
  FROM cohort c
  LEFT JOIN events e ON e.visitor_id = c.visitor_id
  GROUP BY c.visitor_id
),
impressions AS (
  SELECT DISTINCT e.story_id, e.visitor_id
  FROM events e, params p
  WHERE e.event_type = 'impression'
    AND e.event_day_ist BETWEEN p.start_day AND p.end_day
    AND e.story_id IN (SELECT story_id FROM confirmed_story_ids)
),
story_rates AS (
  SELECT i.story_id,
    COUNT(DISTINCT i.visitor_id) AS impression_visitors,
    COUNT(DISTINCT CASE WHEN o.id IS NOT NULL THEN i.visitor_id END) AS opening_visitors
  FROM impressions i
  LEFT JOIN events o
    ON o.story_id = i.story_id
   AND o.visitor_id = i.visitor_id
   AND o.event_type = 'story_open'
   AND o.event_day_ist BETWEEN (SELECT start_day FROM params) AND (SELECT end_day FROM params)
  GROUP BY i.story_id
),
unverified AS (
  SELECT COUNT(DISTINCT e.story_id) AS story_ids
  FROM events e, params p
  LEFT JOIN confirmed_story_ids c ON c.story_id = e.story_id
  WHERE e.event_day_ist BETWEEN p.start_day AND p.end_day
    AND c.story_id IS NULL
)
SELECT
  'range_summary' AS row_type,
  NULL AS story_id,
  (SELECT COUNT(*) FROM range_visitors) AS unique_visitors,
  (SELECT COUNT(*) FROM returns WHERE d1 = 1) AS d_plus_1_returning_visitors,
  (SELECT COUNT(*) FROM returns WHERE d2 = 1) AS d_plus_2_returning_visitors,
  NULL AS impression_visitors,
  NULL AS opening_visitors,
  NULL AS tap_rate_percent,
  (SELECT story_ids FROM unverified) AS unverified_story_ids_excluded
UNION ALL
SELECT
  'confirmed_story' AS row_type,
  story_id,
  NULL AS unique_visitors,
  NULL AS d_plus_1_returning_visitors,
  NULL AS d_plus_2_returning_visitors,
  impression_visitors,
  opening_visitors,
  ROUND(100.0 * opening_visitors / NULLIF(impression_visitors, 0), 2) AS tap_rate_percent,
  0 AS unverified_story_ids_excluded
FROM story_rates
ORDER BY row_type, story_id;
