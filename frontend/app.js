"use strict";

/* ---------- Config & state ---------- */
const API = (window.location.protocol === "http:" || window.location.protocol === "https:")
    ? window.location.origin
    : "http://127.0.0.1:8000";
const PAGE_SIZE = 50;

const ACCENT_COLORS = {
    "markets-investing": "linear-gradient(90deg, #369af8, #1a6fd4)",
    "policy-regulation": "linear-gradient(90deg, #f44336, #c62828)",
    "industry-infrastructure": "linear-gradient(90deg, #f9a825, #ef6c00)",
    "leadership-people": "linear-gradient(90deg, #ab47bc, #7b1fa2)",
    "technology-innovation": "linear-gradient(90deg, #26a69a, #00897b)",
    "global-economy": "linear-gradient(90deg, #5c6bc0, #3949ab)",
    "entrepreneurship": "linear-gradient(90deg, #66bb6a, #2e7d32)",
    "default": "linear-gradient(90deg, #78909c, #455a64)"
};

const ICON = {
    share: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="M8.6 13.5l6.8 4M15.4 6.5l-6.8 4"/></svg>',
    bookmark: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 4h12v17l-6-4-6 4z"/></svg>',
    external: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>',
    nine: '<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="4.5" cy="4.5" r="2"/><circle cx="12" cy="4.5" r="2"/><circle cx="19.5" cy="4.5" r="2"/><circle cx="4.5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19.5" cy="12" r="2"/><circle cx="4.5" cy="19.5" r="2"/><circle cx="12" cy="19.5" r="2"/><circle cx="19.5" cy="19.5" r="2"/></svg>'
};

const state = {
    impact: null,
    category: null,
    categories: [],
    industries: [],
    search: "",
    offset: 0,
    loading: false,
    done: false,
    bookmarkMode: false,
    bookmarks: new Set(loadBookmarks()),
    stories: [],
    selected: new Set()
};

let impactDims = [];
let sentinel = null;
let toastTimer = null;
let ninetStoryId = null;

const feed = document.getElementById("feed");
const filterPills = document.getElementById("filterPills");
const storyCountEl = document.getElementById("storyCount");
const menu = document.getElementById("menu");
const menuBtn = document.getElementById("menuBtn");
const ninetOverlay = document.getElementById("ninetOverlay");
const ninetTitle = document.getElementById("ninetTitle");
const ninetBody = document.getElementById("ninetBody");
const ninetMeta = document.getElementById("ninetMeta");
const ninetRunBtn = document.getElementById("ninetRunBtn");
const connectFab = document.getElementById("connectFab");
const connectCount = document.getElementById("connectCount");
const connectOverlay = document.getElementById("connectOverlay");
const connectTitle = document.getElementById("connectTitle");
const connectBody = document.getElementById("connectBody");
const connectMeta = document.getElementById("connectMeta");
const connectRunBtn = document.getElementById("connectRunBtn");

/* ---------- Helpers ---------- */
function loadBookmarks() {
    try { return JSON.parse(localStorage.getItem("bn_bookmarks") || "[]"); }
    catch { return []; }
}

function saveBookmarks() {
    localStorage.setItem("bn_bookmarks", JSON.stringify([...state.bookmarks]));
}

function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
}

function cleanText(t) {
    return t ? String(t).replace(/Â£/g, "£") : "";
}

function fmtDate(str) {
    if (!str) return "";
    const d = new Date(str);
    if (isNaN(d.getTime())) return "";
    return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

function toast(title, msg) {
    document.getElementById("toastTitle").textContent = title || "";
    document.getElementById("toastMsg").textContent = msg || "";
    const t = document.getElementById("toast");
    t.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove("show"), 3400);
}

async function api(path, opts) {
    const r = await fetch(API + path, opts);
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
}

function findStory(id) {
    return state.stories.find(s => s.id === id);
}

function updateBmCount() {
    const el = document.getElementById("bmMenuItem");
    if (!el) return;
    el.textContent = (state.bookmarkMode ? "✓ Showing bookmarks" : "★ Bookmarks") +
        " (" + state.bookmarks.size + ")";
    el.classList.toggle("on", state.bookmarkMode);
}

