// Pure entity matching and Brief building — no DOM, no fetch, no clock reads.
// Every function takes its data as an argument; nothing here touches the network
// or reads the ambient clock.

import { parseStoryDate } from "./date.mjs";

// Fields a text match may look at. The list payload has no article body,
// so matching runs over the headline and the summary only.
export const TEXT_MATCH_FIELDS = ["headline", "summary_60"];

// Fields a "field" match may compare exactly.
export const FIELD_MATCH_TARGETS = ["category_slug", "industry_slug", "impact_tags"];

// Always shown next to a Brief so the user knows what the match covered.
export const COVERAGE_NOTE = "Matched on headlines and summaries only";

// Theme fields for the Brief and the graph: list-payload fields only.
// impact_dims / impact_dim_slugs are deliberately NOT used — the list endpoint
// and the detail endpoint report different values for the same story.
const THEME_FIELDS = ["category_slug", "industry_slug", "impact_tags", "tags"];

const DIACRITIC_MARKS = /[\u0300-\u036f]/g;
const CURLY_APOSTROPHES = /[\u2018\u2019\u02bc\u00b7\uff07]/g;

/** Lower-case, strip diacritics, flatten curly apostrophes, drop punctuation. */
export function normalizeText(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .normalize("NFKD")
    .replace(DIACRITIC_MARKS, "")
    .replace(CURLY_APOSTROPHES, "'")
    .toLowerCase()
    .replace(/[^a-z0-9'\s]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

/** Whole-word tokens of a text; a trailing possessive "'s" is dropped. */
export function tokenizeText(value) {
  const normalized = normalizeText(value);
  if (!normalized) return [];
  return normalized
    .split(" ")
    .map((token) => token.replace(/'s$/, ""))
    .filter(Boolean);
}

/** Theme entries of a story: { slug, field } for each list-payload theme field. */
export function themeEntries(story) {
  const entries = [];
  const add = (field, value) => {
    if (value === null || value === undefined) return;
    const values = Array.isArray(value) ? value : [value];
    for (const item of values) {
      const slug = String(item).trim();
      if (slug) entries.push({ slug, field });
    }
  };
  for (const field of THEME_FIELDS) add(field, story ? story[field] : null);
  return entries;
}

/** Theme slugs of a story, in field order, without duplicates. */
export function themeSlugs(story) {
  const seen = new Set();
  const slugs = [];
  for (const entry of themeEntries(story)) {
    if (seen.has(entry.slug)) continue;
    seen.add(entry.slug);
    slugs.push(entry.slug);
  }
  return slugs;
}

function containsPhrase(textTokens, phraseTokens) {
  if (!phraseTokens.length) return false;
  if (phraseTokens.length === 1) return textTokens.includes(phraseTokens[0]);
  for (let i = 0; i + phraseTokens.length <= textTokens.length; i++) {
    let same = true;
    for (let j = 0; j < phraseTokens.length; j++) {
      if (textTokens[i + j] !== phraseTokens[j]) { same = false; break; }
    }
    if (same) return true;
  }
  return false;
}

function normalizeExact(value) {
  return String(value === null || value === undefined ? "" : value).trim().toLowerCase();
}

/**
 * Match one story.
 * type "company" | "person" | "topic"  -> whole word / whole phrase over headline + summary_60
 * type "field"                         -> exact match on `field` (category_slug, industry_slug, impact_tags)
 * Returns { type, field, term } (the match reason) or null.
 */
export function matchStory(story, options = {}) {
  if (!story) return null;
  const { type = "topic", term = "", aliases = [], field } = options;

  if (type === "field") {
    if (!FIELD_MATCH_TARGETS.includes(field)) return null;
    const wanted = [term, ...aliases].map(normalizeExact).filter(Boolean);
    if (!wanted.length) return null;
    const actual = field === "impact_tags"
      ? (Array.isArray(story.impact_tags) ? story.impact_tags : [])
      : (Array.isArray(story[field]) ? story[field] : (story[field] ? [story[field]] : []));
    for (const want of wanted) {
      if (actual.some((value) => normalizeExact(value) === want)) {
        return { type, field, term: want };
      }
    }
    return null;
  }

  const terms = [term, ...aliases]
    .map((value) => String(value === null || value === undefined ? "" : value).trim())
    .filter(Boolean);
  for (const candidate of terms) {
    const phrase = tokenizeText(candidate);
    if (!phrase.length) continue;
    for (const target of TEXT_MATCH_FIELDS) {
      const text = story[target];
      if (!text) continue;
      if (containsPhrase(tokenizeText(text), phrase)) {
        return { type, field: target, term: candidate };
      }
    }
  }
  return null;
}

/**
 * Match a list of stories.
 * Returns [{ story, matchReason }] for the stories that matched.
 * The input array and every story in it are left untouched.
 */
export function matchStories(stories, options = {}) {
  const { excludeIds = [] } = options;
  const excluded = new Set(
    (Array.isArray(excludeIds) ? excludeIds : [excludeIds])
      .map((id) => Number(id))
      .filter((id) => Number.isFinite(id))
  );
  const matched = [];
  for (const story of Array.isArray(stories) ? stories : []) {
    if (!story) continue;
    if (excluded.has(story.id)) continue;
    const matchReason = matchStory(story, options);
    if (matchReason) matched.push({ story, matchReason });
  }
  return matched;
}

/**
 * For a person term of two or more words, suggest the surname as an extra alias
 * and list the stories it would add, so the caller can show them for review.
 * OFF unless the caller uses the alias.
 */
export function suggestSurnameAlias(stories, options = {}) {
  const { term = "", aliases = [] } = options;
  const words = String(term === null || term === undefined ? "" : term).trim().split(/\s+/).filter(Boolean);
  if (words.length < 2) return null;
  const alias = words[words.length - 1].replace(/[^\p{L}\p{N}'-]/gu, "");
  if (!alias) return null;

  const current = matchStories(stories, options);
  const currentIds = new Set(current.map((item) => item.story.id));
  const bySurname = matchStories(stories, { ...options, term: alias, aliases: [] });
  const extra = bySurname.filter((item) => !currentIds.has(item.story.id));

  return {
    alias,
    extraStoryIds: extra.map((item) => item.story.id),
    extraStories: extra.map((item) => ({
      id: item.story.id,
      headline: item.story.headline || "",
    })),
    extraCount: extra.length,
  };
}

/**
 * Build a Brief from matched stories.
 *
 * mostConnected rule (deterministic, ties broken all the way down to the story id):
 *   1. theme centrality, descending — how many other matched stories share at least one theme
 *   2. recency, descending — the later parsed date wins
 *   3. story id, ascending — the final tie-break
 * Stories without a parsable date rank after every dated story.
 * The list is called mostConnected because it ranks by connectedness, not by importance.
 */
export function buildBrief(matched, options = {}) {
  const { dataAsOf = null, now = null, maxMostConnected = 5 } = options;
  const items = Array.isArray(matched) ? matched : [];
  const stories = items.map((item) => (item && item.story ? item.story : item)).filter(Boolean);
  const reasons = new Map();
  for (const item of items) {
    if (item && item.story && item.matchReason) reasons.set(item.story.id, item.matchReason);
  }

  const dated = [];
  let earliest = null;
  let latest = null;
  for (const story of stories) {
    const date = parseStoryDate(story.published_at || story.created_at);
    if (!date) continue;
    dated.push({ story, date });
    if (!earliest || date < earliest.date) earliest = { story, date };
    if (!latest || date > latest.date) latest = { story, date };
  }

  const themeCounts = new Map();
  const sourceCounts = new Map();
  for (const story of stories) {
    for (const slug of themeSlugs(story)) {
      themeCounts.set(slug, (themeCounts.get(slug) || 0) + 1);
    }
    const source = String(story.source_name || "").trim();
    if (source) sourceCounts.set(source, (sourceCounts.get(source) || 0) + 1);
  }

  const byCountThenSlug = (a, b) => b.count - a.count || a.slug.localeCompare(b.slug);
  const topThemes = [...themeCounts.entries()]
    .map(([slug, count]) => ({ slug, count }))
    .sort(byCountThenSlug);
  const topSources = [...sourceCounts.entries()]
    .map(([name, count]) => ({ name, count }))
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));

  const centrality = new Map();
  for (const story of stories) {
    const own = new Set(themeSlugs(story));
    let shared = 0;
    for (const other of stories) {
      if (other.id === story.id) continue;
      if (themeSlugs(other).some((slug) => own.has(slug))) shared++;
    }
    centrality.set(story.id, shared);
  }

  const ranked = [...dated].sort((a, b) => {
    const byCentrality = centrality.get(b.story.id) - centrality.get(a.story.id);
    if (byCentrality !== 0) return byCentrality;
    const byRecency = b.date - a.date;
    if (byRecency !== 0) return byRecency;
    return a.story.id - b.story.id;
  });
  const undated = stories
    .filter((story) => !parseStoryDate(story.published_at || story.created_at))
    .sort((a, b) => a.id - b.id);

  const mostConnected = [...ranked, ...undated]
    .slice(0, maxMostConnected)
    .map(({ story, date }) => ({
      storyId: story.id,
      headline: story.headline || "",
      summary: story.summary_60 === undefined ? null : story.summary_60,
      publishedAt: date ? date.toISOString() : null,
      ageHours: date && now ? Math.round(((now - date) / 3600000) * 100) / 100 : null,
      matchReason: reasons.get(story.id) || null,
    }));

  return {
    totalMatched: stories.length,
    coverageNote: COVERAGE_NOTE,
    dataAsOf,
    dateSpan: {
      earliest: earliest ? earliest.date.toISOString() : null,
      latest: latest ? latest.date.toISOString() : null,
    },
    topThemes,
    topSources,
    mostConnected,
  };
}
