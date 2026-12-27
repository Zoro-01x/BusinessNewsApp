/* Wordds Feed — front-end only, full feature parity with the legacy app.
   Design tokens: design-system/businessnews-feed/MASTER.md (+ pages/feed.md). */

import { fmtIST } from "./lib/date.mjs";

const API = localStorage.getItem("bn.api") ||
  ((location.protocol === "http:" || location.protocol === "https:") ? location.origin : "https://business-news-app.vercel.app");
const PAGE_SIZE = 50;

const state = {
  topic: null,
  industries: new Set(),
  sources: new Set(),
  query: "",
  dateRange: null,
  sort: "newest",
  unreadOnly: false,
  savedOnly: false,
  read: loadSet("bn.read"),
  saved: loadSet("bn.saved"),
  notes: loadNotes(),
  view: "feed",
  stories: [],
  offset: 0,
  snapshotMaxId: null,
  refreshNonce: Date.now(),
  done: false,
  loading: false,
  error: null,
  facetsLoaded: false,
  facetsError: false,
};

let searchTimer = null;
let fetchSeq = 0;
let previewId = null;
let pendingStoryId = null;
let detailId = null;
let facetsPromise = null;

const el = { main: document.getElementById("main") };
[
  "navToggle", "sidenav", "navBackdrop", "searchForm", "searchInput", "searchClear", "searchCancel", "feedFreshness", "topbar",
  "themeToggle", "topicList", "unreadToggle", "savedToggle", "notesToggle",
  "financialToggle", "opsToggle", "feedbackToggle", "feedHeading", "status", "filtersToggle",
  "feed", "storyDetailView", "feedEnd", "loadMore", "feedFoot", "feedTools", "toolbarControls", "filters", "filtersBody", "filtersClear", "filterClose", "filterCount",
  "industryList", "sourceList", "dateRangeList", "sortNewest", "sortOldest",
  "notesView", "notesHeading", "notesList",
  "previewDialog", "previewClose", "previewMeta", "previewTitle", "previewImage",
  "previewSummary", "previewWhy", "previewWhyText", "previewBody", "previewBodyText",
  "previewNotes", "previewNoteList", "previewFeedback", "noteForm", "noteInput",
  "previewOpen", "previewSave", "previewShare", "previewCopy",
  "financialDialog", "financialClose", "financialList",
  "opsDialog", "opsClose", "opsList",
  "feedbackDialog", "feedbackClose", "feedbackCancel", "feedbackCopy", "feedbackText",
].forEach((id) => { el[id] = document.getElementById(id); });
[
  "installBtn", "installDialog", "installClose", "installDismiss", "installIntro", "installSteps",
  "logoReset", "chipStrip",
  "toast", "toastMsg", "toastUndo", "offlineBanner", "offlineRetry", "bottomTabs", "railClose",
].forEach((id) => { el[id] = document.getElementById(id); });

/* ---------- storage ---------- */

function loadSet(key) {
  try { const r = JSON.parse(localStorage.getItem(key) || "[]"); return new Set(Array.isArray(r) ? r.map(String) : []); }
  catch { return new Set(); }
}
function saveSet(key, set) {
  try { localStorage.setItem(key, JSON.stringify([...set].slice(-2000))); } catch { /* ignore */ }
}
function loadNotes() {
  try { const r = JSON.parse(localStorage.getItem("bn.notes") || "[]"); return Array.isArray(r) ? r : []; }
  catch { return []; }
}
function saveNotes() {
  try { localStorage.setItem("bn.notes", JSON.stringify(state.notes.slice(-500))); } catch { /* ignore */ }
}

/* ---------- helpers ---------- */

function esc(v) {
  return String(v == null ? "" : v)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}
function plural(n, one, many) { return n === 1 ? one : many; }
function parseTimestamp(value) {
  if (value instanceof Date) return value;
  const s = String(value || "").trim();
  if (!s) return null;
  const d = new Date(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(s)
    ? s.replace(" ", "T") + "Z" : s);
  return Number.isNaN(d.getTime()) ? null : d;
}
function relativeTime(v) {
  const d = parseTimestamp(v);
  if (!d) return "";
  const mins = Math.round((Date.now() - d.getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return mins + " min ago";
  const h = Math.round(mins / 60);
  if (h < 24) return h + " " + plural(h, "hour", "hours") + " ago";
  const days = Math.round(h / 24);
  if (days < 7) return days + " " + plural(days, "day", "days") + " ago";
  return new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata", day: "numeric", month: "short", year: "numeric",
  }).format(d);
}
function debounce(fn, ms) { let t = null; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
/* IST calendar days (Asia/Kolkata), not UTC or visitor-local dates:
   the backend converts these IST boundaries to UTC for storage queries. */
function istDayKey(d) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(d);
}
function dateRangeParams(range) {
  const daysBack = range === "today" ? 0 : range === "7d" ? 7 : range === "30d" ? 30 : null;
  if (daysBack === null) return null;
  const now = new Date();
  return { from: istDayKey(new Date(now.getTime() - daysBack * 86400000)), to: istDayKey(now) };
}

