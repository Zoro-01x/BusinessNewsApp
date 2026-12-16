/* BusinessNews Feed — front-end only, full feature parity with the legacy app.
   Design tokens: design-system/businessnews-feed/MASTER.md (+ pages/feed.md). */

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
  selectMode: false,
  selected: new Set(),
  stories: [],
  offset: 0,
  done: false,
  loading: false,
  error: null,
  facetsLoaded: false,
};

let searchTimer = null;
let previewId = null;

const el = {};
[
  "navToggle", "sidenav", "navBackdrop", "searchForm", "searchInput", "searchClear",
  "themeToggle", "topicList", "unreadToggle", "savedToggle", "notesToggle",
  "financialToggle", "opsToggle", "feedbackToggle", "feedHeading", "status",
  "feed", "feedEnd", "loadMore", "filters", "filtersClear", "filterCount",
  "industryList", "sourceList", "dateRangeList", "sortNewest", "sortOldest",
  "selectToggle", "selectionBar", "selectionCount", "selSave", "selShare", "selCopy", "selCancel",
  "notesView", "notesHeading", "notesList",
  "previewDialog", "previewClose", "previewMeta", "previewTitle", "previewImage",
  "previewSummary", "previewWhy", "previewWhyText", "previewBody", "previewBodyText",
  "previewNotes", "previewNoteList", "noteForm", "noteInput",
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
  try { const r = JSON.parse(localStorage.getItem(key) || "[]"); return new Set(Array.isArray(r) ? r : []); }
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
function relativeTime(v) {
  const s = String(v || "");
  const d = new Date(s.includes("T") ? s : s.replace(" ", "T") + (s.includes("Z") ? "" : "Z"));
  if (Number.isNaN(d.getTime())) return "";
  const mins = Math.round((Date.now() - d.getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return mins + " min ago";
  const h = Math.round(mins / 60);
  if (h < 24) return h + " " + plural(h, "hour", "hours") + " ago";
  const days = Math.round(h / 24);
  if (days < 7) return days + " " + plural(days, "day", "days") + " ago";
  return d.toLocaleDateString();
}
function debounce(fn, ms) { let t = null; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
function isoDay(offsetDays) {
  const d = new Date(Date.now() - offsetDays * 86400000);
  return d.toISOString().slice(0, 10);
}
function dateRangeParams(range) {
  if (range === "today") return { from: isoDay(0), to: isoDay(0) };
  if (range === "7d") return { from: isoDay(7), to: isoDay(0) };
  if (range === "30d") return { from: isoDay(30), to: isoDay(0) };
  return null;
}

async function api(path) {
  const url = API + path;
  /* Per-request controller: a shared one would abort an in-flight feed
     request whenever loadFacets() fires its own requests. */
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(new Error("request timed out (8s)")), 8000);
  try {
    const r = await fetch(url, { signal: ctrl.signal, headers: { Accept: "application/json" } });
    if (!r.ok) throw new Error("API " + r.status + " for " + path);
    return await r.json();
  } finally {
    clearTimeout(timer);
  }
}

/* ---------- URL state ---------- */

function readUrl() {
  const p = new URLSearchParams(location.search);
  state.query = p.get("q") || "";
  state.topic = p.get("topic") || null;
  state.industries = new Set((p.get("ind") || "").split(",").filter(Boolean));
  state.sources = new Set((p.get("src") || "").split(",").filter(Boolean));
  state.dateRange = p.get("range") || null;
  state.sort = p.get("sort") === "oldest" ? "oldest" : "newest";
  state.unreadOnly = p.get("unread") === "1";
  state.savedOnly = p.get("saved") === "1";
  if (state.query) el.searchInput.value = state.query;
  el.searchClear.hidden = !state.query;
}
function writeUrl() {
  const p = new URLSearchParams();
  if (state.query) p.set("q", state.query);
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

/* ---------- facets ---------- */

async function loadFacets() {
  const [cats, inds, srcs] = await Promise.all([api("/categories"), api("/industries"), api("/sources")]);
  const topics = [{ slug: null, name: "All topics" }, ...(cats || [])];
  el.topicList.innerHTML = topics.map((t) => `
    <li><button class="topic-btn" type="button" data-topic="${esc(t.slug || "")}"
        aria-current="${state.topic === t.slug ? "true" : "false"}">
      <span>${esc(t.name)}</span>
    </button></li>`).join("");
  /* Keep the filter wall short: top industries by story count, then the rest
     behind a "More" disclosure. Sources stay a compact select-like chip row. */
  const sorted = [...(inds || [])].sort((a, b) => (b.story_count || 0) - (a.story_count || 0));
  const top = sorted.slice(0, 8);
  const rest = sorted.slice(8);
  el.industryList.innerHTML =
    top.map((i) => chipHTML("industry", i.slug, i.name, state.industries.has(i.slug))).join("") +
    (rest.length ? `<details class="chip-more"><summary>More (${rest.length})</summary><div class="chip-row">${
      rest.map((i) => chipHTML("industry", i.slug, i.name, state.industries.has(i.slug))).join("")
    }</div></details>` : "");
  el.sourceList.innerHTML = (srcs || []).map((s) => chipHTML("source", s.name, s.name, state.sources.has(s.name))).join("");
  el.dateRangeList.querySelectorAll(".chip").forEach((c) =>
    c.setAttribute("aria-pressed", String(c.dataset.range === state.dateRange)));
  state.facetsLoaded = true;
  updateFilterCount();
}
function chipHTML(kind, value, label, pressed) {
  return `<button class="chip" type="button" data-kind="${kind}" data-value="${esc(value)}"
                  aria-pressed="${pressed ? "true" : "false"}">${esc(label)}</button>`;
}

/* ---------- data ---------- */

function storyQuery() {
  const p = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(state.offset) });
  if (state.topic) p.set("categories", state.topic);
  if (state.industries.size) p.set("industries", [...state.industries].join(","));
  if (state.sources.size) p.set("sources", [...state.sources].join(","));
  if (state.query) p.set("q", state.query);
  const dr = dateRangeParams(state.dateRange);
  if (dr) { p.set("date_from", dr.from); p.set("date_to", dr.to); }
  return "/stories?" + p.toString();
}

function sortStories(list) {
  const key = (s) => new Date(String(s.published_at || s.created_at || "").replace(" ", "T") + "Z").getTime() || 0;
  return [...list].sort((a, b) => state.sort === "oldest" ? key(a) - key(b) : key(b) - key(a));
}

async function fetchStories(reset) {
  if (state.loading) return;
  state.loading = true; state.error = null;
  if (reset) { state.offset = 0; state.stories = []; state.done = false; renderSkeleton(); }
  setStatus(reset ? "Loading stories…" : "Loading more…");
  try {
    const list = await api(storyQuery());
    const rows = Array.isArray(list) ? list : (list.stories || []);
    state.stories = reset ? rows : state.stories.concat(rows);
    state.offset += rows.length;
    state.done = rows.length < PAGE_SIZE;
    state._retried = false;
    render(); writeUrl();
  } catch (e) {
    if (e.name === "AbortError") return;
    if (reset && !state._retried) {
      state._retried = true;
      setTimeout(() => fetchStories(true), 1200);
      return;
    }
    state.error = e.message || "Could not reach the API"; render();
  } finally { state.loading = false; }
}

function storyHaystack(s) {
  return ((s.headline || "") + " " + (s.summary_60 || "") + " " + (s.source_name || "")).toLowerCase();
}

function visibleStories() {
  let rows = state.stories.filter((s) => {
    if (state.unreadOnly && state.read.has(s.id)) return false;
    if (state.savedOnly && !state.saved.has(s.id)) return false;
    return true;
  });
  /* Multi-word search: the API matches ANY word (OR) but ranks all-words
     first. Show only stories containing EVERY word when any exist on this
     page, so "india economy" never shows economy-only stories. Falls back
     to the OR list when the page has no full match. */
  const tokens = state.query.trim().split(/\s+/).filter(Boolean);
  if (tokens.length > 1) {
    const full = rows.filter((s) => {
      const hay = storyHaystack(s);
      return tokens.every((t) => hay.includes(t.toLowerCase()));
    });
    if (full.length) rows = full;
  }
  return sortStories(rows);
}

/* ---------- render ---------- */

function setStatus(t) { el.status.textContent = t; }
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

<<<<<<< HEAD
=======
function cleanText(t) {
    return t ? String(t).replace(/Â£/g, "£") : "";
}

/* ---------- API ---------- */
async function api(path, opts) {
    // 15s timeout per attempt, one automatic retry on timeouts/network
    // errors/5xx (e.g. a cold-starting serverless function): a hung or
    // just-waking request must not wedge loading (and every later fetch)
    // forever, and first-load visitors should not need the manual Retry.
    let lastError;
    for (let attempt = 0; attempt < 2; attempt++) {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 15000);
        try {
            const r = await fetch(API + path, { ...opts, signal: controller.signal });
            if (!r.ok) throw new Error("HTTP " + r.status);
            return await r.json();
        } catch (e) {
            lastError = e;
            const status = e && /HTTP (\d+)/.exec(String(e.message || ""))?.[1];
            const retryable = !status || Number(status) >= 500;
            if (!retryable || attempt === 1) throw e;
            await new Promise(resolve => setTimeout(resolve, 600));
        } finally {
            clearTimeout(timer);
        }
    }
    throw lastError;
}

function getJsonCache(key, maxAgeMs) {
    try {
        const raw = sessionStorage.getItem(key);
        if (!raw) return null;
        const parsed = JSON.parse(raw);
        if (!parsed || parsed.data == null || (Date.now() - parsed.ts) > maxAgeMs) return null;
        return parsed.data;
    } catch { return null; }
}

function setJsonCache(key, data) {
    try { sessionStorage.setItem(key, JSON.stringify({ ts: Date.now(), data })); } catch { /* ignore */ }
}

async function fetchCategories() {
    const cached = getJsonCache("bn_cache_categories", 300000);
    if (cached) { state.categories = cached; renderTopics(); }
    try {
        state.categories = await api("/categories");
        setJsonCache("bn_cache_categories", state.categories);
        // Stories may have rendered first with an empty category list
        // (topics stuck at just "All"); repaint topics once they arrive.
        renderTopics();
    } catch { if (!cached) state.categories = []; }
}

async function fetchIndustries() {
    const cached = getJsonCache("bn_cache_industries", 300000);
    if (cached) { state.industries = cached; renderSubtopics(); }
    try {
        state.industries = await api("/industries");
        setJsonCache("bn_cache_industries", state.industries);
        renderSubtopics();
    } catch { if (!cached) state.industries = []; }
}

async function fetchSources() {
    const cached = getJsonCache("bn_cache_sources", 300000);
    if (cached) { state.sources = cached; renderSources(); }
    try {
        state.sources = await api("/sources");
        setJsonCache("bn_cache_sources", state.sources);
        renderSources();
    } catch { if (!cached) state.sources = []; }
}

function dateRangeParams(preset) {
    const fmt = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const now = new Date();
    if (preset === "today") return { from: fmt(now), to: fmt(now) };
    if (preset === "7d" || preset === "30d") {
        const from = new Date(now);
        from.setDate(from.getDate() - (preset === "7d" ? 6 : 29));
        return { from: fmt(from), to: fmt(now) };
    }
    return null;
}

async function fetchStories() {
    // Latest-wins: an immediate fetch (topic/nav/chip/filter) supersedes any
    // pending debounced search fetch, and a slower older response can no
    // longer overwrite - or, via a loading guard, silently drop - the newest
    // topic/search the user asked for. (Sam, 11 Dec: topic clicks right
    // after removing a search appeared to do nothing.)
    clearTimeout(debounceTimer);
    const mySeq = ++fetchSeq;
    const reqOffset = state.offset;
    state.loading = true;
    const loadMoreBtn = document.getElementById("loadMoreBtn");
    if (loadMoreBtn) loadMoreBtn.disabled = true;

    let url = "/stories?limit=" + PAGE_SIZE + "&offset=" + reqOffset;
    if (state.topic && state.topic !== "__ALL__") url += "&categories=" + encodeURIComponent(state.topic);
    if (Array.isArray(state.subtopic) ? state.subtopic.length : state.subtopic) url += "&industries=" + encodeURIComponent(asList(state.subtopic).join(","));
    if (asList(state.source).length) url += "&sources=" + encodeURIComponent(asList(state.source).join(","));
    const range = dateRangeParams(state.dateRange);
    if (range) url += "&date_from=" + range.from + "&date_to=" + range.to;
    if (state.search) url += "&q=" + encodeURIComponent(state.search);

    let applied = false;
    const applyList = (list) => {
        const filtered = applyClientFilters(list, {
            subtopic: state.subtopic,
            unreadOnly: state.unreadOnly,
            savedOnly: state.savedOnly,
            readIds: state.readIds,
            bookmarks: state.bookmarks,
        });
        if (reqOffset === 0) state.stories = filtered;
        else state.stories.push(...filtered);
        state.offset = reqOffset + list.length;
        state.done = list.length < PAGE_SIZE;
        if (reqOffset === 0) {
            state.topStoryId = list.length ? list[0].id : null;
            if (el.newStoriesBtn) el.newStoriesBtn.hidden = true;
        }
        applied = true;
        render();
    };
    if (reqOffset === 0) {
        const cached = getJsonCache("bn_cache_stories_first", 60000);
        if (cached && cached.url === url && Array.isArray(cached.list)) applyList(cached.list);
    }
    try {
        const data = await api(url);
        if (mySeq !== fetchSeq) return;
        const list = Array.isArray(data) ? data : (data.stories || data.items || data.value || []);
        if (reqOffset === 0) setJsonCache("bn_cache_stories_first", { url, list });
        applyList(list);
    } catch (e) {
        if (mySeq === fetchSeq && !applied) {
            console.error("fetchStories failed:", e);
            renderError("Failed to load stories — is the backend running?");
        }
    } finally {
        if (mySeq === fetchSeq) {
            state.loading = false;
            const btn = document.getElementById("loadMoreBtn");
            if (btn) btn.disabled = false;
            // A successful fetch that matched nothing rendered the loading
            // skeleton above (loading was still true); repaint now that it
            // is false so the empty state shows instead of a stuck skeleton.
            if (applied && state.stories.length === 0) renderFeed();
        }
    }
}

/* ---------- Auto-refresh for new stories (Sam: put it automatically) ---------- */
async function checkForNewStories() {
    if (document.hidden || state.loading) return;
    try {
        let url = "/stories?limit=1&offset=0";
        if (state.topic && state.topic !== "__ALL__") url += "&categories=" + encodeURIComponent(state.topic);
        if (asList(state.subtopic).length) url += "&industries=" + encodeURIComponent(asList(state.subtopic).join(","));
        if (asList(state.source).length) url += "&sources=" + encodeURIComponent(asList(state.source).join(","));
        const pollRange = dateRangeParams(state.dateRange);
        if (pollRange) url += "&date_from=" + pollRange.from + "&date_to=" + pollRange.to;
        if (state.search) url += "&q=" + encodeURIComponent(state.search);
        const data = await api(url);
        const list = Array.isArray(data) ? data : (data.stories || data.items || data.value || []);
        const first = list[0];
        if (!first) return;
        if (state.topStoryId == null) { state.topStoryId = first.id; return; }
        if (first.id === state.topStoryId) return;
        if (el.feed && el.feed.scrollTop <= 100) {
            state.offset = 0;
            state.done = false;
            fetchStories();
        } else if (el.newStoriesBtn) {
            el.newStoriesBtn.hidden = false;
        }
    } catch { /* poll failures are silent; manual refresh still works */ }
}

/* ---------- Render ---------- */
>>>>>>> origin/master
function render() {
  try { renderInner(); }
  catch (err) {
    const msg = err && err.message ? err.message : String(err);
    el.status.textContent = "Render error: " + msg;
    el.feed.innerHTML = '<div class="state"><h3>Render error</h3><p>' + esc(msg) + "</p></div>";
  }
}
function renderInner() {
  if (!state.facetsLoaded) loadFacets().catch(() => {});
  el.notesView.hidden = state.view !== "notes";
  if (state.view === "notes") { renderNotes(); return; }
  el.feed.hidden = false;

<<<<<<< HEAD
  const rows = visibleStories();
  if (state.error) {
    el.feed.innerHTML = `<div class="state"><h3>Couldn't load stories</h3><p>${esc(state.error)}</p>
      <button class="btn btn-primary" type="button" data-action="retry">Try again</button></div>`;
    setStatus("Failed to load stories"); el.loadMore.hidden = true; el.feedEnd.hidden = true; return;
  }
  if (!rows.length) {
    el.feed.innerHTML = `<div class="state"><h3>No stories</h3>
      <p>Nothing matches the current filters${state.query ? " and search" : ""}.</p>
      <button class="btn btn-ghost" type="button" data-action="clear">Clear filters</button></div>`;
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

function cardHTML(s) {
  const isRead = state.read.has(s.id);
  const isSaved = state.saved.has(s.id);
  const isSel = state.selected.has(s.id);
  const title = esc(s.headline || "Untitled");
  const meta = [
    `<span class="card-source">${esc(s.source_name || "Unknown source")}</span>`,
    `<span>${esc(relativeTime(s.published_at || s.created_at))}</span>`,
    s.category_name ? `<span class="badge badge-topic">${esc(s.category_name)}</span>` : "",
    s.is_breaking ? '<span class="badge">Breaking</span>' : "",
    notesFor(s.id).length ? '<span class="note-dot" title="Has notes">●</span>' : "",
  ].join("");
  const image = s.image_url
    ? `<img class="card-thumb" src="${esc(s.image_url)}" alt="" width="320" height="180" loading="lazy" decoding="async" onerror="this.dataset.broken='true'">`
    : "";
  const selectBox = state.selectMode
    ? `<input class="card-select" type="checkbox" data-action="select" aria-label="Select: ${title}" ${isSel ? "checked" : ""}>`
    : "";
  const actions = state.selectMode ? "" : `
        <div class="card-actions">
          <button class="card-action" type="button" data-action="preview">Read</button>
          <button class="card-action" type="button" data-action="save" aria-pressed="${isSaved ? "true" : "false"}">${isSaved ? "Saved" : "Save"}</button>
          <button class="card-action" type="button" data-action="share">Share</button>
          <a class="card-action" href="${esc(s.source_url || "#")}" target="_blank" rel="noopener noreferrer">Original</a>
        </div>`;
  return `
    <article class="card" data-id="${esc(s.id)}" data-read="${isRead ? "true" : "false"}" data-selecting="${state.selectMode ? "true" : "false"}">
      <div class="card-body">
        <div class="card-meta">${selectBox}${meta}</div>
        <h3 class="card-headline"><a href="#story-${esc(s.id)}" data-action="preview">${title}</a></h3>
        ${s.summary_60 ? `<p class="card-excerpt">${esc(s.summary_60)}</p>` : ""}
        ${actions}
      </div>
      ${image}
    </article>`;
=======
function renderTopics() {
    if (!el.railTopics) return;
    const allBtn = el.railTopics.querySelector('[data-topic="__ALL__"]');
    if (allBtn) {
        allBtn.classList.toggle("active", state.topic === "__ALL__");
    }
    const existing = el.railTopics.querySelectorAll('[data-topic]:not([data-topic="__ALL__"])');
    existing.forEach(n => n.remove());
    const sorted = [...state.categories].sort((a, b) => String(a.name || "").localeCompare(String(b.name || "")));
    for (const c of sorted) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "topic-item" + (state.topic === c.slug ? " active" : "");
        btn.dataset.topic = c.slug;
        btn.innerHTML = esc(c.name) + '<span class="topic-count">' + (c.story_count != null ? c.story_count : 0) + "</span>";
        btn.addEventListener("click", () => {
            state.topic = c.slug;
            state.offset = 0;
            state.done = false;
            updateURL({ replace: false });
            if (window.innerWidth <= 1023) closeMobileRail();
            fetchStories();
        });
        el.railTopics.appendChild(btn);
    }
}

function renderChips() {
    if (!el.chipStrip) return;
    el.chipStrip.innerHTML = "";
    let hasActive = false;
    const add = (label, onRemove) => {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "chip";
        chip.textContent = label + " ×";
        chip.addEventListener("click", e => {
            e.stopPropagation();
            onRemove();
        });
        el.chipStrip.appendChild(chip);
        hasActive = true;
    };
    if (state.topic && state.topic !== "__ALL__") {
        const c = state.categories.find(x => x.slug === state.topic);
        add(c ? c.name : state.topic, () => { state.topic = "__ALL__"; state.offset = 0; state.done = false; updateURL({ replace: false }); fetchStories(); });
    }
    if (asList(state.subtopic).length) {
        const labelText = asList(state.subtopic).map(slug => {
            const ind = (state.industries || []).find(x => x.slug === slug);
            return ind ? ind.name : slug;
        }).join(" + ");
        add(labelText, () => { state.subtopic = []; state.offset = 0; state.done = false; updateURL({ replace: false }); renderFilterOptions(); fetchStories(); });
    }
    if (asList(state.source).length) {
        add(asList(state.source).join(" + "), () => { state.source = []; state.offset = 0; state.done = false; updateURL({ replace: false }); renderFilterOptions(); fetchStories(); });
    }
    if (state.dateRange) {
        const dateLabels = { today: "Today", "7d": "Last 7 days", "30d": "Last 30 days", custom: "Custom date" };
        add(dateLabels[state.dateRange] || state.dateRange, () => { state.dateRange = null; state.offset = 0; state.done = false; updateURL({ replace: false }); renderFilterOptions(); fetchStories(); });
    }
    if (state.unreadOnly) {
        add("Unread only", () => { state.unreadOnly = false; if (el.unreadOnly) el.unreadOnly.checked = false; state.offset = 0; state.done = false; updateURL({ replace: false }); fetchStories(); });
    }
    if (state.savedOnly) {
        add("Saved only", () => { state.savedOnly = false; if (el.savedOnly) el.savedOnly.checked = false; state.offset = 0; state.done = false; updateURL({ replace: false }); fetchStories(); });
    }
    if (state.search) {
        add(state.search, () => { state.search = ""; state.offset = 0; state.done = false; updateURL({ replace: true }); fetchStories(); el.searchBox.value = ""; });
    }
    el.clearFilters.hidden = !hasActive;
}

function renderResultCount() {
    if (!el.resultCount) return;
    el.resultCount.textContent = state.stories.length + (state.stories.length === 1 ? " story" : " stories");
    // Show sort control only in Saved view
    if (el.sortControl) {
        el.sortControl.hidden = !state.savedOnly;
    }
}

function renderFeed() {
    if (!el.feed) return;
    el.feed.replaceChildren();
    state.cursorIndex = null;

    if (state.stories.length === 0) {
        if (state.loading) {
            el.feed.insertAdjacentHTML("beforeend", skeletonHTML());
        } else {
            el.feed.insertAdjacentHTML("beforeend", emptyHTML());
        }
        // No sentinel when empty
        return;
    }

    // Staleness line at the top of the feed, refreshed on every render
    const staleness = latestStoryLabel(state.stories, new Date());
    if (staleness) {
        el.feed.insertAdjacentHTML("afterbegin", '<div class="staleness-line">' + esc(staleness) + "</div>");
    }

    // Sort stories for Saved view only
    const sortedStories = state.savedOnly ? sortStories(state.stories, state.sort) : state.stories;

    const groups = groupStoriesByDate(sortedStories, state.savedOnly ? state.sort : "newest");
    for (const g of groups) {
        el.feed.insertAdjacentHTML("beforeend", dayHeaderHTML(g));
        for (const s of g.stories) {
            el.feed.insertAdjacentHTML("beforeend", cardHTML(s));
        }
    }

    // Load more button (shows while more stories exist)
    if (!state.done) {
        el.feed.insertAdjacentHTML("beforeend", '<div class="load-more"><button class="load-more-btn" id="loadMoreBtn">Load more</button></div>');
    }
    // Infinite scroll sentinel
    if (!state.done) {
        const sentinel = document.createElement("div");
        sentinel.className = "infinite-sentinel";
        sentinel.style.height = "48px";
        el.feed.appendChild(sentinel);
        if (!el.feed._io) {
            el.feed._io = new IntersectionObserver(entries => {
                if (entries.some(e => e.isIntersecting) && !state.loading && !state.done) {
                    fetchStories();
                }
            }, { root: el.feed, rootMargin: "200px" });
        }
        el.feed._io.observe(sentinel);
    } else {
        el.feed.insertAdjacentHTML("beforeend", '<div class="caught-up">You\'re all caught up</div>');
    }
    if (!state.selectMode) el.selectBtn.hidden = false;
}

function skeletonHTML(count = 4) {
  return Array.from({ length: count }, () => (
    '<div class="skeleton-slot">' +
      '<div class="skeleton-card">' +
        '<div class="skeleton meta"></div>' +
        '<div class="skeleton headline"></div>' +
        '<div class="skeleton excerpt"></div>' +
      '</div>' +
    '</div>'
  )).join("");
}

function dayHeaderHTML(g) {
    return (
        '<div class="day-header" data-day="' + esc(g.key) + '">' +
        '<span class="day-label">' + esc(g.label) + "</span>" +
        '</div>'
    );
}

function cardHTML(s) {
    const rel = relativeTime(s.published_at || s.created_at);
    const isRead = state.readIds.has(s.id);
    const isBookmarked = state.bookmarks.has(s.id);
    const isSelected = state.selectedIds.has(s.id);
    const category = s.category_name || "";
    const selectCheckbox = state.selectMode
        ? '<label class="select-wrap" style="margin-left:auto;"><input type="checkbox" class="select-cb" data-select="' + s.id + '"' + (isSelected ? " checked" : "") + ' aria-label="Select ' + esc(s.headline) + '"></label>'
        : "";
    const image = s.image_url ? '<img class="card-thumb" src="' + esc(s.image_url) + '" alt="" loading="lazy" decoding="async" width="96" height="96" onerror="this.style.display=&#39;none&#39;">' : "";
    const noteDot = '<span class="note-dot-slot" data-note-dot-for="' + s.id + '">' + (hasNote(state.notes, s.id) ? '<span class="note-dot" title="Has a note" aria-label="Has a note"></span>' : "") + "</span>";

    return (
        '<article class="card' + (isSelected ? " selected" : "") + '" data-id="' + s.id + '" role="article">' +
        '<div class="card-meta">' +
        '<span class="card-source">' + esc(s.source_name || "Unknown") + "</span>" +
        '<span class="card-divider">·</span>' +
        '<span class="card-time" title="' + (new Date(s.published_at || s.created_at).toLocaleString()) + '">' + esc(rel) + "</span>" +
        (category ? '<span class="card-divider">·</span><span class="card-category">' + esc(category) + "</span>" : "") +
        noteDot +
        selectCheckbox +
        '</div>' +
        '<div class="card-body"><div class="card-text">' +
        '<h2 class="card-headline' + (isRead ? " read" : "") + '">' +
        (isRead ? "" : '<span class="unread-dot" aria-hidden="true"></span>') +
        esc(s.headline) +
        '</h2>' +
        (s.summary_60 ? '<p class="card-excerpt">' + esc(cleanText(s.summary_60)) + "</p>" : "") +
        '</div>' + image + '</div>' +
        '<div class="card-actions">' +
        '<button class="action-btn" data-action="save" data-id="' + s.id + '" aria-label="' + (isBookmarked ? "Unsave" : "Save") + '">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 4h12v17l-6-4-6 4z"/></svg>' +
        '<span class="action-label">' + (isBookmarked ? "Saved" : "Save") + "</span></button>" +
        '<button class="action-btn" data-action="share" data-id="' + s.id + '" aria-label="Share">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="M8.6 13.5l6.8 4M15.4 6.5l-6.8 4"/></svg>' +
        '<span class="action-label">Share</span></button>' +
        '<button class="action-btn" data-action="open" data-id="' + s.id + '" aria-label="Open original">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>' +
        '<span class="action-label">Original</span></button>' +
        '<button class="action-btn" data-action="more" data-id="' + s.id + '" aria-label="More options">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="1"/><circle cx="12" cy="5" r="1"/><circle cx="12" cy="19" r="1"/></svg>' +
        '<span class="action-label">More</span></button>' +
        '</div>' +
        '</article>'
    );
>>>>>>> origin/master
}

function updateFilterCount() {
  const n = (state.topic ? 1 : 0) + state.industries.size + state.sources.size + (state.dateRange ? 1 : 0);
  el.filterCount.hidden = n === 0;
  el.filterCount.textContent = String(n);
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
  const rows = [...state.notes].sort((a, b) => (b.createdAt || "").localeCompare(a.createdAt || ""));
  el.notesList.innerHTML = rows.length ? rows.map((n) => {
    const s = state.stories.find((x) => String(x.id) === String(n.storyId));
    return `<div class="note-row">
      <a href="#story-${esc(n.storyId)}" data-action="open-note" data-id="${esc(n.storyId)}">${esc(s ? s.headline : "Story " + n.storyId)}</a>
      <span>${esc(n.text)}</span>
      <time>${esc(relativeTime(n.createdAt))}</time>
    </div>`;
  }).join("") : '<p>No notes yet. Open a story and add one.</p>';
}

/* ---------- selection ---------- */

function setSelectMode(on) {
  state.selectMode = on;
  if (!on) state.selected.clear();
  el.selectToggle.setAttribute("aria-pressed", String(on));
  el.selectionBar.hidden = !on;
  updateSelBar();
  render();
}
function toggleSelect(id) {
  if (state.selected.has(id)) state.selected.delete(id); else state.selected.add(id);
  updateSelBar();
}
function updateSelBar() {
  el.selectionCount.textContent = String(state.selected.size);
}
function selectedStories() { return state.stories.filter((s) => state.selected.has(s.id)); }

/* ---------- share / copy ---------- */

async function shareStories(list) {
  if (!list.length) return;
  const text = list.map((s) => s.headline).join("\n");
  const url = list[0].source_url || location.href;
  if (navigator.share) { try { await navigator.share({ title: list[0].headline, text, url }); return; } catch { /* fall through */ } }
  await copyText(list.map((s) => s.source_url).filter(Boolean).join("\n"));
  toast("Links copied to clipboard");
}
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); } catch { /* ignore */ }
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

/* ---------- preview ---------- */

function findStory(id) { return state.stories.find((s) => String(s.id) === String(id)); }

async function openPreview(id) {
  const s = findStory(id);
  if (!s) return;
  previewId = s.id;
  state.read.add(s.id); saveSet("bn.read", state.read);
  el.previewMeta.textContent = [s.source_name, relativeTime(s.published_at || s.created_at)].filter(Boolean).join(" · ");
  el.previewTitle.textContent = s.headline || "Untitled";
  el.previewSummary.textContent = s.summary_60 || "No summary available.";
  el.previewOpen.href = s.source_url || "#";
  el.previewSave.setAttribute("aria-pressed", state.saved.has(s.id) ? "true" : "false");
  el.previewSave.textContent = state.saved.has(s.id) ? "Saved" : "Save";
  el.previewWhy.hidden = true; el.previewBody.hidden = true; el.previewImage.hidden = true;
  renderPreviewNotes(s.id);
  if (s.image_url) {
    el.previewImage.src = s.image_url; el.previewImage.hidden = false;
    el.previewImage.onerror = () => { el.previewImage.hidden = true; };
  }
  el.previewDialog.showModal();
  markRead(id);
  try {
    const d = await api("/stories/" + encodeURIComponent(s.id));
    if (d.why_it_matters) { el.previewWhyText.textContent = d.why_it_matters; el.previewWhy.hidden = false; }
    if (d.content) { el.previewBodyText.textContent = d.content; el.previewBody.hidden = false; }
  } catch { /* enhancement only */ }
}
function markRead(id) {
  const card = el.feed.querySelector('.card[data-id="' + CSS.escape(String(id)) + '"]');
  if (card) card.dataset.read = "true";
}
function toggleSave(id) {
  if (state.saved.has(id)) state.saved.delete(id); else state.saved.add(id);
  saveSet("bn.saved", state.saved);
  render();
  el.previewSave.setAttribute("aria-pressed", state.saved.has(id) ? "true" : "false");
  el.previewSave.textContent = state.saved.has(id) ? "Saved" : "Save";
}

<<<<<<< HEAD
/* ---------- panels: financial / ops / feedback ---------- */

async function openFinancial() {
  el.financialDialog.showModal();
  el.financialList.innerHTML = '<p>Loading…</p>';
  try {
    const d = await api("/financial-events?limit=20");
    const rows = Array.isArray(d) ? d : (d.events || d.items || []);
    el.financialList.innerHTML = rows.length ? rows.map((e) => `
      <div class="event-row">
        <span>${esc(e.headline || e.title || e.name || "Event")}
          ${e.urgency ? `<span class="urgency-${esc(e.urgency)}"> · ${esc(e.urgency)}</span>` : ""}</span>
        <span>${esc(relativeTime(e.detected_at || e.created_at))}</span>
      </div>`).join("") : "<p>No financial events.</p>";
  } catch (e) { el.financialList.innerHTML = "<p>" + esc(e.message) + "</p>"; }
}
async function openOps() {
  el.opsDialog.showModal();
  el.opsList.innerHTML = '<p>Loading…</p>';
  try {
    const s = await api("/ops/status");
    const rows = [
      ["Database", s.database && s.database.ok ? "OK · " + s.database.stories_total + " stories" : "Unavailable"],
      ["Schedule", s.general && s.general.schedule],
      ["Timezone", s.general && s.general.timezone_display],
      ["Last run", s.general && s.general.last_run ? s.general.last_run.completed_at + " (" + s.general.last_run.status + ")" : "—"],
      ["Runs today (UTC)", s.general && s.general.runs_today_utc],
      ["Next run (UTC)", s.general && s.general.next_expected_utc],
      ["Financial events", s.financial ? s.financial.total_events : "—"],
    ];
    el.opsList.innerHTML = rows.filter((r) => r[1] != null).map((r) =>
      `<div class="ops-row"><dt>${esc(r[0])}</dt><dd>${esc(r[1])}</dd></div>`).join("");
  } catch (e) { el.opsList.innerHTML = "<p>" + esc(e.message) + "</p>"; }
}
function openFeedback() { el.feedbackDialog.showModal(); el.feedbackText.focus(); }
async function copyFeedback() {
  const report = [
    "Bug report - BusinessNews",
    "Time: " + new Date().toLocaleString(),
    "Page: " + location.href,
    "Theme: " + document.documentElement.getAttribute("data-theme"),
    "",
    el.feedbackText.value.trim() || "(no description)",
  ].join("\n");
  await copyText(report);
  el.feedbackDialog.close();
  toast("Report copied to clipboard");
=======
/* Keep Tab inside an open aria-modal dialog and restore focus on close. */
const DIALOG_FOCUSABLE = 'a[href], button:not([disabled]), textarea, input:not([type="hidden"]), select, [tabindex]:not([tabindex="-1"])';
function activeDialog() {
    if (el.feedbackDialog && !el.feedbackDialog.hidden) return el.feedbackDialog;
    if (el.filterPopover && !el.filterPopover.hidden) return el.filterPopover;
    return null;
}
document.addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    const box = activeDialog();
    if (!box) return;
    const nodes = [...box.querySelectorAll(DIALOG_FOCUSABLE)].filter((n) => n.getClientRects().length);
    if (!nodes.length) return;
    const first = nodes[0];
    const last = nodes[nodes.length - 1];
    if (!box.contains(document.activeElement)) { e.preventDefault(); first.focus(); return; }
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
});

