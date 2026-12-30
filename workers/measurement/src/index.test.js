import test from "node:test";
import assert from "node:assert/strict";
import {handleRequest, istDay, validatePayload} from "./index.js";

const origin = "https://business-news-app.vercel.app";
const visitor = "00000000-0000-4000-8000-000000000001";
const valid = {visitor_id: visitor, events: [{event_type: "impression", story_id: 123}]};

function request(payload, requestOrigin = origin) {
  return new Request("https://wordds-measurement-preview.workers.dev/events", {
    method: "POST",
    headers: {"Origin": requestOrigin, "Content-Type": "text/plain"},
    body: JSON.stringify(payload)
  });
}

function fakeDb({fail = false} = {}) {
  const rows = [];
  return {
    rows,
    async batch(statements) {
      if (fail) throw new Error("D1 unavailable");
      for (const statement of statements) {
        const [visitorId, storyId, type, day, occurredAt, countVisitor, countDay, limit] = statement.args;
        const count = rows.filter(r => r.visitor_id === countVisitor && r.event_day_ist === countDay).length;
        if (count >= limit) continue;
        if (type === "impression" && rows.some(r => r.visitor_id === visitorId && r.story_id === storyId && r.event_day_ist === day && r.event_type === type)) continue;
        rows.push({visitor_id: visitorId, story_id: storyId, event_type: type, event_day_ist: day, occurred_at: occurredAt});
      }
      return {success: true};
    },
    prepare(sql) {
      return {bind(...args) { return {sql, args}; }};
    }
  };
}

test("IST day uses Asia/Kolkata calendar boundary", () => {
  assert.equal(istDay(new Date("2026-12-30T18:45:00.000Z")), "2026-12-31");
  assert.equal(istDay(new Date("2026-12-30T18:29:59.000Z")), "2026-12-30");
});

test("server-side uniqueness keeps one impression per visitor/story/IST day", async () => {
  const DB = fakeDb();
  await handleRequest(request(valid), {DB}, new Date("2026-12-30T12:00:00Z"));
  await handleRequest(request(valid), {DB}, new Date("2026-12-30T14:00:00Z"));
  assert.equal(DB.rows.length, 1);
});

test("invalid event type and UUID are rejected", async () => {
  assert.equal(validatePayload({visitor_id: visitor, events: [{event_type: "click", story_id: 1}]}), "invalid_event_type");
  assert.equal(validatePayload({visitor_id: "not-a-uuid", events: [{event_type: "impression", story_id: 1}]}), "invalid_visitor_id");
  assert.equal((await handleRequest(request({visitor_id: visitor, events: [{event_type: "click", story_id: 1}]}), {DB: fakeDb()})).status, 400);
  assert.equal((await handleRequest(request({visitor_id: "bad", events: [{event_type: "impression", story_id: 1}]}), {DB: fakeDb()})).status, 400);
});

test("batch cap rejects more than 50 events", () => {
  assert.equal(validatePayload({visitor_id: visitor, events: Array.from({length: 51}, (_, i) => ({event_type: "impression", story_id: i + 1}))}), "batch_limit");
});

test("wrong origin is rejected without CORS permission", async () => {
  const result = await handleRequest(request(valid, "https://attacker.example"), {DB: fakeDb()});
  assert.equal(result.status, 403);
  assert.equal(result.headers.get("Access-Control-Allow-Origin"), null);
});

test("Cloudflare Pages origins are accepted on the preview worker", async () => {
  for (const pagesOrigin of [
    "https://wordds.pages.dev",
    "https://businessnews-preview.pages.dev",
    "https://feat-wordds.wordds.pages.dev",
    "https://feat-preview.businessnews-preview.pages.dev"
  ]) {
    const result = await handleRequest(request(valid, pagesOrigin), {DB: fakeDb()});
    assert.equal(result.status, 204, pagesOrigin);
    assert.equal(result.headers.get("Access-Control-Allow-Origin"), pagesOrigin);
  }
});

test("Cloudflare Pages lookalike origins are rejected on the preview worker", async () => {
  for (const badOrigin of [
    "https://wordds.pages.dev.evil.com",
    "https://evilwordds.pages.dev",
    "https://wordds-pages.dev",
    "https://businessnews-preview.pages.dev.evil.com"
  ]) {
    const result = await handleRequest(request(valid, badOrigin), {DB: fakeDb()});
    assert.equal(result.status, 403, badOrigin);
    assert.equal(result.headers.get("Access-Control-Allow-Origin"), null, badOrigin);
  }
});

test("this project's Vercel preview origin is accepted", async () => {
  const previewOrigin = "https://business-news-app-git-feat-wordds-measurement-worker-aariv2.vercel.app";
  const result = await handleRequest(request(valid, previewOrigin), {DB: fakeDb()});
  assert.equal(result.status, 204);
  assert.equal(result.headers.get("Access-Control-Allow-Origin"), previewOrigin);
});

test("Vercel preview CORS rejects evil and lookalike origins", async () => {
  const rejected = [
    "https://evil.vercel.app",
    "https://business-news-app-evil.com",
    "https://business-news-app.vercel.app.evil.com",
    "https://business-news-app-.vercel.app"
  ];
  for (const badOrigin of rejected) {
    const result = await handleRequest(request(valid, badOrigin), {DB: fakeDb()});
    assert.equal(result.status, 403, badOrigin);
    assert.equal(result.headers.get("Access-Control-Allow-Origin"), null, badOrigin);
  }
});

test("D1 failure is swallowed and request remains successful", async () => {
  const result = await handleRequest(request(valid), {DB: fakeDb({fail: true})});
  assert.equal(result.status, 204);
});

test("per-visitor daily write cap is 120 raw events", async () => {
  const DB = fakeDb();
  const events = Array.from({length: 50}, (_, i) => ({event_type: "story_open", story_id: i + 1}));
  for (let i = 0; i < 3; i++) await handleRequest(request({visitor_id: visitor, events}), {DB}, new Date("2026-12-30T12:00:00Z"));
  assert.equal(DB.rows.length, 120);
});

test("feed and story interaction remain non-blocking when sendBeacon fails", async () => {
  let callback;
  let beaconCalls = 0;
  const node = {dataset: {story: "123"}};
  globalThis.window = {addEventListener() {}, IntersectionObserver: true};
  globalThis.document = {
    visibilityState: "visible",
    addEventListener() {},
    querySelectorAll() { return [node]; }
  };
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: {sendBeacon() { beaconCalls += 1; return false; }}
  });
  globalThis.localStorage = {getItem() { return visitor; }, setItem() {}};
  globalThis.IntersectionObserver = class {
    constructor(fn) { callback = fn; }
    observe() {}
    disconnect() {}
  };
  const client = await import("../../../frontend/lib/measurement.js?collector-down-test");
  client.startFeedMeasurement();
  callback([{target: node, isIntersecting: true, intersectionRatio: 0.5}]);
  assert.doesNotThrow(() => client.flushFeedImpressions());
  assert.doesNotThrow(() => client.trackStoryOpen(123));
  assert.equal(beaconCalls, 2);
});
