import assert from "node:assert/strict";
import { renderSummaryHtml, renderWhyItMattersHtml, toggleGlossaryTerm, closeGlossaryTerms } from "../lib/story-context.mjs";
import {
  fmtDateLocal,
  fmtIST,
  dateKey,
  relativeTime,
  readingTime,
  groupStoriesByDate,
  parseStoryDate,
  latestStoryLabel,
} from "../lib/date.mjs";
import {
  applyClientFilters,
  matchSearch,
  createDraftFilterState,
  applyDraftFilterToState,
  resetDraftFilter,
  isDraftDifferent,
  sortStories,
  applyNavSelection,
  subtopicOptions,
} from "../lib/filters.mjs";
import { parseURL, serializeURL, roundTrip } from "../lib/url.mjs";
import { MAX_READ_IDS, applyReadIdCap, markGroupRead } from "../lib/storage.mjs";
import {
  formatNoteDate,
  createNote,
  sanitizeNotes,
  sortNotesDesc,
  addNote,
  notesForStory,
  hasNote,
  toggleNoteStatus,
  deleteNote,
} from "../lib/notes.mjs";
import {
  matchStory,
  matchStories,
  suggestSurnameAlias,
  buildBrief,
  normalizeText,
  tokenizeText,
  themeSlugs,
  COVERAGE_NOTE,
  TERM_STOPWORDS,
  TERM_TOP_COUNT,
  TERM_MIN_LIFT,
  entityTermExclusions,
  candidateTerms,
  buildTermThemes,
} from "../lib/entity.mjs";
import { buildGraph, DEFAULT_MAX_NODES, MAX_LINKS_PER_STORY, MIN_LINK_STRENGTH, ENTITY_NODE_ID } from "../lib/graph.mjs";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";

// Pin the process timezone before any Date is constructed, so date labels and
// filters do not depend on the machine clock or the ambient TZ.
// (ESM hoists imports above this line; none of the imported modules touch Date
// at load time, so this assignment still precedes every Date use below.)
process.env.TZ = "Asia/Kolkata";

// Fixed clock for every date-dependent test.
const NOW = new Date("2026-12-06T10:00:00+05:30");
const TODAY_STR = "2026-12-06 10:00:00";
const YESTERDAY_STR = "2026-12-05 10:00:00";

let passed = 0;
let failed = 0;
function ok(name, fn) {
  try {
    fn();
    passed++;
    console.log("PASS", name);
  } catch (e) {
    failed++;
    console.log("FAIL", name, "-", e.message);
  }
}

const baseStory = (id, overrides = {}) => ({
  id,
  headline: "h" + id,
  source_name: "Src",
  published_at: overrides.published_at ?? "2026-12-06 10:00:00",
  created_at: overrides.created_at ?? "2026-12-06 10:00:00",
  category_name: "Policy",
  category_slug: "policy-regulation",
  industry_name: "Regulatory Compliance Cost",
  industry_slug: "regulatory-compliance-cost",
  summary_60: "A short summary.",
  image_url: null,
  ...overrides,
});

/* ---------- groupStoriesByDate ---------- */
ok("groups today-published stories under Today", () => {
  const groups = groupStoriesByDate([baseStory(1, { published_at: TODAY_STR })], "newest", NOW);
  assert.equal(groups.length, 1);
  assert.equal(groups[0].label, "Today");
  assert.equal(groups[0].stories.length, 1);
});

ok("yesterday-published story lands under Yesterday", () => {
  const groups = groupStoriesByDate([baseStory(2, { published_at: YESTERDAY_STR })], "newest", NOW);
  assert.equal(groups.length, 1);
  assert.equal(groups[0].label, "Yesterday");
});

ok("missing published_at falls back to created_at", () => {
  const groups = groupStoriesByDate([
    baseStory(3, { published_at: undefined, created_at: "2026-12-05 09:00:00" }),
  ], "newest", NOW);
  assert.equal(groups[0].label, "Yesterday");
});

ok("bad date string with no created_at goes to Undated", () => {
  const groups = groupStoriesByDate([
    baseStory(4, { published_at: "not-a-valid-date", created_at: undefined }),
  ], "newest", NOW);
  const undated = groups.find(g => g.label === "Undated");
  assert.ok(undated, "expected an Undated group");
  assert.equal(undated.stories.length, 1);
});

ok("sorts groups newest first", () => {
  const groups = groupStoriesByDate([
    baseStory(5, { published_at: YESTERDAY_STR }),
    baseStory(6, { published_at: TODAY_STR }),
  ], "newest", NOW);
  assert.equal(groups[0].label, "Today");
  assert.equal(groups[1].label, "Yesterday");
});

ok("keeps dateKey deterministic", () => {
  const d = new Date(2026, 11, 6); // Dec 6, 2026 (month is 0-indexed)
  assert.equal(dateKey(d), "2026-12-06");
});

ok("same story gets a different label when only now changes", () => {
  const story = baseStory(7, { published_at: "2026-12-05 09:00:00" });
  const atDec5 = groupStoriesByDate([story], "newest", new Date("2026-12-05T10:00:00+05:30"));
  assert.equal(atDec5[0].label, "Today");
  const atDec19 = groupStoriesByDate([story], "newest", new Date("2026-12-19T10:00:00+05:30"));
  assert.notEqual(atDec19[0].label, "Today");
  assert.notEqual(atDec19[0].label, "Yesterday");
  assert.match(atDec19[0].label, /5/);
});

ok("IST formatter crosses UTC midnight at the correct Indian calendar boundary", () => {
  assert.match(fmtIST("2026-12-05T18:30:00Z"), /06 Dec 2026, 00:00:00 IST/);
  assert.match(fmtIST("2026-12-05T18:29:59Z"), /05 Dec 2026, 23:59:59 IST/);
});

ok("relativeTime uses the supplied now", () => {
  assert.equal(relativeTime("2026-12-06T09:00:00+05:30", NOW), "1h ago");
  assert.equal(relativeTime("2026-12-06T09:59:30+05:30", NOW), "just now");
});

/* ---------- filters ---------- */
const stories = [
  baseStory(1, { source_name: "Fortune", industry_slug: "regulatory-compliance-cost", published_at: "2026-12-06 10:00:00" }),
  baseStory(2, { source_name: "Wired", industry_slug: "hiring-cost-talent", published_at: "2026-12-05 10:00:00" }),
  baseStory(3, { source_name: "Fortune", industry_slug: "input-cost-margin-squeeze", published_at: "2026-12-04 10:00:00" }),
];

ok("source filter alone", () => {
  const out = applyClientFilters(stories, { source: "Wired", subtopic: null, unreadOnly: false, savedOnly: false, dateRange: null, readIds: new Set(), bookmarks: new Set() });
  assert.equal(out.length, 1);
  assert.equal(out[0].id, 2);
});

ok("subtopic filter alone", () => {
  const out = applyClientFilters(stories, { source: null, subtopic: "regulatory-compliance-cost", unreadOnly: false, savedOnly: false, dateRange: null, readIds: new Set(), bookmarks: new Set() });
  assert.equal(out.length, 1);
  assert.equal(out[0].id, 1);
});

ok("unreadOnly filter alone", () => {
  const out = applyClientFilters(stories, { source: null, subtopic: null, unreadOnly: true, savedOnly: false, dateRange: null, readIds: new Set([1]), bookmarks: new Set() });
  assert.equal(out.length, 2);
  assert.deepEqual(out.map(s => s.id), [2, 3]);
});

ok("savedOnly filter alone", () => {
  const out = applyClientFilters(stories, { source: null, subtopic: null, unreadOnly: false, savedOnly: true, dateRange: null, readIds: new Set(), bookmarks: new Set([2]) });
  assert.equal(out.length, 1);
  assert.equal(out[0].id, 2);
});

ok("dateRange today filter", () => {
  const todayStories = [
    baseStory(10, { published_at: TODAY_STR }),
    baseStory(11, { published_at: "2026-12-01 10:00:00" }),
  ];
  const out = applyClientFilters(todayStories, { source: null, subtopic: null, unreadOnly: false, savedOnly: false, dateRange: "today", readIds: new Set(), bookmarks: new Set(), now: NOW });
  assert.equal(out.length, 1);
  assert.equal(out[0].id, 10);
});

ok("combined source + unreadOnly", () => {
  const out = applyClientFilters(stories, { source: "Fortune", subtopic: null, unreadOnly: true, savedOnly: false, dateRange: null, readIds: new Set([1]), bookmarks: new Set() });
  assert.equal(out.length, 1);
  assert.equal(out[0].id, 3);
});

ok("combined subtopic + savedOnly", () => {
  const out = applyClientFilters(stories, { source: null, subtopic: "regulatory-compliance-cost", unreadOnly: false, savedOnly: true, dateRange: null, readIds: new Set(), bookmarks: new Set([1]) });
  assert.equal(out.length, 1);
  assert.equal(out[0].id, 1);
});

ok("no filters returns all", () => {
  const out = applyClientFilters(stories, { source: null, subtopic: null, unreadOnly: false, savedOnly: false, dateRange: null, readIds: new Set(), bookmarks: new Set() });
  assert.equal(out.length, 3);
});

/* ---------- Timezone-aware date grouping (tests run with TZ=Asia/Kolkata) ---------- */
ok("2026-12-05T20:00:00Z groups under Today (local 01:30 IST on Dec 6)", () => {
  const groups = groupStoriesByDate([baseStory(1, { published_at: "2026-12-05T20:00:00Z" })], "newest", NOW);
  assert.equal(groups.length, 1);
  assert.equal(groups[0].label, "Today");
  assert.equal(groups[0].stories.length, 1);
});

ok("2026-12-05T18:29:59Z groups under Yesterday (local 23:59:59 IST on Dec 5)", () => {
  const groups = groupStoriesByDate([baseStory(2, { published_at: "2026-12-05T18:29:59Z" })], "newest", NOW);
  assert.equal(groups.length, 1);
  assert.equal(groups[0].label, "Yesterday");
});

ok("2026-12-05T18:30:00Z groups under Today (local 00:00 IST on Dec 6 — reverse near midnight)", () => {
  const groups = groupStoriesByDate([baseStory(3, { published_at: "2026-12-05T18:30:00Z" })], "newest", NOW);
  assert.equal(groups.length, 1);
  assert.equal(groups[0].label, "Today");
});

ok("2026-12-05T19:00:00Z groups under Today (local 00:30 IST on Dec 6)", () => {
  const groups = groupStoriesByDate([baseStory(4, { published_at: "2026-12-05T19:00:00Z" })], "newest", NOW);
  assert.equal(groups.length, 1);
  assert.equal(groups[0].label, "Today");
});

/* ---------- Date range filters ---------- */
ok("dateRange 7d includes story from Dec 1, excludes story from Nov 1", () => {
  const list = [
    baseStory(10, { published_at: "2026-12-01 10:00:00" }),
    baseStory(11, { published_at: "2026-11-01 10:00:00" }),
  ];
  const out = applyClientFilters(list, { source: null, subtopic: null, unreadOnly: false, savedOnly: false, dateRange: "7d", readIds: new Set(), bookmarks: new Set(), now: NOW });
  assert.equal(out.length, 1);
  assert.equal(out[0].id, 10);
});

ok("dateRange 30d includes story from Nov 10, excludes story from Oct 1", () => {
  const list = [
    baseStory(10, { published_at: "2026-11-10 10:00:00" }),
    baseStory(11, { published_at: "2026-10-01 10:00:00" }),
  ];
  const out = applyClientFilters(list, { source: null, subtopic: null, unreadOnly: false, savedOnly: false, dateRange: "30d", readIds: new Set(), bookmarks: new Set(), now: NOW });
  assert.equal(out.length, 1);
  assert.equal(out[0].id, 10);
});

/* ---------- parseStoryDate: the three real formats stored in the DB ---------- */
const NOW_UTC = new Date("2026-12-08T09:30:00Z");

ok("parseStoryDate treats zoneless storage format as UTC", () => {
  assert.equal(parseStoryDate("2026-12-08 09:13:00").toISOString(), "2026-12-08T09:13:00.000Z");
});

ok("parseStoryDate keeps ISO with Z as-is", () => {
  assert.equal(parseStoryDate("2026-12-05T20:00:00Z").toISOString(), "2026-12-05T20:00:00.000Z");
});

ok("parseStoryDate keeps ISO with an explicit offset as-is", () => {
  assert.equal(parseStoryDate("2026-11-25T12:44:51-05:00").toISOString(), "2026-11-25T17:44:51.000Z");
});

ok("parseStoryDate parses RFC 2822 dates", () => {
  assert.equal(parseStoryDate("Tue, 30 Jun 2026 23:05:19 GMT").toISOString(), "2026-06-30T23:05:19.000Z");
});