function closeFeedback() {
    el.feedbackDialog.hidden = true;
    el.feedbackBackdrop.hidden = true;
    if (el.feedbackBtn) el.feedbackBtn.focus();
>>>>>>> origin/master
}

/* ---------- theme / nav ---------- */

function applyTheme(t) {
  document.documentElement.setAttribute("data-theme", t);
  const dark = t === "dark";
  el.themeToggle.setAttribute("aria-pressed", String(dark));
  el.themeToggle.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
  try { localStorage.setItem("bn.theme", t); } catch { /* ignore */ }
}
function setNav(open) {
  el.sidenav.dataset.open = String(open);
  el.navToggle.setAttribute("aria-expanded", String(open));
  el.navToggle.setAttribute("aria-label", open ? "Close topics menu" : "Open topics menu");
  el.navBackdrop.hidden = !open;
  /* Only lock the page on desktop. On mobile the drawer is an overlay and a
     stuck body-lock is exactly the "page won't scroll" failure we saw. */
  if (window.innerWidth >= 1024) document.body.style.overflow = open ? "hidden" : "";
  else document.body.style.overflow = "";
}

/* ---------- events ---------- */

el.navToggle.addEventListener("click", () => setNav(el.navToggle.getAttribute("aria-expanded") !== "true"));
el.navBackdrop.addEventListener("click", () => setNav(false));
if (el.railClose) el.railClose.addEventListener("click", () => { setNav(false); el.navToggle.focus(); });
el.themeToggle.addEventListener("click", () =>
  applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark"));

el.topicList.addEventListener("click", (e) => {
  const btn = e.target.closest(".topic-btn");
  if (!btn) return;
  const slug = btn.dataset.topic || null;
  state.topic = slug === "" ? null : slug;
  el.topicList.querySelectorAll(".topic-btn").forEach((b) =>
    b.setAttribute("aria-current", String((b.dataset.topic || null) === state.topic)));
  el.feedHeading.textContent = state.topic ? btn.querySelector("span").textContent : "Latest stories";
  if (window.innerWidth < 1024) setNav(false);
  fetchStories(true);
});

el.industryList.addEventListener("click", (e) => toggleChip(e, state.industries));
el.sourceList.addEventListener("click", (e) => toggleChip(e, state.sources));
function toggleChip(e, set) {
  const chip = e.target.closest(".chip");
  if (!chip) return;
  const v = chip.dataset.value;
  if (set.has(v)) set.delete(v); else set.add(v);
  chip.setAttribute("aria-pressed", set.has(v) ? "true" : "false");
  updateFilterCount(); fetchStories(true);
}

el.dateRangeList.addEventListener("click", (e) => {
  const chip = e.target.closest(".chip");
  if (!chip) return;
  const v = chip.dataset.range;
  state.dateRange = state.dateRange === v ? null : v;
  el.dateRangeList.querySelectorAll(".chip").forEach((c) =>
    c.setAttribute("aria-pressed", String(c.dataset.range === state.dateRange)));
  updateFilterCount(); fetchStories(true);
});

el.filtersClear.addEventListener("click", () => {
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
  updateFilterCount(); fetchStories(true);
});

el.searchInput.addEventListener("input", () => {
  el.searchClear.hidden = !el.searchInput.value;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { state.query = el.searchInput.value.trim(); fetchStories(true); }, 350);
});
el.searchClear.addEventListener("click", () => {
  el.searchInput.value = ""; el.searchClear.hidden = true; state.query = "";
  el.searchInput.focus(); fetchStories(true);
});
el.searchForm.addEventListener("submit", (e) => e.preventDefault());

