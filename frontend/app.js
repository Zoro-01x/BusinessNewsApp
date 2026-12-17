"use strict";

import {
    groupStoriesByDate, relativeTime, latestStoryLabel, fmtIST, dateKey
} from "./lib/date.mjs";
import {
    applyClientFilters,
    createDraftFilterState,
    applyDraftFilterToState,
    resetDraftFilter,
    isDraftDifferent,
    sortStories,
    applyNavSelection,
    subtopicOptions,
} from "./lib/filters.mjs";
import { parseURL, serializeURL } from "./lib/url.mjs";
import { MAX_READ_IDS, applyReadIdCap } from "./lib/storage.mjs";
import {
    createNote, addNote, notesForStory, hasNote,
    toggleNoteStatus, deleteNote, sanitizeNotes, sortNotesDesc, NOTE_TAGS,
} from "./lib/notes.mjs";

/* ---------- Config & state ---------- */
const API = (window.location.protocol === "http:" || window.location.protocol === "https:")
    ? window.location.origin
    : "http://127.0.0.1:8000";
const PAGE_SIZE = 50;

const state = {
    theme: "system",
    topic: "__ALL__",
    subtopic: [],
    source: [],
    dateRange: null,
    unreadOnly: false,
    savedOnly: false,
    search: "",
    offset: 0,
    topStoryId: null,
    loading: false,
    done: false,
    bookmarks: new Set(),
    notes: [],
    notesViewOpen: false,
    opsViewOpen: false,
    readIds: new Set(),
    stories: [],
    categories: [],
    industries: [],
    sources: [],
    cursorIndex: null,
    selectMode: false,
    selectedIds: new Set(),
    railCollapsed: false,
    offline: false,
    savedSort: "newest",
    sort: "newest",
    filterDraft: null,
    filterSheetOpen: false,
};

let debounceTimer = null;
let fetchSeq = 0;

/* ---------- DOM refs ---------- */
const el = {
    html: document.documentElement,
    themeToggle: document.getElementById("themeToggle"),
    sideRail: document.getElementById("sideRail"),
    railBackdrop: document.getElementById("railBackdrop"),
    railTopics: document.getElementById("railTopics"),
    menuBtn: document.getElementById("menuBtn"),
    topBar: document.getElementById("topBar"),
    searchBox: document.getElementById("searchBox"),
    filtersBtn: document.getElementById("filtersBtn"),
    selectBtn: document.getElementById("selectBtn"),
    filterPopover: document.getElementById("filterPopover"),
    filterBackdrop: document.getElementById("filterBackdrop"),
    popoverClose: document.getElementById("popoverClose"),
    subtopicList: document.getElementById("subtopicList"),
    sourceList: document.getElementById("sourceList"),
    unreadOnly: document.getElementById("unreadOnly"),
    savedOnly: document.getElementById("savedOnly"),
    popoverReset: document.getElementById("popoverReset"),
    popoverApply: document.getElementById("popoverApply"),
    chipStrip: document.getElementById("chipStrip"),
    clearFilters: document.getElementById("clearFilters"),
    newStoriesBtn: document.getElementById("newStoriesBtn"),
    feedbackBtn: document.getElementById("feedbackBtn"),
    feedbackDialog: document.getElementById("feedbackDialog"),
    feedbackBackdrop: document.getElementById("feedbackBackdrop"),
    feedbackText: document.getElementById("feedbackText"),
    feedbackClose: document.getElementById("feedbackClose"),
    feedbackCancel: document.getElementById("feedbackCancel"),
    feedbackCopy: document.getElementById("feedbackCopy"),
    resultCount: document.getElementById("resultCount"),
    feed: document.getElementById("feed"),
    myNotesBtn: document.getElementById("myNotesBtn"),
    notesView: document.getElementById("notesView"),
    notesList: document.getElementById("notesList"),
    notesBackBtn: document.getElementById("notesBackBtn"),
    financialAlerts: document.getElementById("financialAlerts"),
    opsBtn: document.getElementById("opsBtn"),
    opsView: document.getElementById("opsView"),
    opsList: document.getElementById("opsList"),
    opsBackBtn: document.getElementById("opsBackBtn"),
    toast: document.getElementById("toast"),
    toastTitle: document.getElementById("toastTitle"),
    toastMsg: document.getElementById("toastMsg"),
    toastUndo: document.getElementById("toastUndo"),
    previewPane: document.getElementById("previewPane"),
    previewBody: document.getElementById("previewBody"),
    previewClose: document.getElementById("previewClose"),
    previewBackdrop: document.getElementById("previewBackdrop"),
    sortNewest: document.getElementById("sortNewest"),
    sortOldest: document.getElementById("sortOldest"),
    sortControl: document.getElementById("sortControl"),
    selectionBar: document.getElementById("selectionBar"),
    selectionCount: document.getElementById("selectionCount"),
    selSave: document.getElementById("selSave"),
    selShare: document.getElementById("selShare"),
    selCopy: document.getElementById("selCopy"),
    selCancel: document.getElementById("selCancel"),
    offlineBanner: document.getElementById("offlineBanner"),
    offlineRetry: document.getElementById("offlineRetry"),
    bottomTabBar: document.getElementById("bottomTabBar"),
};

/* ---------- Theme ---------- */
function loadTheme() {
    try {
        const saved = localStorage.getItem("bn_theme");
        if (saved) state.theme = saved;
    } catch { /* ignore */ }
}

function applyTheme() {
    const theme = state.theme;
    if (theme === "system") {
        el.html.removeAttribute("data-theme");
        if (window.matchMedia("(prefers-color-scheme: dark)").matches) {
            el.html.style.colorScheme = "dark";
        } else {
            el.html.style.colorScheme = "light";
        }
    } else {
        el.html.style.colorScheme = "";
        el.html.setAttribute("data-theme", theme);
    }
    if (el.themeToggle) el.themeToggle.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
}

function toggleTheme() {
    const order = ["system", "light", "dark"];
    const idx = order.indexOf(state.theme);
    state.theme = order[(idx + 1) % order.length];
    try { localStorage.setItem("bn_theme", state.theme); } catch { /* ignore */ }
    applyTheme();
}

/* ---------- Read / saved persistence ---------- */
function loadPersistence() {
    try {
        const raw = localStorage.getItem("bn_read");
        if (raw) {
            const ids = JSON.parse(raw);
            if (Array.isArray(ids)) state.readIds = new Set(applyReadIdCap(ids));
        }
    } catch { /* ignore */ }
    try {
        const raw = localStorage.getItem("bn_bookmarks");
        if (raw) {
            const ids = JSON.parse(raw);
            if (Array.isArray(ids)) state.bookmarks = new Set(ids);
        }
    } catch { /* ignore */ }
    try {
        const raw = localStorage.getItem("bn_notes");
        if (raw) state.notes = sanitizeNotes(JSON.parse(raw));
    } catch { /* ignore */ }
    try {
        const raw = localStorage.getItem("bn_rail");
        if (raw !== null) state.railCollapsed = raw === "1";
    } catch { /* ignore */ }
}

function saveReadIds() {
    try {
        localStorage.setItem("bn_read", JSON.stringify(applyReadIdCap(state.readIds)));
    } catch { /* ignore */ }
}

function saveRailCollapse() {
    try {
        localStorage.setItem("bn_rail", state.railCollapsed ? "1" : "0");
    } catch { /* ignore */ }
}

function toggleRead(id) {
    if (state.readIds.has(id)) state.readIds.delete(id);
    else { state.readIds.add(id); saveReadIds(); }
}

function toggleBookmark(id) {
    if (state.bookmarks.has(id)) state.bookmarks.delete(id);
    else state.bookmarks.add(id);
    try { localStorage.setItem("bn_bookmarks", JSON.stringify([...state.bookmarks])); } catch { /* ignore */ }
}