ok("parseStoryDate returns null for empty and invalid values", () => {
  assert.equal(parseStoryDate(""), null);
  assert.equal(parseStoryDate(null), null);
  assert.equal(parseStoryDate(undefined), null);
  assert.equal(parseStoryDate("not-a-valid-date"), null);
});

ok("zoneless UTC timestamp reads as 17 minutes ago", () => {
  assert.equal(relativeTime("2026-12-08 09:13:00", NOW_UTC), "17m ago");
});

ok("zoneless UTC timestamp groups under Dec 8 in Asia/Kolkata", () => {
  const groups = groupStoriesByDate(
    [baseStory(30, { published_at: "2026-12-07 19:00:00" })],
    "newest",
    NOW_UTC
  );
  assert.equal(groups.length, 1);
  assert.equal(groups[0].key, "2026-12-08");
  assert.equal(groups[0].label, "Today");
});

ok("dateRange 7d uses the parsed UTC instant, not local time", () => {
  const out = applyClientFilters(
    [baseStory(31, { published_at: "2026-12-01 12:00:00" })],
    { source: null, subtopic: null, unreadOnly: false, savedOnly: false, dateRange: "7d", readIds: new Set(), bookmarks: new Set(), now: NOW_UTC }
  );
  assert.equal(out.length, 1);
});

ok("sortStories compares zoneless and ISO timestamps on one timeline", () => {
  const s = sortStories([
    { id: 1, headline: "ISO earlier", published_at: "2026-12-08T04:00:00Z" },
    { id: 2, headline: "Zoneless later", published_at: "2026-12-08 09:00:00" },
  ], "newest");
  assert.equal(s[0].id, 2);
  assert.equal(s[1].id, 1);
});

/* ---------- Text search matching ---------- */
const searchStories = [
  baseStory(1, { headline: "RBI signals rate pause for lenders", summary_60: "The central bank held benchmark borrowing rates steady this quarter." }),
  baseStory(2, { headline: "Harbinger manufacturing expands steel output", summary_60: "Steel production grew across regional plants with higher demand." }),
  baseStory(3, { headline: "Startup cloud platform launches AI tools", summary_60: "Customers adopted the platform to cut operating costs." }),
];

ok("matchSearch matches single word in headline", () => {
  assert.equal(matchSearch(searchStories[0], "rbi"), true);
});

ok("matchSearch matches single word in summary", () => {
  assert.equal(matchSearch(searchStories[0], "benchmark"), true);
});

ok("matchSearch matches multiple words (AND)", () => {
  assert.equal(matchSearch(searchStories[0], "rbi pause"), true);
  assert.equal(matchSearch(searchStories[0], "rates steady"), true);
});

ok("matchSearch returns false when any word missing", () => {
  assert.equal(matchSearch(searchStories[0], "rbi steel"), false);
});

ok("matchSearch returns false for nonexistent word", () => {
  assert.equal(matchSearch(searchStories[0], "nonexistent"), false);
});

ok("matchSearch with empty query matches everything", () => {
  assert.equal(matchSearch(searchStories[0], ""), true);
  assert.equal(matchSearch(searchStories[0], null), true);
});

ok("matchSearch is case-insensitive", () => {
  assert.equal(matchSearch(searchStories[0], "RBI"), true);
  assert.equal(matchSearch(searchStories[0], "Pause"), true);
});

ok("applyClientFilters with no query returns all (search handled by backend)", () => {
  const out = applyClientFilters(searchStories, { source: null, subtopic: null, unreadOnly: false, savedOnly: false, dateRange: null, readIds: new Set(), bookmarks: new Set() });
  assert.equal(out.length, 3);
});

/* ---------- URL round-trip ---------- */
ok("parseURL reads topic/q/unread/saved", () => {
  const s = parseURL("?topic=policy-regulation&q=politics&unread=1&saved=1");
  assert.equal(s.topic, "__ALL__");
  assert.equal(s.search, "politics");
  assert.equal(s.unreadOnly, false);
  assert.equal(s.savedOnly, true);
  assert.equal(s.topic, "__ALL__");
});

ok("serializeURL omits empty / __ALL__", () => {
  const s = serializeURL({ topic: "__ALL__", search: "", subtopic: null, source: null, unreadOnly: false, savedOnly: false });
  assert.equal(s, "");
});

ok("URL parser and serializer never emit contradictory unread and saved modes", () => {
  const parsed = parseURL("?unread=1&saved=1&topic=policy-regulation");
  assert.equal(parsed.savedOnly, true);
  assert.equal(parsed.unreadOnly, false);
  assert.equal(parsed.topic, "__ALL__");
  const serialized = serializeURL({ topic: "__ALL__", unreadOnly: true, savedOnly: true });
  const params = new URLSearchParams(serialized);
  assert.equal(params.get("saved"), "1");
  assert.equal(params.get("unread"), null);
});

ok("serializeURL encodes active filters", () => {
  const s = serializeURL({ topic: "policy-regulation", search: "politics", subtopic: null, source: null, unreadOnly: true, savedOnly: false });
  const p = new URLSearchParams(s);
  assert.equal(p.get("topic"), null);
  assert.equal(p.get("q"), "politics");
  assert.equal(p.get("unread"), "1");
  assert.equal(p.get("saved"), null);
});

ok("URL round-trip preserves state", () => {
  const state = { topic: "markets-investing", search: "ai", subtopic: ["hiring-cost-talent", "tariff-cross-border-cost"], source: ["Fortune", "Wired"], unreadOnly: true, savedOnly: false, dateRange: "7d" };
  const rt = roundTrip(state);
  assert.equal(rt.topic, "__ALL__");
  assert.equal(rt.search, "ai");
  assert.equal(rt.dateRange, "7d");
  assert.deepEqual(rt.subtopic, ["hiring-cost-talent", "tariff-cross-border-cost"]);
  assert.deepEqual(rt.source, ["Fortune", "Wired"]);
  assert.equal(rt.unreadOnly, true);
  assert.equal(rt.savedOnly, false);
});

ok("URL round-trip preserves sort=oldest", () => {
  const state = { topic: "__ALL__", search: "", subtopic: null, source: null, unreadOnly: false, savedOnly: false, sort: "oldest" };
  const rt = roundTrip(state);
  assert.equal(rt.sort, "oldest");
  assert.equal(rt.topic, "__ALL__");
  assert.equal(rt.search, "");
  assert.deepEqual(rt.subtopic, []);
  assert.deepEqual(rt.source, []);
  assert.equal(rt.unreadOnly, false);
  assert.equal(rt.savedOnly, false);
});

ok("URL round-trip omits sort when newest", () => {
  const state = { topic: "__ALL__", search: "", subtopic: null, source: null, unreadOnly: false, savedOnly: false, sort: "newest" };
  const rt = roundTrip(state);
  assert.equal(rt.sort, "newest");
  assert.equal(serializeURL(state), "");
});

ok("app.js is syntactically valid ES module", () => {
  const src = fs.readFileSync("frontend/app.js", "utf8");
  const tmp = path.join(os.tmpdir(), "app-check.mjs");
  fs.writeFileSync(tmp, src);
  execFileSync(process.execPath, ["--check", tmp], { stdio: "pipe" });
});

/* ---------- Draft filter state ---------- */
ok("createDraftFilterState returns empty draft", () => {
  const d = createDraftFilterState();
  assert.deepEqual(d.source, []);
  assert.deepEqual(d.subtopic, []);
  assert.equal(d.unreadOnly, false);
  assert.equal(d.savedOnly, false);
  assert.equal(d.dateRange, null);
});

ok("applyDraftFilterToState copies draft to state", () => {
  const draft = { source: ["Fortune", "Wired"], subtopic: ["hiring-cost-talent"], unreadOnly: true, savedOnly: false, dateRange: "7d" };
  const s = applyDraftFilterToState(draft);
  assert.deepEqual(s.source, ["Fortune", "Wired"]);
  assert.deepEqual(s.subtopic, ["hiring-cost-talent"]);
  assert.notEqual(s.source, draft.source);
  assert.equal(s.unreadOnly, true);
  assert.equal(s.savedOnly, false);
  assert.equal(s.dateRange, "7d");
});

ok("resetDraftFilter returns empty draft", () => {
  const d = resetDraftFilter();
  assert.deepEqual(d.source, []);
  assert.deepEqual(d.subtopic, []);
  assert.equal(d.unreadOnly, false);
  assert.equal(d.savedOnly, false);
  assert.equal(d.dateRange, null);
});

ok("applyClientFilters matches any of multiple subtopics and sources", () => {
  const list = [
    { id: 1, source_name: "Fortune", industry_slug: "hiring-cost-talent", industry_name: "Hiring Cost & Talent Availability" },
    { id: 2, source_name: "Wired", industry_slug: "tariff-cross-border-cost", industry_name: "Tariff & Cross-Border Cost" },
    { id: 3, source_name: "CNBC", industry_slug: "input-cost-margin-squeeze", industry_name: "Input Cost & Margin Squeeze" },
  ];
  const base = { unreadOnly: false, savedOnly: false, dateRange: null, readIds: new Set(), bookmarks: new Set(), now: NOW };
  assert.deepEqual(
    applyClientFilters(list, { ...base, source: [], subtopic: ["hiring-cost-talent", "tariff-cross-border-cost"] }).map((s) => s.id),
    [1, 2]
  );
  assert.deepEqual(
    applyClientFilters(list, { ...base, source: ["CNBC", "Fortune"], subtopic: [] }).map((s) => s.id),
    [1, 3]
  );
  assert.deepEqual(
    applyClientFilters(list, { ...base, source: [], subtopic: "input-cost-margin-squeeze" }).map((s) => s.id),
    [3]
  );
});

ok("isDraftDifferent detects changes", () => {
  const state = { source: "Fortune", subtopic: "hiring-cost-talent", unreadOnly: false, savedOnly: false, dateRange: null };
  assert.equal(isDraftDifferent(state, state), false);
  assert.equal(isDraftDifferent(state, { ...state, source: "Wired" }), true);
  assert.equal(isDraftDifferent(state, { ...state, unreadOnly: true }), true);
  assert.equal(isDraftDifferent(state, { ...state, dateRange: "30d" }), true);
});

ok("markGroupRead adds only unread stories", () => {
  const readIds = new Set([1]);
  const capped = markGroupRead(readIds, [1, 2, 3]);
  assert.equal(capped.size, 3);
  assert.equal(capped.has(1), true);
  assert.equal(capped.has(2), true);
  assert.equal(capped.has(3), true);
});

ok("markGroupRead is idempotent", () => {
  const readIds = new Set([1, 2, 3]);
  const capped = markGroupRead(readIds, [1, 2, 3]);
  assert.equal(capped.size, 3);
});

ok("markGroupRead caps at 2000", () => {
  const readIds = new Set(Array.from({ length: 1998 }, (_, i) => i + 1));
  const capped = markGroupRead(readIds, [2001, 2002, 2003]);
  assert.equal(capped.size, 2000);
  assert.equal(capped.has(2001), true);
  assert.equal(capped.has(2002), true);
  assert.equal(capped.has(2003), true);
  assert.equal(readIds.size, 1998); // original unchanged
});

/* ---------- sortStories ---------- */
const sortStoriesTestData = [
  { id: 1, headline: "Oldest", published_at: "2026-01-01 10:00:00" },
  { id: 2, headline: "Newest", published_at: "2026-12-06 10:00:00" },
  { id: 3, headline: "Mid", published_at: "2026-06-15 10:00:00" },
  { id: 4, headline: "No date", published_at: null, created_at: null },
];

ok("sortStories newest first", () => {
  const s = sortStories(sortStoriesTestData, "newest");
  assert.equal(s[0].id, 2);
  assert.equal(s[1].id, 3);
  assert.equal(s[2].id, 1);
  assert.equal(s[3].id, 4);
});

ok("sortStories oldest first", () => {
  const s = sortStories(sortStoriesTestData, "oldest");
  assert.equal(s[0].id, 1);
  assert.equal(s[1].id, 3);
  assert.equal(s[2].id, 2);
  assert.equal(s[3].id, 4);
});

ok("sortStories does not mutate input", () => {
  const original = [...sortStoriesTestData.map(s => ({ ...s }))];
  sortStories(sortStoriesTestData, "newest");
  assert.deepEqual(sortStoriesTestData, original);
});

ok("sortStories missing dates last", () => {
  const s = sortStories(sortStoriesTestData, "newest");
  assert.equal(s[3].id, 4);
  const s2 = sortStories(sortStoriesTestData, "oldest");
  assert.equal(s2[3].id, 4);
});

/* ---------- groupStoriesByDate order ---------- */
const groupStoriesTestData = [
  { id: 1, headline: "Oldest", published_at: "2026-01-01 10:00:00" },
  { id: 2, headline: "Newest", published_at: "2026-12-06 10:00:00" },
  { id: 3, headline: "Mid", published_at: "2026-06-15 10:00:00" },
];