async function api(path, timeoutMs = 12000, fetchOptions = {}) {
  const url = API + path;
  /* Per-request controller: a shared one would abort an in-flight feed
     request whenever loadFacets() fires its own requests. */
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(new DOMException("Request timed out. Please retry.", "TimeoutError")), timeoutMs);
  try {
    const r = await fetch(url, { ...fetchOptions, signal: ctrl.signal, headers: { Accept: "application/json" } });
    if (!r.ok) throw new Error("API " + r.status + " for " + path);
    const data = await r.json();
    if (path.startsWith("/stories?") && Array.isArray(data)) {
      const snapshot = r.headers.get("X-Feed-Snapshot-Max-Id");
      if (snapshot !== null) data._snapshotMaxId = Number(snapshot);
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

/* ---------- URL state ---------- */

function readUrl() {
  const p = new URLSearchParams(location.search);
  pendingStoryId = p.get("story");
  state.query = (p.get("q") || "").slice(0, 100);
  state.topic = p.get("topic") || null;
  state.industries = new Set((p.get("ind") || "").split(",").filter(Boolean));
  state.sources = new Set((p.get("src") || "").split(",").filter(Boolean));
  const range = p.get("range");
  state.dateRange = ["today", "7d", "30d"].includes(range) ? range : null;
  state.sort = p.get("sort") === "oldest" ? "oldest" : "newest";
  state.unreadOnly = p.get("unread") === "1";
  state.savedOnly = p.get("saved") === "1";
  if (state.savedOnly) { state.unreadOnly = false; state.topic = null; }
  else if (state.unreadOnly) state.topic = null;
  el.searchInput.value = state.query;
  el.searchClear.hidden = !state.query;
}
function writeUrl() {
  const p = new URLSearchParams();
  if (pendingStoryId) p.set("story", pendingStoryId);
  if (state.query) p.set("q", state.query.slice(0, 100));
  if (state.topic) p.set("topic", state.topic);
  if (state.industries.size) p.set("ind", [...state.industries].join(","));
  if (state.sources.size) p.set("src", [...state.sources].join(","));
  if (state.dateRange) p.set("range", state.dateRange);
  if (state.sort !== "newest") p.set("sort", state.sort);
  if (state.unreadOnly) p.set("unread", "1");
  if (state.savedOnly) p.set("saved", "1");
  const qs = p.toString();
  history.replaceState(null, "", qs ? "?" + qs : location.pathname);
}
function pushViewUrl() {
  const p = new URLSearchParams();
  if (pendingStoryId) p.set("story", pendingStoryId);
  if (state.query) p.set("q", state.query);
  if (state.topic) p.set("topic", state.topic);
  if (state.industries.size) p.set("ind", [...state.industries].join(","));
  if (state.sources.size) p.set("src", [...state.sources].join(","));
  if (state.dateRange) p.set("range", state.dateRange);
  if (state.sort !== "newest") p.set("sort", state.sort);
  if (state.unreadOnly) p.set("unread", "1");
  if (state.savedOnly) p.set("saved", "1");
  const qs = p.toString(), next = qs ? "?" + qs : location.pathname;
  if (location.search !== (qs ? "?" + qs : "")) history.pushState({ detail: Boolean(pendingStoryId) }, "", next);
}

/* ---------- facets ---------- */

async function loadFacets() {
  if (state.facetsLoaded) return;
  if (facetsPromise) return facetsPromise;
  facetsPromise = (async () => {
    el.topicList.innerHTML = '<li class="facet-loading">Loading topics…</li>';
    const cats = await api("/categories", 12000);
    const topics = [{ slug: null, name: "All topics" }, ...(cats || []).filter((t) =>
      t && t.slug !== "uncategorized" && String(t.name || "").toLowerCase() !== "uncategorized")];
    el.topicList.innerHTML = topics.map((t) => `<li><button class="topic-btn" type="button" data-topic="${esc(t.slug || "")}" aria-current="${state.topic === t.slug ? "true" : "false"}"><span>${esc(t.name)}</span></button></li>`).join("");
    const [inds, srcs] = await Promise.all([api("/industries"), api("/sources")]);
    const sorted = [...(inds || [])].sort((a, b) => (b.story_count || 0) - (a.story_count || 0));
    const top = sorted.slice(0, 8), rest = sorted.slice(8);
    el.industryList.innerHTML = top.map((i) => chipHTML("industry", i.slug, i.name, state.industries.has(i.slug))).join("") +
      (rest.length ? `<div class="chip-more"><button class="chip-more-toggle" type="button" aria-expanded="false" aria-controls="industryMoreChips">More (${rest.length})</button><div class="chip-row" id="industryMoreChips" hidden>${rest.map((i) => chipHTML("industry", i.slug, i.name, state.industries.has(i.slug))).join("")}</div></div>` : "");
    const sourceRows = srcs || [];
    const srcTop = sourceRows.slice(0, 8), srcRest = sourceRows.slice(8);
    el.sourceList.innerHTML = srcTop.map((s) => chipHTML("source", s.name, s.name, state.sources.has(s.name))).join("") +
      (srcRest.length ? `<div class="chip-more"><button class="chip-more-toggle" type="button" aria-expanded="false" aria-controls="sourceMoreChips">More (${srcRest.length})</button><div class="chip-row" id="sourceMoreChips" hidden>${srcRest.map((s) => chipHTML("source", s.name, s.name, state.sources.has(s.name))).join("")}</div></div>` : "");
    el.dateRangeList.querySelectorAll(".chip").forEach((c) => c.setAttribute("aria-pressed", String(c.dataset.range === state.dateRange)));
    state.facetsLoaded = true; updateFilterCount(); updateFeedHeading();
  })().catch((error) => {
    facetsPromise = null;
    state.facetsError = true;
    el.topicList.innerHTML = '<li class="facet-loading">Topics unavailable. <button type="button" class="facet-retry">Retry</button></li>';
    throw error;
  }).finally(() => { if (state.facetsLoaded) facetsPromise = null; });
  return facetsPromise;
}
function chipHTML(kind, value, label, pressed) {
  return `<button class="chip" type="button" data-kind="${kind}" data-value="${esc(value)}"
                  aria-pressed="${pressed ? "true" : "false"}">${esc(label)}</button>`;
}

/* ---------- data ---------- */

function storyQuery(limit = PAGE_SIZE) {
  const p = new URLSearchParams({ limit: String(limit), offset: String(limit === PAGE_SIZE ? state.offset : 0) });
  if (state.snapshotMaxId !== null) p.set("snapshot_max_id", String(state.snapshotMaxId));
  /* Cache keys stay stable; manual refresh opts out of the browser cache. */
  p.set("sort", state.sort);
  if (state.savedOnly) p.set("ids", [...state.saved].slice(-500).join(","));
  if (state.unreadOnly) p.set("exclude_ids", [...state.read].slice(-500).join(","));
  if (state.topic) p.set("categories", state.topic);
  if (state.industries.size) p.set("industries", [...state.industries].join(","));
  if (state.sources.size) [...state.sources].forEach((name) => p.append("source_names", name));
  if (state.query) p.set("q", state.query.slice(0, 100));
  const dr = dateRangeParams(state.dateRange);
  if (dr) { p.set("date_from", dr.from); p.set("date_to", dr.to); }
  return "/stories?" + p.toString();
}

function sortStories(list) {
  const key = (s) => new Date(String(s.published_at || s.created_at || "").replace(" ", "T") + "Z").getTime() || 0;
  return [...list].sort((a, b) => state.sort === "oldest" ? key(a) - key(b) : key(b) - key(a));
}

function showShortQueryPrompt() {
  ++fetchSeq;
  state.loading = false;
  state.stories = []; state.offset = 0; state.done = true;
  el.feed.innerHTML = '<div class="state"><h3>Keep typing</h3><p>Enter at least 2 characters to search.</p></div>';
  el.feedEnd.hidden = true; el.loadMore.hidden = true;
  setStatus("Enter at least 2 characters to search");
}

async function fetchStories(reset, forceFresh = false) {
  if (reset && state.query.trim().length === 1) { showShortQueryPrompt(); writeUrl(); return; }
  if (state.loading && !reset) return;
  const mySeq = ++fetchSeq;
  state.loading = true; state.error = null;
  if (reset) { state.offset = 0; state.stories = []; state.done = false; renderSkeleton(); }
  setStatus(reset ? "Loading stories…" : "Loading more…");
  try {
    const list = await api(storyQuery(), 25000, forceFresh ? { cache: "no-cache" } : {});
    if (mySeq !== fetchSeq) return;
    if (Array.isArray(list) && list._snapshotMaxId != null && state.snapshotMaxId === null) {
      state.snapshotMaxId = list._snapshotMaxId;
    }
    const rows = Array.isArray(list) ? list : (list.stories || []);
    state.stories = reset ? rows : state.stories.concat(rows);
    state.offset += rows.length;
    state.done = rows.length < PAGE_SIZE;
    state._retried = false;
    lastFeedUpdate = Date.now(); updateFeedFreshness();
    render(); writeUrl();
  } catch (e) {
    if (mySeq !== fetchSeq) return;
    if (e.name === "AbortError" || e.name === "TimeoutError") {
      if (!state._retried) {
        state._retried = true;
        setTimeout(() => fetchStories(reset, forceFresh), 1200);
        return;
      }
      state.error = "The news request took too long. Check your connection and try again.";
      render(); return;
    }
    if (reset && !state._retried) {
      state._retried = true;
      setTimeout(() => fetchStories(true), 1200);
      return;
    }
    state.error = e.message || "Could not reach the API"; render();
  } finally { if (mySeq === fetchSeq) state.loading = false; }
}

function visibleStories() {
  let rows = state.stories.filter((s) => {
    if (state.unreadOnly && state.read.has(String(s.id))) return false;
    if (state.savedOnly && !state.saved.has(String(s.id))) return false;
    return true;
  });
  // The API enforces AND semantics across all search terms.
  return sortStories(rows);
}

/* ---------- render ---------- */

function setStatus(t) { el.status.textContent = t; }
let lastFeedUpdate = null;
function updateFeedFreshness() {
  if (!lastFeedUpdate) { el.feedFreshness.textContent = "Checking for new stories automatically"; return; }
  const age = Math.max(0, Math.floor((Date.now() - lastFeedUpdate) / 1000));
  const label = age < 5 ? "just now" : age < 60 ? age + " sec ago" : Math.floor(age / 60) + " min ago";
  el.feedFreshness.textContent = "Live · checked " + label;
}
function enterFeedView(scrollTop = false) {
  state.view = "feed";
  detailId = null;
  pendingStoryId = null;
  el.storyDetailView.hidden = true;
  el.notesToggle.setAttribute("aria-pressed", "false");
  el.notesView.hidden = true;
  el.feed.hidden = false;
  el.feedTools.hidden = false;
  el.feedFoot.hidden = false;
  el.toolbarControls.hidden = false;
  el.chipStrip.hidden = !el.chipStrip._chips?.length;
  syncBottomTabs();
  if (scrollTop) {
    window.scrollTo({ top: 0, behavior: "instant" });
    el.main?.scrollTo?.({ top: 0, behavior: "instant" });
  }
}
function updateFeedHeading() {
  if (state.savedOnly) el.feedHeading.textContent = "Saved stories";
  else if (state.unreadOnly) el.feedHeading.textContent = "Unread stories";
  else if (state.topic) {
    const topic = el.topicList.querySelector('[data-topic="' + CSS.escape(state.topic) + '"] span');
    el.feedHeading.textContent = topic?.textContent || state.topic;
  } else el.feedHeading.textContent = "Latest stories";
}
function renderSkeleton() {
  el.feed.innerHTML = Array.from({ length: 4 }, () => '<div class="skeleton-card"></div>').join("");
  el.feedEnd.hidden = true; el.loadMore.hidden = true;
}
function activeFilterLabel() {
  const parts = [];
  if (state.topic) parts.push(state.topic);
  if (state.industries.size) parts.push(state.industries.size + " " + plural(state.industries.size, "industry", "industries"));
  if (state.sources.size) parts.push(state.sources.size + " " + plural(state.sources.size, "source", "sources"));
  if (state.dateRange) parts.push(state.dateRange);
  if (state.query) parts.push('"' + state.query + '"');
  return parts.length ? parts.join(" · ") : "all topics";
}

function render() {
  try { renderInner(); }
  catch (err) {
    const msg = err && err.message ? err.message : String(err);
    el.status.textContent = "Render error: " + msg;
    el.feed.innerHTML = '<div class="state"><h3>Render error</h3><p>' + esc(msg) + "</p></div>";
  }
}
function renderInner() {
  if (!state.facetsLoaded && !state.facetsError) loadFacets().catch(() => {});
  if (detailId != null) {
    el.storyDetailView.hidden = false;
    const feedToolbar = el.feedHeading.closest(".toolbar"); if (feedToolbar) feedToolbar.hidden = true;
    el.feed.hidden = true; el.notesView.hidden = true;
    el.feedTools.hidden = true; el.toolbarControls.hidden = true;
    el.chipStrip.hidden = true; el.feedEnd.hidden = true; el.loadMore.hidden = true; el.feedFoot.hidden = true;
    return;
  }
  el.storyDetailView.hidden = true;
  const feedToolbar = el.feedHeading.closest(".toolbar"); if (feedToolbar) feedToolbar.hidden = false;
  el.notesView.hidden = state.view !== "notes";
  if (state.view === "notes") {
    el.feedHeading.textContent = "My notes";
    el.feed.hidden = true;
    el.chipStrip.hidden = true;
    el.feedTools.hidden = true;
    el.toolbarControls.hidden = true;
    el.feedEnd.hidden = true;
    el.loadMore.hidden = true;
    el.feedFoot.hidden = true;
    renderNotes();
    return;
  }
  updateFeedHeading();
  el.feedTools.hidden = false;
  el.toolbarControls.hidden = false;
  el.feed.hidden = false;

  const rows = visibleStories();
  if (state.error) {
    if (rows.length) {
      el.feed.innerHTML = renderGrouped(rows) + `<div class="state"><p>${esc(state.error)}</p>
        <button class="btn btn-primary" type="button" data-action="retry-more">Retry loading more</button></div>`;
      renderChips();
      setStatus(rows.length + " stories loaded · more stories failed to load");
      el.loadMore.hidden = false; el.feedEnd.hidden = true; return;
    }
    el.feed.innerHTML = `<div class="state"><h3>Couldn't load stories</h3><p>${esc(state.error)}</p>
      <button class="btn btn-primary" type="button" data-action="retry">Try again</button></div>`;
    renderChips();
    setStatus("Failed to load stories"); el.loadMore.hidden = true; el.feedEnd.hidden = true; return;
  }
  if (!rows.length) {
    el.feed.innerHTML = `<div class="state"><h3>No stories</h3>
      <p>Nothing matches the current filters${state.query ? " and search" : ""}.</p>
      <button class="btn btn-ghost" type="button" data-action="clear">Clear filters</button></div>`;
    renderChips();
    setStatus("No stories match your filters"); el.loadMore.hidden = true; el.feedEnd.hidden = true; return;
  }
  el.feed.innerHTML = renderGrouped(rows);
  renderChips();
  /* Count is announced for screen readers but not painted — cleaner view. */
  setStatus(rows.length + " " + plural(rows.length, "story", "stories") + " loaded" + (activeFilterLabel() === "all topics" ? "" : " · " + activeFilterLabel()));
  el.loadMore.hidden = state.done;
  el.feedEnd.hidden = !state.done;
  if (state.done) el.feedEnd.textContent = "You're up to date.";
}

function summaryUnderLimit(value, maxWords = 59) {
  const words = String(value || "").trim().split(/\s+/).filter(Boolean);
  if (words.length <= maxWords) return words.join(" ");
  const limited = words.slice(0, maxWords);
  let sentenceEnd = -1;
  limited.forEach((word, index) => { if (/[.!?][”"')\]]?$/.test(word)) sentenceEnd = index; });
  return (sentenceEnd >= 0 ? limited.slice(0, sentenceEnd + 1) : limited).join(" ").replace(/[,;\s]+$/, "") + "…";
}
function storyPermalink(story) {
  const url = new URL(location.pathname, location.origin);
  url.searchParams.set("story", String(story.id));
  return url.toString();
}
function cardHTML(s) {
  const isRead = state.read.has(String(s.id));
  const isSaved = state.saved.has(String(s.id));
  const title = esc(s.hook_headline || s.headline || "Untitled");
  const meta = [
    `<span class="card-source">${esc(s.source_name || "Unknown source")}</span>`,
    `<span>${esc(relativeTime(s.published_at || s.created_at))}</span>`,
    s.category_name ? `<span class="badge badge-topic">${esc(s.category_name)}</span>` : "",
    s.is_breaking ? '<span class="badge">Breaking</span>' : "",
    notesFor(s.id).length ? '<span class="note-dot" title="Has notes">●</span>' : "",
  ].join("");
  const image = s.image_url
    ? `<img class="card-thumb" src="${esc(s.image_url)}" alt="" width="320" height="180" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.dataset.broken='true'">`
    : "";
  const actions = `
        <div class="card-actions">
          <button class="card-action save-action ${isSaved ? "is-saved" : ""}" type="button" data-action="save" aria-pressed="${isSaved ? "true" : "false"}" aria-label="${isSaved ? "Remove saved story" : "Save story"}">${isSaved ? '<span aria-hidden="true">✓</span> Saved' : '<span aria-hidden="true">＋</span> Save'}</button>
        </div>`;
  return `
    <article class="card" data-id="${esc(s.id)}" data-read="${isRead ? "true" : "false"}" tabindex="0" aria-label="Open story: ${title}">
      <div class="card-body">
        <div class="card-meta">${meta}</div>
        <h3 class="card-headline"><a href="#story-${esc(s.id)}" data-action="detail">${title}</a></h3>
        <p class="card-excerpt">${esc(summaryUnderLimit(s.summary_60 || "The source feed did not include enough text for a reliable summary yet."))}</p>
        ${actions}
      </div>
      ${image}
    </article>`;
}

function updateFilterCount() {
  const n = (state.topic ? 1 : 0) + state.industries.size + state.sources.size + (state.dateRange ? 1 : 0) + (state.query ? 1 : 0);
  el.filterCount.hidden = n === 0;
  el.filterCount.textContent = String(n);
  el.filtersClear.disabled = n === 0 && !state.savedOnly && !state.unreadOnly;
}

/* ---------- notes ---------- */

function notesFor(id) { return state.notes.filter((n) => String(n.storyId) === String(id)); }
function addNote(id, text) {
  if (!text) return;
  state.notes.push({ id: Date.now() + "-" + Math.random().toString(36).slice(2, 7), storyId: id, text, createdAt: new Date().toISOString() });
  saveNotes(); renderPreviewNotes(id); if (state.view === "notes") renderNotes();
}
function renderPreviewNotes(id) {
  const list = notesFor(id);
  el.previewNotes.hidden = false;
  el.previewNoteList.innerHTML = list.length
    ? list.map((n) => `<li>${esc(n.text)}</li>`).join("")
    : '<li>No notes yet.</li>';
}
function renderNotes() {
  el.feed.hidden = true;
  el.notesView.hidden = false;
  const rows = [...state.notes].sort((a, b) => (b.createdAt || "").localeCompare(a.createdAt || ""));
  el.notesList.innerHTML = rows.length ? rows.map((n) => {
    const s = state.stories.find((x) => String(x.id) === String(n.storyId));
    return `<div class="note-row" data-note-id="${esc(n.id)}">
      <a href="#story-${esc(n.storyId)}" data-action="open-note" data-id="${esc(n.storyId)}">${esc(s ? s.headline : "Story " + n.storyId)}</a>
      <span>${esc(n.text)}</span>
      <time>${esc(relativeTime(n.createdAt))}</time>
      <div class="note-actions">
        <button class="card-action" type="button" data-action="edit-note" data-note-id="${esc(n.id)}">Edit</button>
        <button class="card-action" type="button" data-action="delete-note" data-note-id="${esc(n.id)}">Delete</button>
      </div>
    </div>`;
  }).join("") : `
    <div class="notes-empty">
      <div class="notes-empty-icon" aria-hidden="true">✎</div>
      <h3>No notes yet</h3>
      <p>When a story gives you an idea, add a note to your reading view. Your notes will collect here.</p>
      <button class="btn btn-primary" type="button" data-action="browse-feed">Browse stories</button>
    </div>`;
}

/* ---------- share / copy ---------- */

async function shareStories(list, inPreview = false) {
  if (!list.length) return;
  trackEvent("share_click", { story_id: list[0].id });
  const text = "Wordds — " + list.map((s) => s.headline).join("\n");
  const url = storyPermalink(list[0]);
  if (navigator.share) {
    try {
      await navigator.share({ title: "Wordds — " + list[0].headline, text, url });
      if (inPreview) showPreviewFeedback("Shared successfully.");
      return;
    } catch (error) { if (error && error.name === "AbortError") return; }
  }
  const copied = await copyText(list.map((s) => storyPermalink(s)).join("\n"));
  const message = copied ? "Link copied to clipboard." : "Could not copy link. Check clipboard permissions.";
  if (inPreview) showPreviewFeedback(message); else toast(message);
}
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); return true; }
  catch { return false; }
}
let toastTimer = null;
let toastUndoFn = null;
function toast(msg, undoFn) {
  el.toastMsg.textContent = msg;
  toastUndoFn = undoFn || null;
  el.toastUndo.hidden = !undoFn;
  el.toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(hideToast, 4000);
}
function hideToast() { el.toast.hidden = true; toastUndoFn = null; }
function showPreviewFeedback(message) {
  el.previewFeedback.textContent = message;
  el.previewFeedback.hidden = false;
}

/* ---------- preview ---------- */

function findStory(id) { return state.stories.find((s) => String(s.id) === String(id)); }

function trackEvent(eventName, details = {}) {
  try {
    console.info("[wordds.event]", JSON.stringify({ event: eventName, ...details, at: new Date().toISOString() }));
  } catch { /* Local console telemetry must never affect reading. */ }
}

function detailField(label, value) {
  return `<section class="story-detail-section"><h3>${esc(label)}</h3><p>${esc(value)}</p></section>`;
}

function renderStoryDetail(story, restoreScroll = null) {
  const hook = story.hook_headline || story.headline || "Untitled";
  const categorySlug = story.category_slug || story.rss_category_slug || "";
  const category = story.category_name || ({ "business-economy": "Business & Economy", "markets-finance": "Markets", "technology-startups": "Technology & Startups", "india-national": "India", "world-international": "World" }[categorySlug] || categorySlug.replace(/-/g, " "));
  const meta = [category, relativeTime(story.published_at || story.created_at), story.source_name].filter(Boolean).map(esc).join("<span>·</span>");
  const image = story.image_url
    ? `<img class="story-detail-image" src="${esc(story.image_url)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">`
    : "";
  const related = story.relevant_news || {};
  const relatedItem = (item, group, index) => {
    const category = item.category_name || ({ "business-economy": "Business & Economy", "markets-finance": "Markets", "technology-startups": "Technology & Startups", "india-national": "India", "world-international": "World" }[item.category_slug] || (item.category_slug || "").replace(/-/g, " "));
    return `
    <a class="relevant-item" href="?story=${encodeURIComponent(item.id)}" data-detail-story-id="${esc(item.id)}" data-group="${group}" data-position="${index + 1}">
      <span class="relevant-item-title">${esc(item.hook_headline || item.headline)}</span>
      <span class="relevant-item-type">${item.link_type === "causal" ? "Causal link" : "Topic link"}</span><span class="relevant-item-reason">${esc(item.curiosity_reason || "")}</span>
      <span class="relevant-item-meta">${esc(relativeTime(item.published_at))}${category ? `<span>${esc(category)}</span>` : ""}</span>
    </a>`;
  };
  const upstream = (related.upstream || []).slice(0, 3).map((item, i) => relatedItem(item, "A", i)).join("");
  const downstream = (related.downstream || []).slice(0, 3).map((item, i) => relatedItem(item, "B", i)).join("");
  const saved = state.saved.has(String(story.id));
  el.storyDetailView.innerHTML = `
    <button class="story-detail-back" type="button" data-detail-back>← Back to feed</button>
    <p class="story-detail-meta">${meta}</p>
    <h1 class="story-detail-title" id="storyDetailTitle">${esc(hook)}</h1>
    <p class="story-detail-original">${esc(story.headline || "")}</p>
    ${image}
    <p class="story-detail-summary">${esc(summaryUnderLimit(story.summary_60 || "The source feed did not include enough text for a reliable summary yet.", 65))}</p>
    ${story.what ? detailField("What", story.what) : ""}
    ${(story.why || story.why_it_matters) ? detailField("Why", story.why || story.why_it_matters) : ""}
    ${story.gains ? detailField("Who gains", story.gains) : ""}
    ${story.loses ? detailField("Who loses", story.loses) : ""}
    ${story.what_next ? detailField("What happens next", story.what_next) : ""}
    <a class="story-detail-source" href="${esc(story.source_url || "#")}" target="_blank" rel="noopener noreferrer">Original source · ${esc(story.source_name || "Publisher")} ↗</a>
    <div class="story-detail-actions">
      <button type="button" data-detail-save aria-pressed="${saved ? "true" : "false"}" class="${saved ? "is-saved" : ""}">${saved ? "✓ Saved" : "＋ Save"}</button>
      <button type="button" data-detail-share>Share</button>
    </div>
    <section class="relevant-news" id="relevantNews"><h2>Relevant News</h2><div class="relevant-group">${upstream}</div><div class="relevant-group">${downstream}</div></section>`;
  el.storyDetailView.hidden = false;
  if (restoreScroll != null) requestAnimationFrame(() => window.scrollTo(0, Math.max(0, Number(restoreScroll) || 0)));
  const relevantNode = el.storyDetailView.querySelector("#relevantNews");
  if (relevantNode) {
    let completed = false;
    const checkReadComplete = () => {
      if (!completed && relevantNode.getBoundingClientRect().top < window.innerHeight) {
        completed = true;
        trackEvent("read_complete", { story_id: story.id, proxy: "relevant_section_visible" });
        window.removeEventListener("scroll", checkReadComplete);
      }
    };
    window.addEventListener("scroll", checkReadComplete, { passive: true });
    checkReadComplete();
  }
}

async function openStoryDetail(id, { push = true, restoreScroll = null } = {}) {
  const existing = findStory(id);
  let story = existing;
  try {
    story = await api("/stories/" + encodeURIComponent(id), 25000);
    if (!story || String(story.id) !== String(id)) throw new Error("Story not found");
    const index = state.stories.findIndex((item) => String(item.id) === String(story.id));
    if (index >= 0) state.stories[index] = story; else state.stories.push(story);
  } catch {
    if (!existing) {
      toast("Could not load this story. It may have been removed or is no longer available.");
      return;
    }
  }
  if (push) {
    const savedPosition = detailId != null ? { detailScrollY: window.scrollY } : { feedScrollY: window.scrollY };
    history.replaceState({ ...(history.state || {}), ...savedPosition }, "", location.href);
    pendingStoryId = String(story.id);
    pushViewUrl();
  } else {
    pendingStoryId = String(story.id);
  }
  detailId = story.id;
  state.view = "feed";
  state.read.add(String(story.id));
  saveSet("bn.read", state.read);
  trackEvent("detail_open", { story_id: story.id });
  renderStoryDetail(story, restoreScroll);
  render();
  markRead(story.id);
}

async function openPreview(id) {
  let s = findStory(id);
  if (!s) {
    try {
      s = await api("/stories/" + encodeURIComponent(id), 25000);
      if (!s || String(s.id) !== String(id)) throw new Error("Story not found");
      state.stories.push(s);
    } catch {
      toast("Could not load this story. It may have been removed or is no longer available.");
      return;
    }
  }
  previewId = s.id;
  state.read.add(String(s.id)); saveSet("bn.read", state.read);
  el.previewMeta.textContent = [s.source_name, relativeTime(s.published_at || s.created_at)].filter(Boolean).join(" · ");
  el.previewTitle.textContent = s.headline || "Untitled";
  el.previewSummary.textContent = summaryUnderLimit(s.summary_60 || "Summary unavailable.", 59);
  el.previewOpen.href = s.source_url || "#";
  el.previewOpen.textContent = "Read the full article on " + (s.source_name || "the publisher") + " ↗";
  el.previewSave.setAttribute("aria-pressed", state.saved.has(String(s.id)) ? "true" : "false");
  el.previewSave.classList.toggle("is-saved", state.saved.has(String(s.id)));
  el.previewSave.textContent = state.saved.has(String(s.id)) ? "✓ Saved to reading list" : "＋ Save to reading list";
  el.previewWhy.hidden = true; el.previewBody.hidden = true; el.previewImage.hidden = true;
  el.previewFeedback.hidden = true; el.previewFeedback.textContent = "";
  renderPreviewNotes(s.id);
  if (s.image_url) {
    el.previewImage.src = s.image_url; el.previewImage.hidden = false;
    el.previewImage.onerror = () => { el.previewImage.hidden = true; };
  }
  el.previewDialog.showModal();
  markRead(id);
  /* Keep the in-app reader focused: the brief and publisher link are the reading experience.
     Full scraped article text is deliberately not inserted into the modal. */
}
function markRead(id) {
  const card = el.feed.querySelector('.card[data-id="' + CSS.escape(String(id)) + '"]');
  if (card) card.dataset.read = "true";
}
function toggleSave(id) {
  id = String(id);
  const wasSaved = state.saved.has(id);
  if (wasSaved) state.saved.delete(id); else state.saved.add(id);
  saveSet("bn.saved", state.saved);
  render();
  const saved = state.saved.has(id);
  el.previewSave.setAttribute("aria-pressed", saved ? "true" : "false");
  el.previewSave.classList.toggle("is-saved", saved);
  el.previewSave.textContent = saved ? "✓ Saved to reading list" : "＋ Save to reading list";
  const detailSave = el.storyDetailView.querySelector("[data-detail-save]");
  if (detailSave) { detailSave.setAttribute("aria-pressed", String(saved)); detailSave.classList.toggle("is-saved", saved); detailSave.textContent = saved ? "✓ Saved" : "＋ Save"; }
  toast(saved ? "Added to your reading list." : "Removed from your reading list.");
}

/* ---------- panels: financial / ops / feedback ---------- */

async function openFinancial() {
  el.financialDialog.showModal();
  el.financialList.innerHTML = '<p>Loading…</p>';
  try {
    const d = await api("/financial-events?limit=20", 25000);
    const rows = Array.isArray(d) ? d : (d.events || d.items || []);
    el.financialList.innerHTML = rows.length ? rows.map((e) => `
      <div class="event-row">
        <span>${esc(e.headline || e.title || e.name || "Event")}
          ${e.urgency ? `<span class="urgency-${esc(e.urgency)}"> · ${esc(e.urgency)}</span>` : ""}</span>
        <span>${esc(relativeTime(e.detected_at || e.created_at))}</span>
      </div>`).join("") : "<p>No financial events.</p>";
  } catch (e) {
    const message = e.name === "TimeoutError" ? "Financial events are taking longer than expected. Your news feed is unaffected." : (e.message || "Could not load financial events.");
    el.financialList.innerHTML = `<div class="state"><p>${esc(message)}</p><button class="btn btn-primary" type="button" data-financial-retry>Try again</button></div>`;
  }
}
el.financialList.addEventListener("click", (event) => { if (event.target.closest("[data-financial-retry]")) openFinancial(); });
async function openOps() {
  el.opsDialog.showModal();
  el.opsList.innerHTML = '<p>Loading…</p>';
  try {
    const s = await api("/ops/status");
    const g = s.general || {};
    const fmtRun = (r) => !r ? "—" : fmtIST(r.completed_at || r.started_at || "—") + " (" + (r.status || "—") + ")";
    const rows = [
      ["Database", s.database && s.database.ok ? "OK · " + s.database.stories_total + " stories" : "Unavailable"],
      ["Schedule", g.schedule],
      ["Timezone", g.timezone_display],
      ["Latest attempted", fmtRun(g.latest_attempted_run || g.last_run)],
      ["Latest completed", fmtRun(g.latest_completed_run || g.last_successful_run)],
      ["Latest partial", (g.latest_partial_run ? fmtRun(g.latest_partial_run) : "none")],
      ["Overdue", g.overdue ? "YES — no completed run in 30+ min" : "No"],
      ["Runs today (IST)", g.runs_today_ist ?? g.runs_today_utc],
      ["Next run (IST)", fmtIST(g.next_expected_ist || g.next_expected_utc)],
      ["Financial events", s.financial ? s.financial.total_events : "—"],
    ];
    el.opsList.innerHTML = rows.filter((r) => r[1] != null).map((r) =>
      `<div class="ops-row"><dt>${esc(r[0])}</dt><dd>${esc(r[1])}</dd></div>`).join("");
  } catch (e) { el.opsList.innerHTML = "<p>" + esc(e.message) + "</p>"; }
}
function openFeedback() { el.feedbackDialog.showModal(); el.feedbackText.focus(); }
async function copyFeedback() {
  const report = [
    "Bug report - Wordds",
    "Time: " + fmtIST(new Date().toISOString()),
    "Page: " + location.href,
    "Theme: " + document.documentElement.getAttribute("data-theme"),
    "",
    el.feedbackText.value.trim() || "(no description)",
  ].join("\n");
  await copyText(report);
  el.feedbackDialog.close();
  toast("Report copied to clipboard");
}

/* ---------- theme / nav ---------- */

function applyTheme(t) {
  document.documentElement.setAttribute("data-theme", t);
  const dark = t === "dark";
  el.themeToggle.setAttribute("aria-pressed", String(dark));
  el.themeToggle.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
  try { localStorage.setItem("bn.theme", t); } catch { /* ignore */ }
}
let activeSurface = null;
let filtersBodyPlaceholder = null;
let lockedScrollX = 0;
let lockedScrollY = 0;
let savedBodyStyle = null;
let pageScrollLocked = false;

function sheetIsModal() { return window.innerWidth < 768; }

function lockPageScroll() {
  if (pageScrollLocked) return;
  lockedScrollX = window.scrollX;
  lockedScrollY = window.scrollY;
  savedBodyStyle = document.body.getAttribute("style");
  pageScrollLocked = true;
  document.body.style.position = "fixed";
  document.body.style.top = (-lockedScrollY) + "px";
  document.body.style.left = "0";
  document.body.style.right = "0";
  document.body.style.width = "100%";
  document.body.style.overflow = "hidden";
}

function unlockPageScroll() {
  if (!pageScrollLocked) return;
  const restoreStyle = savedBodyStyle;
  savedBodyStyle = null;
  pageScrollLocked = false;
  if (restoreStyle === null) document.body.removeAttribute("style");
  else document.body.setAttribute("style", restoreStyle);
  window.scrollTo(lockedScrollX, lockedScrollY);
}

function syncSurfaceState() {
  const mobile = sheetIsModal();
  const menuOpen = activeSurface === "menu";
  const filtersOpen = activeSurface === "filters";
  const shouldPortalSheet = filtersOpen && mobile;
  if (shouldPortalSheet && el.filtersBody.parentElement !== document.body) {
    filtersBodyPlaceholder = document.createComment("filtersBody home");
    el.filtersBody.parentNode.insertBefore(filtersBodyPlaceholder, el.filtersBody);
    document.body.appendChild(el.filtersBody);
  } else if (!shouldPortalSheet && filtersBodyPlaceholder) {
    filtersBodyPlaceholder.parentNode.insertBefore(el.filtersBody, filtersBodyPlaceholder);
    filtersBodyPlaceholder.remove();
    filtersBodyPlaceholder = null;
  }
  el.sidenav.dataset.open = String(menuOpen);
  el.navToggle.setAttribute("aria-expanded", String(menuOpen));
  el.navToggle.setAttribute("aria-label", menuOpen ? "Close topics menu" : "Open topics menu");
  el.filters.classList.toggle("is-open", filtersOpen);
  el.filtersBody.classList.toggle("is-open", filtersOpen && mobile);
  el.filtersToggle.setAttribute("aria-expanded", String(filtersOpen));
  el.navBackdrop.hidden = !(menuOpen || (filtersOpen && mobile));
  if (activeSurface && mobile) lockPageScroll();
  else unlockPageScroll();
  if (filtersOpen && mobile) {
    el.filtersBody.setAttribute("role", "dialog");
    el.filtersBody.setAttribute("aria-modal", "true");
  } else {
    el.filtersBody.removeAttribute("role");
    el.filtersBody.removeAttribute("aria-modal");
  }
}

function setActiveSurface(surface, { restoreFocus = false } = {}) {
  const previous = activeSurface;
  activeSurface = surface;
  syncSurfaceState();
  syncBottomTabs();
  if (surface === "filters" && sheetIsModal()) el.filterClose.focus();
  else if (surface === null && restoreFocus) {
    (previous === "filters" ? el.filtersToggle : el.navToggle).focus();
  }
}

function syncBottomTabs() {
  if (!el.bottomTabs) return;
  const activeTab = state.view === "notes" ? null : state.savedOnly ? "saved" : "feed";
  el.bottomTabs.querySelectorAll(".tab-btn").forEach((tab) => {
    const active = tab.dataset.tab === activeTab ||
      (tab.dataset.tab === "menu" && activeSurface === "menu") ||
      (tab.dataset.tab === "search" && document.activeElement === el.searchInput);
    tab.setAttribute("aria-pressed", String(active));
  });
}

/* ---------- events ---------- */

el.navToggle.addEventListener("click", () => setActiveSurface(activeSurface === "menu" ? null : "menu"));
el.navBackdrop.addEventListener("click", () => setActiveSurface(null, { restoreFocus: true }));
if (el.railClose) el.railClose.addEventListener("click", () => setActiveSurface(null, { restoreFocus: true }));
el.filtersToggle.addEventListener("click", () => setActiveSurface(activeSurface === "filters" ? null : "filters"));
el.filterClose.addEventListener("click", () => setActiveSurface(null, { restoreFocus: true }));
el.themeToggle.addEventListener("click", () =>
  applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark"));

document.addEventListener("pointerdown", (event) => {
  if (activeSurface === "filters" && window.innerWidth >= 768 && !el.filters.contains(event.target)) {
    setActiveSurface(null);
  }
});
window.addEventListener("resize", () => {
  syncSurfaceState();
  syncBottomTabs();
  if (el.topbar.classList.contains("search-open")) setSearchOpen(true);
});

/* Modal sheet on phones: Tab cycles inside the sheet, nowhere else. */
document.addEventListener("keydown", (event) => {
  if (event.key !== "Tab" || activeSurface !== "filters" || !sheetIsModal()) return;
  const sheet = el.filtersBody;
  const nodes = [...sheet.querySelectorAll("summary, button, [href], input, [tabindex]:not([tabindex='-1'])")]
    .filter((n) => !n.disabled && n.getClientRects().length);
  if (!nodes.length) return;
  const first = nodes[0], last = nodes[nodes.length - 1];
  const active = document.activeElement;
  if (!sheet.contains(active)) { event.preventDefault(); first.focus(); return; }
  if (event.shiftKey && active === first) { event.preventDefault(); last.focus(); }
  else if (!event.shiftKey && active === last) { event.preventDefault(); first.focus(); }
});

/* Native scrolling; dismiss with Close, Escape or the shared backdrop. */
el.topicList.addEventListener("click", (e) => {
  const btn = e.target.closest(".topic-btn");
  if (!btn) return;
  const slug = btn.dataset.topic || null;
  enterFeedView(true);
  state.topic = slug === "" ? null : slug;
  state.unreadOnly = false; state.savedOnly = false;
  el.unreadToggle.setAttribute("aria-pressed", "false");
  el.savedToggle.setAttribute("aria-pressed", "false");
  el.topicList.querySelectorAll(".topic-btn").forEach((b) =>
    b.setAttribute("aria-current", String((b.dataset.topic || null) === state.topic)));
  updateFeedHeading();
  pushViewUrl();
  setActiveSurface(null);
  fetchStories(true);
});

el.filtersBody.addEventListener("click", (e) => {
  const toggle = e.target.closest(".chip-more-toggle");
  if (!toggle) return;
  const expanded = toggle.getAttribute("aria-expanded") === "true";
  const panel = document.getElementById(toggle.getAttribute("aria-controls"));
  if (!panel) return;
  toggle.setAttribute("aria-expanded", String(!expanded));
  panel.hidden = expanded;
});

el.industryList.addEventListener("click", (e) => toggleChip(e, state.industries));
el.sourceList.addEventListener("click", (e) => toggleChip(e, state.sources));
function toggleChip(e, set) {
  const chip = e.target.closest(".chip");
  if (!chip) return;
  enterFeedView();
  const v = chip.dataset.value;
  if (set.has(v)) set.delete(v); else set.add(v);
  chip.setAttribute("aria-pressed", set.has(v) ? "true" : "false");
  updateFilterCount(); pushViewUrl(); fetchStories(true);
}

el.dateRangeList.addEventListener("click", (e) => {
  const chip = e.target.closest(".chip");
  if (!chip) return;
  enterFeedView();
  const v = chip.dataset.range;
  state.dateRange = state.dateRange === v ? null : v;
  el.dateRangeList.querySelectorAll(".chip").forEach((c) =>
    c.setAttribute("aria-pressed", String(c.dataset.range === state.dateRange)));
  updateFilterCount(); pushViewUrl(); fetchStories(true);
});

el.filtersClear.addEventListener("click", () => {
  enterFeedView();
  state.industries.clear(); state.sources.clear(); state.dateRange = null;
  /* Clear means EVERYTHING: also leave unread/saved-only views, otherwise
     "Clear filters" on an empty saved view does nothing visible. */
  state.unreadOnly = false; state.savedOnly = false; state.topic = null; state.query = "";
  el.searchInput.value = ""; el.searchClear.hidden = true;
  el.unreadToggle.setAttribute("aria-pressed", "false");
  el.savedToggle.setAttribute("aria-pressed", "false");
  el.feedHeading.textContent = "Latest stories";
  el.topicList.querySelectorAll(".topic-btn").forEach((b) =>
    b.setAttribute("aria-current", String(!b.dataset.topic)));
  el.industryList.querySelectorAll(".chip").forEach((c) => c.setAttribute("aria-pressed", "false"));
  el.sourceList.querySelectorAll(".chip").forEach((c) => c.setAttribute("aria-pressed", "false"));
  el.dateRangeList.querySelectorAll(".chip").forEach((c) => c.setAttribute("aria-pressed", "false"));
  state.view = "feed";
  el.notesToggle.setAttribute("aria-pressed", "false");
  updateFilterCount(); pushViewUrl(); fetchStories(true);
});

el.searchInput.addEventListener("input", () => {
  enterFeedView();
  el.searchClear.hidden = !el.searchInput.value;
  clearTimeout(searchTimer);
  state.query = el.searchInput.value.trim();
  if (state.query.length === 1) { showShortQueryPrompt(); writeUrl(); return; }
  searchTimer = setTimeout(() => { state.query = el.searchInput.value.trim(); fetchStories(true); }, 350);
});
el.searchClear.addEventListener("click", () => {
  enterFeedView();
  el.searchInput.value = ""; el.searchClear.hidden = true; state.query = "";
  el.searchInput.focus(); fetchStories(true);
});
el.searchForm.addEventListener("submit", (e) => e.preventDefault());

/* Expanded search on phones: the field grows across the toolbar while
   focused and collapses on blur, Cancel or Escape. Query logic unchanged. */
function setSearchOpen(open) {
  el.topbar.classList.toggle("search-open", open);
  el.searchCancel.hidden = !open;
  const modal = open && sheetIsModal();
  [el.navToggle, el.logoReset, el.installBtn, el.toolbarControls, el.themeToggle].forEach((n) => {
    if (n) n.inert = modal;
  });
}
el.searchInput.addEventListener("focus", () => setSearchOpen(true));
el.searchForm.addEventListener("focusout", (event) => {
  if (!el.searchForm.contains(event.relatedTarget)) setSearchOpen(false);
});
el.searchCancel.addEventListener("click", () => {
  setSearchOpen(false);
  el.searchInput.blur();
  el.navToggle.focus();
});

el.unreadToggle.addEventListener("click", () => {
  enterFeedView();
  state.unreadOnly = !state.unreadOnly;
  if (state.unreadOnly) { state.savedOnly = false; state.topic = null; }
  state.view = "feed"; el.notesToggle.setAttribute("aria-pressed", "false");
  el.unreadToggle.setAttribute("aria-pressed", String(state.unreadOnly));
  el.savedToggle.setAttribute("aria-pressed", String(state.savedOnly));
  el.topicList.querySelectorAll(".topic-btn").forEach((b) =>
    b.setAttribute("aria-current", String(!state.topic && !state.unreadOnly && !state.savedOnly && !b.dataset.topic)));
  updateFeedHeading(); pushViewUrl(); fetchStories(true);
});
el.savedToggle.addEventListener("click", () => {
  enterFeedView();
  state.savedOnly = !state.savedOnly;
  if (state.savedOnly) { state.unreadOnly = false; state.topic = null; }
  state.view = "feed"; el.notesToggle.setAttribute("aria-pressed", "false");
  el.savedToggle.setAttribute("aria-pressed", String(state.savedOnly));
  el.unreadToggle.setAttribute("aria-pressed", String(state.unreadOnly));
  el.topicList.querySelectorAll(".topic-btn").forEach((b) =>
    b.setAttribute("aria-current", String(!state.topic && !state.unreadOnly && !state.savedOnly && !b.dataset.topic)));
  updateFeedHeading(); pushViewUrl(); fetchStories(true);
});
el.notesToggle.addEventListener("click", () => {
  state.view = state.view === "notes" ? "feed" : "notes";
  el.notesToggle.setAttribute("aria-pressed", String(state.view === "notes"));
  syncBottomTabs(); render();
  if (state.view === "feed") refreshLatestInBackground();
});
el.financialToggle.addEventListener("click", openFinancial);
el.opsToggle.addEventListener("click", openOps);
el.feedbackToggle.addEventListener("click", openFeedback);

[el.sortNewest, el.sortOldest].forEach((b) => b.addEventListener("click", () => {
  enterFeedView();
  state.sort = b.dataset.sort;
  el.sortNewest.setAttribute("aria-pressed", String(state.sort === "newest"));
  el.sortOldest.setAttribute("aria-pressed", String(state.sort === "oldest"));
  updateFeedHeading(); pushViewUrl(); fetchStories(true);
}));

el.feed.addEventListener("keydown", (e) => {
  const card = e.target.closest(".card");
  if (!card || e.target !== card || (e.key !== "Enter" && e.key !== " ")) return;
  e.preventDefault();
  trackEvent("card_click", { story_id: card.dataset.id });
  openStoryDetail(card.dataset.id);
});
el.feed.addEventListener("click", (e) => {
  if (e.target.closest('[data-action="retry-more"]')) { fetchStories(false); return; }
  if (e.target.closest('[data-action="retry"]')) { fetchStories(true); return; }
  if (e.target.closest('[data-action="clear"]')) { el.filtersClear.click(); return; }
  const card = e.target.closest(".card");
  if (!card) return;
  const id = card.dataset.id;
  const action = e.target.closest("[data-action]");
  if (!action) { if (e.target.closest("a,button")) return; trackEvent("card_click", { story_id: id }); openStoryDetail(id); return; }
  const act = action.dataset.action;
  if (act === "detail") { e.preventDefault(); trackEvent("card_click", { story_id: id }); openStoryDetail(id); }
  else if (act === "save") toggleSave(id);
});

el.topicList.addEventListener("click", (event) => {
  if (event.target.closest(".facet-retry")) {
    facetsPromise = null; state.facetsLoaded = false; state.facetsError = false;
    loadFacets().catch(() => {});
  }
});
el.notesList.addEventListener("click", (e) => {
  if (e.target.closest('[data-action="browse-feed"]')) {
    enterFeedView(true); render(); return;
  }
  const edit = e.target.closest('[data-action="edit-note"]');
  if (edit) {
    const note = state.notes.find((n) => String(n.id) === String(edit.dataset.noteId));
    if (!note) return;
    const updated = window.prompt("Edit note", note.text);
    if (updated === null) return;
    if (!updated.trim()) { toast("A note cannot be empty."); return; }
    note.text = updated.trim(); saveNotes(); renderNotes(); return;
  }
  const remove = e.target.closest('[data-action="delete-note"]');
  if (remove) {
    if (!window.confirm("Delete this note?")) return;
    state.notes = state.notes.filter((n) => String(n.id) !== String(remove.dataset.noteId));
    saveNotes(); renderNotes();
    if (previewId != null) renderPreviewNotes(previewId);
    return;
  }
  const a = e.target.closest('[data-action="open-note"]');
  if (!a) return;
  e.preventDefault();
  state.view = "feed"; el.notesToggle.setAttribute("aria-pressed", "false");
  render(); openStoryDetail(a.dataset.id);
});

el.loadMore.addEventListener("click", () => fetchStories(false));
el.previewClose.addEventListener("click", () => el.previewDialog.close());
el.previewSave.addEventListener("click", () => { if (previewId != null) toggleSave(previewId); });
el.previewShare.addEventListener("click", () => { const s = findStory(previewId); if (s) shareStories([s], true); });
el.previewCopy.addEventListener("click", async () => {
  const s = findStory(previewId);
  if (!s) return;
  showPreviewFeedback(await copyText(storyPermalink(s)) ? "Link copied to clipboard." : "Could not copy link. Check clipboard permissions.");
});
el.previewDialog.addEventListener("close", () => render());
el.storyDetailView.addEventListener("click", (event) => {
  if (event.target.closest("[data-detail-back]")) {
    if (history.state && history.state.detail) history.back();
    else {
      pendingStoryId = null; detailId = null;
      const params = new URLSearchParams(location.search); params.delete("story");
      const query = params.toString(); history.replaceState(null, "", query ? "?" + query : location.pathname);
      render(); fetchStories(true);
    }
    return;
  }
  if (event.target.closest("[data-detail-save]")) { if (detailId != null) toggleSave(detailId); return; }
  if (event.target.closest("[data-detail-share]")) { const story = findStory(detailId); if (story) shareStories([story]); return; }
  const link = event.target.closest("[data-detail-story-id]");
  if (!link) return;
  event.preventDefault();
  history.replaceState({ ...(history.state || {}), detailScrollY: window.scrollY }, "", location.href);
  const group = link.dataset.group, position = Number(link.dataset.position || 0), nextId = link.dataset.detailStoryId;
  trackEvent("relevant_click", { story_id: detailId, group, position });
  trackEvent("next_card_click", { story_id: nextId, from_story_id: detailId, group, position });
  openStoryDetail(nextId);
});
[el.previewDialog, el.financialDialog, el.opsDialog, el.feedbackDialog, el.installDialog]
  .filter(Boolean).forEach((dialog) => dialog.addEventListener("click", (event) => {
    if (event.target === dialog && dialog.open) dialog.close();
  }));
window.addEventListener("popstate", (event) => {
  readUrl();
  if (pendingStoryId) { openStoryDetail(pendingStoryId, { push: false, restoreScroll: event.state?.detailScrollY }); return; }
  detailId = null;
  state.view = "feed"; el.storyDetailView.hidden = true; el.notesToggle.setAttribute("aria-pressed", "false");
  el.feedHeading.textContent = state.topic
    ? (el.topicList.querySelector('[data-topic="' + CSS.escape(state.topic) + '"] span')?.textContent || state.topic)
    : "Latest stories";
  el.unreadToggle.setAttribute("aria-pressed", String(state.unreadOnly));
  el.savedToggle.setAttribute("aria-pressed", String(state.savedOnly));
  el.topicList.querySelectorAll(".topic-btn").forEach((b) =>
    b.setAttribute("aria-current", String((b.dataset.topic || null) === state.topic)));
  el.industryList.querySelectorAll(".chip").forEach((chip) => chip.setAttribute("aria-pressed", String(state.industries.has(chip.dataset.value))));
  el.sourceList.querySelectorAll(".chip").forEach((chip) => chip.setAttribute("aria-pressed", String(state.sources.has(chip.dataset.value))));
  el.dateRangeList.querySelectorAll(".chip").forEach((chip) => chip.setAttribute("aria-pressed", String(chip.dataset.range === state.dateRange)));
  el.sortNewest.setAttribute("aria-pressed", String(state.sort === "newest"));
  el.sortOldest.setAttribute("aria-pressed", String(state.sort === "oldest"));
  updateFilterCount(); syncBottomTabs();
  fetchStories(true).then(() => window.scrollTo(0, Math.max(0, Number(event.state?.feedScrollY) || 0)));
});
el.noteForm.addEventListener("submit", (e) => {
  e.preventDefault();
  if (previewId != null && el.noteInput.value.trim()) { addNote(previewId, el.noteInput.value.trim()); el.noteInput.value = ""; }
});

el.financialClose.addEventListener("click", () => el.financialDialog.close());
el.opsClose.addEventListener("click", () => el.opsDialog.close());
el.feedbackClose.addEventListener("click", () => el.feedbackDialog.close());
el.feedbackCancel.addEventListener("click", () => el.feedbackDialog.close());
el.feedbackCopy.addEventListener("click", copyFeedback);

document.addEventListener("keydown", (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;
  if (e.key === "Escape" && activeSurface !== null) { setActiveSurface(null, { restoreFocus: true }); return; }
  if (e.key === "Escape" && el.topbar.classList.contains("search-open")) { setSearchOpen(false); el.searchInput.blur(); return; }
  if (typing) return;
  if (e.key === "/") { e.preventDefault(); el.searchInput.focus(); }
});

/* ---------- PWA install ----------
   Android/Chrome/Edge: capture beforeinstallprompt and fire the native prompt.
   iOS Safari (or any browser without the event): show platform-specific
   "Add to Home Screen" steps, because iOS never fires the event.
   Already installed (display-mode standalone) or dismissed: hide the button. */

let deferredPrompt = null;

function isStandalone() {
  return window.matchMedia("(display-mode: standalone)").matches ||
    window.navigator.standalone === true;
}
function installDismissed() {
  try { return localStorage.getItem("bn.installDismissed") === "1"; } catch { return false; }
}
function markInstallDismissed() {
  try { localStorage.setItem("bn.installDismissed", "1"); } catch { /* ignore */ }
}

function showInstallButton() {
  if (isStandalone() || installDismissed()) { el.installBtn.hidden = true; return; }
  const ua = navigator.userAgent;
  const isiOS = /iPad|iPhone|iPod/.test(ua) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const isAndroid = /Android/i.test(ua);
  const canPrompt = !!deferredPrompt || "onbeforeinstallprompt" in window;
  el.installBtn.hidden = !(isiOS || isAndroid || canPrompt);
}

window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  deferredPrompt = e;
  showInstallButton();
});

window.addEventListener("appinstalled", () => {
  deferredPrompt = null;
  el.installBtn.hidden = true;
  toast("Wordds installed");
});

function installStepsFor() {
  const ua = navigator.userAgent;
  const isiOS = /iPad|iPhone|iPod/.test(ua) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  if (isiOS) {
    return [
      "Tap the <strong>Share</strong> button in Safari (the square with an arrow).",
      "Scroll down and choose <strong>Add to Home Screen</strong>.",
      "Tap <strong>Add</strong>. Wordds appears on your home screen.",
    ];
  }
  const isFirefox = /Firefox/.test(ua);
  const isSamsung = /SamsungBrowser/.test(ua);
  if (isSamsung) {
    return [
      "Tap the <strong>menu</strong> (☰) at the bottom of the browser.",
      "Choose <strong>Add page to</strong> → <strong>Home screen</strong>.",
    ];
  }
  if (isFirefox) {
    return [
      "Tap the <strong>menu</strong> (⋮) at the top right.",
      "Choose <strong>Install app</strong> or <strong>Add to Home screen</strong>.",
    ];
  }
  return [
    "Tap the <strong>menu</strong> (⋮) at the top right.",
    "Choose <strong>Install app</strong> or <strong>Add to Home screen</strong>.",
  ];
}

function openInstallHelp() {
  el.installIntro.textContent = deferredPrompt
    ? "Your browser can install this directly — tap Install below."
    : "Your browser doesn't show an install prompt, so add it manually:";
  el.installSteps.innerHTML = installStepsFor().map((s) => "<li>" + s + "</li>").join("");
  const foot = el.installDialog.querySelector(".panel-foot");
  let btn = foot.querySelector("#installNow");
  if (deferredPrompt && !btn) {
    btn = document.createElement("button");
    btn.id = "installNow";
    btn.type = "button";
    btn.className = "btn btn-primary";
    btn.textContent = "Install";
    btn.addEventListener("click", runInstall);
    foot.insertBefore(btn, foot.firstChild);
  } else if (btn) {
    btn.hidden = !deferredPrompt;
  }
  el.installDialog.showModal();
}

async function runInstall() {
  if (!deferredPrompt) return;
  deferredPrompt.prompt();
  try { await deferredPrompt.userChoice; } catch { /* ignore */ }
  deferredPrompt = null;
  el.installDialog.close();
  el.installBtn.hidden = true;
}

el.installBtn.addEventListener("click", () => {
  if (deferredPrompt) runInstall();
  else openInstallHelp();
});
el.installClose.addEventListener("click", () => el.installDialog.close());
el.installDismiss.addEventListener("click", () => { markInstallDismissed(); el.installDialog.close(); });

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => { /* SW optional */ });
}
showInstallButton();
window.matchMedia("(display-mode: standalone)").addEventListener("change", showInstallButton);

