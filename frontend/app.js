"use strict";

import { groupStoriesByDate, relativeTime, readingTime } from "./lib/date.mjs";
import { applyClientFilters } from "./lib/filters.mjs";
import { parseURL, serializeURL } from "./lib/url.mjs";
import { MAX_READ_IDS, applyReadIdCap } from "./lib/storage.mjs";

/* ---------- Config & state ---------- */
const API = (window.location.protocol === "http:" || window.location.protocol === "https:")
    ? window.location.origin
    : "http://127.0.0.1:8000";
const PAGE_SIZE = 50;

const state = {
    theme: "system",
    topic: "__ALL__",
    subtopic: null,
    source: null,
    dateRange: null,
    unreadOnly: false,
    savedOnly: false,
    search: "",
    offset: 0,
    loading: false,
    done: false,
    bookmarks: new Set(),
    readIds: new Set(),
    stories: [],
    categories: [],
    sources: [],
};

let debounceTimer = null;

/* ---------- DOM refs ---------- */
const el = {
    html: document.documentElement,
    themeToggle: document.getElementById("themeToggle"),
    sideRail: document.getElementById("sideRail"),
    railTopics: document.getElementById("railTopics"),
    menuBtn: document.getElementById("menuBtn"),
    searchBox: document.getElementById("searchBox"),
    filtersBtn: document.getElementById("filtersBtn"),
    filterPopover: document.getElementById("filterPopover"),
    popoverClose: document.getElementById("popoverClose"),
    subtopicList: document.getElementById("subtopicList"),
    sourceList: document.getElementById("sourceList"),
    unreadOnly: document.getElementById("unreadOnly"),
    savedOnly: document.getElementById("savedOnly"),
    popoverReset: document.getElementById("popoverReset"),
    popoverApply: document.getElementById("popoverApply"),
    chipStrip: document.getElementById("chipStrip"),
    clearFilters: document.getElementById("clearFilters"),
    resultCount: document.getElementById("resultCount"),
    feed: document.getElementById("feed"),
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
}

function saveReadIds() {
    try {
        localStorage.setItem("bn_read", JSON.stringify(applyReadIdCap(state.readIds)));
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
    const r = await fetch(API + path, opts);
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
}

async function fetchCategories() {
    try {
        state.categories = await api("/categories");
    } catch { state.categories = []; }
}

async function fetchStories() {
    if (state.loading) return;
    state.loading = true;

    let url = "/stories?limit=" + PAGE_SIZE + "&offset=" + state.offset;
    if (state.topic && state.topic !== "__ALL__") url += "&categories=" + encodeURIComponent(state.topic);
    if (state.search) url += "&q=" + encodeURIComponent(state.search);

    try {
        const data = await api(url);
        const list = Array.isArray(data) ? data : (data.stories || data.items || data.value || []);
        const filtered = applyClientFilters(list, {
            source: state.source,
            subtopic: state.subtopic,
            unreadOnly: state.unreadOnly,
            savedOnly: state.savedOnly,
            dateRange: state.dateRange,
            readIds: state.readIds,
            bookmarks: state.bookmarks,
        });
        if (state.offset === 0) state.stories = filtered;
        else state.stories.push(...filtered);
        state.offset += list.length;
        state.done = list.length < PAGE_SIZE;
        render();
    } catch (e) {
        console.error("fetchStories failed:", e);
        renderError("Failed to load stories — is the backend running?");
    } finally {
        state.loading = false;
    }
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
    for (const c of state.categories) {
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
            fetchStories();
        });
        el.railTopics.insertBefore(btn, el.railTopics.firstChild.nextSibling);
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
    if (state.search) {
        add(state.search, () => { state.search = ""; state.offset = 0; state.done = false; updateURL({ replace: true }); fetchStories(); el.searchBox.value = ""; });
    }
    el.clearFilters.hidden = !hasActive;
}

function renderResultCount() {
    if (!el.resultCount) return;
    el.resultCount.textContent = state.stories.length + " stories";
}

