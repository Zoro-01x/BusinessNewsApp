// Pure filter logic — takes explicit params, no DOM, no global state.
import { dateKey, fmtDateLocal, parseStoryDate } from "./date.mjs";

function wordMatch(text, word) {
  if (!text || !word) return 0;
  return new RegExp("\\b" + RegExp.escape(word) + "\\b", "i").test(text) ? 1 : 0;
}

RegExp.escape = function (s) {
  return String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
};

export function matchSearch(story, query) {
  if (!query) return true;
  const words = String(query).trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return true;
  const haystack = ((story.headline || "") + " " + (story.summary_60 || "")).toLowerCase();
  return words.every((w) => wordMatch(haystack, w.toLowerCase()));
}

function asList(value) {
  if (Array.isArray(value)) return value.filter(Boolean);
  return value ? [value] : [];
}

export function applyClientFilters(list, { source, subtopic, unreadOnly, savedOnly, dateRange, readIds, bookmarks, now = new Date() }) {
  const sources = asList(source);
  const subtopics = asList(subtopic);
  return list.filter((s) => {
    if (sources.length && !sources.includes(s.source_name)) return false;
    if (subtopics.length) {
      const indSlugs = Array.isArray(s.industry_slug) ? s.industry_slug : (s.industry_slug ? [s.industry_slug] : []);
      const indNames = Array.isArray(s.industry_name) ? s.industry_name : (s.industry_name ? [s.industry_name] : []);
      if (!subtopics.some((v) => indSlugs.includes(v) || indNames.includes(v))) return false;
    }
    if (unreadOnly && readIds.has(s.id)) return false;
    if (savedOnly && !bookmarks.has(s.id)) return false;
    if (dateRange) {
      const d = fmtDateLocal(s.published_at || s.created_at);
      if (!d) return false;
      const today = dateKey(now);
      const key = dateKey(d);
      if (dateRange === "today" && key !== today) return false;
      if (dateRange === "7d" && d < new Date(now.getTime() - 7 * 86400000)) return false;
      if (dateRange === "30d" && d < new Date(now.getTime() - 30 * 86400000)) return false;
    }
    return true;
  });
}

// Pure draft filter state — used by the filter sheet/popover on all form
// factors. source/subtopic are multi-select lists.
export function createDraftFilterState() {
  return {
    source: [],
    subtopic: [],
    unreadOnly: false,
    savedOnly: false,
    dateRange: null,
  };
}

export function applyDraftFilterToState(draft) {
  return {
    source: [...asList(draft.source)],
    subtopic: [...asList(draft.subtopic)],
    unreadOnly: draft.unreadOnly,
    savedOnly: draft.savedOnly,
    dateRange: draft.dateRange,
  };
}

function sameList(a, b) {
  const listA = asList(a);
  const listB = asList(b);
  return listA.length === listB.length && listA.every((v) => listB.includes(v));
}

export function resetDraftFilter() {
  return createDraftFilterState();
}

export function isDraftDifferent(state, draft) {
  return (
    !sameList(state.source, draft.source) ||
    !sameList(state.subtopic, draft.subtopic) ||
    state.unreadOnly !== draft.unreadOnly ||
    state.savedOnly !== draft.savedOnly ||
    state.dateRange !== draft.dateRange
  );
}

// Pure rail navigation: returns a NEW state object, input untouched.
// "feed"  -> topic All, savedOnly false (search text cleared, as the
//            existing g-f shortcut and bottom Feed tab already behaved)
// "saved" -> savedOnly true, topic All (search cleared, same as g-s)
// "search"-> no filter change (the caller only focuses the search box)
// "logo"  -> full reset, the same reset the Clear-all chip performs:
//            topic All, search "", subtopic/source lists empty, dateRange null,
//            unreadOnly and savedOnly false. Unknown navs change nothing.
export function applyNavSelection(state, nav) {
  const base = state || {};
  switch (nav) {
    case "feed":
      return { ...base, topic: "__ALL__", unreadOnly: false, savedOnly: false, search: "" };
    case "unread":
      return { ...base, topic: "__ALL__", unreadOnly: true, savedOnly: false, search: "" };
    case "saved":
      return { ...base, topic: "__ALL__", unreadOnly: false, savedOnly: true, search: "" };
    case "topic":
      return { ...base, topic: base.selectedTopic || "__ALL__", unreadOnly: false, savedOnly: false };
    case "logo":
      return {
        ...base,
        topic: "__ALL__",
        search: "",
        subtopic: [],
        source: [],
        dateRange: null,
        unreadOnly: false,
        savedOnly: false,
      };
    case "search":
    default:
      return { ...base };
  }
}

// Subcategory (industry) options for the filter panel: one option per slug
// with its pretty name and approved-story count, sorted by name. Prefers the
// full list from GET /industries; falls back to deriving options from the
// loaded stories when that list is unavailable/empty.
export function subtopicOptions(industries, stories) {
  const bySlug = new Map();
  const add = (slug, name, count) => {
    if (slug && !bySlug.has(slug)) {
      bySlug.set(slug, { slug, name: name || slug, count: count ?? null });
    }
  };
  for (const ind of Array.isArray(industries) ? industries : []) {
    if (ind) add(ind.slug, ind.name, ind.story_count);
  }
  if (bySlug.size === 0) {
    for (const s of Array.isArray(stories) ? stories : []) {
      if (!s) continue;
      const slugs = Array.isArray(s.industry_slug) ? s.industry_slug : (s.industry_slug ? [s.industry_slug] : []);
      const names = Array.isArray(s.industry_name) ? s.industry_name : (s.industry_name ? [s.industry_name] : []);
      slugs.forEach((slug, i) => add(slug, names[i] || slug, null));
    }
  }
  return [...bySlug.values()].sort((a, b) => String(a.name).localeCompare(String(b.name)));
}

// Pure sort: returns a NEW array, does not mutate input.
// Order: "newest" (descending by date) or "oldest" (ascending).
// Missing dates sort last in both orders.
export function sortStories(stories, order) {
  return [...stories].sort((a, b) => {
    const da = parseStoryDate(a.published_at || a.created_at);
    const db = parseStoryDate(b.published_at || b.created_at);
    const aMissing = !da;
    const bMissing = !db;
    if (aMissing && bMissing) return 0;
    if (aMissing) return 1; // missing dates always last
    if (bMissing) return -1; // missing dates always last
    return order === "newest" ? db - da : da - db;
  });
}