/* ---------- Impact Pills & Dropdowns ---------- */
function renderPills() {
    if (!filterPills) return;
    filterPills.replaceChildren();

    const mk = (label, active, fn, count) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "pill-btn" + (active ? " active" : "");
        b.textContent = count != null ? label + " (" + count + ")" : label;
        if (count === 0) b.disabled = true;
        else b.addEventListener("click", fn);
        return b;
    };

    filterPills.appendChild(mk("All", state.impact === null, () => setImpact(null), null));
    const dims = impactDims.slice().sort((a, b) => (b.story_count || 0) - (a.story_count || 0));
    const top = dims.slice(0, 3);
    const rest = dims.slice(3);

    for (const d of top) {
        filterPills.appendChild(mk(d.name, state.impact === d.slug, () => setImpact(d.slug), d.story_count));
    }
    if (rest.length) {
        const more = document.createElement("button");
        more.type = "button";
        more.className = "pill-btn";
        more.textContent = "More";
        more.addEventListener("click", () => {
            for (const d of rest) {
                filterPills.insertBefore(
                    mk(d.name, state.impact === d.slug, () => setImpact(d.slug), d.story_count),
                    more
                );
            }
            more.remove();
        });
        filterPills.appendChild(more);
    }
}

function setImpact(slug) {
    state.impact = slug || null;
    renderPills();
    resetFeed(false);
}

function updateDropdownBtn(btnId, kind, st) {
    const btn = document.getElementById(btnId);
    if (!btn) return;
    const label = kind === "cat" ? "Category" : "Subcategory";
    const selected = kind === "cat" ? st.categories : st.industries;
    btn.textContent = selected.length === 0
        ? label + ": All \u25BC"
        : label + ": " + selected.length + " selected \u25BC";
}

function setupDropdown(btnId, menuId, kind, st, onChange) {
    const btn = document.getElementById(btnId);
    const dropMenu = document.getElementById(menuId);
    if (!btn || !dropMenu) return;

    btn.addEventListener("click", e => {
        e.stopPropagation();
        const isOpen = dropMenu.classList.contains("open");
        document.querySelectorAll(".dropdown-menu.open").forEach(m => m.classList.remove("open"));
        if (!isOpen) dropMenu.classList.add("open");
    });

    dropMenu.addEventListener("change", e => {
        const cb = e.target.closest("input[type=checkbox]");
        if (!cb) return;
        const isAll = cb.dataset[kind] === "__ALL__";
        const allCb = dropMenu.querySelector('input[type=checkbox][data-' + kind + '="__ALL__"]');
        const specific = [...dropMenu.querySelectorAll('input[type=checkbox]:not([data-' + kind + '="__ALL__"])')];

        if (isAll) {
            if (!cb.checked) {
                // Keep "Select All" checked when unchecking directly; users narrow by ticking specific options.
                specific.forEach(s => { s.checked = false; });
                if (kind === "cat") st.categories = [];
                else st.industries = [];
            } else {
                specific.forEach(s => { s.checked = false; });
                if (kind === "cat") st.categories = [];
                else st.industries = [];
            }
        } else {
            const checkedSpecific = specific.filter(s => s.checked);
            if (checkedSpecific.length === 0 || checkedSpecific.length === specific.length) {
                if (allCb) allCb.checked = true;
                if (checkedSpecific.length === specific.length) {
                    specific.forEach(s => { s.checked = false; });
                }
                if (kind === "cat") st.categories = [];
                else st.industries = [];
            } else {
                if (allCb) allCb.checked = false;
                if (kind === "cat") st.categories = checkedSpecific.map(s => s.dataset.cat);
                else st.industries = checkedSpecific.map(s => s.dataset.ind);
            }
        }
        updateDropdownBtn(btnId, kind, st);
        onChange(false);
    });
}

document.addEventListener("click", e => {
    document.querySelectorAll(".dropdown-menu.open").forEach(m => {
        const wrap = m.closest(".dropdown");
        if (!wrap || !wrap.contains(e.target)) m.classList.remove("open");
    });
});

function populateDropdownOptions(menuId, kind, title, items) {
    const dropMenu = document.getElementById(menuId);
    if (!dropMenu) return;
    dropMenu.replaceChildren();
    dropMenu.insertAdjacentHTML(
        "beforeend",
        '<div class="dropdown-header">' + esc(title) + "</div>" +
        '<label class="dropdown-option"><input type="checkbox" data-' + kind + '="__ALL__" checked> Select All</label>'
    );
    for (const item of items) {
        dropMenu.insertAdjacentHTML(
            "beforeend",
            '<label class="dropdown-option"><input type="checkbox" data-' + kind + '="' + esc(item.slug) + '"> ' + esc(item.name) + "</label>"
        );
    }
}

