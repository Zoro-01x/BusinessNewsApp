-- Revert the two targeted corporate story classifications.
UPDATE stories
SET rss_category_slug = 'uncategorized',
    rss_subcategory_slug = 'uncategorized',
    moderation_status = 'pending'
WHERE id = 26345 AND headline LIKE 'Kering CEO%';

UPDATE stories
SET rss_category_slug = 'uncategorized',
    rss_subcategory_slug = 'uncategorized',
    moderation_status = 'pending'
WHERE id = 26351 AND headline LIKE 'Savji Dholakia%';
