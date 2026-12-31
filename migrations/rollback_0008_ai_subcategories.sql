-- Rollback for 0008_ai_subcategories.sql.
-- WARNING: drops the AI subcategory assignments and business-impact flags;
-- keyword placement (rss_category_slug / rss_subcategory_slug) is untouched.
ALTER TABLE stories DROP COLUMN subcategory_slugs;
ALTER TABLE stories DROP COLUMN business_impact;