/* ---------- grouped feed, chips, reset, offline, tabs, banner, poll, shortcuts ---------- */

function dayKey(s) {
  const d = new Date(String(s.published_at || s.created_at || "").replace(" ", "T") + "Z");
  return Number.isNaN(d.getTime()) ? "" :
    new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", weekday: "short", month: "short", day: "numeric" }).format(d);
}
function renderGrouped(rows) {
  const groups = new Map();
  rows.forEach((s) => { const k = dayKey(s); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(s); });
  return [...groups.entries()].map(([k, list]) =>
    `<section class="day-group"><p class="day-header">${esc(k)}</p>` + list.map(cardHTML).join("") + `</section>`).join("");
}

function renderChips() {
  const chips = [];
  if (state.topic) {
    const topic = el.topicList.querySelector('[data-topic="' + CSS.escape(state.topic) + '"] span')?.textContent || state.topic;
    chips.push({ label: topic, clear: () => { state.topic = null; } });
  }
  state.industries.forEach((v) => chips.push({ label: v, clear: () => state.industries.delete(v) }));
  state.sources.forEach((v) => chips.push({ label: v, clear: () => state.sources.delete(v) }));
  if (state.dateRange) chips.push({ label: state.dateRange === "today" ? "Today" : state.dateRange === "7d" ? "Last 7 days" : "Last 30 days", clear: () => { state.dateRange = null; } });
  if (state.query) chips.push({ label: 'Search: "' + state.query + '"', clear: () => { state.query = ""; el.searchInput.value = ""; el.searchClear.hidden = true; } });
  el.chipStrip._chips = chips;
  el.chipStrip.hidden = chips.length === 0;
  el.chipStrip.innerHTML = chips.length
    ? '<span class="active-filter-caption">Filtering by</span>' +
      chips.map((c, i) => `<button class="active-filter-chip" type="button" data-chip="${i}" aria-label="Remove ${esc(c.label)} filter"><span>${esc(c.label)}</span><svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg></button>`).join("") +
      '<button class="active-filter-clear" type="button" data-chip="clear">Clear filters</button>'
    : "";
}
el.chipStrip.addEventListener("click", (e) => {
  const b = e.target.closest("[data-chip]");
  if (!b) return;
  if (b.dataset.chip === "clear") { el.filtersClear.click(); return; }
  const c = (el.chipStrip._chips || [])[+b.dataset.chip];
  if (c) {
    enterFeedView();
    c.clear();
    el.topicList.querySelectorAll(".topic-btn").forEach((topic) =>
      topic.setAttribute("aria-current", String((topic.dataset.topic || null) === state.topic)));
    el.industryList.querySelectorAll(".chip").forEach((chip) => chip.setAttribute("aria-pressed", String(state.industries.has(chip.dataset.value))));
    el.sourceList.querySelectorAll(".chip").forEach((chip) => chip.setAttribute("aria-pressed", String(state.sources.has(chip.dataset.value))));
    el.dateRangeList.querySelectorAll(".chip").forEach((chip) => chip.setAttribute("aria-pressed", String(chip.dataset.range === state.dateRange)));
    updateFeedHeading(); updateFilterCount(); pushViewUrl(); fetchStories(true);
  }
});

