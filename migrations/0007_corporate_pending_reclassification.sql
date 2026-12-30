-- Reclassify two known corporate stories that the previous taxonomy left uncategorized.
-- The WHERE condition makes this a one-time correction and preserves the normal retry backoff.
UPDATE story_index_notes
SET status = 'pending', updated_at = '2000-01-01 00:00:00'
WHERE story_id IN (26345, 26351)
  AND EXISTS (
    SELECT 1 FROM stories s
    WHERE s.id = story_index_notes.story_id
      AND (s.rss_category_slug = 'uncategorized' OR s.moderation_status = 'rejected')
  );

UPDATE stories
SET rss_category_slug = 'business-economy',
    rss_subcategory_slug = 'corporate-business',
    moderation_status = 'pending'
WHERE id = 26345
  AND headline LIKE 'Kering CEO%';

UPDATE stories
SET rss_category_slug = 'business-economy',
    rss_subcategory_slug = 'corporate-business',
    moderation_status = 'pending'
WHERE id = 26351
  AND headline LIKE 'Savji Dholakia%';
