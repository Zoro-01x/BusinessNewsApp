-- Retire endpoints that are dead, blocked, non-business, or disallow automated AI processing.
UPDATE sources SET enabled = 0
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

-- Correct the Bloomberg Technology RSS path and the replacement was live-checked (HTTP 200, 20 items).
UPDATE sources
SET rss_url = 'https://feeds.bloomberg.com/technology/news.rss'
WHERE rss_url = 'https://feeds.bloomberg.com/bloomberg/technology';