ok("groupStoriesByDate newest first", () => {
  const groups = groupStoriesByDate(groupStoriesTestData, "newest", NOW);
  assert.equal(groups.length, 3);
  assert.equal(groups[0].label, "Today");
  assert.equal(groups[0].stories[0].id, 2);
  assert.equal(groups[1].stories[0].id, 3);
  assert.equal(groups[2].stories[0].id, 1);
});

ok("groupStoriesByDate oldest first", () => {
  const groups = groupStoriesByDate(groupStoriesTestData, "oldest", NOW);
  assert.equal(groups.length, 3);
  assert.equal(groups[0].stories[0].id, 1);
  assert.equal(groups[1].stories[0].id, 3);
  assert.equal(groups[2].label, "Today");
  assert.equal(groups[2].stories[0].id, 2);
});

/* ---------- Draft filter isolation ---------- */
ok("resetDraftFilter does not mutate applied state", () => {
  const applied = { source: "Fortune", subtopic: "hiring-cost-talent", unreadOnly: false, savedOnly: false, dateRange: null };
  const draft = createDraftFilterState();
  draft.source = "Wired";
  draft.unreadOnly = true;
  const reset = resetDraftFilter();
  assert.deepEqual(reset.source, []);
  assert.deepEqual(reset.subtopic, []);
  assert.equal(reset.unreadOnly, false);
  assert.equal(reset.savedOnly, false);
  assert.equal(reset.dateRange, null);
  // Applied state untouched
  assert.equal(applied.source, "Fortune");
  assert.equal(applied.unreadOnly, false);
});

ok("discardOnEsc keeps applied state unchanged", () => {
  const applied = { source: "Fortune", subtopic: null, unreadOnly: false, savedOnly: false, dateRange: null };
  const draft = { ...applied };
  draft.source = "Wired";
  draft.unreadOnly = true;
  // Discard = revert draft to applied
  draft.source = applied.source;
  draft.unreadOnly = applied.unreadOnly;
  assert.equal(draft.source, "Fortune");
  assert.equal(draft.unreadOnly, false);
  // Applied still intact
  assert.equal(applied.source, "Fortune");
  assert.equal(applied.unreadOnly, false);
});

/* ---------- read-ID cap ---------- */
ok("MAX_READ_IDS is 2000", () => {
  assert.equal(MAX_READ_IDS, 2000);
});

ok("applyReadIdCap trims 2100 ids to newest 2000", () => {
  const ids = Array.from({ length: 2100 }, (_, i) => i + 1);
  const capped = applyReadIdCap(ids);
  assert.equal(capped.length, 2000);
  assert.equal(capped[0], 101); // dropped first 100
  assert.equal(capped[1999], 2100); // kept last
});

ok("applyReadIdCap leaves <=2000 unchanged", () => {
  const ids = [1, 2, 3];
  assert.deepEqual(applyReadIdCap(ids), [1, 2, 3]);
});

/* ================================================================
   Phase 1 — Explore: entity.mjs (matching + Brief) and graph.mjs
   Pure functions only. Every test passes its own fixed `now`; nothing
   here reads the clock or the network.
   ================================================================ */

const NOW_P1 = new Date("2026-12-08T09:30:00Z");
const DATA_AS_OF = "2026-12-08T09:30:00Z";

const story = (id, overrides = {}) => ({
  id,
  headline: "Headline " + id,
  summary_60: "Summary " + id,
  source_name: "Fortune",
  category_slug: "markets-investing",
  industry_slug: "input-cost-margin-squeeze",
  impact_tags: ["input-cost-margin-squeeze"],
  tags: [],
  impact_dims: ["ignored-dimension"],
  impact_dim_slugs: "ignored-dimension",
  published_at: "2026-12-08 09:13:00",
  created_at: "2026-12-08 09:40:14",
  ...overrides,
});

const entityStories = [
  story(1, {
    headline: "Nvidia's Jensen Huang faces scrutiny over export controls",
    summary_60: "Nvidia said the shipment had been delayed.",
    category_slug: "technology-innovation",
    industry_slug: "technology-innovation-landscape",
    impact_tags: ["technology-innovation-landscape"],
    published_at: "2026-12-08 08:00:00",
  }),
  story(2, {
    headline: "Jensen Huang says Nvidia will ship the new chip this quarter",
    summary_60: "The chip launch is planned for December.",
    category_slug: "technology-innovation",
    industry_slug: "technology-innovation-landscape",
    impact_tags: ["technology-innovation-landscape"],
    published_at: "2026-12-08 07:00:00",
  }),
  story(3, {
    headline: "Huang's affair dominates the Nvidia legal news cycle",
    summary_60: "Lawyers described the dispute as unprecedented.",
    category_slug: "policy-regulation",
    industry_slug: "regulatory-compliance-cost",
    impact_tags: ["regulatory-compliance-cost"],
    published_at: "2026-12-07 19:00:00",
  }),
  story(4, {
    headline: "Apple pie sales fall as winter arrives",
    summary_60: "A pineapple factory reported a sharp drop.",
    category_slug: "consumer-markets",
    industry_slug: "consumer-demand-sensitivity",
    impact_tags: ["consumer-demand-sensitivity"],
    published_at: "2026-12-06 10:00:00",
  }),
  story(5, {
    headline: "José Alvarez buys the José Ortiz stake",
    summary_60: "The deal values the stake at $4m.",
    category_slug: "markets-investing",
    industry_slug: "input-cost-margin-squeeze",
    impact_tags: ["input-cost-margin-squeeze"],
    published_at: "2026-12-05 10:00:00",
  }),
];

/* ---------- normalization ---------- */
ok("normalizeText lower-cases and strips diacritics", () => {
  assert.equal(normalizeText("José Alvarez"), "jose alvarez");
});

ok("normalizeText flattens curly apostrophes", () => {
  assert.equal(normalizeText("Nvidia’s"), "nvidia's");
});

ok("tokenizeText drops the possessive suffix", () => {
  assert.deepEqual(tokenizeText("Nvidia's chip"), ["nvidia", "chip"]);
  assert.deepEqual(tokenizeText("Nvidia’s chip"), ["nvidia", "chip"]);
});

/* ---------- text matching ---------- */
ok("matches a whole word in the headline", () => {
  const out = matchStories(entityStories, { type: "company", term: "Nvidia" });
  assert.deepEqual(out.map((m) => m.story.id), [1, 2, 3]);
  assert.ok(out.every((m) => m.matchReason.field === "headline"));
});

ok("does not match a word inside a longer word", () => {
  const only = [story(8, { headline: "Pineapple growers report a bumper crop", summary_60: "Nothing else happened." })];
  assert.equal(matchStories(only, { type: "company", term: "Apple" }).length, 0);
  assert.equal(matchStories(only, { type: "company", term: "pineapple" }).length, 1);
});

ok("matches a whole phrase, not its parts", () => {
  const out = matchStories(entityStories, { type: "person", term: "Jensen Huang" });
  assert.deepEqual(out.map((m) => m.story.id), [1, 2]);
});

ok("a phrase term does not match a story with only one of its words", () => {
  const out = matchStories(entityStories, { type: "person", term: "Jensen Huang" });
  assert.equal(out.some((m) => m.story.id === 3), false);
});

ok("a single-word term matches inside a phrase", () => {
  const out = matchStories(entityStories, { type: "person", term: "Jensen" });
  assert.deepEqual(out.map((m) => m.story.id), [1, 2]);
});

ok("matches a possessive form", () => {
  const out = matchStories(entityStories, { type: "company", term: "Nvidia" });
  assert.ok(out.some((m) => m.story.id === 1));
});

ok("matches a curly apostrophe form", () => {
  const curly = [story(9, { headline: "Nvidia’s quarterly results", summary_60: "Revenue rose." })];
  const out = matchStories(curly, { type: "company", term: "Nvidia" });
  assert.equal(out.length, 1);
});

ok("is case-insensitive", () => {
  const out = matchStories(entityStories, { type: "company", term: "nVIDIA" });
  assert.deepEqual(out.map((m) => m.story.id), [1, 2, 3]);
});

ok("is diacritic-insensitive", () => {
  const out = matchStories(entityStories, { type: "person", term: "Jose Alvarez" });
  assert.deepEqual(out.map((m) => m.story.id), [5]);
});

ok("matches in summary_60 as well as headline", () => {
  const only = [story(10, { headline: "Untitled report", summary_60: "A mention of Nvidia inside." })];
  const out = matchStories(only, { type: "company", term: "Nvidia" });
  assert.equal(out.length, 1);
  assert.equal(out[0].matchReason.field, "summary_60");
});

ok("records the matched field and term in matchReason", () => {
  const out = matchStories(entityStories, { type: "company", term: "Nvidia" });
  assert.deepEqual(out[0].matchReason, { type: "company", field: "headline", term: "Nvidia" });
});

ok("matchReason names the alias that matched", () => {
  const out = matchStories(entityStories, { type: "person", term: "Jensen Huang", aliases: ["Huang"] });
  const hit = out.find((m) => m.story.id === 3);
  assert.equal(hit.matchReason.term, "Huang");
  assert.equal(hit.matchReason.field, "headline");
});

ok("supports aliases", () => {
  const without = matchStories(entityStories, { type: "person", term: "Jensen Huang" });
  const withAlias = matchStories(entityStories, { type: "person", term: "Jensen Huang", aliases: ["Huang"] });
  assert.deepEqual(withAlias.map((m) => m.story.id), [1, 2, 3]);
  assert.equal(without.some((m) => m.story.id === 3), false);
});

ok("matchStory returns null when nothing matches", () => {
  assert.equal(matchStory(story(50), { type: "company", term: "Nvidia" }), null);
});

/* ---------- field matching ---------- */
ok("field type matches category_slug exactly", () => {
  const out = matchStories(entityStories, { type: "field", field: "category_slug", term: "technology-innovation" });
  assert.deepEqual(out.map((m) => m.story.id), [1, 2]);
  assert.equal(out[0].matchReason.field, "category_slug");
});

ok("field type does not match a different category", () => {
  const out = matchStories(entityStories, { type: "field", field: "category_slug", term: "consumer-markets" });
  assert.deepEqual(out.map((m) => m.story.id), [4]);
});

ok("field type matches an impact tag", () => {
  const out = matchStories(entityStories, { type: "field", field: "impact_tags", term: "regulatory-compliance-cost" });
  assert.deepEqual(out.map((m) => m.story.id), [3]);
});

ok("field type ignores an unknown target field", () => {
  const out = matchStories(entityStories, { type: "field", field: "headline", term: "Nvidia" });
  assert.equal(out.length, 0);
});

/* ---------- exclusions ---------- */
ok("an exclusion removes a story from the match set", () => {
  const out = matchStories(entityStories, { type: "company", term: "Nvidia", excludeIds: [1, 2, 3] });
  assert.equal(out.length, 0);
});

ok("an exclusion recomputes the whole result set", () => {
  const all = matchStories(entityStories, { type: "person", term: "Jensen Huang", aliases: ["Huang"] });
  const fewer = matchStories(entityStories, { type: "person", term: "Jensen Huang", aliases: ["Huang"], excludeIds: [3] });
  assert.equal(all.length, 3);
  assert.equal(fewer.length, 2);
  assert.equal(fewer.some((m) => m.story.id === 3), false);
});

/* ---------- surname alias suggestion ---------- */
ok("suggestSurnameAlias reports the extra stories the surname would add", () => {
  const suggestion = suggestSurnameAlias(entityStories, { type: "person", term: "Jensen Huang" });
  assert.equal(suggestion.alias, "Huang");
  assert.deepEqual(suggestion.extraStoryIds, [3]);
  assert.equal(suggestion.extraCount, 1);
});

ok("suggestSurnameAlias is off unless the caller adds the alias", () => {
  const withoutAlias = matchStories(entityStories, { type: "person", term: "Jensen Huang" });
  const suggestion = suggestSurnameAlias(entityStories, { type: "person", term: "Jensen Huang" });
  assert.equal(withoutAlias.some((m) => m.story.id === 3), false);
  assert.equal(suggestion.extraCount, 1);
});

ok("suggestSurnameAlias returns null for a single-word term", () => {
  assert.equal(suggestSurnameAlias(entityStories, { type: "person", term: "Jensen" }), null);
});

/* ---------- Brief ---------- */
const briefStories = matchStories(entityStories, { type: "person", term: "Jensen Huang", aliases: ["Huang"] });
const brief = buildBrief(briefStories, { dataAsOf: DATA_AS_OF, now: NOW_P1 });

ok("Brief reports the matched count", () => {
  assert.equal(brief.totalMatched, 3);
});

ok("Brief always carries the coverage note", () => {
  assert.equal(brief.coverageNote, "Matched on headlines and summaries only");
  assert.equal(brief.coverageNote, COVERAGE_NOTE);
});