function loadCategories() {
    setupDropdown("catDropBtn", "catDropMenu", "cat", state, resetFeed);
    setupDropdown("indDropBtn", "indDropMenu", "ind", state, resetFeed);

    api("/categories").then(list => {
        populateDropdownOptions("catDropMenu", "cat", "Category", Array.isArray(list) ? list : []);
    }).catch(() => {});

    api("/industries").then(list => {
        populateDropdownOptions("indDropMenu", "ind", "Subcategory", Array.isArray(list) ? list : []);
    }).catch(() => {});
}

function resetAllFilters(reload = true) {
    state.impact = null;
    state.category = null;
    state.categories = [];
    state.industries = [];
    state.search = "";
    state.bookmarkMode = false;

    const sb = document.getElementById("searchBox");
    if (sb) sb.value = "";

    document.querySelectorAll('#catDropMenu input[type="checkbox"]').forEach(cb => {
        cb.checked = cb.dataset.cat === "__ALL__";
    });
    document.querySelectorAll('#indDropMenu input[type="checkbox"]').forEach(cb => {
        cb.checked = cb.dataset.ind === "__ALL__";
    });

    updateDropdownBtn("catDropBtn", "cat", state);
    updateDropdownBtn("indDropBtn", "ind", state);
    renderPills();
    updateBmCount();
    if (reload) resetFeed();
}

/* ---------- Cards ---------- */
function cardHTML(s) {
    const date = fmtDate(s.published_at) || fmtDate(s.created_at);
    const url = esc(s.source_url || "#");
    const accent = ACCENT_COLORS[s.category_slug] || ACCENT_COLORS.default;
    const isBookmarked = state.bookmarks.has(s.id);
    const isSelected = state.selected.has(s.id);

    const summaryHtml = s.summary_60
        ? '<p class="summary">' + esc(cleanText(s.summary_60)) + "</p>"
        : '<p class="summary summary-missing">Summary unavailable.</p>' +
          '<button type="button" class="summary-action" data-summarize="' + s.id + '">Generate 60-word summary &rarr;</button>';

    const rawTags = Array.isArray(s.impact_tags) && s.impact_tags.length
        ? s.impact_tags
        : (Array.isArray(s.impact_dims) ? s.impact_dims : []);
    const uniqueTags = [...new Set(rawTags)].slice(0, 3);
    const tagsHtml = uniqueTags.map(t => '<span class="tag ind">' + esc(String(t).replace(/-/g, " ")) + "</span>").join("");
    const catHtml = s.category_name
        ? '<span class="tag"><span class="dot"></span>' + esc(s.category_name) + "</span>"
        : "";

    return (
        '<article class="slot' + (isSelected ? " selected" : "") + '" data-id="' + s.id + '">' +
            '<div class="card">' +
                '<div class="card-accent" style="background:' + accent + '"></div>' +
                '<div class="card-body">' +
                    '<div class="card-top">' +
                        '<div class="card-source">' +
                            '<span class="src-name">' + esc(s.source_name || "Unknown") + "</span>" +
                            (date ? "<span>&bull; " + esc(date) + "</span>" : "") +
                        "</div>" +
                        '<label class="select-cb-wrap" title="Select for Connect the Dots">' +
                            '<input type="checkbox" class="select-cb" data-select="' + s.id + '"' + (isSelected ? " checked" : "") + ">" +
                            "<span>Select</span>" +
                        "</label>" +
                    "</div>" +
                    '<h2 class="headline"><a href="' + url + '" target="_blank" rel="noopener">' + esc(cleanText(s.headline)) + "</a></h2>" +
                    summaryHtml +
                    ((catHtml || tagsHtml) ? '<div class="meta">' + catHtml + tagsHtml + "</div>" : "") +
                "</div>" +
                '<div class="card-footer">' +
                    '<button type="button" class="foot-btn bm' + (isBookmarked ? " on" : "") + '" data-bm="' + s.id + '">' + ICON.bookmark + "<span>Save</span></button>" +
                    '<button type="button" class="foot-btn" data-share="' + s.id + '">' + ICON.share + "<span>Share</span></button>" +
                    '<button type="button" class="foot-btn analysis" data-nine="' + s.id + '">' + ICON.nine + "<span>9-Dot</span></button>" +
                    '<button type="button" class="foot-btn" data-open="' + s.id + '">' + ICON.external + "<span>Original</span></button>" +
                "</div>" +
            "</div>" +
        "</article>"
    );
}