el.unreadToggle.addEventListener("click", () => {
  state.unreadOnly = !state.unreadOnly;
  el.unreadToggle.setAttribute("aria-pressed", String(state.unreadOnly));
  writeUrl(); render();
});
el.savedToggle.addEventListener("click", () => {
  state.savedOnly = !state.savedOnly;
  el.savedToggle.setAttribute("aria-pressed", String(state.savedOnly));
  writeUrl(); render();
});
el.notesToggle.addEventListener("click", () => {
  state.view = state.view === "notes" ? "feed" : "notes";
  el.notesToggle.setAttribute("aria-pressed", String(state.view === "notes"));
  render();
});
el.financialToggle.addEventListener("click", openFinancial);
el.opsToggle.addEventListener("click", openOps);
el.feedbackToggle.addEventListener("click", openFeedback);

[el.sortNewest, el.sortOldest].forEach((b) => b.addEventListener("click", () => {
  state.sort = b.dataset.sort;
  el.sortNewest.setAttribute("aria-pressed", String(state.sort === "newest"));
  el.sortOldest.setAttribute("aria-pressed", String(state.sort === "oldest"));
  writeUrl(); render();
}));

el.selectToggle.addEventListener("click", () => setSelectMode(!state.selectMode));
el.selCancel.addEventListener("click", () => setSelectMode(false));
el.selSave.addEventListener("click", () => { selectedStories().forEach((s) => state.saved.add(s.id)); saveSet("bn.saved", state.saved); setSelectMode(false); });
el.selShare.addEventListener("click", () => shareStories(selectedStories()));
el.selCopy.addEventListener("click", async () => { await copyText(selectedStories().map((s) => s.source_url).filter(Boolean).join("\n")); setSelectMode(false); });