/* ---------- Notes (private, localStorage bn_notes) ---------- */
function saveNotes() {
    try { localStorage.setItem("bn_notes", JSON.stringify(state.notes)); } catch { /* ignore */ }
}

function storyNotesHTML(s) {
    const notes = notesForStory(state.notes, s.id);
    let h = '<div class="story-notes" data-story-id="' + s.id + '">';
    h += '<div class="note-input-row">' +
        '<input class="note-input" type="text" maxlength="500" placeholder="Add a note..." aria-label="Add a note">' +
        '<select class="note-tag-select" aria-label="Note tag (optional)"><option value="">Tag</option>' +
        NOTE_TAGS.map(t => '<option value="' + t + '">' + t + "</option>").join("") +
        '</select>' +
        '<button class="btn btn-outline note-add-btn" type="button" data-action="note-add" data-id="' + s.id + '">Add</button>' +
        "</div>";
    for (const n of notes) {
        h += '<div class="note-row' + (n.status === "done" ? " done" : "") + '" data-note-id="' + esc(n.id) + '">' +
            '<p class="note-text">' + esc(n.note_text) + "</p>" +
            '<div class="note-meta"><span class="note-date">' + esc(n.created_date) + "</span>" +
            (n.tag ? '<span class="note-chip">' + esc(n.tag) + "</span>" : "") +
            (n.status === "done" ? '<span class="note-chip">done</span>' : "") +
            "</div>" +
            '<div class="note-actions">' +
            '<button class="note-action-btn" type="button" data-action="note-toggle" data-id="' + s.id + '" data-note-id="' + esc(n.id) + '">' + (n.status === "done" ? "Reopen" : "Done") + "</button>" +
            '<button class="note-action-btn" type="button" data-action="note-delete" data-id="' + s.id + '" data-note-id="' + esc(n.id) + '">Delete</button>' +
            "</div></div>";
    }
    return h + "</div>";
}

function refreshPreviewNotes(storyId, focusInput) {
    const s = findStory(storyId);
    if (!s || !el.previewBody) return;
    el.previewBody.innerHTML = previewHTML(s);
    if (focusInput) {
        const inp = el.previewBody.querySelector(".note-input");
        if (inp) inp.focus();
    }
}

function addNoteFromPreview(storyId, container) {
    const input = container.querySelector(".note-input");
    const text = input ? input.value.trim() : "";
    if (!text) { if (input) input.focus(); return; }
    const tagEl = container.querySelector(".note-tag-select");
    const note = createNote({ storyId, text, tag: tagEl ? tagEl.value : "" });
    if (!note) return;
    state.notes = addNote(state.notes, note);
    saveNotes();
    refreshPreviewNotes(storyId, true);
    renderCard(storyId);
    if (state.notesViewOpen) renderMyNotes(false);
    toast("Note added", "");
}

function handleNoteToggleDelete(act, action) {
    const storyId = Number(action.dataset.id);
    const noteId = action.dataset.noteId;
    if (act === "note-toggle") state.notes = toggleNoteStatus(state.notes, noteId);
    else if (act === "note-delete") state.notes = deleteNote(state.notes, noteId);
    else return false;
    saveNotes();
    renderCard(storyId);
    if (el.previewPane && !el.previewPane.hidden) refreshPreviewNotes(storyId, false);
    if (state.notesViewOpen) renderMyNotes(false);
    return true;
}

/* ---------- Helpers ---------- */
function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
}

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
    // Calendar days are IST (Asia/Kolkata), not the visitor's local timezone:
    // dateKey() formats in IST, and IST has no DST so instant arithmetic is safe
    // for stepping back whole days (same approach as groupStoriesByDate).
    const now = new Date();
    if (preset === "today") return { from: dateKey(now), to: dateKey(now) };
    if (preset === "7d" || preset === "30d") {
        const from = new Date(now.getTime() - (preset === "7d" ? 6 : 29) * 86400000);
        return { from: dateKey(from), to: dateKey(now) };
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
function render() {
    renderTopics();
    renderChips();
    renderResultCount();
    renderSubtopics();
    renderSources();
    renderFeed();
}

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
}

function emptyHTML() {
    return (
        '<div class="empty">' +
        '<h2>No stories</h2>' +
        '<p>No results match your current filters.</p>' +
        '<button class="btn-primary" id="emptyClear">Clear filters</button>' +
        '</div>'
    );
}

function renderError(msg) {
    if (!el.feed) return;
    el.feed.replaceChildren();
    el.feed.insertAdjacentHTML("beforeend",
        '<div class="empty">' +
        '<h2>Error</h2>' +
        '<p>' + esc(msg) + '</p>' +
        '<button class="btn-primary" id="errorRetry">Retry</button>' +
        '</div>'
    );
}

/* ---------- Interactions ---------- */
el.feed.addEventListener("scroll", () => {
    document.getElementById("moreMenu")?.remove();
}, { passive: true });
el.feed.addEventListener("click", e => {
    const card = e.target.closest(".card");
    if (card) {
        const id = Number(card.dataset.id);
        const cb = e.target.closest("[data-select]");
        if (cb && state.selectMode) {
            toggleStorySelection(id);
            return;
        }
        const action = e.target.closest("[data-action]");
        if (action) {
            const act = action.dataset.action;
            if (act === "save") {
                const s = findStory(id);
                const wasBookmarked = state.bookmarks.has(id);
                const wasRead = state.readIds.has(id);
                toggleBookmark(id);
                toggleRead(id);
                renderCard(id);
                const nowBookmarked = state.bookmarks.has(id);
                toast(
                    nowBookmarked ? "Saved" : "Unsaved",
                    nowBookmarked ? "Story saved" : "Story removed from saved",
                    {
                        undo: () => {
                            // Revert both bookmark and read to previous state
                            if (wasBookmarked) state.bookmarks.add(id); else state.bookmarks.delete(id);
                            if (wasRead) state.readIds.add(id); else state.readIds.delete(id);
                            saveReadIds();
                            try { localStorage.setItem("bn_bookmarks", JSON.stringify([...state.bookmarks])); } catch { /* ignore */ }
                            renderCard(id);
                            toast("Reverted", "Save undone");
                        },
                        undoMsg: "Undo",
                    }
                );
                return;
            }
            if (act === "share") { const s = findStory(id); if (s) shareStory(s); return; }
            if (act === "open") { const s = findStory(id); if (s) { if (!state.readIds.has(id)) { state.readIds.add(id); saveReadIds(); renderCard(id); } window.open(s.source_url, "_blank", "noopener"); } return; }
            if (act === "more") {
                const s = findStory(id);
                if (s) {
                    const existing = document.getElementById("moreMenu");
                    if (existing && existing.dataset.storyId === String(id)) { existing.remove(); return; }
                    openMoreMenu(s, action);
                }
                return;
            }
        }
        if (!e.target.closest("a, button")) {
            if (state.selectMode) { toggleStorySelection(id); return; }
            openPreview(id);
            return;
        }
        return;
    }
    if (e.target.id === "emptyClear") { state.topic = "__ALL__"; state.search = ""; state.offset = 0; state.done = false; updateURL({ replace: true }); el.searchBox.value = ""; fetchStories(); return; }
    if (e.target.id === "errorRetry") { state.offset = 0; state.done = false; fetchStories(); return; }
    if (e.target.id === "loadMoreBtn") { state.done = false; fetchStories(); return; }
});

function renderCard(id) {
    const card = el.feed.querySelector('.card[data-id="' + id + '"]');
    if (!card) return;
    const s = findStory(id);
    if (!s) return;
    card.outerHTML = cardHTML(s);
}

function findStory(id) {
    return state.stories.find(s => s.id === id);
}

function shareStory(story) {
    if (navigator.share) { navigator.share({ title: story.headline, url: story.source_url }); return; }
    try { navigator.clipboard.writeText(story.source_url); } catch { /* ignore */ }
}

