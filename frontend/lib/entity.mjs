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

/* ================================================================
   TERM THEMES (Explore STEP 1) — pure and deterministic.
   Candidate terms come from headline + summary_60 only (never
   impact_dims / impact_dim_slugs): single words and adjacent
   two-word phrases, normalized with normalizeText.
   ================================================================ */

// Named stopword list. A token on this list is never a term, and a
// two-word phrase containing one is dropped as a whole.
export const TERM_STOPWORDS = new Set([
  "about", "after", "again", "also", "among", "because", "been", "before",
  "being", "both", "does", "done", "down", "each", "from", "have", "here",
  "into", "just", "like", "more", "most", "much", "many", "nor", "not",
  "now", "only", "other", "over", "own", "same", "said", "says", "should",
  "some", "such", "than", "that", "their", "them", "then", "there", "these",
  "they", "this", "those", "through", "under", "until", "upon", "very",
  "what", "when", "where", "which", "while", "who", "whom", "whose", "why",
  "will", "with", "without", "would", "year", "years", "report", "reports",
  "reported", "reporting",
  // KESTREL-54 extension: weekday and month names, plus generic words that
  // kept surfacing as hubs in the real-data runs. No story-specific words.
  "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
  "january", "february", "march", "april", "may", "june", "july", "august",
  "september", "october", "november", "december",
  "company", "companies", "business", "never", "ended", "agreement",
  "expected", "raise", "increase", "lower", "demand", "week",
]);

// A term word must be at least this many letters long and contain no digits.
export const TERM_MIN_WORD_LENGTH = 4;

// A kept term must appear in at least this many matched stories...
// (KESTREL-53 tuning: raised from 2 to 3, so two-story coincidences
// can no longer become hubs.)
export const TERM_MIN_STORIES = 3;

// ...in at most this share of the matched stories (this drops terms shared
// by almost every matched story)...
export const TERM_MAX_SHARE = 0.4;

// ...and its corpus-wide inverse document frequency must exceed this.
// Formula: idf(term) = ln(N / df), where N is the number of stories in the
// full fetched corpus (passed in by the caller) and df is the number of
// corpus stories containing the term.
export const TERM_MIN_IDF = 1.5;

// Lift (KESTREL-54 tuning) measures how much more concentrated a term is in
// the matched set than in the whole corpus:
//   lift = (matchedCount / matchedTotal) / (df / corpusSize)
// A term whose lift is below TERM_MIN_LIFT is dropped, however frequent it
// is in the matched set - that is what removes generic words like "company".
export const TERM_MIN_LIFT = 4;

// Hub score (KESTREL-54) = matchedCount x ln(lift): frequent AND specific
// terms rank highest; frequent-but-generic terms are filtered by lift first.

// The top TERM_TOP_COUNT kept terms (score = matchedCount x ln(lift) descending,
// then matchedCount descending, then term alphabetical) become the hubs.
export const TERM_TOP_COUNT = 8;

function isTermWord(token) {
  return token.length >= TERM_MIN_WORD_LENGTH
    && !/[0-9]/.test(token)
    && !TERM_STOPWORDS.has(token);
}

/**
 * Normalized strings that may never become terms: the entity term, its
 * aliases, the full phrases, and every single word of them.
 */
export function entityTermExclusions(options = {}) {
  const { term = "", aliases = [] } = options;
  const list = Array.isArray(aliases) ? aliases : [aliases];
  const excluded = new Set();
  for (const value of [term, ...list]) {
    const tokens = tokenizeText(value);
    if (!tokens.length) continue;
    excluded.add(tokens.join(" "));
    excluded.add(tokens.map((t) => singularizeTermToken(t)).join(" "));
    for (const token of tokens) {
      excluded.add(token);
      excluded.add(singularizeTermToken(token));
    }
  }
  return excluded;
}

/**
 * Candidate terms of one story: single words and adjacent two-word phrases
 * from headline + summary_60, after stopword / number / short-word /
 * entity-term exclusions. Returns a new Set; the story is not mutated.
 */
// Strip leading/trailing punctuation, quotes and apostrophes from a token,
// so a quoted 'blindness' and a bare blindness build the same term.
function cleanTermToken(token) {
  return token.replace(/^[^a-z0-9]+/, "").replace(/[^a-z0-9]+$/, "");
}

// Simple plural merge so "chips" and "chip" build one term. Words ending
// in "ss", "us" or "is" are skipped, so "business", "status" and "glass"
// stay whole.
function singularizeTermToken(token) {
  if (/(ss|us|is)$/.test(token)) return token;
  if (token.endsWith("ies") && token.length > 4) return token.slice(0, -3) + "y";
  if (token.endsWith("s")) return token.slice(0, -1);
  return token;
}

export function candidateTerms(story, exclusions = new Set()) {
  const terms = new Set();
  if (!story) return terms;
  for (const field of TEXT_MATCH_FIELDS) {
    const tokens = tokenizeText(story[field]).map(cleanTermToken).map(singularizeTermToken).filter(Boolean);
    for (const token of tokens) {
      if (isTermWord(token) && !exclusions.has(token)) terms.add(token);
    }
    for (let i = 0; i + 1 < tokens.length; i++) {
      const first = tokens[i];
      const second = tokens[i + 1];
      if (exclusions.has(first) || exclusions.has(second)) continue;
      if (!isTermWord(first) || !isTermWord(second)) continue;
      const phrase = first + " " + second;
      if (!exclusions.has(phrase)) terms.add(phrase);
    }
  }
  return terms;
}

