// Pure filter logic — takes explicit params, no DOM, no global state.
import { dateKey, fmtDateLocal } from "./date.mjs";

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

export function applyClientFilters(list, { source, subtopic, unreadOnly, savedOnly, dateRange, readIds, bookmarks, now = new Date() }) {
  return list.filter((s) => {
    if (source && s.source_name !== source) return false;
    if (subtopic) {
      const indSlugs = Array.isArray(s.industry_slug) ? s.industry_slug : (s.industry_slug ? [s.industry_slug] : []);
      const indNames = Array.isArray(s.industry_name) ? s.industry_name : (s.industry_name ? [s.industry_name] : []);
      if (!indSlugs.includes(subtopic) && !indNames.includes(subtopic)) return false;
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

// Pure draft filter state — used by the mobile bottom sheet.
export function createDraftFilterState() {
  return {
    source: null,
    subtopic: null,
    unreadOnly: false,
    savedOnly: false,
    dateRange: null,
  };
}

export function applyDraftFilterToState(draft) {
  return {
    source: draft.source,
    subtopic: draft.subtopic,
    unreadOnly: draft.unreadOnly,
    savedOnly: draft.savedOnly,
    dateRange: draft.dateRange,
  };
}

export function resetDraftFilter() {
  return createDraftFilterState();
}

export function isDraftDifferent(state, draft) {
  return (
    state.source !== draft.source ||
    state.subtopic !== draft.subtopic ||
    state.unreadOnly !== draft.unreadOnly ||
    state.savedOnly !== draft.savedOnly ||
    state.dateRange !== draft.dateRange
  );
}

// Pure sort: returns a NEW array, does not mutate input.
// Order: "newest" (descending by date) or "oldest" (ascending).
// Missing dates sort last in both orders.
export function sortStories(stories, order) {
  return [...stories].sort((a, b) => {
    const da = a.published_at || a.created_at ? new Date(a.published_at || a.created_at) : null;
    const db = b.published_at || b.created_at ? new Date(b.published_at || b.created_at) : null;
    const aMissing = !da;
    const bMissing = !db;
    if (aMissing && bMissing) return 0;
    if (aMissing) return 1; // missing dates always last
    if (bMissing) return -1; // missing dates always last
    return order === "newest" ? db - da : da - db;
  });
}