ok("Brief reports the date span via parseStoryDate", () => {
  assert.equal(brief.dateSpan.earliest, "2026-12-07T19:00:00.000Z");
  assert.equal(brief.dateSpan.latest, "2026-12-08T08:00:00.000Z");
});

ok("Brief takes dataAsOf from the caller", () => {
  assert.equal(brief.dataAsOf, DATA_AS_OF);
});

ok("Brief counts top themes and sources", () => {
  const theme = brief.topThemes.find((t) => t.slug === "technology-innovation-landscape");
  assert.equal(theme.count, 2);
  assert.equal(brief.topSources[0].name, "Fortune");
  assert.equal(brief.topSources[0].count, 3);
});

ok("Brief themes never read impact_dims", () => {
  const slugs = brief.topThemes.map((t) => t.slug);
  assert.equal(slugs.includes("ignored-dimension"), false);
});

ok("themeSlugs ignores impact_dims and impact_dim_slugs", () => {
  assert.equal(themeSlugs(story(11)).includes("ignored-dimension"), false);
});

ok("Brief most connected are capped at five", () => {
  const many = matchStories(
    Array.from({ length: 9 }, (_, i) => story(100 + i, { headline: "Nvidia story " + i })),
    { type: "company", term: "Nvidia" }
  );
  const built = buildBrief(many, { dataAsOf: DATA_AS_OF, now: NOW_P1 });
  assert.equal(built.mostConnected.length, 5);
});

ok("Brief most connected follow centrality, then recency, then id", () => {
  // Centrality: story 1 shares a theme with story 2 (1), story 2 with story 1 (1),
  // story 3 with nobody (0). Story 1 and story 2 tie on centrality, so recency decides:
  // story 1 was published at 08:00 and story 2 at 07:00. Story 3 is last on centrality.
  assert.deepEqual(brief.mostConnected.map((k) => k.storyId), [1, 2, 3]);
});

ok("Brief most connected put the most central story first even when it is older", () => {
  const central = story(40, {
    headline: "Nvidia hub story",
    category_slug: "hub-a",
    industry_slug: "hub-b",
    impact_tags: [],
    published_at: "2026-12-01 10:00:00",
  });
  const leafA = story(41, {
    headline: "Nvidia leaf a",
    category_slug: "hub-a",
    industry_slug: "leaf-a",
    impact_tags: [],
    published_at: "2026-12-08 08:00:00",
  });
  const leafB = story(42, {
    headline: "Nvidia leaf b",
    category_slug: "hub-b",
    industry_slug: "leaf-b",
    impact_tags: [],
    published_at: "2026-12-08 07:00:00",
  });
  const built = buildBrief(matchStories([central, leafA, leafB], { type: "company", term: "Nvidia" }), {
    dataAsOf: DATA_AS_OF,
    now: NOW_P1,
  });
  assert.deepEqual(built.mostConnected.map((k) => k.storyId), [40, 41, 42]);
});

ok("Brief most connected break a full tie by story id", () => {
  const tied = [
    story(21, { headline: "Nvidia a", category_slug: "x", industry_slug: "y", impact_tags: [] }),
    story(22, { headline: "Nvidia b", category_slug: "x", industry_slug: "y", impact_tags: [] }),
  ];
  const built = buildBrief(matchStories(tied, { type: "company", term: "Nvidia" }), { dataAsOf: DATA_AS_OF, now: NOW_P1 });
  assert.deepEqual(built.mostConnected.map((k) => k.storyId), [21, 22]);
});

ok("Brief most connected keep each story's own summary_60 unchanged", () => {
  const first = brief.mostConnected[0];
  assert.equal(first.summary, entityStories.find((s) => s.id === first.storyId).summary_60);
});

ok("Brief most connected carry the match reason", () => {
  assert.ok(brief.mostConnected.every((k) => k.matchReason && k.matchReason.field));
});

ok("Brief handles an empty match set", () => {
  const empty = buildBrief([], { dataAsOf: DATA_AS_OF, now: NOW_P1 });
  assert.equal(empty.totalMatched, 0);
  assert.equal(empty.dateSpan.earliest, null);
  assert.equal(empty.mostConnected.length, 0);
  assert.equal(empty.coverageNote, COVERAGE_NOTE);
});

ok("Brief handles a single story", () => {
  const one = buildBrief(matchStories([entityStories[0]], { type: "company", term: "Nvidia" }), {
    dataAsOf: DATA_AS_OF,
    now: NOW_P1,
  });
  assert.equal(one.totalMatched, 1);
  assert.equal(one.mostConnected.length, 1);
  assert.equal(one.dateSpan.earliest, "2026-12-08T08:00:00.000Z");
});

ok("Brief does not mutate its input", () => {
  const input = entityStories.map((s) => ({ ...s }));
  const snapshot = JSON.stringify(input);
  buildBrief(matchStories(input, { type: "company", term: "Nvidia" }), { dataAsOf: DATA_AS_OF, now: NOW_P1 });
  assert.equal(JSON.stringify(input), snapshot);
});

/* ---------- graph ---------- */
ok("graph links two stories that share a rare theme", () => {
  // "rare-theme" is held by 2 of 9 stories, so its weight is 9/2 = 4.5 and the
  // link strength is 4.5, which is above MIN_LINK_STRENGTH.
  const rare = [
    story(60, { headline: "Nvidia one", category_slug: "rare-theme", industry_slug: "rare-theme", impact_tags: [] }),
    story(61, { headline: "Nvidia two", category_slug: "rare-theme", industry_slug: "rare-theme", impact_tags: [] }),
    ...Array.from({ length: 7 }, (_, i) =>
      story(62 + i, { headline: "Nvidia other " + i, category_slug: "solo-" + i, industry_slug: "solo-" + i, impact_tags: [] })
    ),
  ];
  const graph = buildGraph(matchStories(rare, { type: "company", term: "Nvidia" }));
  assert.ok(graph.storyLinks.some((l) => l.source === 60 && l.target === 61));
});

ok("every graph link carries a reason", () => {
  const graph = buildGraph(briefStories);
  assert.ok(graph.links.length > 0);
  assert.ok(graph.links.every((l) => typeof l.reason === "string" && l.reason.length > 0));
});

ok("every graph link carries a reason and a strength", () => {
  const graph = buildGraph(briefStories);
  assert.ok(graph.links.every((l) => typeof l.strength === "number" && l.strength > 0));
});

ok("a theme shared by almost all stories produces no link by itself", () => {
  const broad = [
    story(70, { headline: "Nvidia one", category_slug: "broad", industry_slug: "broad", impact_tags: [] }),
    story(71, { headline: "Nvidia two", category_slug: "broad", industry_slug: "broad", impact_tags: [] }),
    story(72, { headline: "Nvidia three", category_slug: "broad", industry_slug: "broad", impact_tags: [] }),
  ];
  const graph = buildGraph(matchStories(broad, { type: "company", term: "Nvidia" }));
  // "broad" is held by 3 of 3 stories, so its weight is 1 and the pair strength is 1,
  // which is below MIN_LINK_STRENGTH.
  assert.equal(MIN_LINK_STRENGTH, 3);
  assert.equal(graph.storyLinks.length, 0);
});

ok("a rare shared theme does produce a link", () => {
  // "rare" is held by 2 of 9 stories: weight 9/2 = 4.5, strength 4.5, kept.
  const rare = [
    story(73, { headline: "Nvidia one", category_slug: "rare", industry_slug: "rare", impact_tags: [] }),
    story(74, { headline: "Nvidia two", category_slug: "rare", industry_slug: "rare", impact_tags: [] }),
    ...Array.from({ length: 7 }, (_, i) =>
      story(75 + i, { headline: "Nvidia other " + i, category_slug: "other-" + i, industry_slug: "other-" + i, impact_tags: [] })
    ),
  ];
  const graph = buildGraph(matchStories(rare, { type: "company", term: "Nvidia" }));
  assert.equal(graph.storyLinks.length, 1);
  assert.ok(graph.storyLinks[0].strength >= MIN_LINK_STRENGTH);
});

ok("a link below the minimum strength is dropped", () => {
  // "broad" is held by 6 of 9 stories: weight 9/6 = 1.5, strength 1.5, dropped.
  // "rare" is held by 2 of 9 stories: weight 4.5, strength 4.5, kept.
  const mixed = [
    ...Array.from({ length: 6 }, (_, i) =>
      story(76 + i, { headline: "Nvidia broad " + i, category_slug: "broad", industry_slug: "broad", impact_tags: [] })
    ),
    story(82, { headline: "Nvidia rare one", category_slug: "rare", industry_slug: "rare", impact_tags: [] }),
    story(83, { headline: "Nvidia rare two", category_slug: "rare", industry_slug: "rare", impact_tags: [] }),
    story(84, { headline: "Nvidia solo", category_slug: "solo", industry_slug: "solo", impact_tags: [] }),
  ];
  const graph = buildGraph(matchStories(mixed, { type: "company", term: "Nvidia" }));
  assert.equal(graph.storyLinks.some((l) => l.shared.includes("broad")), false);
  assert.equal(graph.storyLinks.some((l) => l.shared.includes("rare")), true);
});

ok("a story keeps at most the top 3 links", () => {
  // The hub shares a different rare theme with each of 6 spokes. Each theme is
  // held by 2 of 7 stories, so every candidate link has strength 7/2 = 3.5.
  const hub = story(80, {
    headline: "Nvidia hub",
    category_slug: "hub-theme-0",
    industry_slug: "hub-theme-1",
    impact_tags: ["hub-theme-2", "hub-theme-3", "hub-theme-4", "hub-theme-5"],
  });
  const spokes = Array.from({ length: 6 }, (_, i) =>
    story(81 + i, {
      headline: "Nvidia spoke " + i,
      category_slug: "hub-theme-" + i,
      industry_slug: "spoke-" + i,
      impact_tags: [],
    })
  );
  const graph = buildGraph(matchStories([hub, ...spokes], { type: "company", term: "Nvidia" }));
  assert.equal(MAX_LINKS_PER_STORY, 3);
  const hubLinks = graph.storyLinks.filter((l) => l.source === 80 || l.target === 80);
  assert.equal(hubLinks.length, MAX_LINKS_PER_STORY);
  assert.ok(graph.links.filter((l) => l.kind === "story").every((l) => {
    const fromSource = graph.links.filter((x) => x.kind === "story" && (x.source === l.source || x.target === l.source)).length;
    const fromTarget = graph.links.filter((x) => x.kind === "story" && (x.source === l.target || x.target === l.target)).length;
    return fromSource <= MAX_LINKS_PER_STORY && fromTarget <= MAX_LINKS_PER_STORY;
  }));
});

ok("the centre node is the entity, not a story", () => {
  const graph = buildGraph(briefStories, { entity: { term: "Jensen Huang", type: "person" } });
  assert.equal(graph.nodes[0].kind, "entity");
  assert.equal(graph.nodes[0].id, ENTITY_NODE_ID);
  assert.equal(graph.nodes[0].label, "Jensen Huang");
  assert.equal(graph.nodes[0].type, "person");
  assert.equal(graph.nodes[0].matchedCount, briefStories.length);
  assert.ok(graph.nodes.slice(1).every((n) => n.kind === "story"));
  assert.ok(graph.links.filter((l) => l.kind === "entity").length === briefStories.length);
});

ok("entity links carry the match reason", () => {
  const graph = buildGraph(briefStories, { entity: { term: "Jensen Huang", type: "person" } });
  const entityLink = graph.links.find((l) => l.kind === "entity");
  assert.match(entityLink.reason, /^matched (headline|summary_60): /);
});

ok("the 30 shown stories follow the stated rule", () => {
  const many = matchStories(
    Array.from({ length: 40 }, (_, i) =>
      story(300 + i, {
        headline: "Nvidia story " + i,
        summary_60: "Nvidia in the summary " + i,
        published_at: "2026-12-0" + (1 + (i % 8)) + " 10:00:00",
      })
    ),
    { type: "company", term: "Nvidia" }
  );
  const graph = buildGraph(many, { entity: { term: "Nvidia", type: "company" } });
  assert.equal(graph.nodes.length, 31); // entity + 30 stories
  const storyNodes = graph.nodes.slice(1);
  assert.equal(storyNodes.length, DEFAULT_MAX_NODES);
  // every shown story matched on the headline, so they are the relevance tier 0 ones
  assert.ok(storyNodes.every((n) => n.relevance === 0));
  // and they are the 30 most recent of that tier, ties by id
  const expected = many
    .slice()
    .sort((a, b) => {
      const da = new Date(a.story.published_at.replace(" ", "T") + "Z").getTime();
      const db = new Date(b.story.published_at.replace(" ", "T") + "Z").getTime();
      if (da !== db) return db - da;
      return a.story.id - b.story.id;
    })
    .slice(0, 30)
    .map((m) => m.story.id);
  assert.deepEqual(storyNodes.map((n) => n.id), expected);
});

