// Public-read snapshot: the feed, categories, sources and search are served
// from a static RSS snapshot with ZERO database calls, so a database quota
// can never 502 the public site again. See docs/snapshot-architecture.md.
// The database still owns writes (reports, public notes), admin routes and
// pre-snapshot story ids. To return public reads to the database later,
// stop calling handleSnapshot() in functions/[[path]].js.
import { SNAPSHOT_GENERATED_AT, SNAPSHOT_STORIES } from "./snapshot-data.js";

const CATEGORY_NAMES = {"business-economy":"Business & Economy","markets-finance":"Markets & Finance","technology":"Technology","india-national":"India / National","world-international":"World / International","politics-governance":"Politics & Governance","science":"Science","health":"Health","education-career":"Education & Career","sports":"Sports","entertainment":"Entertainment","lifestyle":"Lifestyle","environment-weather":"Environment & Weather","crime-law":"Crime & Law"};

const json = (data, maxAge = 300) => new Response(JSON.stringify(data), {
  status: 200,
  headers: {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": `public, max-age=${maxAge}, s-maxage=${maxAge}, stale-while-revalidate=3600`,
    "X-Wordds-Source": "snapshot",
    "X-Snapshot-Generated-At": SNAPSHOT_GENERATED_AT,
  },
});

const csv = v => String(v || "").split(",").map(x => x.trim()).filter(Boolean);
const stamp = s => String(s.published_at || s.created_at || "");

function wordMatch(story, words) {
  const haystack = ` ${String(story.headline || "")} ${String(story.summary_60 || "")} ${String(story.source_name || "")} `
    .toLowerCase().replace(/[’\-./,;:!?()[\]"“”]/g, " ");
  return words.every(w => haystack.includes(` ${w}`));
}

export function filterStories(stories, params) {
  const cats = csv(params.get("categories") || params.get("category"));
  const subs = csv(params.get("subcategories"));
  const bothMode = params.get("mode") === "both";
  const industries = csv(params.get("industries") || params.get("industry"));
  const sources = csv(params.get("sources") || params.get("source"));
  const ids = params.has("ids") ? csv(params.get("ids")).map(Number).filter(Number.isFinite) : null;
  const excludeIds = csv(params.get("exclude_ids")).map(Number).filter(Number.isFinite);
  const words = params.has("q")
    ? params.get("q").trim().toLowerCase().split(/\s+/).filter(Boolean).slice(0, 8)
    : [];
  const from = params.get("date_from");
  const to = params.get("date_to");

  let rows = stories.filter(s => {
    const catMatch = cats.includes(s.rss_category_slug);
    const subMatch = subs.some(sub => (s.subcategories || []).includes(sub));
    if (cats.length && subs.length) {
      if (bothMode ? !(catMatch && subMatch) : !(catMatch || subMatch)) return false;
    } else if (cats.length && !catMatch) return false;
    else if (subs.length && !subMatch) return false;
    if (industries.length && !industries.includes(s.rss_subcategory_slug)) return false;
    if (sources.length && !sources.includes(s.source_name)) return false;
    if (ids && !ids.includes(s.id)) return false;
    if (excludeIds.includes(s.id)) return false;
    if (words.length && !wordMatch(s, words)) return false;
    if (from && stamp(s) < `${from} 00:00:00`) return false;
    if (to && stamp(s) > `${to} 23:59:59`) return false;
    return true;
  });

  const direction = params.get("sort") === "oldest" ? 1 : -1;
  rows = [...rows].sort((a, b) =>
    direction * stamp(a).localeCompare(stamp(b)) || direction * (a.id - b.id));
  return rows;
}

export function getSnapshotStory(id) {
  return SNAPSHOT_STORIES.find(s => s.id === Number(id)) || null;
}

export function snapshotSitemapRows() {
  return SNAPSHOT_STORIES.map(s => ({ id: s.id, d: stamp(s) }));
}

// Returns a Response for public snapshot routes, or null to fall through to
// the database handler (writes, admin, pre-snapshot story ids, reports).
export function handleSnapshot(request) {
  if (request.method !== "GET") return null;
  const url = new URL(request.url);
  const path = url.pathname;

  if (path === "/stories") {
    const params = url.searchParams;
    const limit = Math.min(500, Math.max(1, Number(params.get("limit") || 50)));
    const offset = Math.max(0, Number(params.get("offset") || 0));
    const rows = filterStories(SNAPSHOT_STORIES, params).slice(offset, offset + limit);
    const maxId = SNAPSHOT_STORIES.reduce((m, s) => Math.max(m, s.id), 0);
    const response = json(rows, 300);
    response.headers.set("X-Feed-Snapshot-Max-Id", String(maxId));
    response.headers.set("X-Feed-Offset", String(offset));
    response.headers.set("X-Feed-Limit", String(limit));
    return response;
  }
  if (path === "/categories") {
    const counts = {};
    for (const s of SNAPSHOT_STORIES) counts[s.rss_category_slug] = (counts[s.rss_category_slug] || 0) + 1;
    return json(Object.entries(CATEGORY_NAMES).map(([slug, name]) =>
      ({ name, slug, story_count: counts[slug] || 0 })), 3600);
  }
  if (path === "/industries") {
    const counts = {};
    for (const s of SNAPSHOT_STORIES) {
      if (s.rss_subcategory_slug) counts[s.rss_subcategory_slug] = (counts[s.rss_subcategory_slug] || 0) + 1;
    }
    return json(Object.entries(counts).map(([slug, story_count]) =>
      ({ name: slug, slug, story_count })), 3600);
  }
  if (path === "/sources") {
    const counts = {};
    for (const s of SNAPSHOT_STORIES) counts[s.source_name] = (counts[s.source_name] || 0) + 1;
    return json(Object.entries(counts).sort((a, b) => a[0].localeCompare(b[0]))
      .map(([name, story_count]) => ({ name, story_count })), 3600);
  }
  const detail = path.match(/^\/stories\/(\d+)(?:\/(connections|notes))?$/);
  if (detail) {
    const story = getSnapshotStory(detail[1]);
    if (!story) return null; // pre-snapshot id: database still owns it
    // Relevant News / public notes need the database; answer honestly empty
    // for snapshot stories (the client falls back to same-category stories).
    if (detail[2]) return json([], 300);
    return json(story, 300);
  }
  return null;
}