function openMoreMenu(s, anchor) {
    const isRead = state.readIds.has(s.id);
    const isBookmarked = state.bookmarks.has(s.id);
    const html = (
        '<div class="more-menu" id="moreMenu" style="position:fixed;z-index:3300;background:var(--color-surface);border:var(--border-hairline);border-radius:var(--radius-card);box-shadow:0 8px 24px rgba(0,0,0,0.14);padding:var(--space-8);min-width:160px;">' +
        '<button class="more-item" data-action="more-toggle-read" data-id="' + s.id + '" style="display:flex;align-items:center;gap:var(--space-8);width:100%;padding:var(--space-8) var(--space-12);border:0;background:none;color:inherit;font-size:var(--scale-13);cursor:pointer;text-align:left;">' +
        '<span>' + (isRead ? "Mark unread" : "Mark read") + '</span>' +
        '</button>' +
        '<button class="more-item" data-action="more-toggle-save" data-id="' + s.id + '" style="display:flex;align-items:center;gap:var(--space-8);width:100%;padding:var(--space-8) var(--space-12);border:0;background:none;color:inherit;font-size:var(--scale-13);cursor:pointer;text-align:left;">' +
        '<span>' + (isBookmarked ? "Unsave" : "Save") + '</span>' +
        '</button>' +
        '<button class="more-item" data-action="more-copy" data-id="' + s.id + '" style="display:flex;align-items:center;gap:var(--space-8);width:100%;padding:var(--space-8) var(--space-12);border:0;background:none;color:inherit;font-size:var(--scale-13);cursor:pointer;text-align:left;">' +
        '<span>Copy link</span>' +
        '</button>' +
        '</div>'
    );
    // Remove existing
    const old = document.getElementById("moreMenu");
    if (old) old.remove();
    // Insert at end of body, then position from the anchor button, clamped to the viewport
    document.body.insertAdjacentHTML("beforeend", html);
    const menu = document.getElementById("moreMenu");
    menu.dataset.storyId = String(s.id);
    if (anchor) {
        const r = anchor.getBoundingClientRect();
        menu.style.left = "0px";
        menu.style.top = "0px";
        const mw = menu.offsetWidth;
        const mh = menu.offsetHeight;
        let left = r.right - mw;
        if (left < 8) left = 8;
        if (left + mw > window.innerWidth - 8) left = window.innerWidth - 8 - mw;
        let top = r.bottom + 4;
        if (top + mh > window.innerHeight - 8) top = Math.max(8, r.top - 4 - mh);
        menu.style.left = left + "px";
        menu.style.top = top + "px";
    }
    menu.addEventListener("click", e => {
        const item = e.target.closest("[data-action]");
        if (!item) return;
        const act = item.dataset.action;
        const id = Number(item.dataset.id);
        if (act === "more-toggle-read") { toggleRead(id); renderCard(id); document.getElementById("moreMenu")?.remove(); return; }
        if (act === "more-toggle-save") { toggleBookmark(id); renderCard(id); document.getElementById("moreMenu")?.remove(); return; }
        if (act === "more-copy") { const s2 = findStory(id); if (s2) { try { navigator.clipboard.writeText(s2.source_url); toast("Copied", "Link copied"); } catch {} } document.getElementById("moreMenu")?.remove(); return; }
        document.getElementById("moreMenu")?.remove();
    });
    // Close on click outside (ignore the More button itself)
    const closeMore = e => {
        if (anchor && (e.target === anchor || anchor.contains(e.target))) return;
        if (!e.target.closest("#moreMenu")) { menu.remove(); document.removeEventListener("click", closeMore); }
    };
    setTimeout(() => document.addEventListener("click", closeMore), 50);
}

function markAllRead() {
    state.stories.forEach(s => state.readIds.add(s.id));
    saveReadIds();
    render();
    toast("Marked all as read", state.stories.length + " stories marked read");
}

/* ---------- Toast with Undo ---------- */
let undoTimer = null;
let pendingUndo = null; // { fn, msg }

function toast(title, msg, { undo = null, undoMsg = "Undo" } = {}) {
    clearTimeout(undoTimer);
    el.toastTitle.textContent = esc(title || "");
    el.toastMsg.textContent = esc(msg || "");
    el.toastUndo.textContent = undoMsg;
    el.toastUndo.hidden = !undo;
    pendingUndo = undo || null;
    el.toast.classList.add("show");

    if (undo) {
        undoTimer = setTimeout(() => {
            el.toast.classList.remove("show");
            pendingUndo = null;
        }, 4000);
    } else {
        undoTimer = setTimeout(() => el.toast.classList.remove("show"), 3400);
    }
}

el.toastUndo.addEventListener("click", () => {
    clearTimeout(undoTimer);
    el.toast.classList.remove("show");
    if (pendingUndo) { pendingUndo.fn(); pendingUndo = null; }
});

/* ---------- Preview pane / drawer ---------- */
let previewPushed = false;
let suppressNextPopstate = false;

function closePreview() {
    el.previewPane.hidden = true;
    el.previewBackdrop.hidden = true;
    document.body.style.overflow = "";
    if (previewPushed) {
        previewPushed = false;
        suppressNextPopstate = true;
        history.back();
    }
}

function previewHTML(s) {
    const date = new Date(s.published_at || s.created_at);
    const rel = relativeTime(s.published_at || s.created_at);
    const category = s.category_name || "";
    const isSaved = state.bookmarks.has(s.id);
    const isRead = state.readIds.has(s.id);

    return (
        '<div class="preview-meta">' +
        '<span class="preview-source">' + esc(s.source_name || "Unknown") + "</span>" +
        '<span class="preview-divider">·</span>' +
        '<span class="preview-time" title="' + (date ? date.toLocaleString() : "") + '">' + esc(rel) + "</span>" +
        (category ? '<span class="preview-divider">·</span><span class="preview-category">' + esc(category) + "</span>" : "") +
        '</div>' +
        '<h1 class="preview-headline">' + esc(s.headline) + '</h1>' +
        (s.summary_60 ? '<div class="preview-summary">' + esc(cleanText(s.summary_60)) + "</div>" : '<div class="preview-summary">No summary available for this story.</div>') +
        '<div class="preview-actions">' +
        '<button class="action-btn" data-action="preview-save" data-id="' + s.id + '" aria-label="' + (isSaved ? "Unsave" : "Save") + '">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 4h12v17l-6-4-6 4z"/></svg>' +
        '<span class="action-label">' + (isSaved ? "Saved" : "Save") + "</span></button>" +
        '<button class="action-btn" data-action="preview-share" data-id="' + s.id + '" aria-label="Share">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="M8.6 13.5l6.8 4M15.4 6.5l-6.8 4"/></svg>' +
        '<span class="action-label">Share</span></button>' +
        '<button class="btn-open-original" data-action="preview-open" data-id="' + s.id + '">Open original</button>' +
        '</div>' +
        '<div class="preview-read-state" style="font-size:' + varScale(12) + '; color:' + varColor("secondary") + '; margin-top:var(--space-8);">' +
        (isRead ? "Marked as read" : "Unread") +
        '</div>' +
        storyNotesHTML(s)
    );
}

function varScale(name) { return "var(" + name + ")"; }
function varColor(name) { return "var(" + name + ")"; }

async function openPreview(id) {
    const s = findStory(id);
    if (!s) return;
    const wasHidden = el.previewPane.hidden;
    // Opening a story counts as reading it: clear its unread dot now.
    if (!state.readIds.has(id)) {
        state.readIds.add(id);
        saveReadIds();
        renderCard(id);
    }
    el.previewBody.innerHTML = previewHTML(s);
    el.previewPane.hidden = false;
    el.previewBackdrop.hidden = false;
    document.body.style.overflow = "hidden";
    // One history entry per open, so Back closes the story and returns to
    // the feed at the same scroll position instead of leaving the app.
    if (wasHidden) {
        history.pushState({ preview: id }, "", location.href);
        previewPushed = true;
    }

    // Lazy-fetch full story detail in the background; never block the pane
    try {
        const detail = await api("/stories/" + id);
        if (detail.summary_60 && detail.summary_60 !== s.summary_60) {
            // Update summary if more detail is available
            el.previewBody.querySelector(".preview-summary").textContent = cleanText(detail.summary_60);
        }
        // Merge any new fields into local story object
        Object.assign(s, detail);
    } catch { /* pane already shows list data; detail fetch failed silently */ }
}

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
}