function resetAll() {
  enterFeedView(true);
  state.topic = null; state.query = ""; el.searchInput.value = ""; el.searchClear.hidden = true;
  state.dateRange = null; state.industries.clear(); state.sources.clear();
  state.savedOnly = false; state.unreadOnly = false;
  el.savedToggle.setAttribute("aria-pressed", "false");
  el.unreadToggle.setAttribute("aria-pressed", "false");
  el.topicList.querySelectorAll(".topic-btn").forEach((b) => b.setAttribute("aria-current", String(!b.dataset.topic)));
  updateFeedHeading(); updateFilterCount(); pushViewUrl();
  loadFacets().catch(() => {});
  fetchStories(true);
}
el.logoReset.addEventListener("click", resetAll);

function updateOffline() { el.offlineBanner.hidden = navigator.onLine; }
window.addEventListener("offline", updateOffline);
window.addEventListener("online", () => { updateOffline(); fetchStories(true, true); });
el.offlineRetry.addEventListener("click", () => fetchStories(true));
updateOffline();

el.bottomTabs.addEventListener("click", (e) => {
  const b = e.target.closest(".tab-btn");
  if (!b) return;
  const t = b.dataset.tab;
  if (t === "feed") {
    setActiveSurface(null);
    state.view = "feed";
    state.savedOnly = false; state.unreadOnly = false;
    el.notesToggle.setAttribute("aria-pressed", "false");
    el.savedToggle.setAttribute("aria-pressed", "false");
    pushViewUrl(); fetchStories(true);
  }
  else if (t === "saved") {
    setActiveSurface(null);
    state.view = "feed"; state.savedOnly = true; state.unreadOnly = false; state.topic = null;
    el.notesToggle.setAttribute("aria-pressed", "false");
    el.unreadToggle.setAttribute("aria-pressed", "false");
    el.savedToggle.setAttribute("aria-pressed", "true");
    el.topicList.querySelectorAll(".topic-btn").forEach((topic) => topic.setAttribute("aria-current", "false"));
    pushViewUrl(); fetchStories(true);
  }
  else if (t === "search") { setActiveSurface(null); el.searchInput.focus(); }
  else if (t === "menu") { setActiveSurface(activeSurface === "menu" ? null : "menu"); }
  syncBottomTabs();
});