el.feed.addEventListener("click", (e) => {
  if (e.target.closest('[data-action="retry"]')) { fetchStories(true); return; }
  if (e.target.closest('[data-action="clear"]')) { el.filtersClear.click(); return; }
  const card = e.target.closest(".card");
  if (!card) return;
  const id = card.dataset.id;
  const action = e.target.closest("[data-action]");
  if (!action) { if (state.selectMode) toggleSelect(id); return; }
  const act = action.dataset.action;
  if (act === "preview") { e.preventDefault(); openPreview(id); }
  else if (act === "save") toggleSave(id);
  else if (act === "share") { const s = findStory(id); if (s) shareStories([s]); }
  else if (act === "select") { toggleSelect(id); action.checked = state.selected.has(id); }
});

el.notesList.addEventListener("click", (e) => {
  const a = e.target.closest('[data-action="open-note"]');
  if (!a) return;
  e.preventDefault();
  state.view = "feed"; el.notesToggle.setAttribute("aria-pressed", "false");
  render(); openPreview(a.dataset.id);
});

el.loadMore.addEventListener("click", () => fetchStories(false));
el.previewClose.addEventListener("click", () => el.previewDialog.close());
el.previewSave.addEventListener("click", () => { if (previewId != null) toggleSave(previewId); });
el.previewShare.addEventListener("click", () => { const s = findStory(previewId); if (s) shareStories([s]); });
el.previewCopy.addEventListener("click", () => { const s = findStory(previewId); if (s) copyText(s.source_url || location.href); });
el.previewDialog.addEventListener("close", () => render());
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
  if (e.key === "Escape" && el.navToggle.getAttribute("aria-expanded") === "true") { setNav(false); el.navToggle.focus(); return; }
  if (typing) return;
  if (e.key === "/") { e.preventDefault(); el.searchInput.focus(); }
});