if (el.feedbackBtn) {
    el.feedbackBtn.addEventListener("click", () => {
        el.feedbackDialog.hidden = false;
        el.feedbackBackdrop.hidden = false;
        el.feedbackText.focus();
    });
}
if (el.feedbackClose) el.feedbackClose.addEventListener("click", closeFeedback);
if (el.feedbackCancel) el.feedbackCancel.addEventListener("click", closeFeedback);
if (el.feedbackBackdrop) el.feedbackBackdrop.addEventListener("click", closeFeedback);
if (el.feedbackCopy) {
    el.feedbackCopy.addEventListener("click", async () => {
        const report = [
            "Bug report - BusinessNews",
            "Time: " + new Date().toLocaleString(),
            "Page: " + location.href,
            "Device: " + navigator.userAgent,
            "Topic: " + state.topic + " | Subtopic: " + asList(state.subtopic).join(",") + " | Search: " + state.search,
            "",
            el.feedbackText.value.trim() || "(describe the problem)",
        ].join("\n");
        try { await navigator.clipboard.writeText(report); }
        catch { el.feedbackText.select(); document.execCommand("copy"); }
        closeFeedback();
        toast("Report copied", "Paste it to us on WhatsApp or email");
    });
}

el.previewClose.addEventListener("click", closePreview);
el.previewBackdrop.addEventListener("click", closePreview);

el.previewPane.addEventListener("click", e => {
    const action = e.target.closest("[data-action]");
    if (!action) return;
    const act = action.dataset.action;
    const id = Number(action.dataset.id);
    if (act === "note-add") {
        const box = action.closest(".story-notes");
        if (box) addNoteFromPreview(id, box);
        return;
    }
    if (act === "note-toggle" || act === "note-delete") { handleNoteToggleDelete(act, action); return; }
    if (act === "preview-save") {
        const s = findStory(id);
        const wasBookmarked = state.bookmarks.has(id);
        const wasRead = state.readIds.has(id);
        toggleBookmark(id);
        const nowBookmarked = state.bookmarks.has(id);
        action.querySelector(".action-label").textContent = nowBookmarked ? "Saved" : "Save";
        toast(
            nowBookmarked ? "Saved" : "Unsaved",
            nowBookmarked ? "Story saved" : "Story removed from saved",
            {
                undo: () => {
                    if (wasBookmarked) state.bookmarks.add(id); else state.bookmarks.delete(id);
                    if (wasRead) state.readIds.add(id); else state.readIds.delete(id);
                    saveReadIds();
                    try { localStorage.setItem("bn_bookmarks", JSON.stringify([...state.bookmarks])); } catch { /* ignore */ }
                    action.querySelector(".action-label").textContent = wasBookmarked ? "Saved" : "Save";
                    toast("Reverted", "Save undone");
                },
                undoMsg: "Undo",
            }
        );
        return;
    }
    if (act === "preview-share") { const s = findStory(id); if (s) shareStory(s); return; }
    if (act === "preview-open") { const s = findStory(id); if (s) window.open(s.source_url, "_blank", "noopener"); return; }
});

el.previewPane.addEventListener("keydown", e => {
    if (e.key !== "Enter" || !e.target.classList || !e.target.classList.contains("note-input")) return;
    const box = e.target.closest(".story-notes");
    if (!box) return;
    const storyId = Number(box.dataset.storyId);
    if (storyId) addNoteFromPreview(storyId, box);
});

/* ---------- My Notes view ---------- */
const noteTitleCache = new Map();

async function hydrateNoteTitles() {
    const missing = [...new Set(state.notes.map(n => n.story_id))].filter(id => !findStory(id) && !noteTitleCache.has(id));
    if (!missing.length) return;
    await Promise.allSettled(missing.map(async id => {
        try {
            const d = await api("/stories/" + id);
            if (d && d.headline) noteTitleCache.set(id, d.headline);
        } catch { /* row keeps Story #id fallback */ }
    }));
}

function myNoteRowHTML(n) {
    const story = findStory(n.story_id);
    const title = story ? story.headline : (noteTitleCache.get(n.story_id) || ("Story #" + n.story_id));
    return '<article class="my-note-row' + (n.status === "done" ? " done" : "") + '" data-action="note-open" data-id="' + n.story_id + '" data-note-id="' + esc(n.id) + '" tabindex="0" role="button" aria-label="Open story: ' + esc(title) + '">' +
        '<p class="my-note-title">' + esc(title) + "</p>" +
        '<p class="note-text">' + esc(n.note_text) + "</p>" +
        '<div class="note-meta"><span class="note-date">' + esc(n.created_date) + "</span>" +
        (n.tag ? '<span class="note-chip">' + esc(n.tag) + "</span>" : "") +
        (n.status === "done" ? '<span class="note-chip">done</span>' : "") +
        "</div>" +
        '<div class="note-actions">' +
        '<button class="note-action-btn" type="button" data-action="note-toggle" data-id="' + n.story_id + '" data-note-id="' + esc(n.id) + '">' + (n.status === "done" ? "Reopen" : "Done") + "</button>" +
        '<button class="note-action-btn" type="button" data-action="note-delete" data-id="' + n.story_id + '" data-note-id="' + esc(n.id) + '">Delete</button>' +
        "</div></article>";
}

async function renderMyNotes(hydrate = true) {
    if (!el.notesList) return;
    const list = sortNotesDesc(state.notes);
    el.notesList.innerHTML = list.length
        ? list.map(myNoteRowHTML).join("")
        : '<div class="empty"><h2>No notes yet</h2><p>Open a story and add a note. It will appear here.</p></div>';
    if (hydrate) {
        await hydrateNoteTitles();
        if (state.notesViewOpen) renderMyNotes(false);
    }
}

function setNotesView(open) {
    state.notesViewOpen = open;
    if (el.notesView) el.notesView.hidden = !open;
    if (el.feed) el.feed.hidden = open;
    if (el.chipStrip) el.chipStrip.hidden = open;
    if (el.myNotesBtn) el.myNotesBtn.setAttribute("aria-pressed", open ? "true" : "false");
    if (open) renderMyNotes(true);
}

async function openStoryById(id) {
    let s = findStory(id);
    if (!s) {
        try {
            const d = await api("/stories/" + id);
            if (d) { state.stories.push(d); s = d; }
        } catch { toast("Could not open story", "Story unavailable"); return; }
    }
    if (!s) return;
    setNotesView(false);
    openPreview(id);
}

if (el.myNotesBtn) el.myNotesBtn.addEventListener("click", () => setNotesView(!state.notesViewOpen));
if (el.notesBackBtn) el.notesBackBtn.addEventListener("click", () => setNotesView(false));
if (el.notesList) {
    el.notesList.addEventListener("click", e => {
        const action = e.target.closest("[data-action]");
        if (!action) return;
        const act = action.dataset.action;
        if (act === "note-toggle" || act === "note-delete") { handleNoteToggleDelete(act, action); return; }
        if (act === "note-open") openStoryById(Number(action.dataset.id));
    });
    el.notesList.addEventListener("keydown", e => {
        if (e.key !== "Enter") return;
        const row = e.target.closest ? e.target.closest(".my-note-row") : null;
        if (row && e.target === row) openStoryById(Number(row.dataset.id));
    });
}

/* ---------- Financial alerts + ops status ---------- */
let lastFinSeenId = 0;
try { lastFinSeenId = Number(localStorage.getItem("bn_fin_seen") || 0) || 0; } catch { /* ignore */ }