/* Poll the latest feed quietly and preserve the reader's scroll anchor. */
async function refreshLatestInBackground() {
  if (!navigator.onLine || document.visibilityState !== "visible" || state.view !== "feed" ||
      state.loading || !state.stories.length || state.query.trim().length === 1) return;
  const seq = fetchSeq;
  const previousOffset = state.offset, previousSnapshot = state.snapshotMaxId;
  state.offset = 0; state.snapshotMaxId = null;
  const path = storyQuery(20);
  state.offset = previousOffset; state.snapshotMaxId = previousSnapshot;
  const anchor = cards().find((card) => card.getBoundingClientRect().bottom > 0);
  const anchorId = anchor?.dataset.id;
  const anchorTop = anchor?.getBoundingClientRect().top;
  try {
    const list = await api(path, 20000, { cache: "no-cache" });
    if (seq !== fetchSeq || state.view !== "feed" || !Array.isArray(list)) return;
    if (list._snapshotMaxId != null) state.snapshotMaxId = list._snapshotMaxId;
    const existing = new Set(state.stories.map((story) => String(story.id)));
    const fresh = list.filter((story) => !existing.has(String(story.id)));
    if (fresh.length) {
      state.stories = fresh.concat(state.stories);
      state.offset += fresh.length;
      if (list.length === PAGE_SIZE) state.done = false;
      render();
      if (anchorId) {
        const current = el.feed.querySelector('.card[data-id="' + CSS.escape(anchorId) + '"]');
        if (current) window.scrollBy(0, current.getBoundingClientRect().top - anchorTop);
      }
    }
    lastFeedUpdate = Date.now(); updateFeedFreshness();
  } catch { /* Retry silently on the next cycle. */ }
}
setInterval(refreshLatestInBackground, 15 * 1000);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") refreshLatestInBackground();
});
setInterval(updateFeedFreshness, 60 * 1000);

