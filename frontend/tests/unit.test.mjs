import "./final-design.test.mjs";
import assert from "node:assert/strict";
import { cleanSummaryText } from "../lib/summary-clean.mjs";
import { parseStoryPath, parseHashRoute, storyUrl } from "../lib/story-route.mjs";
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
ok("final Wordds shell exposes only Feed, Projects and Search navigation", () => {
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.match(html, /class="desktop-nav"/);
  assert.match(html, /data-action="feed"/);
  assert.match(html, /data-action="projects"/);
  assert.match(html, /data-action="search"/);
  assert.match(html, /data-action="settings"/);
  assert.doesNotMatch(html, /data-action="filter"/); // pre-launch: Filter lives on the focus bar (app.js)
  assert.doesNotMatch(html, /Home|Markets|Briefing|Profile|Saved|Menu/);
});

ok("styles.css is the sole visual source, light palette tokens intact with scoped dark theme (Batch 1)", () => {
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  assert.match(html, /styles\.css\?v=50/);
  assert.match(css, /:root\[data-theme="dark"\]\{[^}]*--white:#15171c/);
  assert.doesNotMatch(html, /redesign\.css/);
  for (const token of ["--white:#FFFFFF","--black:#000000","--ink:#374151","--muted:#6B7280","--surface:#F3F4F6","--border:#E5E7EB","--dot:#1E40AF"]) assert.ok(css.includes(token), token);
  assert.match(css, /font-family:Nunito/);
  assert.match(css, /font-size:17px/);
  assert.match(css, /line-height:1\.6/);
  assert.match(css, /min-height:48px/);
  assert.match(css, /\.detail-summary\{[^}]*font-size:18px;line-height:1\.6/);
  assert.match(css, /max-width:var\(--max\)/);
  assert.doesNotMatch(css, /linear-gradient|radial-gradient|box-shadow|rgba\(/);
});

ok("final app implements all requested screens and persisted Matchmaker related news", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  for (const marker of ["function renderFeed","function renderDetail","function renderProjects","function renderProject","function renderSearch","function renderSettings","Relevant news","Copy prompt for AI","See prompt","Report a problem","About Wordds"]) assert.ok(app.includes(marker), marker);
  assert.match(app, /api\("\/stories\/"\+encodeURIComponent\(id\)\+"\/connections"\)/);
  assert.match(app, /why_it_matters_hook/);
  assert.match(app, /relatedStories\.length/);
  assert.doesNotMatch(app, /buildGraph\(matched/);
  assert.doesNotMatch(app, /\bUpstream\b|\bDownstream\b|Why it matters|Copy link|\bListen\b|themeToggle|Financial Status|My notes/);
});

ok("filter semantics are no-ticks-all, multi-select-only, source/date and live count", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /No filters ticked: showing all stories/);
  assert.match(app, /data-filter-category/);
  assert.match(app, /data-rail-category/);
  assert.match(app, /state\.categoryTicks\.clear\(\)/);
  assert.match(app, /filterSource/);
  assert.match(app, /filterRange/);
  assert.match(app, /Show "\+rows\.length\+" stories/);
  assert.match(app, /data-action="clear-filters"/);
  assert.match(app, /Clear filters/);
  assert.match(app, /params\.push\(\"categories=\"\+encodeURIComponent\(checked\.join\(\",\"\)\)\)/);
  assert.doesNotMatch(app, /slice\(0,11\)/);
});

ok("project storage migrates legacy data without deleting backup keys", () => {
  const store = fs.readFileSync(new URL("../lib/projects-store.mjs", import.meta.url), "utf8");
  assert.match(store, /migrationVersion/);
  assert.match(store, /storage\.getItem\("bn\.saved"\)/);
  assert.match(store, /storage\.getItem\("bn\.notes"\)/);
  assert.match(store, /title:"Saved stories"/);
  assert.match(store, /projectId,storyId/);
  assert.doesNotMatch(store, /storage\.removeItem/);
});

ok("search is debounced server-side q with no full-corpus client download", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const search = fs.readFileSync(new URL("../lib/search.mjs", import.meta.url), "utf8");
  assert.match(app, /"\/stories\?q="\+encodeURIComponent\(trimmed\)/);
  assert.doesNotMatch(app, /ensureSearchCorpus/);
  assert.doesNotMatch(app, /searchCorpus/);
  assert.doesNotMatch(app, /snapshot_max_id/);
  assert.match(search, /wholeWordMatch/);
  assert.match(search, /s\.source_name/);
});

ok("service worker cache version matches the final app and stylesheet assets", () => {
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const sw = fs.readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  assert.match(sw, /wordds-shell-v50/);
  assert.doesNotMatch(sw, /addEventListener\("fetch"/);
  assert.match(html, /app\.js\?v=50/);
  assert.doesNotMatch(html, /serviceWorker\.register/);
});


import { searchStories as searchWholeWordStories, wholeWordMatch } from "../lib/search.mjs";
import { migrateLegacy as migrateProjectsLegacy, readStore as readProjectsStore } from "../lib/projects-store.mjs";
ok("projects migration preserves legacy keys, note-only stories, text and timestamps, and is idempotent", () => {
  const savedRaw = ["story-1", { storyId:"story-2", createdAt:"2026-12-01T00:00:00.000Z" }];
  const notesRaw = [{ id:"note-1", storyId:"story-3", text:"Story note", createdAt:"2026-12-02T00:00:00.000Z" }, { id:"note-2", text:"Project note", createdAt:"2026-12-03T00:00:00.000Z" }];
  const data = new Map([["bn.saved",JSON.stringify(savedRaw)],["bn.notes",JSON.stringify(notesRaw)],["bn.read",JSON.stringify(["read-1"])]]);
  const storage = { getItem:k=>data.has(k)?data.get(k):null, setItem:(k,v)=>data.set(k,v) };
  const result = migrateProjectsLegacy(storage);
  assert.deepEqual(result.counts.before,{projects:0,stories:0,notes:0});
  assert.deepEqual(result.counts.after,{projects:1,stories:3,notes:2});
  const saved = readProjectsStore(storage);
  assert.deepEqual(saved.projectStories.map(x=>x.storyId).sort(),["story-1","story-2","story-3"]);
  assert.equal(saved.notes.find(x=>x.id==="note-1").text,"Story note");
  assert.equal(saved.notes.find(x=>x.id==="note-1").created,"2026-12-02T00:00:00.000Z");
  assert.equal(saved.notes.find(x=>x.id==="note-2").storyId,null);
  assert.equal(data.get("bn.saved"),JSON.stringify(savedRaw));
  assert.equal(data.get("bn.notes"),JSON.stringify(notesRaw));
  assert.equal(data.get("bn.read"),JSON.stringify(["read-1"]));
  const second = migrateProjectsLegacy(storage);
  assert.equal(second.migrated,false);
  assert.deepEqual(second.counts.after,{projects:1,stories:3,notes:2});
});

ok("search uses whole-word matching across headline, summary and source", () => {
  const rows = [
    { id:1, headline:"Chip makers report growth", summary_60:"Demand expands.", source_name:"Daily Ledger" },
    { id:2, headline:"Microchip exports increase", summary_60:"Fabrication improves.", source_name:"Market Wire" },
    { id:3, headline:"Cloud platform launches", summary_60:"A new chip design ships.", source_name:"Chip Journal" },
  ];
  assert.equal(wholeWordMatch("Chip makers report growth","chip"),true);
  assert.equal(wholeWordMatch("Microchip exports increase","chip"),false);
  assert.equal(wholeWordMatch("Chip makers report growth","chi"),false);
  assert.deepEqual(searchWholeWordStories(rows,"chip").map(s=>s.id),[1,3]);
  assert.deepEqual(searchWholeWordStories(rows,"microchip").map(s=>s.id),[2]);
  assert.deepEqual(searchWholeWordStories(rows,"journal").map(s=>s.id),[3]);
});

ok("whole-word search rejects prefixes and requires every query word across headline, summary and source", () => {
  const rows = [
    { id:10, headline:"Chip makers expand", summary_60:"Cloud capacity increases.", source_name:"Daily Ledger" },
    { id:11, headline:"Microchip exports grow", summary_60:"Chip demand rises.", source_name:"Market Wire" },
    { id:12, headline:"Cloud platform launches", summary_60:"A new chip design ships.", source_name:"Chip Journal" },
    { id:13, headline:"Chip supply improves", summary_60:"Cloud demand remains high.", source_name:"Market Journal" },
  ];
  assert.equal(wholeWordMatch("Chip makers expand","chip"),true);
  assert.equal(wholeWordMatch("Chip makers expand","chi"),false);
  assert.equal(wholeWordMatch("Microchip exports grow","chip"),false);
  assert.deepEqual(searchWholeWordStories(rows,"chip").map(s=>s.id),[10,11,12,13]);
  assert.deepEqual(searchWholeWordStories(rows,"chip cloud").map(s=>s.id),[10,12,13]);
  assert.deepEqual(searchWholeWordStories(rows,"cloud chip").map(s=>s.id),[10,12,13]);
  assert.deepEqual(searchWholeWordStories(rows,"chip wire").map(s=>s.id),[11]);
  assert.deepEqual(searchWholeWordStories(rows,"chip market").map(s=>s.id),[11,13]);
  assert.deepEqual(searchWholeWordStories(rows,"chi cloud").map(s=>s.id),[]);
});

/* ---------- deep-audit fixes (Dec 30-31) ---------- */
import { sizedImage, imageSrcSet } from "../lib/image-url.mjs";

ok("sizedImage rewrites w/width params down to the display target", () => {
  assert.equal(sizedImage("https://cdn.example.com/a.jpg?w=2400&q=80", 352), "https://cdn.example.com/a.jpg?w=352&q=80");
  assert.equal(sizedImage("https://cdn.example.com/a.jpg?width=1600", 640), "https://cdn.example.com/a.jpg?width=640");
  assert.equal(sizedImage("https://cdn.example.com/a.jpg?w=1200", 176), "https://cdn.example.com/a.jpg?w=176");
});

ok("sizedImage never upscales and leaves other URLs unchanged", () => {
  assert.equal(sizedImage("https://cdn.example.com/a.jpg?w=88", 352), "https://cdn.example.com/a.jpg?w=88");
  assert.equal(sizedImage("https://cdn.example.com/a.jpg", 352), "https://cdn.example.com/a.jpg");
  assert.equal(sizedImage("", 352), "");
  assert.equal(sizedImage("/img/a.jpg?w=2000", 352), "/img/a.jpg?w=352");
  assert.equal(imageSrcSet("https://cdn.example.com/a.jpg?w=2400", [176, 352]), "https://cdn.example.com/a.jpg?w=176 176w, https://cdn.example.com/a.jpg?w=352 352w");
});

ok("sizedImage and imageSrcSet upgrade http image URLs to https", () => {
  assert.equal(sizedImage("http://cdn.example.com/a.jpg?w=1200", 176), "https://cdn.example.com/a.jpg?w=176");
  assert.equal(sizedImage("http://cdn.example.com/a.jpg", 352), "https://cdn.example.com/a.jpg");
  assert.equal(imageSrcSet("http://cdn.example.com/a.jpg?w=2400", [176, 352]), "https://cdn.example.com/a.jpg?w=176 176w, https://cdn.example.com/a.jpg?w=352 352w");
});

ok("app.js implements the deep-audit interaction fixes", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  // server-side debounced search; no full-corpus client download
  assert.doesNotMatch(app, /searchCorpus/);
  assert.doesNotMatch(app, /if\(!fresh\.length\)break/);
  assert.doesNotMatch(app, /ensureSearchCorpus/);
  assert.match(app, /searchTimer/);
  assert.match(app, /data-connections-state/);
  assert.match(app, /scrollRestoration/);
  // sheet focus trap + inert background + focus restore
  assert.match(app, /el\.inert=inert/);
  assert.match(app, /sheetFocusables/);
  assert.match(app, /sheetTrigger\.focus/);
  assert.match(app, /e\.key==="Tab"/);
  // feed rows roving tabindex + arrow navigation
  assert.match(app, /opts\.roving/);
  assert.match(app, /ArrowDown/);
  // saved project stories loaded per-ID with an explicit unavailable placeholder
  assert.match(app, /Story unavailable/);
  assert.match(app, /still saved in this project/);
  assert.match(app, /entries\.map/);
  // hash history: push on open, popstate renders, deep-link boot
  assert.match(app, /pushState\(\{route:"story"/);
  assert.match(app, /pushState\(\{route:"project"/);
  assert.match(app, /addEventListener\("popstate"/);
  assert.match(app, /parseHashRoute/);
  assert.match(app, /focusSavedRow/);
  // category tab kept visible after render
  assert.match(app, /scrollActiveCategoryTab/);
  // images sized for their slots, detail alt from headline
  assert.match(app, /sizedImage\(s\.image_url,352\)/);
  assert.match(app, /sizedImage\(s\.image_url,640\)/);
  assert.match(app, /decoding="async"/);
  // duplicate sources deduped by normalized name
  assert.match(app, /dedupeSources/);
  assert.match(app, /normSource/);
});

ok("detail view falls back to same-category stories and hooks are unclamped", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  assert.match(app, /continue-row/);
  assert.match(app, /More in /);
  assert.match(app, /exclude_ids=/);
  assert.doesNotMatch(css, /\.relevant-hook\{[^}]*line-clamp/);
});

ok("connections endpoint sends long-lived public cache headers (Pages)", () => {
  const dt = fs.readFileSync(new URL("../../functions/_lib/direct-turso.js", import.meta.url), "utf8");
  assert.match(dt, /s-maxage=600/);
  assert.match(dt, /stale-while-revalidate=86400/);
});

ok("styles.css no longer clips long detail headlines and the note composer stays on-screen", () => {
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  assert.doesNotMatch(css, /\.detail-top\{[^}]*max-height/);
  assert.match(css, /\.note-composer\{display:flex;gap:9px;position:sticky;left:auto;transform:none;width:auto;/);
});

ok("service worker is pass-through kill switch: no fetch handler, clears caches", async () => {
  const sw = fs.readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  assert.match(sw, /wordds-shell-v50/);
  assert.doesNotMatch(sw, /addEventListener\("fetch"/);
  assert.doesNotMatch(sw, /respondWith/);
  // Execute the real SW with mocks: install skips waiting, activate
  // deletes every cache and claims clients, no fetch listener registered.
  const handlers = {}; const deleted = []; let claimed = false, skipped = false;
  const self = { addEventListener: (n, fn) => { handlers[n] = fn; },
    skipWaiting: () => { skipped = true; },
    clients: { claim: () => { claimed = true; return Promise.resolve(); } } };
  const caches = { keys: () => Promise.resolve(["wordds-shell-v43", "wordds-api-v1"]),
    delete: k => { deleted.push(k); return Promise.resolve(true); } };
  new Function("self", "caches", sw)(self, caches);
  assert.equal(typeof handlers.fetch, "undefined");
  handlers.install();
  assert.equal(skipped, true);
  let waited; handlers.activate({ waitUntil: p => { waited = p; } });
  await waited;
  assert.deepEqual(deleted.sort(), ["wordds-api-v1", "wordds-shell-v43"]);
  assert.equal(claimed, true);
});

ok("no SW registration; watchdog interval before module, fires at 8s, ignores resource errors", () => {
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.doesNotMatch(html, /serviceWorker\.register/);
  assert.doesNotMatch(app, /serviceWorker\.register/);
  assert.ok(html.indexOf("__worddsBootFail") < html.indexOf('type="module"'), "watchdog must precede module");
  // Execute the real inline watchdog with mocks; drive its 1s interval.
  const block = html.match(/<script>\n\/\* Boot watchdog[\s\S]*?<\/script>/)[0].replace(/<\/?script>/g, "");
  const runWatchdog = () => {
    let intervalFn = null, intervalMs = null, cleared = 0, unregistered = 0, cachesCleared = 0, now = 100000;
    const handlers = {};
    const appEl = { innerHTML: "skeleton" };
    const window = { addEventListener: (n, fn) => { handlers[n] = fn; }, caches: null };
    const document = { getElementById: id => id === "app" ? appEl : { addEventListener: () => {} } };
    const syncThen = v => ({ then: fn => { const r = fn(v); return { then: f2 => syncThen(f2(r)), catch: () => {} }; }, catch: () => {} });
    const navigator = { serviceWorker: { getRegistrations: () => syncThen([{ unregister: () => { unregistered++; return syncThen(true); } }]) } };
    const caches = { keys: () => syncThen(["wordds-shell-v45"]), delete: () => { cachesCleared++; return syncThen(true); } };
    window.caches = caches;
    const fakeSetInterval = (fn, ms) => { intervalFn = fn; intervalMs = ms; return 7; };
    const fakeClearInterval = () => { cleared++; };
    const FakeDate = { now: () => now };
    new Function("window", "document", "navigator", "caches", "setTimeout", "setInterval", "clearInterval", "Date", "location", block)(
      window, document, navigator, caches, () => 1, fakeSetInterval, fakeClearInterval, FakeDate, { pathname: "/app", replace: () => {} });
    return { window, appEl, handlers, tick: ms => { now += ms; intervalFn(); },
      get intervalMs() { return intervalMs; }, get cleared() { return cleared; },
      get unregistered() { return unregistered; }, get cachesCleared() { return cachesCleared; } };
  };
  { const w = runWatchdog();
    assert.equal(w.intervalMs, 1000, "watchdog checks every 1s");
    assert.equal(w.unregistered, 1, "boot unregisters leftovers non-blocking");
    assert.equal(w.cachesCleared, 1, "boot clears caches non-blocking");
    // Resource-load errors (img/script/link) must not fail the boot.
    w.handlers.error({ target: { tagName: "IMG" } });
    w.handlers.error({ target: { tagName: "SCRIPT" } });
    w.handlers.error({});
    assert.equal(w.appEl.innerHTML, "skeleton");
    w.tick(7000); assert.equal(w.appEl.innerHTML, "skeleton", "no fail before 8s");
    w.tick(1000); // 8s, module never booted
    assert.match(w.appEl.innerHTML, /Could not load stories/);
    assert.match(w.appEl.innerHTML, /Try again/);
    assert.ok(w.cleared >= 1, "interval cleared after fail"); }
  { const w = runWatchdog();
    // Real script error fails fast.
    w.handlers.error({ target: w.window, error: new Error("boom"), message: "boom" });
    assert.match(w.appEl.innerHTML, /Could not load stories/); }
  { const w = runWatchdog();
    w.window.__worddsBooted = true;
    w.tick(60000);
    assert.equal(w.appEl.innerHTML, "skeleton", "booted app is never failed");
    assert.ok(w.cleared >= 1, "interval stops once booted"); }
});

ok("boot watchdog: interval error+retry within 8s, guarded storage init", () => {
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(html, /__worddsBootFail/);
  assert.match(html, /setInterval\(function\(\)\{[\s\S]*?>=8000[\s\S]*?\},1000\);/);
  assert.match(html, /e\.target!==window/);
  assert.match(html, /unregister/);
  assert.match(html, /addEventListener\("unhandledrejection"/);
  assert.match(app, /window\.__worddsBooted=true/);
  assert.doesNotMatch(app, /const API=localStorage\.getItem/);
});


import { PREFS_KEY, MAX_SAVED_PREFS, emptyPrefs, normalizePrefs, readPrefs, writePrefs, resolveTheme, comboActive, suggestLabel, savePreference, deletePreference, findPreference, applyPreference, deriveTeaser, countNewStories, ROLE_OPTIONS, WORLD_PRESETS } from "../lib/feed-prefs.mjs";
ok("feed prefs defaults: compact view, system theme, no prefs, onboarding not dismissed", () => {
  const p = emptyPrefs();
  assert.equal(p.feedView, "compact"); assert.equal(p.theme, null); assert.equal(p.onboardingDismissed, false);
  assert.deepEqual(p.prefs, []); assert.equal(p.activePrefId, null);
});
ok("saved preferences enforce strict max of 3 with reason max", () => {
  let prefs = emptyPrefs();
  for (let i = 0; i < MAX_SAVED_PREFS; i++) { const r = savePreference(prefs, { label: "P" + i, categories: ["technology"], topic: "" }); assert.equal(r.ok, true); prefs = r.prefs; }
  const fourth = savePreference(prefs, { label: "P4", categories: ["sports"], topic: "" });
  assert.equal(fourth.ok, false); assert.equal(fourth.reason, "max"); assert.equal(fourth.prefs.prefs.length, 3);
});
ok("savePreference rejects empty combo and normalizes mode/subcategories", () => {
  assert.equal(savePreference(emptyPrefs(), { label: "X", categories: [], topic: "  " }).ok, false);
  const r = savePreference(emptyPrefs(), { label: "EV", categories: ["technology"], topic: "EV batteries", mode: "bogus" });
  assert.equal(r.ok, true); assert.equal(r.pref.mode, "any"); assert.deepEqual(r.pref.subcategories, []); assert.equal(r.pref.topic, "EV batteries");
});
ok("deletePreference removes entry and clears activePrefId", () => {
  const r = savePreference(emptyPrefs(), { label: "A", categories: ["sports"], topic: "" });
  const after = deletePreference({ ...r.prefs, activePrefId: r.pref.id }, r.pref.id);
  assert.equal(after.prefs.length, 0); assert.equal(after.activePrefId, null);
});
ok("normalizePrefs clamps to 3, validates theme/feedView, drops invalid entries", () => {
  const n = normalizePrefs({ theme: "neon", feedView: "wide", prefs: [0, 1, 2, 3].map(i => ({ id: "p" + i, label: "L" + i, categories: ["technology"], topic: "" })) });
  assert.equal(n.theme, null); assert.equal(n.feedView, "compact"); assert.equal(n.prefs.length, 3);
  assert.equal(normalizePrefs({ prefs: [{ id: "x", label: "bad", categories: [], topic: "" }] }).prefs.length, 0);
});
ok("suggestLabel prefers topic, else first category name plus count", () => {
  assert.equal(suggestLabel(["technology"], "EV batteries"), "EV batteries");
  assert.equal(suggestLabel(["technology", "sports"], "", s => "Name:" + s), "Name:technology +1");
  assert.equal(suggestLabel([], ""), "My feed");
});
ok("applyPreference returns one-click combo (categories + topic + active id)", () => {
  const a = applyPreference({ id: "p1", categories: ["markets-finance"], topic: "RBI", subcategories: [] });
  assert.deepEqual(a.categories, ["markets-finance"]); assert.equal(a.topic, "RBI"); assert.equal(a.activePrefId, "p1");
  assert.equal(comboActive(["technology"], ""), true); assert.equal(comboActive([], "tariffs"), true); assert.equal(comboActive([], ""), false);
});
ok("resolveTheme honors stored choice else system preference", () => {
  assert.equal(resolveTheme({ theme: "dark" }, false), "dark");
  assert.equal(resolveTheme({ theme: "light" }, true), "light");
  assert.equal(resolveTheme({ theme: null }, true), "dark");
  assert.equal(resolveTheme({ theme: null }, false), "light");
});
ok("deriveTeaser returns first sentence/clause, never mid-word, empty stays empty", () => {
  assert.equal(deriveTeaser(""), "");
  assert.equal(deriveTeaser("   "), "");
  assert.equal(deriveTeaser("Shares rose today. More detail follows here."), "Shares rose today.");
  const long = "The central bank kept rates unchanged while signalling a longer pause, citing sticky food inflation and weak rural demand across districts.";
  const t = deriveTeaser(long, 60);
  assert.ok(t.length <= 61, t);
  assert.ok(!t.endsWith("…") || !/\s/.test(t.slice(-2, -1)), t);
  assert.equal(deriveTeaser("No period at end of this headline summary"), "No period at end of this headline summary");
  assert.equal(deriveTeaser("She pleaded guilty to a $5.48 crore fraud scheme today. More detail follows."), "She pleaded guilty to a $5.48 crore fraud scheme today.");
});
ok("countNewStories counts only unseen ids (quiet auto-refresh)", () => {
  assert.equal(countNewStories([1, 2, 3], [{ id: 3 }, { id: 4 }, { id: "5" }, { id: 2 }]), 2);
  assert.equal(countNewStories([], []), 0);
});
ok("feed prefs round-trip through storage and survive corrupt data", () => {
  const data = new Map();
  const storage = { getItem: k => data.has(k) ? data.get(k) : null, setItem: (k, v) => data.set(k, v) };
  const saved = savePreference(emptyPrefs(), { label: "Markets", categories: ["markets-finance"], topic: "RBI" });
  writePrefs({ ...saved.prefs, theme: "dark", feedView: "full", activePrefId: saved.pref.id, onboardingDismissed: true }, storage);
  const back = readPrefs(storage);
  assert.equal(back.theme, "dark"); assert.equal(back.feedView, "full"); assert.equal(back.activePrefId, saved.pref.id); assert.equal(back.onboardingDismissed, true);
  assert.equal(findPreference(back, saved.pref.id).topic, "RBI");
  data.set(PREFS_KEY, "{not json");
  assert.deepEqual(readPrefs(storage), emptyPrefs());
});
ok("onboarding world presets map to locked taxonomy categories with typed topics", () => {
  assert.equal(ROLE_OPTIONS.length, 4);
  assert.equal(WORLD_PRESETS.length, 4);
  for (const w of WORLD_PRESETS) { assert.ok(w.topic.length > 0, w.id); assert.ok(w.categories.length > 0, w.id); }
});
ok("batch 1 app wiring: focus bar, combined q, quiet poll, theme flood, onboarding", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.match(app, /feed-prefs\.mjs/);
  assert.match(app, /focusTopicInput/);
  assert.match(app, /"load-new"/);
  assert.match(app, /setInterval\(pollForNew,600000\)/);
  assert.match(app, /visibilityState/);
  assert.doesNotMatch(app, /theme-flood/); // redesign removed the flood animation
  assert.match(app, /ob-world/);
  assert.match(app, /"q="\+seg\.slice\(2\)/);
  assert.match(app, /story-teaser/);
  assert.match(html, /data-action="theme-toggle"/);
  assert.match(html, /wordds\.feedprefs\.v1/);
});


import { READER_KEY, PRIVATE_PER_CATEGORY, PRIVATE_TOTAL_MAX, emptyReader, normalizeReader, readReader, writeReader, isSaved, toggleSaved, privateNotesFor, slotsLeft, addPrivateNote, deletePrivateNote } from "../lib/reader-store.mjs";
ok("reader store defaults: empty saved list, saved view off, no private notes", () => {
  const r = emptyReader();
  assert.deepEqual(r.saved, []); assert.equal(r.savedView, false); assert.deepEqual(r.privateNotes, []);
});
ok("toggleSaved adds, removes and dedupes story ids", () => {
  let r = toggleSaved(emptyReader(), "42");
  assert.equal(isSaved(r, 42), true); assert.equal(isSaved(r, "42"), true);
  r = toggleSaved(r, "42");
  assert.equal(isSaved(r, "42"), false); assert.deepEqual(r.saved, []);
  const dup = normalizeReader({ saved: ["1", "1", 2, ""] });
  assert.deepEqual(dup.saved, ["1", "2"]);
});
ok("private notes enforce 15-per-category and 50-total limits", () => {
  let r = emptyReader();
  for (let i = 0; i < PRIVATE_PER_CATEGORY; i++) {
    const res = addPrivateNote(r, { storyId: "s" + i, category: "technology", text: "note " + i });
    assert.equal(res.ok, true); r = res.reader;
  }
  const catFull = addPrivateNote(r, { storyId: "extra", category: "technology", text: "one too many" });
  assert.equal(catFull.ok, false); assert.equal(catFull.reason, "category");
  const otherCat = addPrivateNote(r, { storyId: "extra", category: "sports", text: "different category fits" });
  assert.equal(otherCat.ok, true);
  const filled = normalizeReader({ privateNotes: Array.from({ length: PRIVATE_TOTAL_MAX }, (_, i) => ({ id: "n" + i, storyId: "s", category: "c" + (i % 7), text: "t" })) });
  const totalFull = addPrivateNote(filled, { storyId: "s", category: "technology", text: "overflow" });
  assert.equal(totalFull.ok, false); assert.equal(totalFull.reason, "total");
  assert.equal(addPrivateNote(emptyReader(), { storyId: "s", category: "technology", text: "   " }).reason, "empty");
});
ok("slotsLeft reports remaining private-note capacity per category and total", () => {
  let r = emptyReader();
  r = addPrivateNote(r, { storyId: "s1", category: "health", text: "hello" }).reader;
  const slots = slotsLeft(r, "health");
  assert.equal(slots.categoryUsed, 1); assert.equal(slots.categoryLeft, PRIVATE_PER_CATEGORY - 1);
  assert.equal(slots.totalUsed, 1); assert.equal(slots.totalLeft, PRIVATE_TOTAL_MAX - 1);
  assert.equal(privateNotesFor(r, "s1").length, 1);
  r = deletePrivateNote(r, privateNotesFor(r, "s1")[0].id);
  assert.equal(privateNotesFor(r, "s1").length, 0);
});
ok("reader store round-trips through storage and survives corrupt data", () => {
  const data = new Map();
  const storage = { getItem: k => data.has(k) ? data.get(k) : null, setItem: (k, v) => data.set(k, v) };
  let r = toggleSaved(emptyReader(), "7");
  r = addPrivateNote(r, { storyId: "7", category: "markets-finance", text: "watch rates" }).reader;
  writeReader({ ...r, savedView: true }, storage);
  const back = readReader(storage);
  assert.equal(back.savedView, true); assert.equal(isSaved(back, "7"), true);
  assert.equal(privateNotesFor(back, "7")[0].text, "watch rates");
  data.set(READER_KEY, "not json at all");
  assert.deepEqual(readReader(storage), emptyReader());
});
ok("batch 2 app wiring: save button, notes, real report POST, owner inbox", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /reader-store\.mjs/);
  assert.match(app, /toggle-save/);
  assert.match(app, /savedPillHtml/);
  assert.match(app, /notesSection/);
  assert.match(app, /Make Public/);
  assert.match(app, /Keep Private/);
  assert.match(app, /method:"POST",body:\{message/);
  assert.match(app, /\/owner\/notes/);
  assert.match(app, /inboxToken/);
  assert.match(app, /delete-priv-note/);
});

ok("note action buttons are compact 38px, matching the redesigned top bar", () => {
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  assert.match(css, /\.note-actions \.outline-button,\.note-actions \.black-button\{[^}]*height:38px;min-height:38px;padding:0 14px;[^}]*font-size:14px/);
  assert.match(css, /\.note-actions \.outline-button,\.note-actions \.black-button\{[^}]*width:auto;flex:0 0 auto/);
  assert.match(css, /\.detail-actions \.outline-button\{min-height:38px;height:38px/);
  assert.match(css, /\.note-composer button\{min-width:38px;min-height:38px;width:38px;height:38px\}/);
});

if (failed > 0) {
  console.error(`Frontend contract checks failed: ${failed}`);
  process.exitCode = 1;
} else {
  console.log(`Frontend contract checks passed: ${passed}`);
}


/* ---------- audited RSS summary cleaning ---------- */
ok("removes the audited illustration credit without removing the summary", () => {
  assert.equal(cleanSummaryText("Illustration: Binay Sinha The company reported stronger quarterly revenue after demand improved.", ""), "The company reported stronger quarterly revenue after demand improved.");
});
ok("removes a matching RSS author prefix", () => {
  assert.equal(cleanSummaryText("Subrata Panda Japan's SMFG confirmed plans under consideration to raise its stake in Yes Bank.", "Subrata Panda"), "Japan's SMFG confirmed plans under consideration to raise its stake in Yes Bank.");
});
ok("removes the audited author prefix when RSS author metadata is missing", () => {
  assert.equal(cleanSummaryText("Subrata Panda Japan's SMFG confirmed plans under consideration to raise its stake in Yes Bank."), "Japan's SMFG confirmed plans under consideration to raise its stake in Yes Bank.");
});
ok("removes article chrome and boilerplate while preserving business facts", () => {
  assert.equal(cleanSummaryText("The company raised revenue by 12%. Listen to this article. All rights reserved."), "The company raised revenue by 12%.");
});

ok("canonical story paths parse ids and reject lookalikes", () => {
  assert.equal(parseStoryPath("/story/26246"), "26246");
  assert.equal(parseStoryPath("/story/26246-rbi-flags-ai-risk"), "26246");
  assert.equal(parseStoryPath("/story/26246/"), "26246");
  assert.equal(parseStoryPath("/stories/26246"), null);
  assert.equal(parseStoryPath("/story/"), null);
  assert.equal(parseStoryPath("/app"), null);
  assert.equal(storyUrl(26246), "/story/26246");
});
ok("legacy hash routes still parse for the client-side redirect", () => {
  assert.deepEqual(parseHashRoute("#/story/26246"), { kind: "story", id: "26246" });
  assert.deepEqual(parseHashRoute("#/project/abc"), { kind: "project", id: "abc" });
  assert.equal(parseHashRoute(""), null);
  assert.equal(parseHashRoute("#/feed"), null);
});

import { AI_PRIMARY_CATEGORIES, AI_SUBCATEGORY_PARENT, AI_SUBCATEGORY_SLUGS, subcategoryName, subcategoriesFor } from "../lib/ai-taxonomy.mjs";
ok("Batch 3 taxonomy: 14 primaries, 5 subcategories each, 70 total", () => {
  assert.equal(AI_PRIMARY_CATEGORIES.length, 14);
  for (const p of AI_PRIMARY_CATEGORIES) assert.equal(subcategoriesFor(p.slug).length, 5, p.slug);
  assert.equal(AI_SUBCATEGORY_SLUGS.size, 70);
  assert.equal(AI_SUBCATEGORY_PARENT["sports-business"], "sports");
  assert.equal(AI_SUBCATEGORY_PARENT["stocks-markets"], "markets-finance");
  assert.equal(subcategoryName("stocks-markets"), "Stocks & Markets");
});
ok("Batch 3 prefs: subcategory-only preference saves and restores mode", () => {
  const r = savePreference(emptyPrefs(), { label: "Cricket", categories: [], subcategories: ["cricket"], topic: "", mode: "both" });
  assert.equal(r.ok, true);
  assert.equal(r.pref.mode, "both");
  const applied = applyPreference(r.pref);
  assert.deepEqual(applied.subcategories, ["cricket"]);
  assert.equal(applied.mode, "both");
});
ok("Batch 3 prefs: comboActive and suggestLabel understand subcategories", () => {
  assert.equal(comboActive([], "", ["cricket"]), true);
  assert.equal(comboActive([], "", []), false);
  assert.equal(suggestLabel([], "", null, ["cricket"]), "Cricket");
});

ok("Pre-launch boot: restored saved/pref feed is fetched on first load, not unfiltered home", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /const bootKey=feedKey\(\);/);
  assert.match(app, /state\.feedCache\[bootKey\]=Array\.isArray\(brows\)\?brows:\[\]/);
  assert.match(app, /feedPath\(bootKey\)/);
});
ok("Pre-launch feedPath: subcategory segment slice keeps the first slug character", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /subcategories="\+seg\.slice\(4\)/);
  assert.doesNotMatch(app, /subcategories="\+seg\.slice\(5\)/);
});
ok("Pre-launch notes: clicked submitter decides visibility and public posts send visibility", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /e\.submitter&&e\.submitter\.value==="public"/);
  assert.match(app, /body:\{visibility:"public",body:text,/);
});
ok("Pre-launch shell: single Filter control (focus bar), no duplicate For-you pill", () => {
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.doesNotMatch(html, /mobile-filter/);
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.doesNotMatch(app, /data-action="focus-foryou"/);
  assert.match(app, /focus-filter-btn/);
});
ok("Pre-launch theme: pill switch knob, bottom-up flood, safe-area header, meta wraps", () => {
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  assert.match(css, /padding-top:env\(safe-area-inset-top/);
  assert.match(css, /\.theme-toggle\{width:44px;height:24px;min-height:24px;border-radius:999px/);
  assert.match(css, /@keyframes knob-squash/);
  assert.match(css, /@keyframes theme-rise\{to\{height:calc\(100% \+ 4px\)\}\}/);
  assert.match(css, /\.story-meta\{white-space:normal;overflow:visible;text-overflow:clip;/);
  assert.match(css, /\.filter-pills\{flex-wrap:nowrap;overflow-x:auto;/);
});
ok("Pre-launch filter sheet: category checkbox changes refresh the Show-N count", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /\[data-filter-category\]"\)\)\{refreshSubGroups\(e\.target\);updateFilterStatusFromSheet\(\);/);
});
ok("Minimal top: active saved pref shows once, in the chip row", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /chip-row/);
  assert.doesNotMatch(app, /Clear saved filter/);
});

ok("Redesign: compact top bar, small theme switch, search icon/clear, filter count", () => {
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.match(css, /\.site-header\{height:56px;min-height:56px\}/);
  assert.doesNotMatch(app, /focus-go/); // Go button removed: enter/debounce submits
  assert.match(css, /\.search-field\{[^}]*height:38px/);
  assert.match(html, /toggle-sun/);
  assert.match(html, /toggle-moon/);
  assert.match(app, /search-icon/);
  assert.match(app, /search-clear/);
  assert.match(app, /function activeFilterCount\(\)\{return state\.categoryTicks\.size\+state\.subcategoryTicks\.size/);
  assert.match(app, /filter-count/);
  assert.match(app, /last-updated/);
});
ok("Regression: feed top-bar render calls only defined functions", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  // activeFilterCount was called by focusBarHtml (PR #147) but never defined,
  // breaking the whole feed: "Can't find variable: activeFilterCount".
  assert.match(app, /function activeFilterCount\(\)\{return state\.categoryTicks\.size\+state\.subcategoryTicks\.size/);
  const defined = new Set([
    ...[...app.matchAll(/(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(/g)].map(m => m[1]),
    ...[...app.matchAll(/(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=/g)].map(m => m[1]),
    ...[...app.matchAll(/import\s*\{([^}]*)\}/g)].flatMap(m => m[1].split(",").map(x => x.trim().split(/\s+as\s+/).pop()).filter(Boolean)),
  ]);
  const builtins = new Set(["if","for","while","switch","catch","return","typeof","new","await","Intl","Date","Set","Map","Promise","Error","Number","String","Boolean","Array","Object","JSON","Math","URL","URLSearchParams","FormData","AbortController","IntersectionObserver","encodeURIComponent","decodeURIComponent","setTimeout","clearTimeout","setInterval","clearInterval","requestAnimationFrame","fetch","btoa","atob"]);
  for (const fn of ["focusBarHtml", "tabs", "filterPillsHtml", "renderFeed"]) {
    const start = app.indexOf("function " + fn + "(");
    assert.ok(start >= 0, fn + " exists");
    const body = app.slice(start, app.indexOf("\nfunction ", start + 1) >>> 0 || undefined);
    const called = new Set([...body.matchAll(/(?<![\w$.])([A-Za-z_$][\w$]*)\s*\(/g)].map(m => m[1]));
    const missing = [...called].filter(n => !defined.has(n) && !builtins.has(n));
    assert.deepEqual(missing, [], fn + " calls undefined: " + missing.join(", "));
  }
});
ok("Redesign: collapsible sticky rail, persisted, feed widens when collapsed", () => {
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(css, /\.category-rail\{position:sticky;top:72px/);
  assert.match(css, /\.feed-layout\.rail-collapsed\{grid-template-columns:0 minmax\(0,760px\)/);
  assert.match(app, /wordds\.railCollapsed/);
  assert.match(app, /data-action="toggle-rail"/);
  assert.match(app, /rail-reopen/);
});
ok("Redesign: feed paginates with load-more, sentinel and end state", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /visibleCount:20/);
  assert.match(app, /rows\.slice\(0,state\.visibleCount\)/);
  assert.match(app, /async function loadMoreFeed/);
  assert.match(app, /feedPath\(key,100,loaded\.length\)/);
  assert.match(app, /data-feed-sentinel/);
  assert.match(app, /IntersectionObserver/);
  assert.match(app, /all caught up/);
  assert.match(app, /Load more stories/);
});

/* ---------- Landing/trust page (/about) ---------- */
ok("landing page explains wordds and the 60-word promise with a feed CTA", () => {
  const about = fs.readFileSync(new URL("../about.html", import.meta.url), "utf8");
  assert.match(about, /Business news in about 60 words/);
  assert.match(about, /href="\/app"/);
  assert.match(about, /Open the wordds feed/);
  assert.match(about, /rel="canonical" href="https:\/\/wordds\.pages\.dev\/about"/);
  assert.match(about, /styles\.css\?v=50/);
});

ok("landing page is honest about paused AI summaries and publisher excerpts", () => {
  const about = fs.readFileSync(new URL("../about.html", import.meta.url), "utf8");
  assert.match(about, /AI-written summaries are paused/);
  assert.match(about, /excerpt from the publisher/);
  assert.match(about, /at most 60 words/);
  assert.match(about, /link to the original/);
  assert.match(about, /do not call these excerpts summaries/);
  assert.doesNotMatch(about, /AI summaries? (?:for every|on every)|summarised by AI|AI-powered summaries/);
});

ok("landing page discloses sources, method and snapshot freshness", () => {
  const about = fs.readFileSync(new URL("../about.html", import.meta.url), "utf8");
  for (const source of ["Bloomberg", "CNBC", "Moneycontrol", "BBC Business", "TechCrunch"]) assert.ok(about.includes(source), source);
  assert.match(about, /RSS feeds/);
  assert.match(about, /newest 300 stories/);
  assert.match(about, /about once an hour/);
  assert.match(about, /Last updated/);
  assert.match(about, /X-Snapshot-Generated-At/);
  assert.match(about, /is financial advice/);
});

ok("landing page pilot pricing is a clearly marked placeholder with no payment", () => {
  const about = fs.readFileSync(new URL("../about.html", import.meta.url), "utf8");
  assert.match(about, /personalised morning briefing pilot/);
  assert.match(about, /Price placeholder/);
  assert.match(about, /not final/);
  assert.match(about, /no payment is taken/);
  assert.doesNotMatch(about, /checkout|razorpay|stripe|pay now|subscribe now/i);
});

ok("landing route is wired: app header link, static route, sitemap, shell precache", () => {
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const sw = fs.readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  const dispatcher = fs.readFileSync(new URL("../../functions/[[path]].js", import.meta.url), "utf8");
  const ssr = fs.readFileSync(new URL("../../functions/_lib/story-ssr.js", import.meta.url), "utf8");
  const sitemap = fs.readFileSync(new URL("../sitemap.xml", import.meta.url), "utf8");
  assert.match(html, /<a class="quiet-link header-about-link" href="\/about">About<\/a>/);
  assert.match(dispatcher, /STATIC_EXACT = new Set\(\[[^\]]*"\/about"/);
  assert.match(dispatcher, /\/about<\/loc>/);
  assert.match(ssr, /\/about<\/loc>/);
  assert.match(sitemap, /https:\/\/wordds\.pages\.dev\/about/);
  assert.doesNotMatch(sw, /addEventListener\("fetch"/);
});

ok("landing page is accessible and matches the minimal clean redesign", () => {
  const about = fs.readFileSync(new URL("../about.html", import.meta.url), "utf8");
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  assert.match(about, /class="skip-link" href="#main"/);
  assert.match(about, /<main id="main"/);
  assert.match(about, /aria-labelledby="currentModeTitle"/);
  assert.match(about, /class="site-header"/);
  assert.match(css, /\.site-header\{height:56px;min-height:56px\}/);
  assert.match(css, /\.about-cta\{[^}]*min-height:48px/);
  assert.match(css, /@media\(max-width:480px\)\{[^}]*\.about-hero h1/);
});

ok("Minimal search/filter top: sticky mini bar, one chip row, no Go button", () => {
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(css, /\.feed-topbar\{position:sticky;top:0/);
  assert.match(css, /\.chip-row \.chip,[^}]*height:32px;min-height:32px/);
  assert.match(css, /\.search-field\{height:36px/);
  assert.match(css, /\.focus-filter-btn\{[^}]*width:36px;height:36px/);
  assert.match(css, /\.feed-head\{display:flex/);
  assert.match(app, /placeholder="Search topics"/);
  assert.doesNotMatch(app, /focus-go|>Go<\/button>/);
  assert.doesNotMatch(app, /focus-pills/);
  assert.match(app, /state\.focusTimer=setTimeout/);
  assert.match(app, /data-action="filter" aria-label="Filter stories/);
  assert.match(app, /savedPillHtml\(\)\+prefPills/);
});

ok("Perf: immutable versioned assets, preload, skeleton, timeout, cached feed", () => {
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  const sw = fs.readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  const headers = fs.readFileSync(new URL("../_headers", import.meta.url), "utf8");
  assert.match(headers, /\/assets\/styles\.css\n {2}Cache-Control: public, max-age=31536000, immutable/);
  assert.match(headers, /\/assets\/app\.js\n {2}Cache-Control: public, max-age=31536000, immutable/);
  assert.match(headers, /\/sw\.js\n {2}Cache-Control: no-cache/);
  assert.match(headers, /\/app\n {2}Cache-Control: public, max-age=0, must-revalidate/);
  assert.match(html, /rel="preload" as="style" href="\/assets\/styles\.css\?v=50"/);
  assert.match(html, /rel="modulepreload" href="\/assets\/app\.js\?v=50"/);
  assert.match(html, /display=swap" rel="stylesheet" media="print" onload=/);
  assert.match(html, /class="skeleton-list"/);
  assert.doesNotMatch(html, /Loading stories…/);
  assert.match(css, /\.skeleton-row\{/);
  assert.match(css, /prefers-reduced-motion:reduce\)\{\.skeleton-line/);
  assert.match(app, /AbortController/);
  assert.match(app, /opts\.timeout\|\|8000/);
  assert.match(app, /Request timed out/);
  assert.match(app, /function skeletonRows/);
  assert.match(app, /data-action="retry-feed"/);
  assert.match(app, /wordds\.lastFeed\.v1/);
  assert.match(app, /readLastFeed\(\)/);
  assert.match(app, /index<3\?'eager':'lazy'/);
  assert.doesNotMatch(sw, /addEventListener\("fetch"/);
});

ok("Filter modal: subcategories inline under their category only", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const css = fs.readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  // No separate all-categories subcategory block any more.
  assert.doesNotMatch(app, /subGroupsHtml|id=\\"subGroups\\"|Select a category to see its subcategories/);
  assert.doesNotMatch(css, /\.sheet-subgroup\{[^}]*animation|\.sheet-subrow\{[^}]*animation/);
  assert.match(app, /refreshSubGroups\(e\.target\)/);
  // Deselect paths elsewhere still clear orphan subcategory ticks.
  assert.match(app, /function pruneSubcategoryTicks\(cats\)/);
  assert.match(app, /data-rail-category[^]*pruneSubcategoryTicks\(state\.categoryTicks\)/);
  assert.match(app, /remove-cat[^]*pruneSubcategoryTicks\(state\.categoryTicks\)/);
  assert.match(app, /function activeFilterCount\(\)\{return state\.categoryTicks\.size\+state\.subcategoryTicks\.size/);
  assert.match(app, /state\.categoryTicks\.has\(c\.slug\)\?\(AI_SUBCATEGORIES\[c\.slug\]/);

  // Execute the real render functions extracted from app.js.
  const extract = n => app.match(new RegExp("function " + n + "\\([\\s\\S]*?\\n(?=function |async function )"))[0];
  const AI_SUBCATEGORIES = { tech: [{ slug: "ai", name: "AI" }, { slug: "chips", name: "Chips" }],
    markets: [{ slug: "stocks", name: "Stocks" }], empty: [] };
  const cats = [{ slug: "tech", name: "Technology" }, { slug: "markets", name: "Markets" }, { slug: "empty", name: "Empty" }];
  const make = (stateOver = {}) => {
    const state = { categories: cats, categoryTicks: new Set(), subcategoryTicks: new Set(),
      filterMode: "any", activeCategory: null, sources: [], source: "", range: "", ...stateOver };
    let sheetHtml = "";
    const env = { state, AI_SUBCATEGORIES, esc: x => String(x),
      feedCategories: () => cats, pruneSubcategoryTicks: () => {},
      filterStatusText: () => "status", openSheet: html => { sheetHtml = html; },
      sheetRoot: { querySelector: () => null, querySelectorAll: () => [] },
      $: () => null, document: {}, updateFilterCount: () => {} };
    const names = Object.keys(env);
    const api = new Function(...names,
      ["subGroupHtml", "subtopicMatchHtml", "openFilter"].map(extract).join("\n") + ";return {subGroupHtml,openFilter};"
    )(...names.map(n => env[n]));
    return { api, html: () => sheetHtml };
  };
  // Selected category: its subcategories sit immediately below its row,
  // before the next category; unselected categories have none.
  { const { api, html } = make({ categoryTicks: new Set(["tech"]), subcategoryTicks: new Set(["ai"]) });
    api.openFilter(); const h = html();
    assert.ok(h.indexOf('data-category-row="tech"') < h.indexOf('data-subgroup-for="tech"'), "subs below tech row");
    assert.ok(h.indexOf('data-subgroup-for="tech"') < h.indexOf('data-category-row="markets"'), "subs above next category");
    assert.doesNotMatch(h, /data-subgroup-for="markets"|data-subgroup-for="empty"|Stocks/);
    assert.match(h, /data-filter-subcategory="ai" data-sub-parent="tech" checked/);
    assert.match(h, /Subtopic match/); }
  // Nothing selected: no subcategory rows, no Subtopic match control.
  { const { api, html } = make(); api.openFilter(); const h = html();
    assert.doesNotMatch(h, /data-subgroup-for|data-filter-subcategory|Subtopic match/); }
  // Selected category without subcategories: still no Subtopic match.
  { const { api, html } = make({ categoryTicks: new Set(["empty"]) }); api.openFilter(); const h = html();
    assert.doesNotMatch(h, /data-subgroup-for|Subtopic match/); }
  // subGroupHtml renders only that category's subs, ticks preserved.
  { const { api } = make();
    assert.match(api.subGroupHtml("tech", new Set(["chips"])), /data-filter-subcategory="chips" data-sub-parent="tech" checked/);
    assert.doesNotMatch(api.subGroupHtml("tech", new Set()), /Stocks|checked/);
    assert.equal(api.subGroupHtml("empty", new Set()), ""); }
});

ok("Filter modal toggle: select shows subs inline, deselect hides and clears them", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const extract = n => app.match(new RegExp("function " + n + "\\([\\s\\S]*?\\n(?=function |async function )"))[0];
  const AI_SUBCATEGORIES = { tech: [{ slug: "ai", name: "AI" }], markets: [{ slug: "stocks", name: "Stocks" }], empty: [] };
  const state = { categories: [], filterMode: "any" };
  const modeBox = { dataset: { mode: "any" }, innerHTML: "" };
  let boxes = [], modeChecked = null;
  const rows = {}, inputs = {};
  for (const slug of ["tech", "markets", "empty"]) {
    rows[slug] = { after: box => { box.afterSlug = slug; boxes.push(box); } };
    inputs[slug] = { checked: false, dataset: { filterCategory: slug }, closest: () => rows[slug] };
  }
  const sheetRoot = {
    querySelector: sel => sel === "[name=filterMode]:checked" && modeChecked ? { value: modeChecked } : null,
    querySelectorAll: sel => sel === "[data-subgroup-for]" ? boxes
      : sel === "[data-filter-category]:checked" ? Object.values(inputs).filter(x => x.checked)
      : Object.values(inputs),
  };
  const document = { createElement: () => ({ className: "", dataset: {}, innerHTML: "",
    remove() { boxes = boxes.filter(b => b !== this); } }) };
  const env = { state, AI_SUBCATEGORIES, esc: x => String(x), sheetRoot, document,
    $: sel => sel === "#subtopicMatch" ? modeBox : null };
  const names = Object.keys(env);
  const { refreshSubGroups } = new Function(...names,
    ["subGroupHtml", "subtopicMatchHtml", "refreshSubGroups"].map(extract).join("\n") + ";return {refreshSubGroups};"
  )(...names.map(n => env[n]));
  const boxFor = slug => boxes.find(b => b.dataset.subgroupFor === slug);

  // Select tech: subs appear immediately, attached under the tech row,
  // and the Subtopic match control appears.
  inputs.tech.checked = true; refreshSubGroups(inputs.tech);
  assert.equal(boxFor("tech").afterSlug, "tech");
  assert.match(boxFor("tech").innerHTML, /data-filter-subcategory="ai"/);
  assert.match(modeBox.innerHTML, /Subtopic match/);
  // Select markets too, choose "In both", then deselect tech: only the
  // tech block (and its ticked subs inside it) goes; markets stays.
  inputs.markets.checked = true; refreshSubGroups(inputs.markets);
  modeChecked = "both";
  inputs.tech.checked = false; refreshSubGroups(inputs.tech);
  assert.equal(boxFor("tech"), undefined);
  assert.match(boxFor("markets").innerHTML, /data-filter-subcategory="stocks"/);
  assert.match(modeBox.innerHTML, /value="both" checked/);
  // Deselect the last category with subs: control hides again.
  inputs.markets.checked = false; modeChecked = "both"; refreshSubGroups(inputs.markets);
  assert.equal(boxes.length, 0);
  assert.equal(modeBox.innerHTML, "");
  // Reselecting restores the mode chosen earlier in this sheet session.
  inputs.markets.checked = true; modeChecked = null; refreshSubGroups(inputs.markets);
  assert.match(modeBox.innerHTML, /value="both" checked/);
  // A category with no subcategories shows no block and no control.
  inputs.markets.checked = false; refreshSubGroups(inputs.markets);
  inputs.empty.checked = true; refreshSubGroups(inputs.empty);
  assert.equal(boxes.length, 0);
  assert.equal(modeBox.innerHTML, "");
  // Select-all path (refresh with no changed input) clears every block.
  inputs.tech.checked = true; refreshSubGroups(inputs.tech);
  assert.equal(boxes.length, 1);
  inputs.tech.checked = false; inputs.empty.checked = false; refreshSubGroups();
  assert.equal(boxes.length, 0);
  assert.equal(modeBox.innerHTML, "");
});


ok("Load hang regression: deadlines cover body, SW ceiling never falls back to hung network", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const sw = fs.readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  assert.doesNotMatch(sw, /addEventListener\("fetch"/);
  assert.doesNotMatch(sw, /respondWith/);
  assert.match(app, /const cached=readLastFeed\(\)/);
  assert.doesNotMatch(app, /await Promise\.all\(\[bootKey/);
  assert.match(app, /api\("\/categories"\)\.catch\(\(\)=>null\)/);
  // Execute real api() (stalled body) and real SW handler (hung network,
  // cache miss) in a child process; both must settle, not hang.
  const script = `
    const fs = require("fs");
    const app = fs.readFileSync(process.argv[1], "utf8");
    const sw = fs.readFileSync(process.argv[2], "utf8");
    (async () => {
      const fn = app.match(/async function api\\(path,opts=\\{\\}\\)\\{[\\s\\S]*?\\n(?=function save\\(\\))/)[0];
      const hungBody = async () => ({ ok: true, status: 200, headers: { get: () => null }, json: () => new Promise(() => {}) });
      const api = new Function("API", "state", "fetch", fn + ";return api;")("https://x", {}, hungBody);
      let timedOut = false;
      try { await api("/stories?limit=1", { timeout: 100 }); } catch (e) { timedOut = /Request timed out/.test(e.message); }
      if (!timedOut) throw new Error("api() hung on stalled body");
      const listeners = {};
      const selfStub = { location: { origin: "https://wordds.pages.dev" }, addEventListener: (n, f) => { listeners[n] = f; }, skipWaiting() {}, clients: { claim() {} } };
      const cachesStub = { open: async () => ({ match: async () => undefined, put: async () => {}, add: async () => {} }), keys: async () => [], delete: async () => true, match: async () => undefined };
      new Function("self", "caches", "fetch", sw)(selfStub, cachesStub, () => new Promise(() => {}));
      if (listeners.fetch) throw new Error("SW must not register a fetch handler");
      console.log("load-hang regression ok");
    })().catch((e) => { console.error(e.message); process.exit(1); });
  `;
  const out = execFileSync(process.execPath, ["-e", script,
    new URL("../app.js", import.meta.url).pathname,
    new URL("../sw.js", import.meta.url).pathname], { encoding: "utf8", timeout: 15000 });
  assert.match(out, /load-hang regression ok/);
});

ok("Regression v46: renderFeed executes with categories present (selectedCats hang)", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  // v45: renderFeed's rail used bare `selectedCats` (only a local in
  // openFilter). With categories non-empty it
  // threw ReferenceError, async render() swallowed it into a rejected
  // promise, __worddsBooted was still set, and the feed hung on skeletons.
  // Execute the real render/boot-path functions, not name-presence checks.
  const extract = n => {
    const m = app.match(new RegExp("(?:async )?function " + n + "\\([\\s\\S]*?\\n(?=(?:async )?function |const [A-Z_]+=|let )"));
    assert.ok(m, "extract " + n);
    return m[0];
  };
  const makeEnv = (stateOver = {}, envOver = {}) => {
    const state = { view: "feed", stories: [{ id: 1, headline: "H1", summary_60: "s", source_name: "Src", category_name: "Tech", image_url: null }],
      categories: [{ slug: "tech", name: "Technology" }, { slug: "markets", name: "Markets" }], sources: [{ name: "Src" }],
      activeCategory: null, feedCache: {}, feedLoading: null, feedError: null, categoryTicks: new Set(["tech"]),
      subcategoryTicks: new Set(["ai"]), filterMode: "any", source: "", range: "", focusTopic: "", storyCache: {},
      snapshotAt: null, feedExhausted: {}, feedMoreLoading: false, railCollapsed: false, visibleCount: 20,
      pendingNewCount: 0, feedView: "compact", prefsFp: { prefs: [], onboardingDismissed: true }, activePrefId: null,
      reader: { saved: [], savedView: false }, savedView: false, store: { projects: [] }, returnView: "feed", ...stateOver };
    const env = { state, app: { innerHTML: '<div class="skeleton-list"></div>' },
      window: { __worddsBooted: false, matchMedia: () => ({ matches: false }) },
      document: { documentElement: { dataset: {} }, querySelectorAll: () => [], querySelector: () => null, contains: () => false },
      esc: x => String(x ?? ""), $: () => ({ hidden: false, dataset: {}, querySelector: () => ({ hidden: false }) }),
      AI_SUBCATEGORIES: { tech: [{ slug: "ai", name: "AI" }] }, subcategoryName: s => s,
      normSource: s => String(s || "").trim().toLowerCase(), readPrefs: () => ({ prefs: [], onboardingDismissed: true }),
      comboActive: () => false, isSaved: () => false, title: s => s.headline || "Untitled", summary: () => "sum",
      meta: () => "Src", deriveTeaser: () => "teaser", sizedImage: x => x, imageSrcSet: x => x,
      scrollActiveCategoryTab: () => {}, startFeedMeasurement: () => {}, toast: () => {},
      localStorage: { getItem: () => null, setItem: () => {} }, location: { pathname: "/app", hash: "", search: "" },
      history: { replaceState: () => {} }, parseStoryPath: () => null, parseHashRoute: () => null,
      storyUrl: id => "/story/" + id, migrateLegacy: () => ({ store: { projects: [] }, counts: {} }),
      resolveTheme: () => "light", findPreference: () => null, applyPreference: p => p, dedupeSources: x => x,
      startAutoRefresh: () => {}, openOnboardingIntro: () => {}, openSheet: () => {},
      sheetRoot: { querySelector: () => null, querySelectorAll: () => [], innerHTML: "" }, MAX_SAVED_PREFS: 3,
      api: async p => p.startsWith("/stories") ? state.stories : p === "/categories" ? state.categories : [{ name: "Src" }],
      ...envOver };
    const fns = ["feedKey", "feedPath", "currentFeedRows", "skeletonRows", "markBootedIfPainted", "readLastFeed",
      "saveLastFeed", "loadFeed", "boot", "feedCategories", "tabs", "storyRow", "filtered", "bookmarkSvg",
      "saveButtonHtml", "setSavedView", "savedPillHtml", "catName", "isSavedCombo", "newPillHtml",
      "filterPillsHtml", "activeFilterCount", "focusBarHtml", "feedFooterHtml", "observeFeedEnd", "renderFeed",
      "render", "filterStatusText", "subSlugsFor", "pruneSubcategoryTicks", "subGroupHtml", "subtopicMatchHtml", "refreshSubGroups", "openFilter",
      "updateFilterStatusFromSheet", "updateFilterCount"];
    const names = Object.keys(env);
    const api = new Function(...names, fns.map(extract).join("\n") + ";return {renderFeed,boot,loadFeed,openFilter};")(...names.map(n => env[n]));
    return { env, api };
  };
  // Ticked category checked, unticked not, subcategories expand, booted after paint.
  { const { env, api } = makeEnv({ feedCache: { "ticks:tech|sub:ai": [{ id: 1, headline: "H1", summary_60: "s", source_name: "Src", image_url: null }] } }); api.renderFeed();
    assert.match(env.app.innerHTML, /data-rail-category="tech" checked/);
    assert.doesNotMatch(env.app.innerHTML, /data-rail-category="markets" checked/);
    assert.match(env.app.innerHTML, /data-rail-subcategory="ai" checked/);
    assert.match(env.app.innerHTML, /H1/);
    assert.equal(env.window.__worddsBooted, true); }
  // Active category (chip tap) also checks its rail box.
  { const { env, api } = makeEnv({ categoryTicks: new Set(), subcategoryTicks: new Set(), activeCategory: "markets" });
    api.renderFeed(); assert.match(env.app.innerHTML, /data-rail-category="markets" checked/); }
  // Loading skeleton must NOT mark booted (watchdog stays armed).
  { const { env, api } = makeEnv({ feedLoading: "ticks:tech", subcategoryTicks: new Set() }); api.renderFeed();
    assert.match(env.app.innerHTML, /skeleton-list/); assert.equal(env.window.__worddsBooted, false); }
  // Error and empty states execute without throwing.
  { const { env, api } = makeEnv({ stories: [], categoryTicks: new Set(), subcategoryTicks: new Set(), feedError: "home" });
    api.renderFeed(); assert.match(env.app.innerHTML, /Could not load stories/); }
  { const { api } = makeEnv(); api.openFilter(); }
  // Boot paths are async: run them in a child so failures really fail.
  const script = `
    const fs = require("fs");
    const app = fs.readFileSync(process.argv[1], "utf8");
    const extract = n => app.match(new RegExp("(?:async )?function " + n + "\\\\([\\\\s\\\\S]*?\\\\n(?=(?:async )?function |const [A-Z_]+=|let )"))[0];
    const fns = ["feedKey","feedPath","currentFeedRows","skeletonRows","markBootedIfPainted","readLastFeed","saveLastFeed","boot","feedCategories","tabs","storyRow","filtered","bookmarkSvg","saveButtonHtml","setSavedView","savedPillHtml","catName","isSavedCombo","newPillHtml","filterPillsHtml","activeFilterCount","focusBarHtml","feedFooterHtml","observeFeedEnd","renderFeed","render"];
    function make(stateOver, envOver) {
      const state = { view:"feed", stories:[{id:1,headline:"H1",summary_60:"s",source_name:"Src",image_url:null}],
        categories:[{slug:"tech",name:"Technology"}], sources:[], activeCategory:null, feedCache:{}, feedLoading:null,
        feedError:null, categoryTicks:new Set(), subcategoryTicks:new Set(), filterMode:"any", source:"", range:"",
        focusTopic:"", storyCache:{}, snapshotAt:null, feedExhausted:{}, feedMoreLoading:false, railCollapsed:false,
        visibleCount:20, pendingNewCount:0, feedView:"compact", prefsFp:{prefs:[],onboardingDismissed:true},
        activePrefId:null, reader:{saved:[],savedView:false}, savedView:false, store:{projects:[]}, returnView:"feed", ...stateOver };
      const env = { state, app:{innerHTML:'<div class="skeleton-list"></div>'},
        window:{__worddsBooted:false,matchMedia:()=>({matches:false})},
        document:{documentElement:{dataset:{}},querySelectorAll:()=>[],querySelector:()=>null},
        esc:x=>String(x??""), $:()=>({hidden:false,querySelector:()=>({hidden:false})}),
        AI_SUBCATEGORIES:{}, subcategoryName:s=>s, normSource:s=>String(s||"").toLowerCase(),
        readPrefs:()=>({prefs:[],onboardingDismissed:true}), comboActive:()=>false, isSaved:()=>false,
        title:s=>s.headline, summary:()=>"s", meta:()=>"m", deriveTeaser:()=>"t", sizedImage:x=>x, imageSrcSet:x=>x,
        scrollActiveCategoryTab:()=>{}, startFeedMeasurement:()=>{}, toast:()=>{},
        localStorage:{getItem:()=>null,setItem:()=>{}}, location:{pathname:"/app",hash:"",search:""},
        history:{replaceState:()=>{}}, parseStoryPath:()=>null, parseHashRoute:()=>null, storyUrl:id=>"/s/"+id,
        migrateLegacy:()=>({store:{projects:[]},counts:{}}), resolveTheme:()=>"light", findPreference:()=>null,
        applyPreference:p=>p, dedupeSources:x=>x, startAutoRefresh:()=>{}, openOnboardingIntro:()=>{},
        api:async p=>p.startsWith("/stories")?state.stories:p==="/categories"?state.categories:[], ...envOver };
      const names = Object.keys(env);
      const api = new Function(...names, fns.map(extract).join("\\n") + ";return {boot};")(...names.map(n=>env[n]));
      return { env, api };
    }
    (async () => {
      let { env, api } = make({}, {});
      await api.boot();
      if (!env.window.__worddsBooted || !env.app.innerHTML.includes("H1")) throw new Error("fetched boot did not paint+boot");
      ({ env, api } = make({ stories: [] }, { api: async p => { if (p.startsWith("/stories")) throw new Error("down"); return []; } }));
      await api.boot();
      if (!env.app.innerHTML.includes("Could not load stories") || !env.window.__worddsBooted) throw new Error("error boot did not paint error+boot");
      // renderFeed throws inside boot catch: must fall back to error DOM, not re-throw/hang.
      ({ env, api } = make({}, { esc: x => { if (x === "Technology") throw new Error("render boom"); return String(x ?? ""); },
        api: async p => { if (p.startsWith("/stories")) throw new Error("down"); if (p === "/categories") return [{slug:"tech",name:"Technology"}]; return []; } }));
      await api.boot();
      if (!env.app.innerHTML.includes("Could not load stories") || !env.window.__worddsBooted) throw new Error("guarded catch did not paint fallback");
      console.log("boot regression ok");
    })().catch(e => { console.error(e.message); process.exit(1); });
  `;
  const out = execFileSync(process.execPath, ["-e", script,
    new URL("../app.js", import.meta.url).pathname], { encoding: "utf8", timeout: 15000 });
  assert.match(out, /boot regression ok/);
});

ok("Regression v47: stale bn.api override ignored+cleared, refresh error surfaced", () => {
  const src = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.doesNotMatch(src, /getItem\("bn\.api"\)/);
  assert.match(src, /removeItem\("bn\.api"\)/);
  // Execute the real API-resolution snippet with a poisoned bn.api present.
  const snippet = src.match(/try\{localStorage\.removeItem\("bn\.api"\)\}[\s\S]*?const API=[^;]+;/)[0];
  const store = { "bn.api": "https://business-news-app.vercel.app" };
  const localStorage = { getItem: k => store[k] ?? null, removeItem: k => { delete store[k]; } };
  const location = { protocol: "https:", origin: "https://wordds.pages.dev" };
  const API = new Function("localStorage", "location", snippet + ";return API;")(localStorage, location);
  assert.equal(API, "https://wordds.pages.dev");
  assert.equal(store["bn.api"], undefined);
  assert.match(src, /console\.error\("\[wordds\] refresh failed:"/);
  assert.match(src, /Could not refresh \("\+/);
});

ok("Regression v48: render executes when filter element is missing (null filter.hidden)", async () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  // v47: render() did actions.querySelector('[data-action="filter"]').hidden
  // but the filter button lives in the feed focus bar, not #feedHeaderActions,
  // so it was always null and every render/refresh threw.
  assert.doesNotMatch(app, /\$\([^)]*\)\.hidden\s*=/);
  const extract = n => app.match(new RegExp("(?:async )?function " + n + "\\([\\s\\S]*?\\n(?=(?:async )?function |const [A-Z_]+=|let )"))[0];
  const state = { view: "feed" };
  let painted = false;
  const env = { state,
    document: { querySelectorAll: () => [] },
    // bottom-nav/site-header missing entirely; header actions present but
    // containing no filter button (the exact live v47 shape).
    $: sel => sel === "#feedHeaderActions" ? { hidden: false, querySelector: () => null } : null,
    renderFeed: () => { painted = true; }, renderProjects: () => {}, renderProject: async () => {},
    renderDetail: async () => {}, renderSearch: () => {}, renderSettings: () => {}, renderInbox: () => {},
    applyPageMeta: () => {} };
  const names = Object.keys(env);
  const render = new Function(...names, extract("render") + ";return render;")(...names.map(n => env[n]));
  await render();
  assert.equal(painted, true);
  state.view = "search";
  await render();
  // Header actions element itself missing must not throw either.
  env.$ = () => null;
  const render2 = new Function(...names, extract("render") + ";return render;")(...names.map(n => env[n]));
  await render2();
});

if (failed > 0) process.exitCode = 1;