function renderFeed() {
    if (!el.feed) return;
    el.feed.replaceChildren();

    if (state.stories.length === 0) {
        if (state.loading) {
            el.feed.insertAdjacentHTML("beforeend", skeletonHTML());
        } else {
            el.feed.insertAdjacentHTML("beforeend", emptyHTML());
        }
        return;
    }

    const groups = groupStoriesByDate(state.stories);
    for (const g of groups) {
        el.feed.insertAdjacentHTML("beforeend", dayHeaderHTML(g));
        for (const s of g.stories) {
            el.feed.insertAdjacentHTML("beforeend", cardHTML(s));
        }
    }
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
        '<button class="day-menu" aria-label="Day options">⋮</button>' +
        '</div>'
    );
}

function cardHTML(s) {
    const rel = relativeTime(s.published_at || s.created_at);
    const isRead = state.readIds.has(s.id);
    const isBookmarked = state.bookmarks.has(s.id);
    const words = (s.summary_60 || "").split(/\s+/).length;
    const rt = words ? readingTime(words) : "";
    const category = s.category_name || "";
    const image = s.image_url ? '<img class="card-thumb" src="' + esc(s.image_url) + '" alt="" loading="lazy" width="96" height="96">' : "";

    return (
        '<article class="card" data-id="' + s.id + '" tabindex="0" role="article" aria-label="' + esc(s.headline) + '">' +
        '<div class="card-meta">' +
        '<span class="card-source">' + esc(s.source_name || "Unknown") + "</span>" +
        '<span class="card-divider">·</span>' +
        '<span class="card-time" title="' + (new Date(s.published_at || s.created_at).toLocaleString()) + '">' + esc(rel) + "</span>" +
        (rt ? '<span class="card-divider">·</span><span class="card-reading">' + esc(rt) + "</span>" : "") +
        (category ? '<span class="card-divider">·</span><span class="card-category">' + esc(category) + "</span>" : "") +
        image +
        '</div>' +
        '<h2 class="card-headline' + (isRead ? " read" : "") + '">' +
        (isRead ? "" : '<span class="unread-dot" aria-hidden="true"></span>') +
        esc(s.headline) +
        '</h2>' +
        (s.summary_60 ? '<p class="card-excerpt">' + esc(cleanText(s.summary_60)) + "</p>" : "") +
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
el.feed.addEventListener("click", e => {
    const card = e.target.closest(".card");
    if (card) {
        const id = Number(card.dataset.id);
        const action = e.target.closest("[data-action]");
        if (action) {
            const act = action.dataset.action;
            if (act === "save") { toggleBookmark(id); toggleRead(id); renderCard(id); return; }
            if (act === "share") { const s = findStory(id); if (s) shareStory(s); return; }
            if (act === "open") { const s = findStory(id); if (s) window.open(s.source_url, "_blank", "noopener"); return; }
        }
        if (!e.target.closest("a, button")) { toggleRead(id); renderCard(id); return; }
        return;
    }
    if (e.target.id === "emptyClear") { state.topic = "__ALL__"; state.search = ""; state.offset = 0; state.done = false; updateURL({ replace: true }); el.searchBox.value = ""; fetchStories(); return; }
    if (e.target.id === "errorRetry") { state.offset = 0; state.done = false; fetchStories(); return; }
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

/* ---------- Search ---------- */
el.searchBox.addEventListener("input", () => {
    clearTimeout(debounceTimer);
    state.search = el.searchBox.value.trim();
    debounceTimer = setTimeout(() => {
        state.offset = 0;
        state.done = false;
        updateURL({ replace: true });
        fetchStories();
    }, 250);
});

/* ---------- Filters ---------- */
el.filtersBtn.addEventListener("click", () => {
    el.filterPopover.hidden = !el.filterPopover.hidden;
});
el.popoverClose.addEventListener("click", () => { el.filterPopover.hidden = true; });
el.filterPopover.addEventListener("click", e => {
    if (e.target.closest(".popover")) return;
    el.filterPopover.hidden = true;
});

el.popoverReset.addEventListener("click", () => {
    state.subtopic = null;
    state.source = null;
    state.dateRange = null;
    state.unreadOnly = false;
    state.savedOnly = false;
    state.offset = 0;
    state.done = false;
    updateURL({ replace: false });
    el.unreadOnly.checked = false;
    el.savedOnly.checked = false;
    fetchStories();
    el.filterPopover.hidden = true;
});

el.popoverApply.addEventListener("click", () => {
    state.offset = 0;
    state.done = false;
    updateURL({ replace: false });
    fetchStories();
    el.filterPopover.hidden = true;
});

function renderSubtopics() {
    if (!el.subtopicList) return;
    const set = new Set();
    for (const s of state.stories) {
        if (s.industry_slug) set.add(s.industry_slug);
        if (s.industry_name) set.add(s.industry_name);
    }
    el.subtopicList.replaceChildren();
    for (const slug of [...set].sort()) {
        const label = document.createElement("label");
        label.className = "filter-option";
        label.innerHTML = '<input type="radio" name="subtopic" value="' + esc(slug) + '">' + esc(slug);
        label.addEventListener("click", () => { state.subtopic = slug; });
        el.subtopicList.appendChild(label);
    }
}

function renderSources() {
    if (!el.sourceList) return;
    const set = new Set();
    for (const s of state.stories) { if (s.source_name) set.add(s.source_name); }
    el.sourceList.replaceChildren();
    for (const name of [...set].sort()) {
        const label = document.createElement("label");
        label.className = "filter-option";
        label.innerHTML = '<input type="radio" name="source" value="' + esc(name) + '">' + esc(name);
        label.addEventListener("click", () => { state.source = name; });
        el.sourceList.appendChild(label);
    }
}

/* ---------- URL sync ---------- */
function updateURL({ replace } = { replace: false }) {
    const params = new URLSearchParams(window.location.search);
    if (state.topic && state.topic !== "__ALL__") params.set("topic", state.topic);
    else params.delete("topic");
    if (state.search) params.set("q", state.search);
    else params.delete("q");
    if (state.subtopic) params.set("subtopic", state.subtopic);
    else params.delete("subtopic");
    if (state.source) params.set("source", state.source);
    else params.delete("source");
    if (state.unreadOnly) params.set("unread", "1");
    else params.delete("unread");
    if (state.savedOnly) params.set("saved", "1");
    else params.delete("saved");
    const url = window.location.pathname + "?" + params.toString();
    if (replace) window.history.replaceState({}, "", url);
    else window.history.pushState({}, "", url);
}

function parseURLFromString(search) {
    const parsed = parseURL(search);
    state.topic = parsed.topic || "__ALL__";
    state.search = parsed.search || "";
    state.subtopic = parsed.subtopic || null;
    state.source = parsed.source || null;
    state.unreadOnly = !!parsed.unreadOnly;
    state.savedOnly = !!parsed.savedOnly;
    if (el.searchBox) el.searchBox.value = state.search;
}

window.addEventListener("popstate", () => {
    parseURLFromString(window.location.search);
    state.offset = 0;
    state.done = false;
    fetchStories();
});

/* ---------- Esc closes popover ---------- */
document.addEventListener("keydown", e => {
    if (e.key === "Escape" && el.filterPopover && !el.filterPopover.hidden) {
        el.filterPopover.hidden = true;
    }
});

/* ---------- Menu / rail toggle ---------- */
el.menuBtn.addEventListener("click", () => {
    const hidden = el.sideRail.hidden || el.sideRail.style.transform === "translateX(-100%)";
    if (window.innerWidth <= 767) {
        el.sideRail.style.transform = hidden ? "translateX(0)" : "translateX(-100%)";
    } else {
        el.sideRail.hidden = hidden;
    }
});

/* ---------- Init ---------- */
(function init() {
    loadTheme();
    loadPersistence();
    applyTheme();
    parseURLFromString(window.location.search);

    if (el.themeToggle) el.themeToggle.addEventListener("click", toggleTheme);

    fetchCategories();
    fetchStories();
})();