/* Financial banner + new-stories poll removed on request (2026-12-16). */

let cursor = -1;
let ggMode = false;
function cards() { return [...el.feed.querySelectorAll(".card")]; }
function moveCursor(step) {
  const list = cards();
  if (!list.length) return;
  cursor = Math.max(0, Math.min(list.length - 1, cursor + step));
  list[cursor].scrollIntoView({ block: "nearest" });
  list[cursor].querySelector(".card-headline a").focus();
}
function focusCard() {
  const active = document.activeElement && document.activeElement.closest ? document.activeElement.closest(".card") : null;
  return active || (cursor >= 0 ? cards()[cursor] || null : null);
}
document.addEventListener("keydown", (e) => {
  const target = e.target;
  const typing = /^(INPUT|TEXTAREA|SELECT|BUTTON|A)$/.test(target.tagName) || target.isContentEditable ||
    !!target.closest("dialog,[role='dialog']");
  if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
  if (ggMode) {
    ggMode = false;
    if (e.key === "f") { state.view = "feed"; render(); }
    else if (e.key === "s") { state.savedOnly = true; el.savedToggle.setAttribute("aria-pressed", "true"); writeUrl(); render(); }
  } else if (e.key === "j") { e.preventDefault(); moveCursor(1); }
  else if (e.key === "k") { e.preventDefault(); moveCursor(-1); }
  else if (e.key === "Enter") { const c = focusCard(); if (c) openStoryDetail(c.dataset.id); }
  else if (e.key === "o") { const c = focusCard(); const story = c && findStory(c.dataset.id); if (story && story.source_url) window.open(story.source_url, "_blank", "noopener"); }
  else if (e.key === "s") { const c = focusCard(); if (c) toggleSave(c.dataset.id); }
  else if (e.key === "u") { el.unreadToggle.click(); }
  else if (e.key === "g") { ggMode = true; setTimeout(() => { ggMode = false; }, 800); }
});

/* ---------- boot ---------- */

if ("scrollRestoration" in history) history.scrollRestoration = "manual";
applyTheme(localStorage.getItem("bn.theme") ||
  (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
readUrl();
updateFeedHeading();
updateFeedFreshness();
el.searchClear.hidden = !state.query;
el.sortNewest.setAttribute("aria-pressed", String(state.sort === "newest"));
el.sortOldest.setAttribute("aria-pressed", String(state.sort === "oldest"));
el.unreadToggle.setAttribute("aria-pressed", String(state.unreadOnly));
el.savedToggle.setAttribute("aria-pressed", String(state.savedOnly));
setActiveSurface(null);
fetchStories(true).then(() => {
  if (pendingStoryId) openStoryDetail(pendingStoryId, { push: false });
});