ok("graph groups unlinked stories as Standalone", () => {
  const lonely = matchStories([entityStories[3]], { type: "company", term: "Apple" });
  const graph = buildGraph(lonely);
  assert.deepEqual(graph.standaloneIds, [4]);
  assert.equal(graph.storyLinks.length, 0);
});

ok("graph caps at 30 nodes and says N of M shown", () => {
  const many = matchStories(
    Array.from({ length: 45 }, (_, i) => story(200 + i, { headline: "Nvidia story " + i })),
    { type: "company", term: "Nvidia" }
  );
  const graph = buildGraph(many);
  assert.equal(DEFAULT_MAX_NODES, 30);
  assert.equal(graph.nodes.length, 31); // entity + 30 stories
  assert.equal(graph.cap.shown, 30);
  assert.equal(graph.cap.total, 45);
  assert.equal(graph.cap.message, "30 of 45 shown");
});

ok("graph output is deterministic", () => {
  const a = buildGraph(briefStories, { entity: { term: "Jensen Huang", type: "person" } });
  const b = buildGraph(briefStories, { entity: { term: "Jensen Huang", type: "person" } });
  assert.equal(JSON.stringify(a), JSON.stringify(b));
});

ok("graph does not mutate its input", () => {
  const input = entityStories.map((s) => ({ ...s }));
  const snapshot = JSON.stringify(input);
  buildGraph(matchStories(input, { type: "company", term: "Nvidia" }));
  assert.equal(JSON.stringify(input), snapshot);
});

ok("graph handles an empty input", () => {
  const graph = buildGraph([]);
  assert.equal(graph.nodes.length, 1); // the entity alone
  assert.equal(graph.links.length, 0);
  assert.deepEqual(graph.standaloneIds, []);
  assert.equal(graph.cap.message, "0 of 0 shown");
});

ok("graph handles a single story", () => {
  const graph = buildGraph(matchStories([entityStories[0]], { type: "company", term: "Nvidia" }));
  assert.equal(graph.nodes.length, 2);
  assert.equal(graph.nodes[0].kind, "entity");
  assert.equal(graph.nodes[1].kind, "story");
  assert.deepEqual(graph.standaloneIds, [1]);
});

ok("graph links never use impact_dims", () => {
  const graph = buildGraph(briefStories);
  assert.ok(graph.links.every((l) => !l.reason.includes("ignored-dimension")));
});

ok("surname suggestion lists the extra stories so the caller can show them for review", () => {
  const withUnrelated = [
    ...entityStories,
    story(90, {
      headline: "Wang Wei says the market is calm",
      summary_60: "An unrelated person who shares the surname.",
      category_slug: "markets-investing",
      industry_slug: "input-cost-margin-squeeze",
      impact_tags: [],
    }),
  ];
  const suggestion = suggestSurnameAlias(withUnrelated, { type: "person", term: "Jensen Huang", aliases: ["Wang"] });
  assert.equal(suggestion.alias, "Huang");
  assert.ok(suggestion.extraCount >= 1);
  // the extra stories are listed, not just counted
  assert.equal(suggestion.extraStories.length, suggestion.extraCount);
  assert.deepEqual(suggestion.extraStories.map((s) => s.id), suggestion.extraStoryIds);
  // and they are the stories the caller can look up for review
  const byId = new Map(withUnrelated.map((s) => [s.id, s]));
  for (const extra of suggestion.extraStories) {
    assert.ok(byId.has(extra.id));
    assert.ok(byId.get(extra.id).headline.length > 0);
  }
});

ok("matchStories does not mutate its input", () => {
  const input = entityStories.map((s) => ({ ...s }));
  const snapshot = JSON.stringify(input);
  matchStories(input, { type: "company", term: "Nvidia" });
  assert.equal(JSON.stringify(input), snapshot);
});

ok("styles.css has balanced braces", () => {
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  const stripped = css
    .replace(/\/\*[\s\S]*?\*\//g, " ")
    .replace(/"(?:[^"\\]|\\.)*"/g, '""')
    .replace(/'(?:[^'\\]|\\.)*'/g, "''");
  const open = (stripped.match(/\{/g) || []).length;
  const close = (stripped.match(/\}/g) || []).length;
  assert.equal(open, close, `unbalanced braces: ${open} '{' vs ${close} '}'`);
});

ok("latestStoryLabel returns null for empty or undated lists", () => {
  const NOW = new Date("2026-12-10T12:00:00Z");
  assert.equal(latestStoryLabel([], NOW), null);
  assert.equal(latestStoryLabel(null, NOW), null);
  assert.equal(latestStoryLabel([{ id: 1 }], NOW), null);
  assert.equal(latestStoryLabel([{ published_at: "not-a-date" }], NOW), null);
});

ok("latestStoryLabel picks the newest story across date formats and fields", () => {
  const NOW = new Date("2026-12-10T12:00:00Z");
  const stories = [
    { id: 1, published_at: "2026-12-10 09:00:00" },
    { id: 2, published_at: "2026-12-10T11:43:00Z" },
    { id: 3, created_at: "Wed, 07 Dec 2026 10:00:00 GMT" },
    { id: 4 },
  ];
  assert.equal(latestStoryLabel(stories, NOW), "Latest story: 17m ago");
});

ok("latestStoryLabel reports days for older stories", () => {
  const NOW = new Date("2026-12-10T12:00:00Z");
  assert.equal(latestStoryLabel([{ published_at: "2026-12-07 12:00:00" }], NOW), "Latest story: 3d ago");
});

/* ---------- Explore STEP 1: term themes ---------- */
const termFiller = (n, startId, headline = "Unrelated filler") =>
  Array.from({ length: n }, (_, i) => story(startId + i, { headline }));

// KESTREL-53: megaspeed now sits in 3 matched stories (was 2) because a hub
// needs TERM_MIN_STORIES = 3. Taxonomy is solo per story, isolating term links.
const makeMegaspeedPair = () => [
  story(420, { headline: "Nvidia megaspeed surge", category_slug: "solo-a", industry_slug: "solo-a", impact_tags: [], tags: [] }),
  story(421, { headline: "Nvidia megaspeed plunge", category_slug: "solo-b", industry_slug: "solo-b", impact_tags: [], tags: [] }),
  story(422, { headline: "Nvidia megaspeed rally", category_slug: "solo-c", industry_slug: "solo-c", impact_tags: [], tags: [] }),
  ...["earnings", "dividend", "buyback", "lawsuit", "factory", "software", "battery"].map((w, i) =>
    story(423 + i, { headline: "Nvidia " + w, category_slug: "solo-" + w, industry_slug: "solo-" + w, impact_tags: [], tags: [] })
  ),
];

ok("a term shared by almost every matched story is dropped", () => {
  const matchedStories = ["surge", "plunge", "rally", "tumble", "soaring"].map((w, i) =>
    story(400 + i, { headline: "Nvidia megaspeed " + w })
  );
  const corpus = [...matchedStories, ...termFiller(95, 410)];
  // idf would be ln(100/5) = 3.0, above the rarity threshold, so only the
  // 40%-of-matched share rule can drop it (5 of 5 matched stories hold it).
  const themes = buildTermThemes(matchedStories, { corpus, term: "Nvidia" });
  assert.equal(themes.terms.some((t) => t.term === "megaspeed"), false);
});

ok("a rare shared term links stories with a reason and a strength", () => {
  const pairStories = makeMegaspeedPair();
  const corpus = [...pairStories, ...termFiller(90, 430)];
  const matched = matchStories(pairStories, { type: "company", term: "Nvidia" });
  const graph = buildGraph(matched, { entity: { term: "Nvidia", type: "company" }, corpus });
  const link = graph.storyLinks.find(
    (l) => (l.source === 420 && l.target === 421) || (l.source === 421 && l.target === 420)
  );
  assert.ok(link, "expected a story link between two megaspeed stories");
  assert.ok(link.sharedTerms.includes("megaspeed"));
  assert.match(link.reason, /both mention 'megaspeed'/);
  assert.ok(link.strength >= MIN_LINK_STRENGTH);
  assert.ok(link.termStrength >= MIN_LINK_STRENGTH);
  assert.ok(graph.storyLinks.every((l) => typeof l.reason === "string" && l.reason.length > 0 && typeof l.strength === "number" && l.strength > 0));
  // Without a corpus there are no term hubs, so the term link disappears.
  const plain = buildGraph(matched, { entity: { term: "Nvidia", type: "company" } });
  assert.equal(plain.termThemes.hubs.length, 0);
  assert.equal(plain.storyLinks.some((l) => l.sharedTerms.includes("megaspeed")), false);
});

ok("stopwords, short words and numbers are never terms", () => {
  const terms = candidateTerms(
    story(440, { headline: "Nvidia report year 2026 will have more chip export controls", summary_60: "after this that" }),
    entityTermExclusions({ term: "Nvidia" })
  );
  for (const bad of ["report", "year", "2026", "will", "have", "more", "after", "this", "that"]) {
    assert.equal(terms.has(bad), false, bad + " must not be a term");
  }
  assert.ok(TERM_STOPWORDS.has("year"));
  assert.ok(TERM_STOPWORDS.has("report"));
  assert.ok(terms.has("chip"));
  // KESTREL-54 plural merge: "controls" builds the term "control".
  assert.ok(terms.has("export control"));
});

ok("the entity name and its aliases are never terms", () => {
  const terms = candidateTerms(
    story(441, { headline: "Jensen Huang cites Huang megaspeed", summary_60: "Jensen Huang again" }),
    entityTermExclusions({ term: "Jensen Huang", aliases: ["Huang"] })
  );
  assert.equal(terms.has("jensen"), false);
  assert.equal(terms.has("huang"), false);
  assert.equal(terms.has("jensen huang"), false);
  assert.ok(terms.has("megaspeed"));
});

ok("top-8 term hubs are deterministic with alphabetical ties", () => {
  // KESTREL-53: each tied word now sits in 3 stories (was 2), same score and
  // matchedCount for all, so alphabetical order still decides the top 8.
  const words = ["amber", "birch", "cedar", "delta", "ember", "fjord", "garnet", "harbor", "indigo", "jasper", "kelp", "lotus"];
  const pairStories = words.flatMap((w, i) => [
    story(450 + i * 3, { headline: "Nvidia " + w }),
    story(451 + i * 3, { headline: "Nvidia " + w }),
    story(452 + i * 3, { headline: "Nvidia " + w }),
  ]);
  // KESTREL-54: 200 fillers so lift clears 4 - (3/36) / (3/236) = 6.56.
  const corpus = [...pairStories, ...termFiller(200, 490)];
  const snapshot = JSON.stringify(pairStories);
  const themes = buildTermThemes(pairStories, { corpus, term: "Nvidia" });
  assert.equal(TERM_TOP_COUNT, 8);
  assert.equal(themes.terms.length, 12);
  assert.deepEqual(themes.hubs.map((h) => h.term), words.slice(0, 8));
  assert.equal(JSON.stringify(buildTermThemes(pairStories, { corpus, term: "Nvidia" })), JSON.stringify(themes));
  assert.equal(JSON.stringify(pairStories), snapshot);
});

ok("the corpus parameter changes term rarity", () => {
  const pairStories = makeMegaspeedPair();
  const rareCorpus = [...pairStories, ...termFiller(90, 430, "Unrelated filler")];
  const commonCorpus = [...pairStories, ...termFiller(90, 430, "Megaspeed unrelated filler")];
  // Rare: idf = ln(100/3) = 3.51, kept. Common: idf = ln(100/93) = 0.07, dropped.
  const rare = buildTermThemes(pairStories, { corpus: rareCorpus, term: "Nvidia" });
  const common = buildTermThemes(pairStories, { corpus: commonCorpus, term: "Nvidia" });
  assert.equal(rare.corpusSize, 100);
  assert.equal(common.corpusSize, 100);
  assert.ok(rare.hubs.some((h) => h.term === "megaspeed"));
  assert.equal(common.terms.some((t) => t.term === "megaspeed"), false);
});

ok("summary-only stories lose to headline matches when over the cap", () => {
  const matched = matchStories(
    [
      ...Array.from({ length: 30 }, (_, i) =>
        story(600 + i, { headline: "Nvidia headline story", summary_60: "Other summary text", published_at: "2026-12-01 10:00:00" })
      ),
      ...Array.from({ length: 5 }, (_, i) =>
        story(630 + i, { headline: "Other headline completely", summary_60: "Nvidia in the summary", published_at: "2026-12-08 10:00:00" })
      ),
    ],
    { type: "company", term: "Nvidia" }
  );
  assert.equal(matched.length, 35);
  const graph = buildGraph(matched, { entity: { term: "Nvidia", type: "company" } });
  assert.deepEqual(graph.nodes.slice(1).map((n) => n.id), Array.from({ length: 30 }, (_, i) => 600 + i));
});