async function refreshFinancialAlerts() {
    if (!el.financialAlerts) return;
    try {
        const data = await api("/financial-events?limit=20");
        const list = Array.isArray(data) ? data : [];
        const urgent = list.filter(e => e.urgency === "CRITICAL" || e.urgency === "HIGH");
        if (!urgent.length) { el.financialAlerts.hidden = true; return; }
        const maxId = Math.max(...urgent.map(e => Number(e.id) || 0));
        if (lastFinSeenId === 0) {
            lastFinSeenId = maxId;
            try { localStorage.setItem("bn_fin_seen", String(lastFinSeenId)); } catch { /* ignore */ }
        } else if (maxId > lastFinSeenId && "Notification" in window && Notification.permission === "granted") {
            for (const e of urgent) {
                if (Number(e.id) > lastFinSeenId && e.urgency === "CRITICAL") {
                    new Notification(e.headline || "Financial alert", { body: [e.ticker, e.company_name].filter(Boolean).join(" · ") });
                }
            }
            lastFinSeenId = maxId;
            try { localStorage.setItem("bn_fin_seen", String(lastFinSeenId)); } catch { /* ignore */ }
        }
        const notifyBtn = ("Notification" in window && Notification.permission === "default")
            ? '<button class="btn btn-outline" type="button" id="finNotifyBtn">Enable notifications</button>' : "";
        el.financialAlerts.innerHTML =
            '<div class="financial-alerts-head"><h3>Financial alerts</h3>' + notifyBtn + "</div>" +
            urgent.slice(0, 5).map(e =>
                '<a class="financial-alert-item" href="' + esc(e.source_url || "#") + '" target="_blank" rel="noopener">' +
                '<span class="financial-alert-text">' + esc(e.headline || "") + "</span>" +
                '<span class="financial-alert-meta">' + esc(e.urgency || "") +
                (e.ticker ? " · " + esc(e.ticker) : "") +
                " · " + esc(e.source || "") +
                " · " + esc(fmtIST(e.detected_at || e.published_at)) +
                "</span></a>"
            ).join("");
        el.financialAlerts.hidden = false;
    } catch { /* alerts are best-effort; feed still works */ }
}

function setOpsView(open) {
    state.opsViewOpen = open;
    if (open && state.notesViewOpen) setNotesView(false);
    if (el.opsView) el.opsView.hidden = !open;
    if (el.feed) el.feed.hidden = open;
    if (el.chipStrip) el.chipStrip.hidden = open;
    if (el.financialAlerts && open) el.financialAlerts.hidden = true;
    if (el.myNotesBtn && open) el.myNotesBtn.setAttribute("aria-pressed", "false");
    if (el.opsBtn) el.opsBtn.setAttribute("aria-pressed", open ? "true" : "false");
    if (open) renderOps();
}

async function renderOps() {
    if (!el.opsList) return;
    try {
        const s = await api("/ops/status");
        const g = s.general || {};
        const f = s.financial || {};
        const lr = g.last_run || {};
        const row = (label, value) =>
            '<div class="my-note-row"><p class="my-note-title">' + esc(label) + '</p><p class="note-text">' + esc(String(value == null ? "—" : value)) + "</p></div>";
        el.opsList.innerHTML =
            row("Database", s.database && s.database.ok ? "OK · " + s.database.stories_total + " stories" : "Unavailable") +
            row("General news schedule", g.schedule || "—") +
            row("Last general run (IST)", fmtIST(lr.completed_at || lr.started_at) || "—") +
            row("Last run status", (lr.status || "—") + " · processed " + (lr.articles_processed == null ? "—" : lr.articles_processed) + (g.overdue ? " · OVERDUE" : "")) +
            row("Last completed run (IST)", fmtIST((g.latest_completed_run || g.last_successful_run || {}).completed_at) || "—") +
            row("Last partial run (IST)", fmtIST((g.latest_partial_run || {}).completed_at) || "none") +
            row("Planned executions today (UTC)", g.runs_today_utc == null ? "—" : g.runs_today_utc) +
            row("Next expected (IST)", fmtIST(g.next_expected_utc) || "—") +
            row("Financial events stored", f.total_events == null ? "—" : f.total_events) +
            row("Financial by priority", Object.entries(f.by_urgency || {}).map(([k, v]) => k + ": " + v).join(", ") || "none yet") +
            row("Latest financial detection (IST)", fmtIST(f.latest_detected_at) || "none yet") +
            row("Financial sources configured", (f.configured_sources || []).join(", ") || "—");
    } catch {
        el.opsList.innerHTML = '<div class="empty"><h2>Status unavailable</h2><p>Could not load system status.</p></div>';
    }
}

if (el.opsBtn) el.opsBtn.addEventListener("click", () => setOpsView(!state.opsViewOpen));
if (el.opsBackBtn) el.opsBackBtn.addEventListener("click", () => setOpsView(false));
if (el.financialAlerts) {
    el.financialAlerts.addEventListener("click", e => {
        if (e.target && e.target.id === "finNotifyBtn" && "Notification" in window) {
            Notification.requestPermission().then(() => refreshFinancialAlerts());
        }
    });
}

/* ---------- Selection mode ---------- */
function enterSelectMode() {
    state.selectMode = true;
    state.selectedIds = new Set();
    el.selectBtn.hidden = true;
    el.filtersBtn.hidden = true;
    el.selectionBar.hidden = false;
    el.selectionCount.textContent = "0";
    document.body.classList.add("select-mode");
    render();
}

function exitSelectMode() {
    state.selectMode = false;
    state.selectedIds = new Set();
    el.selectBtn.hidden = false;
    el.filtersBtn.hidden = false;
    el.selectionBar.hidden = true;
    document.body.classList.remove("select-mode");
    render();
}

function toggleStorySelection(id) {
    if (state.selectedIds.has(id)) state.selectedIds.delete(id);
    else state.selectedIds.add(id);
    updateSelectionBar();
    renderCard(id);
}

function updateSelectionBar() {
    const n = state.selectedIds.size;
    el.selectionCount.textContent = String(n);
    el.selSave.disabled = n === 0;
    el.selShare.disabled = n === 0;
    el.selCopy.disabled = n === 0;
}

function getSelectedStories() {
    return state.stories.filter(s => state.selectedIds.has(s.id));
}

el.selectBtn.addEventListener("click", enterSelectMode);
el.selCancel.addEventListener("click", exitSelectMode);

el.selSave.addEventListener("click", () => {
    const stories = getSelectedStories();
    let saved = 0;
    for (const s of stories) {
        if (!state.bookmarks.has(s.id)) { toggleBookmark(s.id); saved++; }
    }
    toast("Saved", saved + " story" + (saved !== 1 ? "s" : "") + " saved");
    exitSelectMode();
});

el.selShare.addEventListener("click", () => {
    const stories = getSelectedStories();
    const links = stories.map(s => s.source_url).join("\n");
    if (navigator.share) { navigator.share({ title: stories.length + " stories", text: links }); return; }
    try { navigator.clipboard.writeText(links); toast("Copied", links.length + " chars copied"); } catch { /* ignore */ }
    exitSelectMode();
});

el.selCopy.addEventListener("click", () => {
    const stories = getSelectedStories();
    const links = stories.map(s => s.source_url).join("\n");
    try { navigator.clipboard.writeText(links); toast("Copied", stories.length + " link" + (stories.length !== 1 ? "s" : "") + " copied"); } catch { /* ignore */ }
    exitSelectMode();
});

/* ---------- Search ---------- */
el.searchBox.addEventListener("input", () => {
    clearTimeout(debounceTimer);
    state.search = el.searchBox.value.trim();
    // One character is too little to search on (the server would return
    // near-everything). Show a prompt and clear stale results instead of
    // silently keeping the previous query's feed; ++fetchSeq also
    // invalidates any older in-flight response.
    if (state.search.length === 1) {
        ++fetchSeq;
        state.loading = false;
        state.offset = 0;
        state.done = true;
        state.stories = [];
        updateURL({ replace: true });
        el.feed.innerHTML =
            '<div class="empty"><h2>Keep typing</h2>' +
            "<p>Enter at least 2 characters to search.</p></div>";
        return;
    }
    debounceTimer = setTimeout(() => {
        state.offset = 0;
        state.done = false;
        updateURL({ replace: true });
        fetchStories();
    }, 250);
});

