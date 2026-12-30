-- TEST-only fixture query. Replace the UUIDs and story IDs with the exact test fixtures
-- inserted into the preview D1 database. These IDs are test-confirmed only, not production feed validation.
WITH test_visitors(visitor_id) AS (
  VALUES ('00000000-0000-4000-8000-000000000001'),
         ('00000000-0000-4000-8000-000000000002')
),
test_story_ids(story_id) AS (
  VALUES (910000001)
),
daily AS (
  SELECT visitor_id, event_day_ist,
         MIN(occurred_at) AS first_event_at
  FROM events
  WHERE visitor_id IN (SELECT visitor_id FROM test_visitors)
  GROUP BY visitor_id, event_day_ist
),
first_days AS (
  SELECT visitor_id, MIN(event_day_ist) AS cohort_day
  FROM daily
  GROUP BY visitor_id
),
returns AS (
  SELECT f.visitor_id,
         MAX(CASE WHEN julianday(d.event_day_ist) - julianday(f.cohort_day) = 1 THEN 1 ELSE 0 END) AS d1,
         MAX(CASE WHEN julianday(d.event_day_ist) - julianday(f.cohort_day) = 2 THEN 1 ELSE 0 END) AS d2
  FROM first_days f
  LEFT JOIN daily d ON d.visitor_id = f.visitor_id
  GROUP BY f.visitor_id
)
SELECT
  (SELECT COUNT(*) FROM test_visitors v
   WHERE EXISTS (SELECT 1 FROM events e WHERE e.visitor_id = v.visitor_id)) AS unique_test_visitors,
  (SELECT COUNT(*) FROM returns WHERE d1 = 1) AS d_plus_1_returning_visitors,
  (SELECT COUNT(*) FROM returns WHERE d2 = 1) AS d_plus_2_returning_visitors;

-- TEST-only per-story tap rate. Story IDs below are explicit TEST fixtures.
-- Production reports must populate confirmed_story_ids only from canonical Wordds feed data;
-- all other story IDs stay labelled unverified and are excluded from story-level metrics.
WITH confirmed_story_ids(story_id) AS (
  VALUES (910000001)
),
impressions AS (
  SELECT story_id, COUNT(DISTINCT visitor_id) AS visitors
  FROM events
  WHERE event_type = 'impression'
    AND story_id IN (SELECT story_id FROM confirmed_story_ids)
  GROUP BY story_id
),
opens AS (
  SELECT i.story_id, COUNT(DISTINCT i.visitor_id) AS visitors
  FROM events i
  JOIN events o
    ON o.story_id = i.story_id
   AND o.visitor_id = i.visitor_id
   AND o.event_type = 'story_open'
  WHERE i.event_type = 'impression'
    AND i.story_id IN (SELECT story_id FROM confirmed_story_ids)
  GROUP BY i.story_id
)
SELECT i.story_id, i.visitors AS impression_visitors,
       COALESCE(o.visitors, 0) AS opening_visitors,
       ROUND(100.0 * COALESCE(o.visitors, 0) / NULLIF(i.visitors, 0), 2) AS tap_rate_percent,
       'TEST' AS data_label
FROM impressions i
LEFT JOIN opens o USING (story_id)
ORDER BY i.story_id;

-- Production reporting verification status: supply IDs confirmed against the canonical
-- Wordds feed in the confirmed_story_ids CTE. IDs absent from that list are explicitly
-- labelled unverified. Keep them in raw storage, but never include them in story metrics.
WITH confirmed_story_ids(story_id) AS (
  VALUES (910000001)
)
SELECT e.story_id,
       CASE WHEN c.story_id IS NULL THEN 'unverified' ELSE 'confirmed' END AS verification_status,
       COUNT(*) AS raw_event_count
FROM events e
LEFT JOIN confirmed_story_ids c ON c.story_id = e.story_id
GROUP BY e.story_id, verification_status
ORDER BY e.story_id;