function skeletonHTML() {
    return (
        '<div class="slot skel-slot">' +
            '<div class="card">' +
                '<div class="card-body">' +
                    '<div class="skel" style="height:18px;width:92%"></div>' +
                    '<div class="skel" style="height:14px;width:70%;margin-top:8px"></div>' +
                    '<div class="skel" style="height:14px;width:86%"></div>' +
                    '<div class="skel" style="height:14px;width:58%"></div>' +
                "</div>" +
            "</div>" +
        "</div>"
    );
}

function emptyHTML() {
    if (state.bookmarkMode) {
        return '<div class="empty"><h2>No bookmarked stories</h2>' +
            "<p>Tap Save on any story to keep it here.</p></div>";
    }
    if (state.search || state.categories.length || state.industries.length || state.impact) {
        const active = [];
        if (state.search) active.push('search "' + esc(state.search) + '"');
        if (state.categories.length) active.push("category: " + esc(state.categories.join(", ")));
        if (state.industries.length) active.push("subcategory: " + esc(state.industries.join(", ")));
        if (state.impact) active.push("impact: " + esc(state.impact));
        return '<div class="empty"><h2>No stories match your filters</h2>' +
            "<p>No results for " + active.join(", ") + ".</p>" +
            '<button type="button" class="empty-action" data-clear-filters>Clear search + filters</button></div>';
    }
    return '<div class="empty"><h2>No stories yet</h2>' +
        "<p>Open the &#8942; menu &rarr; Ingest news to fetch the latest stories.</p></div>";
}

/* ---------- Feed loading ---------- */
const io = new IntersectionObserver(entries => {
    if (entries.some(e => e.isIntersecting)) loadMore();
}, { root: feed, rootMargin: "500px" });

function observeSentinel() {
    io.disconnect();
    if (sentinel) io.observe(sentinel);
}

async function resetFeed(showSkeletons = true) {
    state.offset = 0;
    state.done = false;
    state.stories = [];
    state.loading = false;
    if (storyCountEl) storyCountEl.textContent = "0";

    feed.replaceChildren();
    if (showSkeletons) {
        feed.insertAdjacentHTML("beforeend", skeletonHTML());
    }
    sentinel = document.createElement("div");
    sentinel.className = "sentinel";
    feed.appendChild(sentinel);
    observeSentinel();
    await loadMore();
}

async function loadMore() {
    if (state.loading || state.done) return;
    state.loading = true;
    try {
        let url = "/stories?limit=" + (state.bookmarkMode ? 500 : PAGE_SIZE) +
                  "&offset=" + state.offset;
        if (state.impact) url += "&impact=" + encodeURIComponent(state.impact);
        if (state.categories.length) url += "&categories=" + encodeURIComponent(state.categories.join(","));
        else if (state.category) url += "&category=" + encodeURIComponent(state.category);
        if (state.industries.length) url += "&industries=" + encodeURIComponent(state.industries.join(","));
        if (state.search) url += "&q=" + encodeURIComponent(state.search);

        const data = await api(url);
        let list = Array.isArray(data) ? data : (data.stories || data.items || data.value || []);
        if (state.bookmarkMode) list = list.filter(s => state.bookmarks.has(s.id));

        const seen = new Set(state.stories.map(s => s.id));
        list = list.filter(s => s && s.id != null && !seen.has(s.id));

        feed.querySelectorAll(".skel-slot").forEach(el => el.remove());

        const firstLoad = state.stories.length === 0;
        if (list.length) {
            state.stories.push(...list);
            sentinel.insertAdjacentHTML("beforebegin", list.map(cardHTML).join(""));
        }
        if (storyCountEl) storyCountEl.textContent = String(state.stories.length);

        if (state.bookmarkMode) {
            state.done = true;
        } else {
            state.offset += list.length;
            if (list.length < PAGE_SIZE) state.done = true;
        }
        if (firstLoad && !list.length) {
            sentinel.insertAdjacentHTML("beforebegin", emptyHTML());
            state.done = true;
        }
    } catch (e) {
        console.error("loadMore failed:", e);
        feed.querySelectorAll(".skel-slot").forEach(el => el.remove());
        if (state.stories.length === 0) sentinel.insertAdjacentHTML("beforebegin", emptyHTML());
        state.done = true;
        toast("Error", "Failed to load stories — is the backend running?");
    } finally {
        state.loading = false;
    }
}

/* ---------- Interactions ---------- */
function toggleBookmark(id) {
    const was = state.bookmarks.has(id);
    if (was) state.bookmarks.delete(id);
    else state.bookmarks.add(id);
    saveBookmarks();
    document.querySelectorAll('[data-bm="' + id + '"]').forEach(el => el.classList.toggle("on", !was));
    updateBmCount();
    toast(was ? "Removed" : "Saved", was ? "Removed from bookmarks" : "Added to bookmarks");
    if (state.bookmarkMode) resetFeed();
}