/* ---------- Filters ---------- */
el.popoverClose.addEventListener("click", () => closeFilterSheet());

/* ---------- Filter sheet (mobile) / popover (desktop) ---------- */
function setInert(inert) {
    // Whole top bar (logo, search, filters, result count, sort) goes inert too
    const inertTargets = [el.sideRail, el.feed, el.bottomTabBar, el.topBar];
    inertTargets.forEach(el => {
        if (el) {
            if (inert) el.setAttribute("inert", "");
            else el.removeAttribute("inert");
        }
    });
}

function lockBodyScroll() {
    const scrollY = window.scrollY;
    document.body.style.top = `-${scrollY}px`;
    document.body.classList.add("filter-open");
    document.body.dataset.scrollY = scrollY;
}

function unlockBodyScroll() {
    const scrollY = parseInt(document.body.dataset.scrollY || "0", 10);
    document.body.classList.remove("filter-open");
    document.body.style.top = "";
    window.scrollTo(0, scrollY);
}

function asList(value) {
    if (Array.isArray(value)) return [...value];
    return value ? [value] : [];
}

function renderFilterOptions() {
    // Sync radio buttons and checkboxes to draft state (if sheet open) or applied state
    if (el.unreadOnly) el.unreadOnly.checked = state.filterSheetOpen ? state.filterDraft.unreadOnly : state.unreadOnly;
    if (el.savedOnly) el.savedOnly.checked = state.filterSheetOpen ? state.filterDraft.savedOnly : state.savedOnly;

    // Sync subtopic checkboxes (multi-select; value "" is All subtopics)
    if (el.subtopicList) {
        const selected = asList(state.filterSheetOpen ? state.filterDraft.subtopic : state.subtopic);
        el.subtopicList.querySelectorAll('input[name="subtopic"]').forEach(r => {
            r.checked = r.value === "" ? selected.length === 0 : selected.includes(r.value);
        });
    }
    // Sync source checkboxes (multi-select)
    if (el.sourceList) {
        const selectedSources = asList(state.filterSheetOpen ? state.filterDraft.source : state.source);
        el.sourceList.querySelectorAll('input[name="source"]').forEach(r => {
            r.checked = selectedSources.includes(r.value);
        });
    }
    // Sync date range radios
    const dateRadios = document.querySelectorAll('input[name="dateRange"]');
    dateRadios.forEach(r => {
        r.checked = r.value === (state.filterSheetOpen ? state.filterDraft.dateRange : state.dateRange);
    });
}

function openFilterSheet() {
    // Both form factors edit a draft copy; nothing applies until Apply.
    // Closing (X, Esc, backdrop) discards the draft - one behaviour to
    // learn, on desktop and mobile alike.
    state.filterSheetOpen = true;
    renderFilterOptions();
    el.filterPopover.hidden = false;
    if (el.filterBackdrop) el.filterBackdrop.hidden = false;
    if (window.innerWidth <= 767) {
        el.filterPopover.setAttribute("aria-modal", "true");
        setInert(true);
        lockBodyScroll();
        const firstFocusable = el.filterPopover.querySelector("button, input, [href]");
        if (firstFocusable) firstFocusable.focus();
    }
}

function closeFilterSheet() {
    if (state.filterSheetOpen) {
        // Mobile: discard draft, close sheet
        state.filterDraft = createDraftFilterState();
        state.filterDraft.source = asList(state.source);
        state.filterDraft.subtopic = asList(state.subtopic);
        state.filterDraft.unreadOnly = state.unreadOnly;
        state.filterDraft.savedOnly = state.savedOnly;
        state.filterDraft.dateRange = state.dateRange;
        state.filterSheetOpen = false;
    }
    el.filterPopover.hidden = true;
    if (el.filterBackdrop) el.filterBackdrop.hidden = true;
    el.filterPopover.removeAttribute("aria-modal");
    setInert(false);
    unlockBodyScroll();
    // Return focus to Filters button
    if (el.filtersBtn) el.filtersBtn.focus();
}

function applyFilterDraft() {
    if (!state.filterSheetOpen) return;
    state.source = asList(state.filterDraft.source);
    state.subtopic = asList(state.filterDraft.subtopic);
    state.unreadOnly = state.filterDraft.unreadOnly;
    state.savedOnly = state.filterDraft.savedOnly;
    state.dateRange = state.filterDraft.dateRange;
    state.filterSheetOpen = false;
    el.filterPopover.hidden = true;
    if (el.filterBackdrop) el.filterBackdrop.hidden = true;
    el.filterPopover.removeAttribute("aria-modal");
    setInert(false);
    unlockBodyScroll();
    // Return focus to Filters button
    if (el.filtersBtn) el.filtersBtn.focus();
    state.offset = 0;
    state.done = false;
    updateURL({ replace: false });
    fetchStories();
}

function resetFilterDraft() {
    if (!state.filterSheetOpen) return;
    // True clear of the choices in the panel (all null/false). Nothing is
    // applied until Apply; closing without Apply keeps current filters.
    state.filterDraft = createDraftFilterState();
    renderFilterOptions();
}

// Keyboard: Esc closes sheet/popover (discard draft on mobile)
function handleFilterKeydown(e) {
    if (e.key === "Escape" && el.filterPopover && !el.filterPopover.hidden) {
        e.preventDefault();
        closeFilterSheet();
    }
}
document.addEventListener("keydown", handleFilterKeydown);

// Backdrop tap closes sheet/popover (discards the draft)
if (el.filterBackdrop) {
    el.filterBackdrop.addEventListener("click", () => closeFilterSheet());
}

// Filters button: open sheet on mobile, popover on desktop
el.filtersBtn.addEventListener("click", () => {
    if (el.filterPopover.hidden) {
        openFilterSheet();
    } else {
        closeFilterSheet();
    }
});

// Reset button: clears the choices in the panel (both form factors).
// Tap Apply afterwards to make the cleared state take effect.
el.popoverReset.addEventListener("click", () => {
    resetFilterDraft();
});

// Apply button: commits the draft, closes, and refetches (both form factors)
el.popoverApply.addEventListener("click", () => {
    applyFilterDraft();
});

/* ---------- Sort control ---------- */
el.sortNewest.addEventListener("click", () => {
    if (state.sort !== "newest") {
        state.sort = "newest";
        el.sortNewest.setAttribute("aria-pressed", "true");
        el.sortOldest.setAttribute("aria-pressed", "false");
        state.offset = 0;
        state.done = false;
        updateURL({ replace: false });
        render();
    }
});

el.sortOldest.addEventListener("click", () => {
    if (state.sort !== "oldest") {
        state.sort = "oldest";
        el.sortNewest.setAttribute("aria-pressed", "false");
        el.sortOldest.setAttribute("aria-pressed", "true");
        state.offset = 0;
        state.done = false;
        updateURL({ replace: false });
        render();
    }
});

/* ---------- URL sync ---------- */

