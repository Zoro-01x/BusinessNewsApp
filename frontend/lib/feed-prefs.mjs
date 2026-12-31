// Wordds feed preferences — theme, feed card view, saved preferences (max 3),
// and onboarding state. Pure module with an injectable storage backend so it
// can be unit-tested in Node (mirrors lib/projects-store.mjs patterns).
//
// Saved preference schema (extensible for Batch 3 subcategories):
// {
//   id:           string,
//   label:        string,
//   categories:   [categorySlug, ...],   // RSS taxonomy slugs (the 14 locked)
//   subcategories: [subcategorySlug, ...], // Batch 3 — reserved, always present
//   topic:        string,                 // typed topic, "" when none
//   mode:         "any" | "both"          // "any" (default): categories OR'd,
//                                         // topic words AND'd in one query.
//                                         // "both": reserved for Batch 3
//                                         // subcategory AND-mode semantics.
// }
export const PREFS_KEY = "wordds.feedprefs.v1";
export const MAX_SAVED_PREFS = 3;
export const PREF_MODES = ["any", "both"];
export const FEED_VIEWS = ["compact", "full"];

let idCounter = 0;
function newPrefId() {
  idCounter += 1;
  return "pref-" + Date.now().toString(36) + "-" + idCounter.toString(36) + Math.floor(Math.random() * 1e6).toString(36);
}

function defaultStorage() {
  try { return typeof localStorage !== "undefined" ? localStorage : null; } catch { return null; }
}

export function emptyPrefs() {
  return {
    version: 1,
    onboardingDismissed: false,
    onboarding: null,      // { role, categories, world } once personalized
    theme: null,           // null = follow system; "light" | "dark"
    feedView: "compact",   // "compact" (headline + teaser) | "full" (60-word cards)
    activePrefId: null,    // last-used saved preference (returning-user landing)
    prefs: []
  };
}

function normalizePref(raw) {
  if (!raw || typeof raw !== "object") return null;
  const categories = Array.isArray(raw.categories) ? raw.categories.map(String).filter(Boolean) : [];
  const subcategories = Array.isArray(raw.subcategories) ? raw.subcategories.map(String).filter(Boolean) : [];
  const topic = typeof raw.topic === "string" ? raw.topic.trim().slice(0, 100) : "";
  if (!categories.length && !topic && !subcategories.length) return null;
  return {
    id: String(raw.id || newPrefId()),
    label: String(raw.label || "").trim().slice(0, 40) || suggestLabel(categories, topic, null, subcategories),
    categories,
    subcategories,
    topic,
    mode: PREF_MODES.includes(raw.mode) ? raw.mode : "any"
  };
}

export function normalizePrefs(raw) {
  const base = emptyPrefs();
  if (!raw || typeof raw !== "object") return base;
  const prefs = [];
  const seen = new Set();
  for (const item of Array.isArray(raw.prefs) ? raw.prefs : []) {
    const pref = normalizePref(item);
    if (!pref || seen.has(pref.id) || prefs.length >= MAX_SAVED_PREFS) continue;
    seen.add(pref.id);
    prefs.push(pref);
  }
  return {
    version: 1,
    onboardingDismissed: raw.onboardingDismissed === true,
    onboarding: raw.onboarding && typeof raw.onboarding === "object" ? raw.onboarding : null,
    theme: raw.theme === "dark" || raw.theme === "light" ? raw.theme : null,
    feedView: FEED_VIEWS.includes(raw.feedView) ? raw.feedView : "compact",
    activePrefId: typeof raw.activePrefId === "string" && seen.has(raw.activePrefId) ? raw.activePrefId : null,
    prefs
  };
}

export function readPrefs(storage) {
  const store = storage || defaultStorage();
  if (!store) return emptyPrefs();
  try {
    const raw = store.getItem(PREFS_KEY);
    return raw ? normalizePrefs(JSON.parse(raw)) : emptyPrefs();
  } catch { return emptyPrefs(); }
}

export function writePrefs(prefs, storage) {
  const store = storage || defaultStorage();
  const normalized = normalizePrefs(prefs);
  if (store) {
    try { store.setItem(PREFS_KEY, JSON.stringify(normalized)); } catch { /* private mode: keep in-memory state */ }
  }
  return normalized;
}

export function resolveTheme(prefs, prefersDark) {
  if (prefs && (prefs.theme === "dark" || prefs.theme === "light")) return prefs.theme;
  return prefersDark ? "dark" : "light";
}

export function comboActive(categories, topic, subcategories) {
  const cats = categories instanceof Set ? [...categories] : (Array.isArray(categories) ? categories : []);
  const subs = subcategories instanceof Set ? [...subcategories] : (Array.isArray(subcategories) ? subcategories : []);
  return cats.length > 0 || subs.length > 0 || String(topic || "").trim().length > 0;
}