async function shareStory(story) {
    const data = { title: story.headline, url: story.source_url };
    if (navigator.share) {
        try { await navigator.share(data); return; }
        catch (e) { if (e && e.name === "AbortError") return; }
    }
    try {
        await navigator.clipboard.writeText(story.source_url);
        toast("Copied", "Article link copied to clipboard");
    } catch {
        toast("Share", story.source_url);
    }
}

function refreshStoryCard(id) {
    const el = feed.querySelector('.slot[data-id="' + id + '"]');
    const s = findStory(id);
    if (el && s) el.outerHTML = cardHTML(s);
}

async function summarizeStory(id, btn) {
    if (btn) { btn.disabled = true; btn.textContent = "Generating…"; }
    try {
        const r = await api("/summarize/" + id, { method: "POST" });
        const story = findStory(id);
        if (story) story.summary_60 = r.summary;
        refreshStoryCard(id);
        toast("Summary saved", (r.word_count || 0) + " words stored on this story");
    } catch {
        if (btn) { btn.disabled = false; btn.textContent = "Generate 60-word summary →"; }
        toast("Error", "Summarization failed");
    }
}

/* ---------- Nine-dot analysis panel ---------- */
function openNineDot(id) {
    const s = findStory(id);
    if (!s) return;
    ninetStoryId = id;
    ninetOverlay.hidden = false;
    ninetTitle.textContent = cleanText(s.headline);
    ninetMeta.textContent = "";
    ninetBody.innerHTML = '<div class="ninet-empty"><h3>Loading saved analysis…</h3>' +
        "<p>Checking the analysis vault for this story.</p></div>";
    ninetRunBtn.disabled = true;
    ninetRunBtn.textContent = "Loading…";
    loadNineDot(id);
}

async function loadNineDot(id) {
    try {
        const a = await api("/api/stories/" + id + "/analysis");
        renderNineDot(a);
    } catch (e) {
        if (e && String(e.message).indexOf("404") !== -1) {
            ninetBody.innerHTML = '<div class="ninet-empty"><h3>No analysis saved yet</h3>' +
                "<p>Run the 9-dot framework on this story to break it into nine business angles. " +
                "Every dot stays tied to the original article.</p></div>";
            ninetRunBtn.textContent = "Run 9-dot analysis";
            ninetRunBtn.disabled = false;
        } else {
            ninetBody.innerHTML = '<div class="ninet-empty"><h3>Could not load analysis</h3>' +
                "<p>Check that the backend is running, then try again.</p></div>";
            ninetRunBtn.textContent = "Try again";
            ninetRunBtn.disabled = false;
        }
    }
}

function renderNineDot(a) {
    const dots = Array.isArray(a.dots) ? a.dots : [];
    let html = "";
    if (a.strategic_lens) {
        html += '<div class="ninet-lens"><div class="ninet-lens-label">Strategic lens — the so what</div>' +
            '<div class="ninet-lens-text">' + esc(a.strategic_lens) + "</div></div>";
    }
    html += '<div class="ninet-grid">';
    for (const d of dots) {
        html += '<div class="ninet-dot">' +
            '<div class="ninet-dot-head"><span class="ninet-num">' + esc(d.order || 0) + "</span>" +
            '<span class="ninet-dot-title">' + esc(d.title) + "</span></div>" +
            '<div class="ninet-insight">' + esc(d.insight) + "</div>" +
            '<div class="ninet-cite">Source: <a href="' + esc(d.citation) + '" target="_blank" rel="noopener">' +
            esc(d.citation) + "</a></div>" +
            "</div>";
    }
    html += "</div>";
    ninetBody.innerHTML = html;
    ninetMeta.textContent = "Version " + (a.version || 1) + " · saved " + (a.created_at || "") +
        " · " + dots.length + "/9 dots";
    ninetRunBtn.textContent = "Re-run analysis";
    ninetRunBtn.disabled = false;
}

