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

export function applyClientFilters(list, { source, subtopic, unreadOnly, savedOnly, dateRange, readIds, bookmarks }) {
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
      const now = new Date();
      const today = dateKey(new Date());
      const key = dateKey(d);
      if (dateRange === "today" && key !== today) return false;
      if (dateRange === "7d" && d < new Date(now - 7 * 86400000)) return false;
      if (dateRange === "30d" && d < new Date(now - 30 * 86400000)) return false;
    }
    return true;
  });
}