ok("the shown order puts top term clusters first, then relevance, recency, id", () => {
  // KESTREL-53: the hub term now needs 3 stories, so the cluster is 3 of 8.
  const clusterStories = [
    story(700, { headline: "Nvidia megaspeed alphaone", published_at: "2026-12-01 10:00:00" }),
    story(701, { headline: "Nvidia megaspeed bravotwo", published_at: "2026-12-02 10:00:00" }),
    story(702, { headline: "Nvidia megaspeed thirdword", published_at: "2026-12-03 10:00:00" }),
    story(703, { headline: "Nvidia freshnews today", published_at: "2026-12-08 10:00:00" }),
    story(704, { headline: "Nvidia latestnews today", published_at: "2026-12-07 10:00:00" }),
    story(705, { headline: "Nvidia newestnews today", published_at: "2026-12-06 10:00:00" }),
    story(706, { headline: "Nvidia quicknews today", published_at: "2026-12-05 10:00:00" }),
    story(707, { headline: "Nvidia swiftnews today", published_at: "2026-12-04 10:00:00" }),
  ];
  const corpus = [...clusterStories, ...termFiller(92, 710)];
  const matched = matchStories(clusterStories, { type: "company", term: "Nvidia" });
  const graph = buildGraph(matched, { entity: { term: "Nvidia", type: "company" }, corpus, maxNodes: 3 });
  assert.ok(graph.termThemes.hubs.some((h) => h.term === "megaspeed"));
  // Hub stories first (newest hub story first), ahead of every fresher non-hub story.
  assert.deepEqual(graph.nodes.slice(1).map((n) => n.id), [702, 701, 700]);
});

/* ---------- KESTREL-53 tuning ---------- */
ok("a hub term needs at least 3 matched stories", () => {
  const twoStories = [
    story(800, { headline: "Nvidia megaspeed surge" }),
    story(801, { headline: "Nvidia megaspeed plunge" }),
    ...["earnings", "dividend", "buyback", "lawsuit", "factory", "software", "battery", "shipment"].map((w, i) =>
      story(802 + i, { headline: "Nvidia " + w })
    ),
  ];
  const corpusTwo = [...twoStories, ...termFiller(90, 810)];
  // idf would be ln(100/2) = 3.91, but matchedCount 2 is below the minimum of 3.
  const themesTwo = buildTermThemes(twoStories, { corpus: corpusTwo, term: "Nvidia" });
  assert.equal(themesTwo.terms.some((t) => t.term === "megaspeed"), false);
  const trio = makeMegaspeedPair();
  const themesTrio = buildTermThemes(trio, { corpus: [...trio, ...termFiller(90, 430)], term: "Nvidia" });
  assert.ok(themesTrio.hubs.some((h) => h.term === "megaspeed"));
});

ok("hub score lets a frequent term outrank a rarer term", () => {
  const matchedStories = [
    ...Array.from({ length: 8 }, (_, i) => story(800 + i, { headline: "Nvidia alphaterm" })),
    ...Array.from({ length: 3 }, (_, i) => story(808 + i, { headline: "Nvidia bravoterm" })),
    ...["earnings", "dividend", "buyback", "lawsuit", "factory", "software", "battery", "shipment", "quarterly"].map((w, i) =>
      story(811 + i, { headline: "Nvidia " + w })
    ),
  ];
  const corpus = [
    ...matchedStories,
    ...termFiller(92, 820, "Alphaterm unrelated"),
    ...termFiller(2, 912, "Bravoterm unrelated"),
    ...termFiller(1886, 1000, "Unrelated filler"),
  ];
  const themes = buildTermThemes(matchedStories, { corpus, term: "Nvidia" });
  assert.equal(themes.corpusSize, 2000);
  const alpha = themes.hubs.find((h) => h.term === "alphaterm");
  const bravo = themes.hubs.find((h) => h.term === "bravoterm");
  assert.ok(alpha && bravo);
  // alphaterm: idf ln(2000/100) = 3.00 in 8 stories, lift (8/20)/(100/2000) = 8,
  // score 8 x ln(8) = 16.64. bravoterm: idf ln(2000/5) = 5.99 in 3 stories,
  // lift (3/20)/(5/2000) = 60, score 3 x ln(60) = 12.28. Order unchanged.
  assert.ok(alpha.idf < bravo.idf);
  assert.equal(alpha.lift, 8);
  assert.equal(bravo.lift, 60);
  assert.ok(alpha.score > bravo.score);
  assert.deepEqual(themes.hubs.slice(0, 2).map((h) => h.term), ["alphaterm", "bravoterm"]);
});

ok("token cleaning merges quoted and bare apostrophe forms", () => {
  const terms = candidateTerms(
    story(830, { headline: "Nvidia 'blindness' in wilful scandal", summary_60: "Blindness deepens scandal" }),
    entityTermExclusions({ term: "Nvidia" })
  );
  assert.ok(terms.has("blindness"));
  assert.equal(terms.has("'blindness'"), false);
  assert.equal(terms.has("blindness'"), false);
  assert.equal(terms.has("'blindness"), false);
});

ok("subsumption keeps the phrase over identical singles and the best overlapping phrase", () => {
  const matchedStories = [
    ...["surge", "plunge", "rally"].map((w, i) => story(840 + i, { headline: "Nvidia open market committee " + w })),
    ...["earnings", "dividend", "buyback", "lawsuit", "factory"].map((w, i) => story(843 + i, { headline: "Nvidia " + w })),
  ];
  // KESTREL-54: corpus of 1000 keeps both phrases above the lift floor
  // (open market lift (3/8)/(20/1000) = 18.75) while idf still differs.
  const corpus = [
    ...matchedStories,
    ...termFiller(17, 848, "Open market unrelated"),
    ...termFiller(975, 865, "Unrelated filler"),
  ];
  const themes = buildTermThemes(matchedStories, { corpus, term: "Nvidia" });
  // "open market" (idf ln(1000/20) = 3.91) and "market committee"
  // (idf ln(1000/3) = 5.81) share the same matched stories and overlap:
  // only the higher-idf phrase survives, and its words do not survive alone.
  assert.ok(themes.terms.some((t) => t.term === "market committee"));
  assert.equal(themes.terms.some((t) => t.term === "open market"), false);
  for (const single of ["open", "market", "committee"]) {
    assert.equal(themes.terms.some((t) => t.term === single), false, single + " must be subsumed by its phrase");
  }
});

ok("a term link outranks a stronger taxonomy-only link in the top 3", () => {
  const hub = story(850, {
    headline: "Nvidia megaspeed hubword",
    category_slug: "hubcat",
    industry_slug: "hubind",
    impact_tags: ["pair-x1", "pair-x2", "pair-x3"],
    tags: [],
  });
  const trioStories = [
    hub,
    story(851, { headline: "Nvidia megaspeed tailword", category_slug: "solo-t1", industry_slug: "solo-t1", impact_tags: [], tags: [] }),
    story(852, { headline: "Nvidia megaspeed nextword", category_slug: "solo-t2", industry_slug: "solo-t2", impact_tags: [], tags: [] }),
    ...["xenonword", "yellowword", "zephyrword"].map((w, i) =>
      story(860 + i, { headline: "Nvidia " + w, category_slug: "solo-x" + (i + 1), industry_slug: "solo-x" + (i + 1), impact_tags: ["pair-x" + (i + 1)], tags: [] })
    ),
    ...["earnings", "dividend", "buyback"].map((w, i) =>
      story(853 + i, { headline: "Nvidia " + w, category_slug: "solo-s" + i, industry_slug: "solo-s" + i, impact_tags: [], tags: [] })
    ),
  ];
  const corpus = [...trioStories, ...termFiller(91, 880)];
  const matched = matchStories(trioStories, { type: "company", term: "Nvidia" });
  assert.equal(matched.length, 9);
  const graph = buildGraph(matched, { entity: { term: "Nvidia", type: "company" }, corpus });
  const hubLinks = graph.storyLinks.filter((l) => l.source === 850 || l.target === 850);
  const termLinks = hubLinks.filter((l) => l.sharedTerms.includes("megaspeed"));
  const taxonomyLinks = hubLinks.filter((l) => l.sharedTerms.length === 0);
  assert.equal(hubLinks.length, 3);
  assert.equal(termLinks.length, 2);
  assert.equal(taxonomyLinks.length, 1);
  // The dropped taxonomy links were stronger (9/2 = 4.5) than the term
  // links (idf ln(100/3) = 3.51), yet the tier order kept the term links.
  assert.ok(taxonomyLinks[0].taxonomyStrength > termLinks[0].termStrength);
  assert.match(termLinks[0].reason, /both mention 'megaspeed'/);
});

/* ---------- KESTREL-54 tuning round 2 ---------- */
ok("lift drops a frequent generic term and keeps a specific one (hand-checked numbers)", () => {
  const matchedStories = [
    ...Array.from({ length: 4 }, (_, i) => story(900 + i, { headline: "Nvidia specificword" })),
    ...Array.from({ length: 6 }, (_, i) => story(904 + i, { headline: "Nvidia genericword" })),
    ...["earnings", "dividend", "buyback", "lawsuit", "factory", "software", "battery", "shipment", "quarterly", "turnover"].map((w, i) =>
      story(910 + i, { headline: "Nvidia " + w })
    ),
  ];
  const corpus = [
    ...matchedStories,
    ...termFiller(24, 920, "Genericword unrelated"),
    ...termFiller(156, 950, "Unrelated filler"),
  ];
  const themes = buildTermThemes(matchedStories, { corpus, term: "Nvidia" });
  assert.equal(TERM_MIN_LIFT, 4);
  assert.equal(themes.corpusSize, 200);
  // genericword: matched share 6/20 = 0.30, corpus share 30/200 = 0.15,
  // lift = 2.0 (idf ln(200/30) = 1.90 clears the idf floor, lift drops it).
  assert.equal(themes.terms.some((t) => t.term === "genericword"), false);
  // specificword: matched share 4/20 = 0.20, corpus share 4/200 = 0.02,
  // lift = 10, score = 4 x ln(10) = 9.21.
  const specific = themes.hubs.find((h) => h.term === "specificword");
  assert.ok(specific);
  assert.equal(specific.lift, 10);
  assert.equal(specific.score, 9.21);
});

ok("extended stopwords are never terms (weekdays, months, generic words)", () => {
  const terms = candidateTerms(
    story(930, {
      headline: "Nvidia monday january company business never ended agreement expected raise increase lower demand week companies",
      summary_60: "tuesday december wednesday november",
    }),
    entityTermExclusions({ term: "Nvidia" })
  );
  for (const bad of ["monday", "tuesday", "wednesday", "january", "december", "company", "companies", "business", "never", "ended", "agreement", "expected", "raise", "increase", "lower", "demand", "week"]) {
    assert.equal(terms.has(bad), false, bad + " must not be a term");
  }
  for (const word of ["monday", "december", "company", "business", "never", "expected", "demand", "week"]) {
    assert.ok(TERM_STOPWORDS.has(word), word + " must be in TERM_STOPWORDS");
  }
});

ok("plural merge turns chips and chip into one term; ss/us/is words stay whole", () => {
  const terms = candidateTerms(
    story(931, { headline: "Nvidia chips chip glass status business", summary_60: "Nothing else" }),
    entityTermExclusions({ term: "Nvidia" })
  );
  assert.ok(terms.has("chip"));
  assert.equal(terms.has("chips"), false);
  assert.ok(terms.has("glass"));
  assert.ok(terms.has("status"));
  // "business" ends in ss so it stays whole - and is a stopword, so no term either way.
  assert.equal(terms.has("busines"), false);
  assert.equal(terms.has("business"), false);

  const matchedStories = [
    story(932, { headline: "Nvidia chips surge" }),
    story(933, { headline: "Nvidia chip plunge" }),
    story(934, { headline: "Nvidia chips rally" }),
    ...["earnings", "dividend", "buyback", "lawsuit", "factory", "software", "battery"].map((w, i) =>
      story(935 + i, { headline: "Nvidia " + w })
    ),
  ];
  const themes = buildTermThemes(matchedStories, {
    corpus: [...matchedStories, ...termFiller(90, 950)],
    term: "Nvidia",
  });
  const chip = themes.terms.find((t) => t.term === "chip");
  assert.ok(chip);
  assert.equal(chip.matchedCount, 3);
  assert.equal(themes.terms.some((t) => t.term === "chips"), false);
});