async function runNineDot() {
    if (!ninetStoryId) return;
    const id = ninetStoryId;
    ninetRunBtn.disabled = true;
    ninetRunBtn.textContent = "Running…";
    ninetBody.innerHTML = '<div class="ninet-empty"><h3>Running 9-dot analysis…</h3>' +
        "<p>Reading the article and grounding every dot in the source.</p></div>";
    try {
        const a = await api("/api/stories/" + id + "/analyse-9dot", { method: "POST" });
        renderNineDot(a);
        toast("9-dot saved", "Version " + a.version + " · 9 dots stored for this story");
    } catch (e2) {
        ninetBody.innerHTML = '<div class="ninet-empty"><h3>Analysis failed</h3><p>' +
            esc(e2 && e2.message ? e2.message : "Unknown error") + "</p></div>";
        ninetRunBtn.textContent = "Try again";
        ninetRunBtn.disabled = false;
        toast("Error", "9-dot analysis failed");
    }
}

function closeNineDot() {
    ninetOverlay.hidden = true;
    ninetStoryId = null;
}

/* ---------- Connect the Dots ---------- */
function updateConnectFab() {
    const n = state.selected.size;
    if (n >= 2) {
        connectFab.hidden = false;
        connectCount.textContent = String(n);
    } else {
        connectFab.hidden = true;
    }
}

function toggleSelect(id, checked) {
    const numId = Number(id);
    if (checked) state.selected.add(numId);
    else state.selected.delete(numId);
    const slot = feed.querySelector('.slot[data-id="' + numId + '"]');
    if (slot) slot.classList.toggle("selected", checked);
    updateConnectFab();
}

async function runConnectDots() {
    if (state.selected.size < 2) return;
    const ids = [...state.selected];
    connectOverlay.hidden = false;
    connectTitle.textContent = "Connecting " + ids.length + " stories…";
    connectBody.innerHTML = '<div class="cd-empty"><h3>Connecting the dots…</h3>' +
        "<p>Reading all stories and finding real connections.</p></div>";
    connectMeta.textContent = "";
    connectRunBtn.disabled = true;
    connectRunBtn.textContent = "Running…";
    try {
        const r = await api("/api/stories/connect-dots", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(ids)
        });
        renderConnectDots(r);
        toast("Connect the dots", r.story_count + " stories analysed");
    } catch (e2) {
        connectBody.innerHTML = '<div class="cd-empty"><h3>Analysis failed</h3><p>' +
            esc(e2 && e2.message ? e2.message : "Unknown error") + "</p></div>";
        connectRunBtn.disabled = false;
        connectRunBtn.textContent = "Try again";
        toast("Error", "Connect the dots failed");
    }
}

