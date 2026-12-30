-- Restore the prior source configuration if rollback is required.
UPDATE sources SET enabled = 1
WHERE rss_url IN (
  'https://www.business-standard.com/rss/latest.rss',
  'https://feeds.reuters.com/reuters/businessNews',
  'https://feeds.reuters.com/reuters/technologyNews',
  'https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml',
  'https://variety.com/feed/',
  'https://deadline.com/feed/',
  'https://www.hollywoodreporter.com/tv/tv-news/feed/',
  'https://feeds.bbci.co.uk/news/health/rss.xml',
  'https://feeds.bbci.co.uk/sport/rss.xml?edition=uk',
  'https://feeds.bbci.co.uk/news/science_and_environment/rss.xml',
  'https://www.theguardian.com/lifeandstyle/rss',
  'https://venturebeat.com/feed/'
);

UPDATE sources
SET rss_url = 'https://feeds.bloomberg.com/bloomberg/technology'
WHERE rss_url = 'https://feeds.bloomberg.com/technology/news.rss';