/* ---------- PWA install ----------
   Android/Chrome/Edge: capture beforeinstallprompt and fire the native prompt.
   iOS Safari (and any browser without the event): show platform-specific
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
  el.installBtn.hidden = false;
}

window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  deferredPrompt = e;
  showInstallButton();
});

window.addEventListener("appinstalled", () => {
  deferredPrompt = null;
  el.installBtn.hidden = true;
  toast("BusinessNews installed");
});

function installStepsFor() {
  const ua = navigator.userAgent;
  const isiOS = /iPad|iPhone|iPod/.test(ua) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  if (isiOS) {
    return [
      "Tap the <strong>Share</strong> button in Safari (the square with an arrow).",
      "Scroll down and choose <strong>Add to Home Screen</strong>.",
      "Tap <strong>Add</strong>. BusinessNews appears on your home screen.",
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
      "Choose <strong>Install</strong>, or <strong>Add to Home screen</strong>.",
    ];
  }
  return [
    "Tap the <strong>menu</strong> (⋮) at the top right.",
    "Choose <strong>Add to Home screen</strong> or <strong>Install app</strong>.",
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
  navigator.serviceWorker.register("/assets/sw.js", { scope: "/assets/" }).catch(() => { /* SW optional */ });
}
showInstallButton();
window.matchMedia("(display-mode: standalone)").addEventListener("change", showInstallButton);

