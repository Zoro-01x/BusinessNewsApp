import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  CANONICAL_ORIGIN,
  parseStoryPath,
  renderSitemap,
  renderStoryShell,
} from "../functions/_lib/story-ssr.js";
import { onRequest } from "../functions/[[path]].js";

const template = readFileSync(new URL("../frontend/index.html", import.meta.url), "utf8");

const STORY = {
  id: 42,
  headline: "RBI flags AI vendor concentration risk for banks",
  summary_60:
    "The RBI warned banks that growing dependence on a handful of AI vendors could expose multiple lenders to simultaneous disruptions, vulnerabilities and operational failures across critical systems.",
  image_url: "http://images.example.com/rbi.jpg?w=1200",
  source_name: "Reuters",
  published_at: "2026-12-31 09:30:00",
  created_at: "2026-12-31 09:31:00",
  rss_category_slug: "markets-finance",
  author: "A. Reporter",
};

function toCell(v) {
  if (v === null || v === undefined) return { type: "null" };
  if (Number.isInteger(v)) return { type: "integer", value: String(v) };
  return { type: "text", value: String(v) };
}
function pipeline(cols, objects) {
  return {
    ok: true,
    status: 200,
    json: async () => ({
      results: [{
        type: "execute",
        response: { result: { cols: cols.map(name => ({ name })), rows: objects.map(o => cols.map(c => toCell(o[c]))) } }
      }]
    })
  };
}

// Stub the Turso HTTP pipeline used by direct-turso.js query().
const realFetch = globalThis.fetch;
globalThis.fetch = async (url, init = {}) => {
  const href = String(url);
  if (!href.includes("/v2/pipeline")) return realFetch(url, init);
  const body = JSON.parse(init.body || "{}");
  const sql = body.requests?.[0]?.stmt?.sql || "";
  const args = body.requests?.[0]?.stmt?.args || [];
  if (sql.includes("LIMIT 50000")) {
    return pipeline(["id", "d"], [
      { id: 42, d: "2026-12-31 09:30:00" },
      { id: 7, d: "2026-12-30 10:00:00" },
    ]);
  }
  if (sql.includes("WHERE id=? AND moderation_status='approved'")) {
    const id = Number(args[0]?.value);
    return id === 42 ? pipeline(Object.keys(STORY), [STORY]) : pipeline(Object.keys(STORY), []);
  }
  if (sql.includes("WHERE s.id=? AND s.moderation_status='approved'")) {
    return pipeline(["id", "headline", "summary_60"], [{
      id: 42, headline: STORY.headline, summary_60: STORY.summary_60,
    }]);
  }
  return pipeline([], []);
};

const env = {
  BUSINESSNEWS_DB: "turso",
  TURSO_URL: "fake.turso.io",
  TURSO_TOKEN: "test-token",
  ASSETS: {
    fetch: async () => new Response(template, { headers: { "Content-Type": "text/html" } }),
  },
};

function ctx(path) {
  return {
    request: new Request(`https://wordds.pages.dev${path}`),
    env,
    next: async () => new Response("next"),
  };
}

test("parseStoryPath accepts numeric and slugged paths only", () => {
  assert.equal(parseStoryPath("/story/42"), "42");
  assert.equal(parseStoryPath("/story/42/"), "42");
  assert.equal(parseStoryPath("/story/42-rbi-flags-risk"), "42");
  assert.equal(parseStoryPath("/stories/42"), null);
  assert.equal(parseStoryPath("/story/"), null);
  assert.equal(parseStoryPath("/story/abc"), null);
  assert.equal(parseStoryPath("/app"), null);
});

test("renderStoryShell puts headline, summary and OG tags in the HTML", () => {
  const html = renderStoryShell(template, STORY);
  assert.match(html, /<title>RBI flags AI vendor concentration risk for banks — wordds\.<\/title>/);
  assert.match(html, new RegExp(`<link rel="canonical" href="${CANONICAL_ORIGIN}/story/42">`));
  assert.match(html, /property="og:title"/);
  assert.match(html, /property="og:image" content="https:\/\/images\.example\.com\/rbi\.jpg\?w=1200"/);
  assert.match(html, /name="twitter:card" content="summary_large_image"/);
  assert.ok(html.includes(STORY.headline), "headline prerendered in <main>");
  assert.ok(html.includes("The RBI warned banks"), "summary prerendered in <main>");
  assert.ok(!html.includes("Loading stories…"), "loading placeholder replaced");
  // Shell defaults must not survive alongside story tags.
  assert.equal((html.match(/property="og:title"/g) || []).length, 1);
  assert.equal((html.match(/rel="canonical"/g) || []).length, 1);
});

test("renderStoryShell escapes hostile headline text and 404s cleanly", () => {
  const evil = renderStoryShell(template, { ...STORY, headline: "<script>alert(1)</script>" });
  assert.ok(!evil.includes("<script>alert(1)</script>"));
  assert.match(evil, /&lt;script&gt;/);
  const missing = renderStoryShell(template, null);
  assert.match(missing, /<title>Story not found — wordds\.<\/title>/);
  assert.match(missing, /<h1>Story not found<\/h1>/);
});

test("GET /story/42 serves SSR HTML 200 with security headers", async () => {
  const res = await onRequest(ctx("/story/42"));
  assert.equal(res.status, 200);
  assert.match(res.headers.get("Content-Type"), /text\/html/);
  assert.match(res.headers.get("Content-Security-Policy"), /default-src 'self'/);
  const body = await res.text();
  assert.ok(body.includes(STORY.headline));
  assert.ok(body.includes("The RBI warned banks"));
  assert.match(body, new RegExp(`<link rel="canonical" href="${CANONICAL_ORIGIN}/story/42">`));
});

test("GET /story/42-any-slug canonicalizes to /story/42", async () => {
  const res = await onRequest(ctx("/story/42-rbi-flags-risk"));
  assert.equal(res.status, 200);
  const body = await res.text();
  assert.match(body, new RegExp(`property="og:url" content="${CANONICAL_ORIGIN}/story/42"`));
});

test("GET /story/999 returns the 404 shell", async () => {
  const res = await onRequest(ctx("/story/999"));
  assert.equal(res.status, 404);
  const body = await res.text();
  assert.match(body, /Story not found/);
});

test("GET /stories/42 still serves the JSON API, not SSR", async () => {
  const res = await onRequest(ctx("/stories/42"));
  assert.equal(res.status, 200);
  assert.match(res.headers.get("Content-Type"), /application\/json/);
  const payload = JSON.parse(await res.text());
  assert.equal(payload.headline, STORY.headline);
});

test("GET /sitemap.xml lists /app and canonical story URLs with lastmod", async () => {
  const res = await onRequest(ctx("/sitemap.xml"));
  assert.equal(res.status, 200);
  assert.match(res.headers.get("Content-Type"), /application\/xml/);
  const body = await res.text();
  assert.match(body, new RegExp(`<loc>${CANONICAL_ORIGIN}/app</loc>`));
  assert.match(body, new RegExp(`<loc>${CANONICAL_ORIGIN}/story/42</loc><lastmod>2026-12-31</lastmod>`));
  assert.match(body, new RegExp(`<loc>${CANONICAL_ORIGIN}/story/7</loc><lastmod>2026-12-30</lastmod>`));
  // Pure-helper parity check.
  const manual = renderSitemap(CANONICAL_ORIGIN, [{ id: 42, d: "2026-12-31 09:30:00" }]);
  assert.match(manual, /\/story\/42<\/loc><lastmod>2026-12-31<\/lastmod>/);
});