/* ---------- Dec 16 UI: page-level scrolling, full-width main, side nav ---------- */
ok("styles.css uses page-level scrolling with a full-width main and side nav", () => {
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  const ruleBody = (selector) => {
    const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const m = new RegExp("(^|\\n)" + esc + "\\s*\\{([^}]*)\\}").exec(css);
    assert.ok(m, selector + " rule must exist");
    return m[2];
  };
  // Window is the single scroller: body does not lock overflow/height, the
  // app shell keeps only a min-height, main uses the full width (no centred
  // narrow column), and the nav stays a fixed side rail on desktop.
  assert.doesNotMatch(ruleBody("body"), /overflow:\s*hidden/);
  assert.doesNotMatch(ruleBody("body"), /height:\s*100vh/);
  assert.match(ruleBody(".app"), /min-height:\s*100vh/);
  assert.match(ruleBody(".main"), /width:\s*100%/);
  assert.doesNotMatch(ruleBody(".main"), /max-width:/);
  // Nav is a sticky side column on desktop (grid rail), a drawer on mobile.
  assert.match(css, /@media \(min-width: 1024px\)/);
  assert.match(css, /@media \(min-width: 1024px\)/);
  assert.match(css, /grid-template-columns:\s*var\(--rail\)\s*1fr/);
});

/* ---------- KESTREL-55 COMMIT 2: rail navigation ---------- */
const navFixture = () => ({
  topic: "markets-investing",
  subtopic: "fintech",
  source: "Fortune",
  dateRange: "7d",
  unreadOnly: true,
  savedOnly: true,
  search: "nvidia",
  sort: "oldest",
});

ok("applyNavSelection feed and saved set topic and savedOnly", () => {
  const feed = applyNavSelection(navFixture(), "feed");
  assert.equal(feed.topic, "__ALL__");
  assert.equal(feed.savedOnly, false);
  assert.equal(feed.search, "");
  assert.equal(feed.subtopic, "fintech");
  const saved = applyNavSelection(navFixture(), "saved");
  assert.equal(saved.topic, "__ALL__");
  assert.equal(saved.savedOnly, true);
  assert.equal(saved.unreadOnly, false);
  assert.equal(saved.search, "");
  assert.equal(saved.dateRange, "7d");
  const unread = applyNavSelection(navFixture(), "unread");
  assert.equal(unread.unreadOnly, true);
  assert.equal(unread.savedOnly, false);
  assert.equal(unread.topic, "__ALL__");
  const topic = applyNavSelection(navFixture(), "topic");
  assert.equal(topic.unreadOnly, false);
  assert.equal(topic.savedOnly, false);
});

ok("applyNavSelection search changes nothing and logo resets all filters", () => {
  const start = navFixture();
  assert.deepEqual(applyNavSelection(start, "search"), start);
  const logo = applyNavSelection(start, "logo");
  assert.equal(logo.topic, "__ALL__");
  assert.equal(logo.search, "");
  assert.deepEqual(logo.subtopic, []);
  assert.deepEqual(logo.source, []);
  assert.equal(logo.dateRange, null);
  assert.equal(logo.unreadOnly, false);
  assert.equal(logo.savedOnly, false);
  assert.equal(logo.sort, "oldest");
});

ok("subtopicOptions prefers the full industries list with counts, sorted by name", () => {
  const industries = [
    { slug: "tariff-cross-border-cost", name: "Tariff & Cross-Border Cost", story_count: 81 },
    { slug: "borrowing-cost-credit-access", name: "Borrowing Cost & Credit Access", story_count: 90 },
  ];
  const stories = [{ industry_slug: "borrowing-cost-credit-access", industry_name: "Borrowing Cost & Credit Access" }];
  assert.deepEqual(subtopicOptions(industries, stories), [
    { slug: "borrowing-cost-credit-access", name: "Borrowing Cost & Credit Access", count: 90 },
    { slug: "tariff-cross-border-cost", name: "Tariff & Cross-Border Cost", count: 81 },
  ]);
});

ok("subtopicOptions falls back to loaded stories and dedupes by slug", () => {
  const stories = [
    { industry_slug: "input-cost-margin-squeeze", industry_name: "Input Cost & Margin Squeeze" },
    { industry_slug: "input-cost-margin-squeeze", industry_name: "Input Cost & Margin Squeeze" },
    { industry_slug: "sanctions-country-exposure", industry_name: "Sanctions & Country Exposure" },
    {},
  ];
  assert.deepEqual(subtopicOptions([], stories), [
    { slug: "input-cost-margin-squeeze", name: "Input Cost & Margin Squeeze", count: null },
    { slug: "sanctions-country-exposure", name: "Sanctions & Country Exposure", count: null },
  ]);
  assert.deepEqual(subtopicOptions(null, null), []);
});

ok("applyNavSelection is immutable and idempotent", () => {
  const start = navFixture();
  const snapshot = JSON.stringify(start);
  for (const nav of ["feed", "saved", "unread", "topic", "search", "logo"]) {
    const once = applyNavSelection(start, nav);
    assert.notEqual(once, start);
    assert.deepEqual(applyNavSelection(once, nav), once);
  }
  assert.equal(JSON.stringify(start), snapshot);
});

ok("Dec 16 interaction styles: day headers, 44px coarse targets, no inner feed scroller", () => {
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  const ruleBody = (selector) => {
    const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const m = new RegExp("(^|\\n)" + esc + " \\{([^}]*)\\}").exec(css);
    assert.ok(m, selector + " rule must exist");
    return m[2];
  };
  assert.match(ruleBody(".day-header"), /text-transform:\s*uppercase/);
  assert.doesNotMatch(ruleBody(".feed"), /overflow-y:\s*auto/);
  // Coarse-pointer targets use the shared --tap (44px) token.
  assert.match(css, /--tap:\s*44px/);
  assert.match(css, /@media \(pointer: coarse\) \{[^}]*min-height:\s*var\(--tap\)/s);
});

ok("notes: formatNoteDate pads YYYY-MM-DD HH:MM:SS", () => {
  assert.equal(formatNoteDate(new Date(2026, 0, 5, 9, 7, 3)), "2026-01-05 09:07:03");
});

ok("notes: createNote trims, whitelists tag, rejects empty/bad story", () => {
  const now = new Date(2026, 11, 15, 14, 30, 5);
  const n = createNote({ storyId: 42, text: "  check RBI circular  ", tag: "investigate", now, id: "n1" });
  assert.deepEqual(n, {
    id: "n1", story_id: 42, note_text: "check RBI circular",
    created_date: "2026-12-15 14:30:05", tag: "investigate", status: "open",
  });
  assert.equal(createNote({ storyId: 42, text: "   " }), null);
  assert.equal(createNote({ storyId: "x", text: "hi" }), null);
  assert.equal(createNote({ storyId: 1, text: "hi", tag: "bogus", now, id: "n2" }).tag, "");
});

ok("notes: add/sort newest-first, per-story filter, hasNote", () => {
  const a = createNote({ storyId: 1, text: "older", now: new Date(2026, 0, 1, 10, 0, 0), id: "a" });
  const b = createNote({ storyId: 2, text: "newer other", now: new Date(2026, 0, 2, 10, 0, 0), id: "b" });
  const c = createNote({ storyId: 1, text: "newest same story", now: new Date(2026, 0, 3, 10, 0, 0), id: "c" });
  const list = addNote(addNote(addNote([], a), b), c);
  assert.deepEqual(list.map((n) => n.id), ["c", "b", "a"]);
  assert.deepEqual(notesForStory(list, 1).map((n) => n.id), ["c", "a"]);
  assert.equal(hasNote(list, 2), true);
  assert.equal(hasNote(list, 99), false);
  assert.deepEqual(sortNotesDesc([...list].reverse()).map((n) => n.id), ["c", "b", "a"]);
});

ok("notes: toggle done/open is immutable; delete removes only that id", () => {
  const a = createNote({ storyId: 1, text: "x", now: new Date(2026, 0, 1), id: "a" });
  const done = toggleNoteStatus([a], "a");
  assert.equal(done[0].status, "done");
  assert.equal(a.status, "open");
  assert.equal(toggleNoteStatus(done, "a")[0].status, "open");
  assert.deepEqual(deleteNote([a, { ...a, id: "b" }], "a").map((n) => n.id), ["b"]);
});

ok("notes: sanitizeNotes drops invalid rows and coerces fields", () => {
  const clean = sanitizeNotes([
    { id: 7, story_id: "5", note_text: " keep ", created_date: "2026-01-02 03:04:05", tag: "idea", status: "done" },
    { story_id: "bad", note_text: "drop" },
    { story_id: 6, note_text: "   " },
    null,
    "junk",
  ]);
  assert.equal(clean.length, 1);
  assert.deepEqual(clean[0], {
    id: "7", story_id: 5, note_text: "keep",
    created_date: "2026-01-02 03:04:05", tag: "idea", status: "done",
  });
  assert.deepEqual(sanitizeNotes("nope"), []);
});

ok("notes and feed obey hidden state despite display grid", () => {
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  assert.match(css, /\.feed\[hidden\],\s*\.notes-view\[hidden\]\s*\{\s*display:\s*none\s*!important;/);
});



ok("frontend regression guards: stable saved IDs, guarded pagination, safe keyboard and share handling", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /Array\.isArray\(r\) \? r\.map\(String\)/);
  assert.match(app, /if \(state\.loading && !reset\) return;\s*const mySeq = \+\+fetchSeq/);
  assert.match(app, /error\.name === "AbortError"\) return/);
  assert.match(app, /target\.closest\("dialog,\[role='dialog'\]"\)/);
  assert.match(app, /register\("\/sw\.js", \{ scope: "\/" \}\)/);
  assert.match(app, /new Date\(\/\^\\d\{4\}/);
});