/* ---------- grouped feed, chips, reset, offline, tabs, banner, poll, shortcuts ---------- */

function dayKey(s) {
  const d = new Date(String(s.published_at || s.created_at || "").replace(" ", "T") + "Z");
  return Number.isNaN(d.getTime()) ? "" :
    d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}
function renderGrouped(rows) {
  const groups = new Map();
  rows.forEach((s) => { const k = dayKey(s); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(s); });
  return [...groups.entries()].map(([k, list]) =>
    `<section class="day-group"><p class="day-header">${esc(k)}</p>` + list.map(cardHTML).join("") + `</section>`).join("");
}

function renderChips() {
  const chips = [];
  if (state.topic) chips.push({ label: state.topic, clear: () => { state.topic = null; } });
  state.industries.forEach((v) => chips.push({ label: v, clear: () => state.industries.delete(v) }));
  state.sources.forEach((v) => chips.push({ label: v, clear: () => state.sources.delete(v) }));
  if (state.dateRange) chips.push({ label: state.dateRange, clear: () => { state.dateRange = null; } });
  if (state.query) chips.push({ label: '"' + state.query + '"', clear: () => { state.query = ""; el.searchInput.value = ""; el.searchClear.hidden = true; } });
  el.chipStrip._chips = chips;
  el.chipStrip.hidden = chips.length === 0;
  el.chipStrip.innerHTML = chips.map((c, i) =>
    `<button class="chip chip-active" type="button" data-chip="${i}">${esc(c.label)} ×</button>`).join("") +
    (chips.length ? '<button class="chip chip-clear" type="button" data-chip="clear">Clear all</button>' : "");
}
el.chipStrip.addEventListener("click", (e) => {
  const b = e.target.closest("[data-chip]");
  if (!b) return;
  if (b.dataset.chip === "clear") { el.filtersClear.click(); state.topic = null; loadFacets().catch(() => {}); fetchStories(true); return; }
  const c = (el.chipStrip._chips || [])[+b.dataset.chip];
  if (c) { c.clear(); loadFacets().catch(() => {}); fetchStories(true); }
});