function renderConnectDots(r) {
    let html = "";
    if (r.clusters && r.clusters.length) {
        html += '<div class="cd-layer"><div class="cd-layer-head"><span class="cd-badge evidence">Clusters</span></div>';
        for (const c of r.clusters) {
            html += '<div class="cd-cluster"><div class="cd-cluster-title">' + esc(c.label) +
                (c.theme ? " — " + esc(c.theme) : "") + "</div>" +
                '<div class="cd-cluster-stories">Stories: ' + esc(c.story_ids.join(", ")) + "</div></div>";
        }
        html += "</div>";
    }
    if (r.strategic_lens) {
        const sl = r.strategic_lens;
        html += '<div class="cd-strategic"><div class="cd-strategic-label">Strategic lens</div>';
        if (sl.so_what) html += '<div class="cd-strategic-text">' + esc(sl.so_what) + "</div>";
        if (sl.who_is_affected) html += '<div class="cd-strategic-who">Who is affected: ' + esc(sl.who_is_affected) + "</div>";
        html += "</div>";
    }
    if (r.evidence && r.evidence.length) {
        html += '<div class="cd-layer"><div class="cd-layer-head"><span class="cd-badge evidence">Evidence — FACT</span></div>';
        for (const e of r.evidence) {
            html += '<div class="cd-block evidence"><div class="cd-text">' + esc(e.text) + "</div>" +
                '<div class="cd-sources">Sources: ' + e.sources.map(s => esc(s)).join(", ") + "</div></div>";
        }
        html += "</div>";
    }
    if (r.intent && r.intent.length) {
        html += '<div class="cd-layer"><div class="cd-layer-head"><span class="cd-badge intent">Intent — INTERPRETATION</span></div>';
        for (const it of r.intent) {
            const conf = String(it.confidence || "Medium");
            html += '<div class="cd-block intent"><div class="cd-text">' + esc(it.text) + "</div>" +
                '<span class="cd-conf ' + esc(conf.toLowerCase()) + '">' + esc(conf) + "</span>" +
                '<div class="cd-sources">Sources: ' + it.sources.map(s => esc(s)).join(", ") + "</div></div>";
        }
        html += "</div>";
    }
    if (r.impact && r.impact.length) {
        html += '<div class="cd-layer"><div class="cd-layer-head"><span class="cd-badge impact">Impact</span></div>';
        for (const imp of r.impact) {
            html += '<div class="cd-block impact"><div class="cd-text"><strong>' + esc(imp.dimension) + ":</strong> " + esc(imp.text) + "</div>" +
                '<div class="cd-sources">Sources: ' + imp.sources.map(s => esc(s)).join(", ") + "</div></div>";
        }
        html += "</div>";
    }
    if (r.possibilities && r.possibilities.length) {
        html += '<div class="cd-layer"><div class="cd-layer-head"><span class="cd-badge possibility">Possibilities</span></div>';
        for (const p of r.possibilities) {
            html += '<div class="cd-block possibility"><div class="cd-text">' + esc(p.text) + "</div>" +
                '<div class="cd-sources">Sources: ' + p.sources.map(s => esc(s)).join(", ") + "</div></div>";
        }
        html += "</div>";
    }
    if (r.chances && r.chances.length) {
        html += '<div class="cd-layer"><div class="cd-layer-head"><span class="cd-badge chance">Chances</span></div>';
        for (const ch of r.chances) {
            const conf = String(ch.confidence || "Medium");
            html += '<div class="cd-block chance"><div class="cd-text">' + esc(ch.text) + "</div>" +
                '<span class="cd-conf ' + esc(conf.toLowerCase()) + '">' + esc(ch.range || conf) + "</span>" +
                '<div class="cd-sources">Sources: ' + ch.sources.map(s => esc(s)).join(", ") + "</div></div>";
        }
        html += "</div>";
    }
    if (r.unconnected && r.unconnected.length) {
        html += '<div class="cd-layer"><div class="cd-layer-head"><span class="cd-badge unconnected">Unconnected — not forced</span></div>';
        html += '<div class="cd-block unconnected"><div class="cd-text">Stories ' + esc(r.unconnected.join(", ")) +
            " had no evidence connection to the group. No inference was forced.</div></div></div>";
    }
    if (!html) {
        html = '<div class="cd-empty"><h3>No connections found</h3><p>The selected stories had no evidence-based links.</p></div>';
    }
    connectBody.innerHTML = html;
    connectTitle.textContent = "Connections across " + r.story_count + " stories";
    connectMeta.textContent = r.story_count + " stories · version " + r.version;
    connectRunBtn.textContent = "Re-run";
    connectRunBtn.disabled = false;
}

function closeConnectDots() {
    connectOverlay.hidden = true;
}

/* ---------- Event Listeners ---------- */
connectFab.addEventListener("click", runConnectDots);
document.getElementById("connectClose").addEventListener("click", closeConnectDots);
document.getElementById("connectCloseBtn").addEventListener("click", closeConnectDots);
connectOverlay.addEventListener("click", e => {
    if (!e.target.closest(".ninet-panel")) closeConnectDots();
});
connectRunBtn.addEventListener("click", runConnectDots);

feed.addEventListener("change", e => {
    const cb = e.target.closest("[data-select]");
    if (cb) toggleSelect(cb.dataset.select, cb.checked);
});

feed.addEventListener("click", e => {
    const cf = e.target.closest("[data-clear-filters]");
    if (cf) {
        resetAllFilters(true);
        toast("Filters cleared", "Showing all approved stories");
        return;
    }
    const bm = e.target.closest("[data-bm]");
    if (bm) { toggleBookmark(+bm.dataset.bm); return; }
    const sh = e.target.closest("[data-share]");
    if (sh) { const s = findStory(+sh.dataset.share); if (s) shareStory(s); return; }
    const nine = e.target.closest("[data-nine]");
    if (nine) { openNineDot(+nine.dataset.nine); return; }
    const sm = e.target.closest("[data-summarize]");
    if (sm) { summarizeStory(+sm.dataset.summarize, sm); return; }
    const op = e.target.closest("[data-open]");
    if (op) { const s = findStory(+op.dataset.open); if (s) window.open(s.source_url, "_blank", "noopener"); }
});

ninetRunBtn.addEventListener("click", runNineDot);
document.getElementById("ninetClose").addEventListener("click", closeNineDot);
document.getElementById("ninetCloseBtn").addEventListener("click", closeNineDot);
ninetOverlay.addEventListener("click", e => {
    if (!e.target.closest(".ninet-panel")) closeNineDot();
});

function closeMenu() {
    if (menu) menu.hidden = true;
}