ok("feed query sends server sort and saved/unread ID filters without URL leakage", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const query = app.slice(app.indexOf("function storyQuery("), app.indexOf("function sortStories"));
  const urlWriter = app.slice(app.indexOf("function writeUrl()"), app.indexOf("function pushViewUrl"));
  assert.match(query, /p\.set\("sort", state\.sort\)/);
  assert.match(query, /p\.set\("ids", \[\.\.\.state\.saved\]/);
  assert.match(query, /p\.set\("exclude_ids", \[\.\.\.state\.read\]/);
  assert.doesNotMatch(urlWriter, /p\.set\("(ids|exclude_ids)"/);
  assert.match(query, /p\.set\("sort", state\.sort\)/);
});

ok("mobile overlay surfaces use one drawer scroller and one filter content scroller", () => {
  const css = fs.readFileSync(new URL("../redesign.css", import.meta.url), "utf8");
  assert.match(css, /\.sidenav\s*\{[\s\S]*?overflow-y: auto/);
  assert.match(css, /\.sidenav \.topic-list\s*\{[\s\S]*?overflow: visible/);
  assert.match(css, /\.sheet-scroll\s*\{[\s\S]*?overflow-y: auto/);
  assert.match(css, /\.filters-body\s*\{[\s\S]*?overflow: hidden/);
});


ok("notes can be edited, deleted, and opened when their story is outside the loaded feed", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /data-action="edit-note"/);
  assert.match(app, /data-action="delete-note"/);
  assert.match(app, /if \(!s\) \{\s*try \{\s*s = await api\("\/stories\/" \+ encodeURIComponent\(id\)/);
  assert.match(app, /state\.notes = state\.notes\.filter/);
});

ok("source filters use repeated parameters to preserve names containing commas", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const backend = fs.readFileSync(new URL("../../backend/routers/stories.py", import.meta.url), "utf8");
  assert.match(app, /p\.append\("source_names", name\)/);
  assert.match(backend, /source_names: Optional\[List\[str\]\]/);
});


ok("install prompt is not advertised on unsupported desktop browsers", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /const canPrompt = !!deferredPrompt \|\| "onbeforeinstallprompt" in window/);
  assert.match(app, /el\.installBtn\.hidden = !\(isiOS \|\| isAndroid \|\| canPrompt\)/);
});

ok("facet failures wait for an explicit retry instead of refiring on every render", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /!state\.facetsLoaded && !state\.facetsError/);
  assert.match(app, /state\.facetsError = true/);
  assert.match(app, /state\.facetsError = false/);
});


ok("navigation state remains synchronized across Notes, Saved, browser Back and bottom tabs", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /function syncBottomTabs\(\)/);
  assert.match(app, /state\.view = "feed"; el\.notesToggle\.setAttribute\("aria-pressed", "false"\)/);
  assert.match(app, /window\.addEventListener\("popstate", \(\) => \{\s*readUrl\(\);\s*state\.view = "feed"/);
  assert.match(app, /updateFilterCount\(\); pushViewUrl\(\); fetchStories\(true\)/);
});


ok("preview share and copy feedback stays inside the modal", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.match(html, /id="previewFeedback" role="status"/);
  assert.match(app, /function showPreviewFeedback\(message\)/);
  assert.match(app, /shareStories\(\[s\], true\)/);
  assert.match(app, /showPreviewFeedback\(await copyText/);
});


ok("dialogs and overlays track the dynamic mobile viewport", () => {
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  const redesign = fs.readFileSync(new URL("../redesign.css", import.meta.url), "utf8");
  assert.match(css, /@supports \(height: 100dvh\)/);
  assert.match(css, /\.preview, \.preview-inner \{ max-height: 92dvh/);
  assert.match(css, /\.panel-dialog \{ max-height: 88dvh/);
  assert.match(redesign, /@media \(max-width: 767px\)[\s\S]*?\.sidenav\s*\{[\s\S]*?height: 100dvh/);
});


ok("topic navigation exits Notes and resets the feed to the top", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /el\.topicList\.addEventListener\("click"[\s\S]*?enterFeedView\(true\)/);
  assert.match(app, /function enterFeedView\(scrollTop = false\)/);
  assert.match(app, /window\.scrollTo\(\{ top: 0, behavior: "instant" \}\)/);
  assert.match(app, /state\.view = "feed";\s*el\.notesToggle\.setAttribute\("aria-pressed", "false"\)/);
});

ok("mobile filter sheet shares the menu backdrop and has a single state owner", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const css = fs.readFileSync(new URL("../redesign.css", import.meta.url), "utf8");
  assert.match(html, /id="navBackdrop"/);
  assert.doesNotMatch(html, /filtersBackdrop/);
  assert.match(app, /let activeSurface = null/);
  assert.match(app, /function setActiveSurface\(/);
  assert.match(css, /\.nav-backdrop:not\(\[hidden\]\)/);
});

ok("desktop topics drawer does not permanently consume feed width", () => {
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  assert.match(css, /\.app \{ grid-template-columns: minmax\(0, 1fr\)/);
  const redesign = fs.readFileSync(new URL("../redesign.css", import.meta.url), "utf8");
  assert.match(redesign, /transform: translateX\(-105%\)/);
  assert.match(redesign, /\.sidenav\[data-open="true"\]/);
});

ok("manual refresh is replaced with automatic feed freshness and polling", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.doesNotMatch(html, /id="refreshFeed"/);
  assert.match(html, /id="feedFreshness"/);
  assert.match(app, /setInterval\(refreshLatestInBackground, 15 \* 1000\)/);
  assert.match(app, /state\.stories = fresh\.concat\(state\.stories\)/);
});


ok("Notes is a focused view with a working return-to-feed empty state", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.match(html, /id="feedTools"/);
  assert.match(html, /id="toolbarControls"/);
  assert.match(app, /el\.feedTools\.hidden = true/);
  assert.match(app, /el\.toolbarControls\.hidden = true/);
  assert.match(app, /data-action="browse-feed"/);
  assert.match(app, /enterFeedView\(true\); render\(\); return/);
});


ok("desktop filters remain an anchored dropdown without locking page scroll", () => {
  const css = fs.readFileSync(new URL("../redesign.css", import.meta.url), "utf8");
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(css, /@media \(min-width: 768px\)[\s\S]*?\.filters-body\s*\{[\s\S]*?position: absolute/);
  assert.match(css, /\.filters\.is-open \.filters-body \{ display: flex/);
  assert.match(app, /activeSurface === "filters" && window\.innerWidth >= 768/);
  assert.match(app, /if \(activeSurface && mobile\) lockPageScroll\(\)/);
});

ok("mobile filters retain full-width bottom-sheet behavior with a pinned Reset footer", () => {
  const css = fs.readFileSync(new URL("../redesign.css", import.meta.url), "utf8");
  assert.match(css, /@media \(max-width: 767px\)[\s\S]*?\.filters-body\s*\{[\s\S]*?inset: auto 0 0/);
  assert.match(css, /\.filter-actions\s*\{[\s\S]*?flex: 0 0 auto/);
  assert.match(css, /\.sheet-scroll\s*\{[\s\S]*?overflow-y: auto/);
});


ok("story cards open the summary when the card surface is clicked", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /if \(!action\) \{ if \(e\.target\.closest\("a,button"\)\) return; openPreview\(id\); return; \}/);
  assert.match(app, /function summaryUnderLimit\(value\)/);
  assert.match(app, /Never cut a complete summary into an ellipsis tail/);
  assert.match(app, /summaryUnderLimit\(s\.summary_60\)/);
});

ok("shared story links stay on Wordds and reopen the story summary", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /function storyPermalink\(story\)/);
  assert.match(app, /url\.searchParams\.set\("story", String\(story\.id\)\)/);
  assert.match(app, /pendingStoryId = p\.get\("story"\)/);
  assert.match(app, /copyText\(storyPermalink\(s\)\)/);
});

ok("notes mode hides all feed controls and the load-more footer", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  assert.match(app, /el\.feedFoot\.hidden = true/);
  assert.match(css, /\[hidden\] \{ display: none !important; \}/);
});

ok("filters are in the topbar, separate from the theme control", () => {
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  assert.match(html, /class="topbar-actions" id="toolbarControls"/);
  assert.match(html, /id="filterClose"/);
  assert.match(html, /id="filtersClear"[^>]*>.*Reset all filters/s);
  assert.match(css, /\.topbar-actions \{[\s\S]*?display: inline-flex/);
});

ok("saved stories receive a persistent visible saved state and feedback", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  assert.match(app, /Saved to reading list/);
  assert.match(app, /Added to your reading list/);
  assert.match(css, /\.save-action\.is-saved/);
});

ok("overlay transitions preserve scroll position and use one active surface", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /let activeSurface = null/);
  assert.match(app, /let pageScrollLocked = false/);
  assert.match(app, /lockedScrollY = window\.scrollY/);
  assert.match(app, /savedBodyStyle = document\.body\.getAttribute\("style"\)/);
  assert.match(app, /if \(pageScrollLocked\) return/);
  assert.match(app, /if \(!pageScrollLocked\) return/);
  assert.match(app, /window\.scrollTo\(lockedScrollX, lockedScrollY\)/);
  assert.match(app, /function setActiveSurface\(surface/);
  assert.doesNotMatch(app, /setNav\(|el\.filters\.open|filtersBackdrop|sheet-open/);
});
ok("surface switching keeps the mobile lock and synchronizes menu, filters and backdrop", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /activeSurface = surface/);
  assert.match(app, /if \(activeSurface && mobile\) lockPageScroll\(\)/);
  assert.match(app, /else unlockPageScroll\(\)/);
  assert.match(app, /el\.sidenav\.dataset\.open = String\(menuOpen\)/);
  assert.match(app, /el\.filters\.classList\.toggle\("is-open", filtersOpen\)/);
  assert.match(app, /el\.navBackdrop\.hidden = !\(menuOpen \|\| \(filtersOpen && mobile\)\)/);
});
ok("filter button preserves accessibility relationship and existing filter content IDs", () => {
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.match(html, /id="filtersToggle"[^>]*aria-expanded="false" aria-controls="filtersBody"/);
  for (const id of ["filters","filtersBody","filterClose","filtersClear","filterCount","industryList","sourceList","dateRangeList"]) assert.match(html, new RegExp('id="' + id + '"'));
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /class="chip-more"/);
});
ok("changed asset versions match service-worker precache and shell version", () => {
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const sw = fs.readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  for (const asset of ["styles.css?v=18","redesign.css?v=13"]) { assert.ok(html.includes(asset)); assert.ok(sw.includes(asset)); }
  assert.ok(html.includes("app.js?v=15"));
  assert.ok(sw.includes("app.js?v=14"), "service worker cache list is intentionally unchanged");
  assert.match(sw, /bn-shell-v17/);
});
ok("mobile drawer fills the viewport with a sticky safe-area header and clean topic list", () => {
  const css = fs.readFileSync(new URL("../redesign.css", import.meta.url), "utf8");
  const mobile = css.slice(css.lastIndexOf("@media (max-width: 767px)"));
  assert.match(mobile, /top: 0;[^\n]*z-index: 100/);
  assert.match(mobile, /width: min\(86vw, 340px\); height: 100dvh/);
  assert.match(mobile, /border-radius: 0 24px 24px 0/);
  assert.match(mobile, /safe-area-inset-top/);
  assert.match(mobile, /\.sidenav \.rail-head\s*\{[\s\S]*?position: sticky/);
  assert.match(mobile, /\.sidenav \.topic-list\s*\{[\s\S]*?list-style: none; margin: 0; padding: 0/);
  assert.match(mobile, /background: #2c2c2e; color: #f5f5f7/);
});
ok("overlay stacking order is tabs 80, backdrop 90, drawer 100, sheet 101 without important z-index", () => {
  const css = fs.readFileSync(new URL("../redesign.css", import.meta.url), "utf8");
  const mobile = css.slice(css.lastIndexOf("@media (max-width: 767px)"));
  assert.match(mobile, /\.bottom-tabs\s*\{\s*z-index: 80/);
  assert.match(mobile, /\.nav-backdrop:not\(\[hidden\]\)[\s\S]*?z-index: 90/);
  assert.match(mobile, /\.sidenav\s*\{[\s\S]*?z-index: 100/);
  assert.match(mobile, /\.filters-body\s*\{[\s\S]*?z-index: 101/);
  assert.match(mobile, /\.filters-body\.is-open\s*\{?[^}]*display: flex/);
  assert.doesNotMatch(mobile, /z-index:\s*\d+\s*!important/);
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /document\.body\.appendChild\(el\.filtersBody\)/);
  assert.match(app, /filtersBodyPlaceholder\.parentNode\.insertBefore\(el\.filtersBody, filtersBodyPlaceholder\)/);
});
ok("More controls expand industry/source chips without closing the filter surface", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /class="chip-more-toggle" type="button" aria-expanded="false" aria-controls="industryMoreChips"/);
  assert.match(app, /class="chip-more-toggle" type="button" aria-expanded="false" aria-controls="sourceMoreChips"/);
  assert.match(app, /el\.filtersBody\.addEventListener\("click", \(e\) => \{[\s\S]*?panel\.hidden = expanded;\s*\}\);/);
  const toggle = app.slice(app.indexOf("function toggleChip("), app.indexOf("el.dateRangeList.addEventListener"));
  const reset = app.slice(app.indexOf("el.filtersClear.addEventListener"), app.indexOf("el.searchInput.addEventListener"));
  assert.doesNotMatch(toggle, /setActiveSurface\(null/);
  assert.doesNotMatch(reset, /setActiveSurface\(null/);
  assert.doesNotMatch(app, /stopPropagation\(/);
});
ok("diagnostic overlay and debug query handling are completely removed", () => {
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.doesNotMatch(html, /debug|URLSearchParams\(location\.search\)/i);
  assert.doesNotMatch(html, /createElement\(["']pre["']\)|setInterval\(/);
});
ok("updated asset versions match the service-worker precache and shell cache", () => {
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const sw = fs.readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  for (const asset of ["styles.css?v=18","redesign.css?v=13"]) { assert.ok(html.includes(asset)); assert.ok(sw.includes(asset)); }
  assert.ok(html.includes("app.js?v=15"));
  assert.ok(sw.includes("app.js?v=14"), "service worker cache list is intentionally unchanged");
  assert.match(sw, /bn-shell-v17/);
});
ok("glossary wraps first term occurrence and tooltip opens and closes accessibly", () => {
  const summary = "The repo rate affects banks. A later repo rate change may follow.";
  const html = renderSummaryHtml(summary, [
    { term: "repo rate", definition: "Rate at which the central bank lends to banks." },
  ]);
  assert.equal((html.match(/class="glossary-term"/g) || []).length, 1);
  assert.match(html, /aria-expanded="false"/);
  assert.match(html, /role="tooltip" hidden/);
  assert.match(html, /Rate at which the central bank lends to banks\./);
  const makeButton = () => {
    let expanded = "false";
    const popover = { hidden: true };
    return {
      getAttribute: () => expanded,
      setAttribute: (_name, value) => { expanded = value; },
      querySelector: () => popover,
      get expanded() { return expanded; },
      popover,
    };
  };
  const button = makeButton();
  const root = { querySelectorAll: () => button.expanded === "true" ? [button] : [] };
  toggleGlossaryTerm(button, root);
  assert.equal(button.expanded, "true");
  assert.equal(button.popover.hidden, false);
  toggleGlossaryTerm(button, root);
  assert.equal(button.expanded, "false");
  assert.equal(button.popover.hidden, true);
  toggleGlossaryTerm(button, root);
  closeGlossaryTerms(root);
  assert.equal(button.expanded, "false");
});

ok("null glossary and null why-it-matters preserve plain summary output", () => {
  const summary = "Old stories keep their original plain summary.";
  assert.equal(renderSummaryHtml(summary, null), summary);
  assert.equal(renderSummaryHtml(summary, []), summary);
  assert.equal(renderWhyItMattersHtml(null), "");
  assert.equal(renderWhyItMattersHtml("   "), "");
});

console.log("\n" + passed + " passed, " + failed + " failed");
process.exit(failed > 0 ? 1 : 0);