function renderSubtopics() {
    if (!el.subtopicList) return;
    // Multi-select checkboxes over the full subcategory list from
    // GET /industries (name + story count per slug), falling back to the
    // loaded stories until it arrives. "All subtopics" clears the list.
    el.subtopicList.replaceChildren();
    const allLabel = document.createElement("label");
    allLabel.className = "filter-option";
    allLabel.innerHTML = '<input type="checkbox" name="subtopic" value="">All subtopics';
    const allInput = allLabel.querySelector("input");
    allInput.addEventListener("change", () => {
        if (!allInput.checked) return;
        if (state.filterSheetOpen) state.filterDraft.subtopic = [];
        else state.subtopic = [];
        renderFilterOptions();
    });
    el.subtopicList.appendChild(allLabel);
    for (const opt of subtopicOptions(state.industries, state.stories)) {
        const label = document.createElement("label");
        label.className = "filter-option";
        const input = document.createElement("input");
        input.type = "checkbox";
        input.name = "subtopic";
        input.value = opt.slug;
        label.appendChild(input);
        label.appendChild(document.createTextNode(opt.name));
        if (opt.count != null) {
            const count = document.createElement("span");
            count.className = "filter-count";
            count.textContent = opt.count;
            label.appendChild(count);
        }
        input.addEventListener("change", () => {
            const target = state.filterSheetOpen ? state.filterDraft : state;
            const current = asList(target.subtopic);
            target.subtopic = input.checked ? [...current, opt.slug] : current.filter(s => s !== opt.slug);
            renderFilterOptions();
        });
        el.subtopicList.appendChild(label);
    }
}

function renderSources() {
    if (!el.sourceList) return;
    const set = new Set();
    const fromConfig = (state.sources || [])
        .filter(x => x && x.name && x.enabled !== 0 && x.enabled !== false)
        .map(x => x.name);
    if (fromConfig.length) fromConfig.forEach(n => set.add(n));
    else for (const s of state.stories) { if (s.source_name) set.add(s.source_name); }
    el.sourceList.replaceChildren();
    for (const name of [...set].sort()) {
        const label = document.createElement("label");
        label.className = "filter-option";
        const input = document.createElement("input");
        input.type = "checkbox";
        input.name = "source";
        input.value = name;
        label.appendChild(input);
        label.appendChild(document.createTextNode(name));
        input.addEventListener("change", () => {
            const target = state.filterSheetOpen ? state.filterDraft : state;
            const current = asList(target.source);
            target.source = input.checked ? [...current, name] : current.filter(s => s !== name);
            renderFilterOptions();
        });
        el.sourceList.appendChild(label);
    }
}

/* ---------- Date range radio handlers ---------- */
const dateRadios = document.querySelectorAll('input[name="dateRange"]');
dateRadios.forEach(r => {
    r.addEventListener("click", () => {
        if (state.filterSheetOpen) state.filterDraft.dateRange = r.value;
        else state.dateRange = r.value;
    });
});

    // Unread / saved checkboxes
    if (el.unreadOnly) {
        el.unreadOnly.addEventListener("change", () => {
            if (state.filterSheetOpen) state.filterDraft.unreadOnly = el.unreadOnly.checked;
            else state.unreadOnly = el.unreadOnly.checked;
        });
    }
    if (el.savedOnly) {
        el.savedOnly.addEventListener("change", () => {
            if (state.filterSheetOpen) state.filterDraft.savedOnly = el.savedOnly.checked;
            else state.savedOnly = el.savedOnly.checked;
        });
    }

/* ---------- URL sync ---------- */
function updateURL({ replace } = { replace: false }) {
    const params = new URLSearchParams(window.location.search);
    if (state.topic && state.topic !== "__ALL__") params.set("topic", state.topic);
    else params.delete("topic");
    if (state.search) params.set("q", state.search);
    else params.delete("q");
    if (asList(state.subtopic).length) params.set("subtopic", asList(state.subtopic).join(","));
    else params.delete("subtopic");
    if (asList(state.source).length) params.set("source", asList(state.source).join(","));
    else params.delete("source");
    if (state.unreadOnly) params.set("unread", "1");
    else params.delete("unread");
    if (state.savedOnly) params.set("saved", "1");
    else params.delete("saved");
    if (state.sort && state.sort !== "newest") params.set("sort", state.sort);
    else params.delete("sort");
    if (state.dateRange === "today" || state.dateRange === "7d" || state.dateRange === "30d") params.set("date", state.dateRange);
    else params.delete("date");
    const url = window.location.pathname + "?" + params.toString();
    if (replace) window.history.replaceState({}, "", url);
    else window.history.pushState({}, "", url);
}

function parseURLFromString(search) {
    const parsed = parseURL(search);
    state.topic = parsed.topic || "__ALL__";
    state.search = parsed.search || "";
    state.subtopic = asList(parsed.subtopic);
    state.source = asList(parsed.source);
    state.unreadOnly = !!parsed.unreadOnly;
    state.savedOnly = !!parsed.savedOnly;
    state.sort = parsed.sort || "newest";
    state.dateRange = parsed.dateRange || null;
    if (el.searchBox) el.searchBox.value = state.search;
}

window.addEventListener("popstate", () => {
    if (suppressNextPopstate) { suppressNextPopstate = false; return; }
    if (el.previewPane && !el.previewPane.hidden) {
        previewPushed = false;
        closePreview();
        return;
    }
    parseURLFromString(window.location.search);
    state.offset = 0;
    state.done = false;
    fetchStories();
});

/* ---------- Keyboard shortcuts ---------- */
function getVisibleStoryElements() {
    return [...el.feed.querySelectorAll(".card")];
}

function getCursorStoryId() {
    if (state.cursorIndex == null) return null;
    const cards = getVisibleStoryElements();
    if (state.cursorIndex < 0 || state.cursorIndex >= cards.length) return null;
    return Number(cards[state.cursorIndex].dataset.id);
}

function setCursor(index) {
    const cards = getVisibleStoryElements();
    if (cards.length === 0) { state.cursorIndex = null; return; }
    state.cursorIndex = Math.max(0, Math.min(index, cards.length - 1));
    const id = getCursorStoryId();
    if (id) {
        const card = el.feed.querySelector('.card[data-id="' + id + '"]');
        if (card) {
            card.scrollIntoView({ behavior: "smooth", block: "center" });
            card.focus();
        }
    }
}

function clearCursor() {
    state.cursorIndex = null;
}

let ggMode = false;
let ggTimer = null;

document.addEventListener("keydown", e => {
    // Don't shortcut when typing in an input
    if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA" || e.target.isContentEditable) return;

    if (e.key === "Escape") {
        if (el.feedbackDialog && !el.feedbackDialog.hidden) {
            closeFeedback();
            return;
        }
        if (el.filterPopover && !el.filterPopover.hidden) {
            closeFilterSheet();
            return;
        }
        if (document.getElementById("moreMenu")) {
            document.getElementById("moreMenu").remove();
            return;
        }
        if (el.previewPane && !el.previewPane.hidden) {
            closePreview();
            return;
        }
        clearCursor();
        return;
    }

    if (e.key === "/") { el.searchBox.focus(); return; }

    if (e.key === "?") {
        toast("Keyboard shortcuts", "j/k next/prev · Enter open preview · o original · s save · u unread · / search · Esc close", { undo: null });
        return;
    }

    // g then f/s sequence
    if (ggMode) {
        clearTimeout(ggTimer);
        ggMode = false;
        if (e.key === "f") { applyNav("feed"); return; }
        if (e.key === "s") { applyNav("saved"); return; }
        return;
    }
    if (e.key === "g") {
        ggMode = true;
        ggTimer = setTimeout(() => { ggMode = false; }, 1000);
        return;
    }

    const cards = getVisibleStoryElements();
    if (cards.length === 0) return;

    if (e.key === "j" || e.key === "ArrowDown") {
        e.preventDefault();
        const next = state.cursorIndex == null ? 0 : state.cursorIndex + 1;
        setCursor(Math.min(next, cards.length - 1));
        return;
    }
    if (e.key === "k" || e.key === "ArrowUp") {
        e.preventDefault();
        const next = state.cursorIndex == null ? 0 : state.cursorIndex - 1;
        setCursor(Math.max(0, next));
        return;
    }

    const id = getCursorStoryId();
    const s = id ? findStory(id) : null;

    if (e.key === "Enter") {
        if (s) { openPreview(id); return; }
        return;
    }
    if (e.key === "o" && s) { window.open(s.source_url, "_blank", "noopener"); return; }
    if (e.key === "s" && s) {
        const card = el.feed.querySelector('.card[data-id="' + id + '"]');
        const btn = card ? card.querySelector('[data-action="save"]') : null;
        if (btn) btn.click();
        return;
    }
    if (e.key === "u" && s) { toggleRead(id); renderCard(id); return; }
});

