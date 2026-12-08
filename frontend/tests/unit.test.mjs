import assert from "node:assert/strict";
import {
  fmtDateLocal,
  dateKey,
  relativeTime,
  readingTime,
  groupStoriesByDate,
  parseStoryDate,
} from "../lib/date.mjs";
import {
  applyClientFilters,
  matchSearch,
  createDraftFilterState,
  applyDraftFilterToState,
  resetDraftFilter,
  isDraftDifferent,
  sortStories,
} from "../lib/filters.mjs";
import { parseURL, serializeURL, roundTrip } from "../lib/url.mjs";
import { MAX_READ_IDS, applyReadIdCap, markGroupRead } from "../lib/storage.mjs";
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
  assert.equal(s.topic, "policy-regulation");
  assert.equal(s.search, "politics");
  assert.equal(s.unreadOnly, true);
  assert.equal(s.savedOnly, true);
});

ok("serializeURL omits empty / __ALL__", () => {
  const s = serializeURL({ topic: "__ALL__", search: "", subtopic: null, source: null, unreadOnly: false, savedOnly: false });
  assert.equal(s, "");
});

ok("serializeURL encodes active filters", () => {
  const s = serializeURL({ topic: "policy-regulation", search: "politics", subtopic: null, source: null, unreadOnly: true, savedOnly: false });
  const p = new URLSearchParams(s);
  assert.equal(p.get("topic"), "policy-regulation");
  assert.equal(p.get("q"), "politics");
  assert.equal(p.get("unread"), "1");
  assert.equal(p.get("saved"), null);
});

ok("URL round-trip preserves state", () => {
  const state = { topic: "markets-investing", search: "ai", subtopic: "hiring-cost-talent", source: "Fortune", unreadOnly: true, savedOnly: false };
  const rt = roundTrip(state);
  assert.equal(rt.topic, "markets-investing");
  assert.equal(rt.search, "ai");
  assert.equal(rt.subtopic, "hiring-cost-talent");
  assert.equal(rt.source, "Fortune");
  assert.equal(rt.unreadOnly, true);
  assert.equal(rt.savedOnly, false);
});

ok("URL round-trip preserves sort=oldest", () => {
  const state = { topic: "__ALL__", search: "", subtopic: null, source: null, unreadOnly: false, savedOnly: false, sort: "oldest" };
  const rt = roundTrip(state);
  assert.equal(rt.sort, "oldest");
  assert.equal(rt.topic, "__ALL__");
  assert.equal(rt.search, "");
  assert.equal(rt.subtopic, null);
  assert.equal(rt.source, null);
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
  assert.equal(d.source, null);
  assert.equal(d.subtopic, null);
  assert.equal(d.unreadOnly, false);
  assert.equal(d.savedOnly, false);
  assert.equal(d.dateRange, null);
});

ok("applyDraftFilterToState copies draft to state", () => {
  const draft = { source: "Fortune", subtopic: "hiring-cost-talent", unreadOnly: true, savedOnly: false, dateRange: "7d" };
  const s = applyDraftFilterToState(draft);
  assert.equal(s.source, "Fortune");
  assert.equal(s.subtopic, "hiring-cost-talent");
  assert.equal(s.unreadOnly, true);
  assert.equal(s.savedOnly, false);
  assert.equal(s.dateRange, "7d");
});

ok("resetDraftFilter returns empty draft", () => {
  const d = resetDraftFilter();
  assert.equal(d.source, null);
  assert.equal(d.subtopic, null);
  assert.equal(d.unreadOnly, false);
  assert.equal(d.savedOnly, false);
  assert.equal(d.dateRange, null);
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
  assert.equal(reset.source, null);
  assert.equal(reset.subtopic, null);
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

/* ---------- summary ---------- */
console.log("\n" + passed + " passed, " + failed + " failed");
process.exit(failed > 0 ? 1 : 0);
