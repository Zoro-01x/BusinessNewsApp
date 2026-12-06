import assert from "node:assert/strict";
import {
  fmtDateLocal,
  dateKey,
  relativeTime,
  readingTime,
  groupStoriesByDate,
} from "../lib/date.mjs";
import { applyClientFilters } from "../lib/filters.mjs";
import { parseURL, serializeURL, roundTrip } from "../lib/url.mjs";
import { MAX_READ_IDS, applyReadIdCap } from "../lib/storage.mjs";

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
  const now = new Date();
  const todayStr = now.toISOString().replace(/T.*/, " ") + " 10:00:00";
  const groups = groupStoriesByDate([baseStory(1, { published_at: todayStr })]);
  assert.equal(groups.length, 1);
  assert.equal(groups[0].label, "Today");
  assert.equal(groups[0].stories.length, 1);
});

ok("yesterday-published story lands under Yesterday", () => {
  const yesterday = new Date(Date.now() - 86400000);
  const yStr = yesterday.toISOString().replace(/T.*/, " ") + " 10:00:00";
  const groups = groupStoriesByDate([baseStory(2, { published_at: yStr })]);
  assert.equal(groups.length, 1);
  assert.equal(groups[0].label, "Yesterday");
});

ok("missing published_at falls back to created_at", () => {
  const groups = groupStoriesByDate([
    baseStory(3, { published_at: undefined, created_at: "2026-12-05 09:00:00" }),
  ]);
  assert.equal(groups[0].label, "Yesterday");
});

ok("bad date string with no created_at goes to Undated", () => {
  const groups = groupStoriesByDate([
    baseStory(4, { published_at: "not-a-valid-date", created_at: undefined }),
  ]);
  const undated = groups.find(g => g.label === "Undated");
  assert.ok(undated, "expected an Undated group");
  assert.equal(undated.stories.length, 1);
});

ok("sorts groups newest first", () => {
  const now = new Date();
  const todayStr = now.toISOString().replace(/T.*/, " ") + " 10:00:00";
  const yesterday = new Date(Date.now() - 86400000);
  const yStr = yesterday.toISOString().replace(/T.*/, " ") + " 10:00:00";
  const groups = groupStoriesByDate([
    baseStory(5, { published_at: yStr }),
    baseStory(6, { published_at: todayStr }),
  ]);
  assert.equal(groups[0].label, "Today");
  assert.equal(groups[1].label, "Yesterday");
});

ok("keeps dateKey deterministic", () => {
  const d = new Date(2026, 11, 6); // Dec 6, 2026 (month is 0-indexed)
  assert.equal(dateKey(d), "2026-12-06");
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
  const now = new Date();
  const todayStories = [
    baseStory(10, { published_at: now.toISOString().replace(/T.*/, " ") + " 10:00:00" }),
    baseStory(11, { published_at: "2026-12-01 10:00:00" }),
  ];
  const out = applyClientFilters(todayStories, { source: null, subtopic: null, unreadOnly: false, savedOnly: false, dateRange: "today", readIds: new Set(), bookmarks: new Set() });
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