if (menuBtn && menu) {
    menuBtn.addEventListener("click", e => {
        e.stopPropagation();
        menu.hidden = !menu.hidden;
    });
    document.addEventListener("click", e => {
        if (!menu.hidden && !menu.contains(e.target) && e.target !== menuBtn) closeMenu();
    });
    menu.addEventListener("click", async e => {
        const btn = e.target.closest("[data-action]");
        if (!btn) return;
        const action = btn.dataset.action;
        closeMenu();

        if (action === "refresh") { resetFeed(); return; }
        if (action === "bookmarks") {
            state.bookmarkMode = !state.bookmarkMode;
            updateBmCount();
            toast("Bookmarks", state.bookmarkMode ? "Showing bookmarked stories" : "Back to all stories");
            resetFeed();
            return;
        }
        if (action === "ingest") {
            toast("Ingesting…", "Fetching from all sources — may take up to 2 minutes");
            try {
                await api("/ingest", { method: "POST" });
                const st = await api("/stats");
                toast("Ingest done", st.pending_stories
                    ? st.pending_stories + " stories pending — approve via menu"
                    : "Feed updated");
                resetFeed();
            } catch { toast("Error", "Ingest failed"); }
            return;
        }
        if (action === "summarize") {
            toast("Summarizing…", "Saving 60-word summaries onto the story cards");
            try {
                const r = await api("/summarize-all", { method: "POST" });
                toast("Summaries saved", r.summarized
                    ? r.summarized + " missing summaries filled in"
                    : "Every approved story already has a summary");
                resetFeed();
            } catch { toast("Error", "Summarize failed"); }
            return;
        }
        if (action === "moderation") {
            try {
                const pending = await api("/moderation/pending");
                if (!Array.isArray(pending) || !pending.length) {
                    toast("Moderation", "Nothing pending approval");
                    return;
                }
                for (const s of pending) {
                    await api("/moderation/" + s.id + "/approve", { method: "POST" });
                }
                toast("Moderation", "Approved " + pending.length + " stories");
                resetFeed();
            } catch { toast("Error", "Moderation failed"); }
            return;
        }
        if (action === "stats") {
            try {
                const s = await api("/stats");
                toast("Stats", s.total_stories + " stories · " + s.pending_stories +
                    " pending · " + s.total_sources + " sources · " +
                    s.total_categories + " categories · " + s.total_industries + " subcategories");
            } catch { toast("Error", "Failed to load stats"); }
        }
    });
}

document.addEventListener("keydown", e => {
    if (e.key === "Escape" && !ninetOverlay.hidden) { closeNineDot(); return; }
    if (e.key === "Escape" && !connectOverlay.hidden) { closeConnectDots(); return; }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    if (menu && !menu.hidden) return;
    if (document.activeElement && document.activeElement.tagName === "INPUT") return;
    const slots = [...feed.querySelectorAll(".slot:not(.skel-slot)")];
    if (!slots.length) return;
    e.preventDefault();
    const top = feed.scrollTop;
    let idx = 0;
    for (let i = 0; i < slots.length; i++) {
        if (slots[i].offsetTop <= top + 8) idx = i;
    }
    const next = e.key === "ArrowDown"
        ? Math.min(idx + 1, slots.length - 1)
        : Math.max(idx - 1, 0);
    slots[next].scrollIntoView({ behavior: "smooth" });
});

const logoEl = document.getElementById("logo");
if (logoEl) {
    logoEl.addEventListener("click", () => resetAllFilters(true));
}

/* ---------- Init ---------- */
(async function init() {
    try {
        impactDims = await api("/impact-dimensions");
    } catch {
        toast("Error", "Cannot reach backend");
    }

    const sb = document.getElementById("searchBox");
    if (sb) state.search = sb.value.trim();

    try {
        renderPills();
        loadCategories();
        updateBmCount();
        await resetFeed();
    } catch (e) {
        feed.innerHTML = '<div class="empty"><h2>Init error</h2><p>' +
            esc(e && e.message ? e.message : String(e)) + "</p></div>";
        console.error(e);
    }

    let lastRefresh = 0;
    setInterval(() => {
        const now = Date.now();
        if (now - lastRefresh < 60000) return;
        if (
            state.loading || state.bookmarkMode || state.search ||
            state.impact || state.category || state.categories.length || state.industries.length
        ) {
            return;
        }
        if (document.visibilityState !== "hidden") return;
        lastRefresh = now;
        resetFeed(false);
    }, 60000);

    if (sb) {
        let timer = null;
        sb.addEventListener("input", () => {
            clearTimeout(timer);
            timer = setTimeout(() => {
                state.search = sb.value.trim();
                resetFeed(false);
            }, 300);
        });
    }
})();