/**
 * Build the term themes of a matched set.
 *
 * `corpus` is the full fetched corpus, passed in by the caller; a term's
 * idf is ln(N / df) with N = corpus size and df = corpus stories containing
 * the term. Its lift is (matchedCount / matchedTotal) / (df / corpusSize)
 * and its hub score is matchedCount x ln(lift). A term is kept only when
 * all thresholds hold: at least TERM_MIN_STORIES matched stories contain
 * it, at most TERM_MAX_SHARE of the matched stories contain it, its idf
 * exceeds TERM_MIN_IDF, and its lift is at least TERM_MIN_LIFT. Subsumption then drops a single word whose
 * matched story set is identical to a phrase containing it, and drops the
 * weaker of two overlapping phrases with identical story sets (higher idf
 * wins, ties alphabetical). The top TERM_TOP_COUNT kept terms (score desc,
 * matchedCount desc, ties alphabetical) are the hubs.
 *
 * Pure: no clock, no fetch, no randomness, no mutation, byte-identical
 * output for identical input.
 */
export function buildTermThemes(matched, options = {}) {
  const { corpus = [], term = "", aliases = [] } = options;
  const items = Array.isArray(matched) ? matched : [];
  const stories = items.map((item) => (item && item.story ? item.story : item)).filter(Boolean);
  const corpusStories = (Array.isArray(corpus) ? corpus : []).filter(Boolean);
  const exclusions = entityTermExclusions({ term, aliases });

  const corpusSize = corpusStories.length;
  const df = new Map();
  for (const story of corpusStories) {
    for (const t of candidateTerms(story, exclusions)) {
      df.set(t, (df.get(t) || 0) + 1);
    }
  }

  const matchedCount = new Map();
  const storySets = new Map();
  const example = new Map();
  for (const story of stories) {
    for (const t of candidateTerms(story, exclusions)) {
      matchedCount.set(t, (matchedCount.get(t) || 0) + 1);
      if (!storySets.has(t)) storySets.set(t, new Set());
      storySets.get(t).add(story.id);
      if (!example.has(t)) example.set(t, { id: story.id, headline: story.headline || "" });
    }
  }

  const total = stories.length;
  const kept = [];
  for (const [t, count] of matchedCount) {
    const share = total ? count / total : 0;
    const termDf = df.get(t) || 0;
    const idf = corpusSize > 0 && termDf > 0 ? Math.log(corpusSize / termDf) : 0;
    const lift = total > 0 && corpusSize > 0 && termDf > 0
      ? (count / total) / (termDf / corpusSize)
      : 0;
    if (count < TERM_MIN_STORIES) continue;
    if (share > TERM_MAX_SHARE) continue;
    if (idf <= TERM_MIN_IDF) continue;
    if (lift < TERM_MIN_LIFT) continue;
    const ex = example.get(t);
    kept.push({
      term: t,
      matchedCount: count,
      share: Math.round(share * 1000) / 1000,
      corpusDf: termDf,
      corpusSize,
      idf: Math.round(idf * 1000) / 1000,
      lift: Math.round(lift * 1000) / 1000,
      weight: Math.round(idf * 100) / 100,
      score: Math.round(count * Math.log(lift) * 100) / 100,
      exampleId: ex.id,
      exampleHeadline: ex.headline,
    });
  }

  // Subsumption over the kept terms, using matched story sets.
  const sameStorySet = (a, b) => {
    const setA = storySets.get(a);
    const setB = storySets.get(b);
    if (!setA || !setB || setA.size !== setB.size) return false;
    for (const id of setA) if (!setB.has(id)) return false;
    return true;
  };
  const phrases = kept.filter((k) => k.term.includes(" "));
  const dropped = new Set();
  // Single word + phrase containing it with identical sets: keep the phrase.
  for (const single of kept) {
    if (single.term.includes(" ")) continue;
    if (phrases.some((p) => p.term.split(" ").includes(single.term) && sameStorySet(p.term, single.term))) {
      dropped.add(single.term);
    }
  }
  // Overlapping phrases with identical sets: keep the higher idf
  // (ties alphabetical); a non-overlapping phrase in the same set stays.
  const phraseGroups = new Map();
  for (const p of phrases) {
    const signature = [...storySets.get(p.term)].map(String).sort().join("");
    if (!phraseGroups.has(signature)) phraseGroups.set(signature, []);
    phraseGroups.get(signature).push(p);
  }
  for (const group of phraseGroups.values()) {
    if (group.length < 2) continue;
    const wordsOf = (term) => term.split(" ");
    const ranked = [...group].sort((a, b) => b.idf - a.idf || a.term.localeCompare(b.term));
    const keptPhrases = [];
    for (const phrase of ranked) {
      const overlapsKept = keptPhrases.some((other) =>
        wordsOf(phrase.term).some((w) => wordsOf(other.term).includes(w))
      );
      if (overlapsKept) dropped.add(phrase.term);
      else keptPhrases.push(phrase);
    }
  }
  const finalKept = kept.filter((k) => !dropped.has(k.term));
  finalKept.sort((a, b) => b.score - a.score || b.matchedCount - a.matchedCount || a.term.localeCompare(b.term));
  const keptFinal = finalKept;

  return {
    totalMatched: total,
    corpusSize,
    terms: keptFinal,
    hubs: keptFinal.slice(0, TERM_TOP_COUNT),
  };
}