export function slugToLabel(slug) {
  return String(slug || "").split("-").filter(Boolean)
    .map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
}

// Auto-suggested preference label: topic wins, else first category (+N more).
export function suggestLabel(categories, topic, nameOf, subcategories) {
  const t = String(topic || "").trim();
  if (t) return t.length > 28 ? t.slice(0, 28).trim() : t;
  const cats = Array.isArray(categories) ? categories.filter(Boolean) : [];
  const subs = Array.isArray(subcategories) ? subcategories.filter(Boolean) : [];
  if (!cats.length && !subs.length) return "My feed";
  const name = slug => (typeof nameOf === "function" && nameOf(slug)) || slugToLabel(slug);
  if (!cats.length) return subs.length > 1 ? name(subs[0]) + " +" + (subs.length - 1) : name(subs[0]);
  return cats.length > 1 ? name(cats[0]) + " +" + (cats.length - 1) : name(cats[0]);
}

export function findPreference(prefs, id) {
  if (!prefs || !Array.isArray(prefs.prefs)) return null;
  return prefs.prefs.find(p => p.id === id) || null;
}

// Save a preference. Strict max of MAX_SAVED_PREFS: returns ok:false with
// reason "max" when full so the UI can prompt the user to remove one first.
export function savePreference(prefs, input) {
  const current = normalizePrefs(prefs);
  if (current.prefs.length >= MAX_SAVED_PREFS) return { ok: false, reason: "max", prefs: current, pref: null };
  const pref = normalizePref({
    id: newPrefId(),
    label: input && input.label,
    categories: input && input.categories,
    subcategories: input && input.subcategories,
    topic: input && input.topic,
    mode: input && input.mode
  });
  if (!pref) return { ok: false, reason: "empty", prefs: current, pref: null };
  const next = { ...current, prefs: [...current.prefs, pref] };
  return { ok: true, reason: null, prefs: next, pref };
}

export function deletePreference(prefs, id) {
  const current = normalizePrefs(prefs);
  const next = { ...current, prefs: current.prefs.filter(p => p.id !== id) };
  if (next.activePrefId === id) next.activePrefId = null;
  return next;
}

export function applyPreference(pref) {
  if (!pref) return { categories: [], subcategories: [], topic: "", mode: "any", activePrefId: null };
  return {
    categories: [...pref.categories],
    subcategories: [...(pref.subcategories || [])],
    mode: pref.mode === "both" ? "both" : "any",
    topic: pref.topic || "",
    activePrefId: pref.id
  };
}

// Compact-card teaser: first sentence of the summary, trimmed to a clean
// clause at a word boundary — never a mid-word or mid-sentence cut when the
// source sentence allows a whole clause. Returns "" for empty summaries.
export function deriveTeaser(summary, maxChars) {
  const limit = Number.isInteger(maxChars) && maxChars > 20 ? maxChars : 140;
  const text = String(summary || "").replace(/\s+/g, " ").trim();
  if (!text) return "";
  let sentenceEnd = -1;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if ((ch === "." || ch === "!" || ch === "?") && !/\d/.test(text[i + 1] || "")) { sentenceEnd = i; break; }
  }
  let sentence = (sentenceEnd >= 0 ? text.slice(0, sentenceEnd + 1) : text).trim();
  if (sentence.length <= limit) return sentence;
  const head = sentence.slice(0, limit);
  const clause = head.split(/[,;:]/)[0].trim();
  if (clause.length >= 40 && clause.length < head.length) return clause + ".";
  const lastSpace = head.lastIndexOf(" ");
  return (lastSpace > 40 ? head.slice(0, lastSpace) : head).trim() + "…";
}

// Quiet auto-refresh: count incoming rows whose ids are not already shown.
export function countNewStories(existingIds, incoming) {
  const seen = new Set((existingIds || []).map(String));
  let count = 0;
  for (const story of incoming || []) {
    if (story && story.id != null && !seen.has(String(story.id))) count += 1;
  }
  return count;
}

export const ROLE_OPTIONS = ["Investor", "Professional", "Student", "Curious reader"];

// Onboarding Q3 "What moves their world" → starter preference presets.
// Categories come from the locked 14-category taxonomy; topic is a typed
// topic that combines with categories in one `/stories` query.
export const WORLD_PRESETS = [
  { id: "policy", label: "Policy", topic: "policy", categories: ["politics-governance", "india-national"] },
  { id: "markets", label: "Markets", topic: "markets", categories: ["markets-finance", "business-economy"] },
  { id: "tech", label: "Tech", topic: "technology", categories: ["technology"] },
  { id: "supply-chain", label: "Supply Chain", topic: "supply chain", categories: ["business-economy", "world-international"] }
];