function resetAll() {
  state.topic = null; state.query = ""; el.searchInput.value = ""; el.searchClear.hidden = true;
  state.dateRange = null; state.industries.clear(); state.sources.clear();
  el.feedHeading.textContent = "Latest stories";
  loadFacets().catch(() => {});
  fetchStories(true);
}
el.logoReset.addEventListener("click", resetAll);

function updateOffline() { el.offlineBanner.hidden = navigator.onLine; }
window.addEventListener("offline", updateOffline);
window.addEventListener("online", () => { updateOffline(); fetchStories(true); });
el.offlineRetry.addEventListener("click", () => fetchStories(true));
updateOffline();

el.bottomTabs.addEventListener("click", (e) => {
  const b = e.target.closest(".tab-btn");
  if (!b) return;
  const t = b.dataset.tab;
  if (t === "feed") {
    state.view = "feed";
    state.savedOnly = false;
    el.notesToggle.setAttribute("aria-pressed", "false");
    el.savedToggle.setAttribute("aria-pressed", "false");
    writeUrl(); render();
  }
  else if (t === "saved") { state.savedOnly = true; el.savedToggle.setAttribute("aria-pressed", "true"); writeUrl(); render(); }
  else if (t === "search") { el.searchInput.focus(); }
  else if (t === "menu") { setNav(el.navToggle.getAttribute("aria-expanded") !== "true"); }
});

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
  const a = document.activeElement && document.activeElement.closest ? document.activeElement.closest(".card") : null;
  return a || cards()[Math.max(0, cursor)] || null;
}
document.addEventListener("keydown", (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;
  if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === "j") { e.preventDefault(); moveCursor(1); }
  else if (e.key === "k") { e.preventDefault(); moveCursor(-1); }
  else if (e.key === "Enter") { const c = focusCard(); if (c) openPreview(c.dataset.id); }
  else if (e.key === "o") { const c = focusCard(); const s = c && findStory(c.dataset.id); if (s && s.source_url) window.open(s.source_url, "_blank", "noopener"); }
  else if (e.key === "s") { const c = focusCard(); if (c) toggleSave(c.dataset.id); }
  else if (e.key === "u") { el.unreadToggle.click(); }
  else if (ggMode) {
    ggMode = false;
    if (e.key === "f") { state.view = "feed"; render(); }
    else if (e.key === "s") { state.savedOnly = true; el.savedToggle.setAttribute("aria-pressed", "true"); writeUrl(); render(); }
  } else if (e.key === "g") { ggMode = true; setTimeout(() => { ggMode = false; }, 800); }
});

/* ---------- boot ---------- */

applyTheme(localStorage.getItem("bn.theme") ||
  (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
readUrl();
el.searchClear.hidden = !state.query;
el.sortNewest.setAttribute("aria-pressed", String(state.sort === "newest"));
el.sortOldest.setAttribute("aria-pressed", String(state.sort === "oldest"));
el.unreadToggle.setAttribute("aria-pressed", String(state.unreadOnly));
el.savedToggle.setAttribute("aria-pressed", String(state.savedOnly));
if (window.innerWidth < 1024) el.sidenav.dataset.open = "false";
fetchStories(true);