/* ---------- Rail navigation (KESTREL-55 COMMIT 2) ---------- */
function syncRailNav(nav) {
    if (!el.sideRail) return;
    el.sideRail.querySelectorAll("[data-nav]").forEach(btn => {
        const active = btn.dataset.nav === nav;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
}

function applyNav(nav) {
    if (nav === "search") {
        syncRailNav("search");
        if (el.searchBox) el.searchBox.focus();
        return;
    }
    const next = applyNavSelection(state, nav);
    state.topic = next.topic;
    state.search = next.search;
    state.subtopic = next.subtopic;
    state.source = next.source;
    state.dateRange = next.dateRange;
    state.unreadOnly = next.unreadOnly;
    state.savedOnly = next.savedOnly;
    state.offset = 0;
    state.done = false;
    clearCursor();
    if (el.searchBox) el.searchBox.value = state.search;
    if (el.unreadOnly) el.unreadOnly.checked = state.unreadOnly;
    if (el.savedOnly) el.savedOnly.checked = state.savedOnly;
    syncRailNav(nav === "logo" ? "feed" : nav);
    updateURL({ replace: true });
    if (window.innerWidth <= 1023) closeMobileRail();
    fetchStories();
}

/* ---------- Menu / rail toggle ---------- */
function setMobileRail(open) {
    if (!el.sideRail) return;
    el.sideRail.style.transform = open ? "translateX(0)" : "translateX(-105%)";
    if (el.railBackdrop) el.railBackdrop.hidden = !open;
    if (el.menuBtn) el.menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
}

function closeMobileRail() {
    setMobileRail(false);
}

el.menuBtn.addEventListener("click", () => {
    if (window.innerWidth <= 1023) {
        const open = el.railBackdrop ? !el.railBackdrop.hidden : el.sideRail.getBoundingClientRect().right > 0;
        setMobileRail(!open);
    } else {
        // Desktop: single mechanism is the .collapsed class
        el.sideRail.classList.toggle("collapsed");
        state.railCollapsed = el.sideRail.classList.contains("collapsed");
        saveRailCollapse();
        el.menuBtn.setAttribute("aria-expanded", String(!state.railCollapsed));
    }
});

// Rail Feed/Saved/Search buttons and the logo had no handlers before
// KESTREL-55; one delegated listener on the rail wires them all. The
// Clear-all chip button was likewise dead and gets the logo reset.
if (el.sideRail) {
    el.sideRail.addEventListener("click", e => {
        const navBtn = e.target.closest("[data-nav]");
        if (navBtn) { applyNav(navBtn.dataset.nav); return; }
        if (e.target.closest("#logo")) { e.preventDefault(); applyNav("logo"); }
    });
}
if (el.clearFilters) {
    el.clearFilters.addEventListener("click", () => applyNav("logo"));
}
if (el.railBackdrop) {
    el.railBackdrop.addEventListener("click", () => closeMobileRail());
}
if (el.newStoriesBtn) {
    el.newStoriesBtn.addEventListener("click", () => {
        el.newStoriesBtn.hidden = true;
        state.offset = 0;
        state.done = false;
        if (el.feed) el.feed.scrollTop = 0;
        fetchStories();
    });
}
// The static All topic button never had a listener (only the dynamically
// created topic buttons do); one delegated handler covers it. Dynamic
// topic buttons keep their own creation-time listeners.
if (el.railTopics) {
    el.railTopics.addEventListener("click", e => {
        if (!e.target.closest('[data-topic="__ALL__"]')) return;
        state.topic = "__ALL__";
        state.offset = 0;
        state.done = false;
        updateURL({ replace: false });
        if (window.innerWidth <= 1023) closeMobileRail();
        fetchStories();
    });
}

/* ---------- Init ---------- */
(function init() {
    loadTheme();
    loadPersistence();
    applyTheme();
    parseURLFromString(window.location.search);

    if (el.themeToggle) el.themeToggle.addEventListener("click", toggleTheme);

    // Initialize filter draft state from current applied state
    state.filterDraft = createDraftFilterState();
    state.filterDraft.source = asList(state.source);
    state.filterDraft.subtopic = asList(state.subtopic);
    state.filterDraft.unreadOnly = state.unreadOnly;
    state.filterDraft.savedOnly = state.savedOnly;
    state.filterDraft.dateRange = state.dateRange;
    state.filterSheetOpen = false;

    // Apply persisted rail collapse
    if (state.railCollapsed && el.sideRail) el.sideRail.classList.add("collapsed");
    if (el.menuBtn) el.menuBtn.setAttribute("aria-expanded", window.innerWidth <= 1023 ? "false" : String(!state.railCollapsed));

    // Offline / online detection
    function updateOffline() {
        const wasOffline = state.offline;
        state.offline = !navigator.onLine;
        if (el.offlineBanner) {
            if (state.offline) el.offlineBanner.classList.add("show");
            else el.offlineBanner.classList.remove("show");
        }
        if (wasOffline && !state.offline) {
            toast("Back online", "Reconnecting…");
            fetchStories();
        }
    }
    window.addEventListener("online", updateOffline);
    window.addEventListener("offline", updateOffline);
    updateOffline();

    if (el.offlineRetry) {
        el.offlineRetry.addEventListener("click", () => {
            updateOffline();
            fetchStories();
        });
    }

    // Bottom tab bar navigation
    if (el.bottomTabBar) {
        el.bottomTabBar.addEventListener("click", e => {
            const btn = e.target.closest(".tab-btn");
            if (!btn) return;
            const tab = btn.dataset.tab;
            el.bottomTabBar.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
            btn.classList.add("active");
            if (tab === "feed" || tab === "saved" || tab === "search") {
                applyNav(tab);
            } else if (tab === "menu") {
                if (el.menuBtn) el.menuBtn.click();
            }
        });
    }

    // Saved view sort toggle (click result count to cycle sort)
    if (el.resultCount) {
        el.resultCount.style.cursor = "pointer";
        el.resultCount.title = state.savedOnly ? ("Sort: " + state.savedSort) : "";
        el.resultCount.addEventListener("click", () => {
            if (!state.savedOnly) return;
            state.savedSort = state.savedSort === "newest" ? "oldest" : "newest";
            state.stories.sort((a, b) => {
                const da = new Date(a.published_at || a.created_at || 0);
                const db = new Date(b.published_at || b.created_at || 0);
                return state.savedSort === "newest" ? db - da : da - db;
            });
            render();
            el.resultCount.title = "Sort: " + state.savedSort;
            toast("Saved sort", state.savedSort.charAt(0).toUpperCase() + state.savedSort.slice(1));
        });
    }

    // Bottom tab bar visibility (mobile only)
    function updateBottomTabVisibility() {
        if (el.bottomTabBar) {
            el.bottomTabBar.hidden = window.innerWidth > 767;
        }
    }
    updateBottomTabVisibility();
    window.addEventListener("resize", () => {
        updateBottomTabVisibility();
        // Close sheet when crossing 768px
        if (window.innerWidth >= 768 && state.filterSheetOpen) {
            closeFilterSheet();
        }
        // Crossing to desktop: drop the mobile inline rail transform/backdrop
        if (window.innerWidth > 1023 && el.sideRail && el.sideRail.style.transform) {
            el.sideRail.style.transform = "";
            if (el.railBackdrop) el.railBackdrop.hidden = true;
        }
    });

    fetchCategories();
    fetchIndustries();
    fetchSources();
    fetchStories();
    setInterval(checkForNewStories, 60000);
    refreshFinancialAlerts();
    setInterval(refreshFinancialAlerts, 60000);
})();
