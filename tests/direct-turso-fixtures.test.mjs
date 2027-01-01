import test from "node:test";
import assert from "node:assert/strict";
import { __test } from "../functions/_lib/direct-turso.js";
import { stripSummaryJunk } from "../functions/_lib/summary-clean.js";

test("summary hydration removes metadata and rejects short summaries",()=>{
  const s=__test.hydrate({id:1,headline:"Company raises funding",summary_60:"Illustration: Binay Sinha Company raises funding. The company plans to expand operations across three regions and hire more staff as demand increases.",source_url:"https://example.com/a",image_url:"javascript:alert(1)",tags:"[]",impact_tags:"[]"});
  assert.equal(s.image_url,null);
  assert.ok(!s.summary_60.startsWith("Illustration:"));
  const nav=__test.cleanSummary("| Today News View Market Dashboard The RBI flags banks dependence on AI vendors, warning that concentration risks could expose lenders to disruptions and operational failures.", "", "RBI survey: Banks see vendor concentration as major AI risk");
  assert.ok(nav.startsWith("The RBI flags"));
  const credit=__test.cleanSummary("Bloomberg/Getty Images Meta AI chief Alexandr Wang drew backlash over his private remarks about humans and AI. Critics and defenders have weighed in on the remarks and their implications for technology companies.", "", "Meta AI chief Alexandr Wang’s provocative remarks set off an online firestorm");
  assert.ok(credit.startsWith("Meta AI chief"));
});
test("business relevance keeps clear economy stories and blocks lifestyle leakage",()=>{
  assert.equal(__test.relevant({headline:"Geothermal reshaping grid investment",rss_category_slug:"business-economy"}),true);
  assert.equal(__test.relevant({headline:"How to plan a holiday",rss_category_slug:"business-economy"}),false);
});
test("default feed ranking puts recency before category priority",()=>{
  const rows=[
    {id:1,headline:"World markets report",rss_category_slug:"world-international",published_at:"2026-12-31 10:00:00"},
    {id:2,headline:"Indian company expands",rss_category_slug:"business-economy",published_at:"2026-12-30 10:00:00"},
    {id:3,headline:"Indian company reports profits",rss_category_slug:"business-economy",published_at:"2026-12-29 10:00:00"},
    {id:4,headline:"Banking technology update",rss_category_slug:"technology",published_at:"2026-12-28 10:00:00"}
  ];
  const ranked=[...rows].sort(__test.compareDefaultFeed);
  assert.deepEqual(ranked.map(r=>r.id),[1,2,3,4], "newer world story outranks older business stories");
  const tied=[
    {id:5,headline:"World markets update",rss_category_slug:"world-international",published_at:"2026-12-31 10:00:00"},
    {id:6,headline:"Company earnings update",rss_category_slug:"business-economy",published_at:"2026-12-31 10:00:00"}
  ].sort(__test.compareDefaultFeed);
  assert.deepEqual(tied.map(r=>r.id),[6,5], "category priority only breaks exact timestamp ties");
  const selected=__test.diversify(ranked,4);
  assert.ok(selected.length>=2);
});

test("edge response sanitizer strips exact navigation and photo-credit prefixes",()=>{
  assert.equal(stripSummaryJunk("| Today News View Market Dashboard The RBI flags banks' AI vendor risk."),"The RBI flags banks' AI vendor risk.");
  assert.equal(stripSummaryJunk("Bloomberg/Getty Images Meta AI chief discussed company strategy."),"Meta AI chief discussed company strategy.");
});

test("summary cleaner removes skip-link and source entity prefixes",()=>{
  const prefixes=[
    "Skip Navigation Skip to content 【entity-CNBC¦canonical_name=CNBC】 CNBC says banks are expanding AI risk reviews across the financial sector.",
    "【entity-TechCrunch¦canonical_name=TechCrunch】 Skip Navigation TechCrunch reports that the company raised new funding to expand operations.",
    "Skip to content 【entity-Reuters¦canonical_name=Reuters】 The central bank held rates steady as inflation eased."
  ];
  const cleaned=prefixes.map(value=>stripSummaryJunk(value));
  assert.deepEqual(cleaned,[
    "CNBC says banks are expanding AI risk reviews across the financial sector.",
    "TechCrunch reports that the company raised new funding to expand operations.",
    "The central bank held rates steady as inflation eased."
  ]);
  assert.equal(stripSummaryJunk("| WIRED Skip to main content Comment Loader Save Story Save this story Comment Loader Save Story Save this story trying to be truly private online. Experts say device makers need stronger privacy controls."),"trying to be truly private online. Experts say device makers need stronger privacy controls.");
});

/* ---------- mocked-Turso pagination (chunked accumulation) ---------- */
import { handleDirect } from "../functions/_lib/direct-turso.js";

const SUMMARY_27 = "The company reported stronger quarterly revenue as market demand improved across regions with disciplined cost control and steady hiring plans for the coming year ahead today overall";
function uniqueWord(i) {
  let n = i + 1, s = "";
  do { s = String.fromCharCode(97 + ((n - 1) % 26)) + s; n = Math.floor((n - 1) / 26); } while (n > 0);
  return "Story" + s;
}
function makeMockRow(i, overrides = {}) {
  const published = new Date(Date.UTC(2026, 11, 31, 12, 0, 0) - i * 60000).toISOString().slice(0, 19).replace("T", " ");
  return {
    id: i,
    headline: `${uniqueWord(i)} reports revenue growth for company operations amid market demand today`,
    summary_60: SUMMARY_27,
    source_url: `https://example.com/story/${i}`,
    source_name: "Reuters",
    author: "",
    published_at: published,
    created_at: published,
    category_id: null,
    industry_id: null,
    tags: "[]",
    impact_tags: "[]",
    image_url: `https://images.example.com/${i}.jpg?w=1600`,
    is_breaking: 0,
    moderation_status: "approved",
    rss_category_slug: "business-economy",
    rss_subcategory_slug: "stocks",
    category_name: null,
    category_slug: null,
    industry_name: null,
    industry_slug: null,
    content: "x".repeat(5000),
    ...overrides
  };
}

let mockRows = [];
let mockCalls = [];
let mockScenario = { qWords: [], cats: null };
let mockConnections = [];
let mockReports = [];
let mockNotes = [];
const REPORT_COLS = ["id","message","url","story_id","context_json","status","created_at"];
const CONN_COLS = ["connection_id","why_it_matters_hook","shared_force","relationship_type","hedge_level","id","headline","summary_60","source_url","source_name","published_at","created_at","image_url","rss_category_slug","author","tags","impact_tags"];
const MOCK_COLS = ["id","headline","summary_60","source_url","source_name","author","published_at","category_id","industry_id","tags","impact_tags","image_url","is_breaking","moderation_status","created_at","rss_category_slug","rss_subcategory_slug","category_name","category_slug","industry_name","industry_slug"];

function toCell(v) {
  if (v === null || v === undefined) return { type: "null" };
  if (Number.isInteger(v)) return { type: "integer", value: String(v) };
  return { type: "text", value: String(v) };
}
function pipeline(cols, objects) {
  return {
    ok: true,
    json: async () => ({
      results: [{
        type: "execute",
        response: { result: { cols: cols.map(name => ({ name })), rows: objects.map(o => cols.map(c => toCell(o[c]))) } }
      }]
    })
  };
}
function mockFiltered(args) {
  let rows = mockRows.filter(r => r.moderation_status === "approved" && r.id <= args[0] && String(r.summary_60 || "").trim());
  if (mockScenario.cats) rows = rows.filter(r => mockScenario.cats.includes(r.rss_category_slug));
  if (mockScenario.qWords.length) {
    const wordHit = (f, w) => new RegExp("\\b" + w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\w*").test(String(f || "").toLowerCase());
    rows = rows.filter(r => mockScenario.qWords.every(w =>
      [r.headline, r.summary_60, r.source_name].some(f => wordHit(f, w))));
  }
  return rows;
}
function byDateDesc(a, b) {
  return String(b.published_at || b.created_at).localeCompare(String(a.published_at || a.created_at)) || b.id - a.id;
}
function mockOrdered(rows, sql) {
  const out = [...rows];
  if (sql.includes("WHEN rss_subcategory_slug='startups'")) {
    const pr = r => r.rss_subcategory_slug === "startups" ? 2 : ({"business-economy":0,"markets-finance":1,"technology":2,"india-national":3,"world-international":4}[r.rss_category_slug] ?? 5);
    out.sort((a, b) => String(b.published_at || b.created_at).localeCompare(String(a.published_at || a.created_at)) || pr(a) - pr(b) || b.id - a.id);
  } else if (mockScenario.qWords.length) {
    const hit = (f, w) => new RegExp("\\b" + w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\w*").test(String(f || "").toLowerCase());
    const score = r => mockScenario.qWords.reduce((n, w) =>
      n + ((hit(r.headline, w) || hit(r.summary_60, w) || hit(r.source_name, w)) ? 10 : 0)
        + (hit(r.headline, w) ? 2 : 0) + (hit(r.summary_60, w) ? 1 : 0) + (hit(r.source_name, w) ? 1 : 0), 0);
    out.sort((a, b) => score(b) - score(a) || byDateDesc(a, b));
  } else {
    out.sort(byDateDesc);
  }
  return out;
}
async function mockTursoFetch(url, init) {
  assert.ok(String(url).includes("/v2/pipeline"), url);
  const stmt = JSON.parse(init.body).requests[0].stmt;
  const sql = stmt.sql;
  const args = (stmt.args || []).map(a => a.type === "null" ? null : a.type === "integer" ? Number(a.value) : a.value);
  mockCalls.push({ sql, args });
  if (sql.includes("COUNT(*) AS total_count")) {
    return pipeline(["total_count"], [{ total_count: mockFiltered(args).length }]);
  }
  if (sql.includes("MAX(id)")) {
    return pipeline(["max_id"], [{ max_id: mockRows.reduce((m, r) => Math.max(m, r.id), 0) }]);
  }
  if (sql.includes("GROUP BY slug") && sql.includes("rss_subcategory_slug")) {
    const counts = {};
    for (const r of mockRows) {
      const slug = r.rss_subcategory_slug || "uncategorized";
      counts[slug] = (counts[slug] || 0) + 1;
    }
    return pipeline(["slug", "story_count"], Object.entries(counts).map(([slug, story_count]) => ({ slug, story_count })));
  }
  if (sql.includes("FROM ranked")) {
    const [lim, off] = args.slice(-2);
    return pipeline(MOCK_COLS, mockOrdered(mockFiltered(args), sql).slice(off, off + lim));
  }
  if (sql.includes("SELECT id FROM stories WHERE id=?")) {
    const row = mockRows.find(r => r.id === args[0] && r.moderation_status === "approved");
    return pipeline(["id"], row ? [{ id: row.id }] : []);
  }
  if (sql.includes("FROM story_connections")) {
    return pipeline(CONN_COLS, mockConnections);
  }
  if (sql.includes("WHERE s.id=?")) {
    const row = mockRows.find(r => r.id === args[0]);
    return pipeline([...MOCK_COLS, "impact_dim_slugs"], row ? [{ ...row, impact_dim_slugs: "" }] : []);
  }
  if (sql.includes("CREATE TABLE") || sql.includes("CREATE INDEX")) return pipeline([], []);
  if (sql.includes("COUNT(*) c FROM")) {
    const table = sql.includes("story_public_notes") ? mockNotes : mockReports;
    return pipeline(["c"], [{ c: table.filter(r => r.ip_hash === args[0]).length }]);
  }
  if (sql.includes("INSERT INTO reports")) {
    const row = { id: mockReports.length + 1, message: args[0], url: args[1], story_id: args[2], context_json: args[3], ip_hash: args[4], status: "open", created_at: "2026-12-31 12:00:00" };
    mockReports.push(row);
    return pipeline(["id"], [{ id: row.id }]);
  }
  if (sql.includes("INSERT INTO story_public_notes")) {
    const row = { id: mockNotes.length + 1, story_id: args[0], display_name: args[1], body: args[2], ip_hash: args[3], status: "visible", created_at: "2026-12-31 12:00:00" };
    mockNotes.push(row);
    return pipeline(["id", "story_id", "display_name", "body", "created_at"], [row]);
  }
  if (sql.includes("UPDATE reports")) {
    const row = mockReports.find(r => r.id === args[1]);
    if (!row) return pipeline(REPORT_COLS, []);
    row.status = args[0];
    return pipeline(REPORT_COLS, [row]);
  }
  if (sql.includes("FROM reports")) {
    let rows = [...mockReports].reverse();
    if (sql.includes("WHERE status=?")) rows = rows.filter(r => r.status === args[0]);
    return pipeline(REPORT_COLS, rows);
  }
  if (sql.includes("LEFT JOIN stories")) {
    const rows = [...mockNotes].reverse().map(n => ({ ...n, headline: (mockRows.find(r => r.id === n.story_id) || {}).headline || null }));
    return pipeline(["id", "story_id", "headline", "display_name", "body", "status", "created_at"], rows);
  }
  if (sql.includes("UPDATE story_public_notes")) {
    const row = mockNotes.find(n => n.id === args[1]);
    if (!row) return pipeline(["id", "status"], []);
    row.status = args[0];
    return pipeline(["id", "status"], [{ id: row.id, status: row.status }]);
  }
  if (sql.includes("DELETE FROM story_public_notes")) {
    const idx = mockNotes.findIndex(n => n.id === args[0]);
    if (idx < 0) return pipeline(["id"], []);
    const [row] = mockNotes.splice(idx, 1);
    return pipeline(["id"], [{ id: row.id }]);
  }
  if (sql.includes("FROM story_public_notes")) {
    let rows = [...mockNotes].reverse();
    if (sql.includes("story_id=?")) rows = rows.filter(n => n.story_id === args[0]);
    if (sql.includes("status='visible'")) rows = rows.filter(n => n.status === "visible");
    return pipeline(["id", "story_id", "display_name", "body", "created_at"], rows);
  }
  throw new Error("unmocked SQL: " + sql.slice(0, 120));
}
async function withMockTurso(fn) {
  const original = globalThis.fetch;
  globalThis.fetch = mockTursoFetch;
  try { return await fn(); } finally { globalThis.fetch = original; }
}
const testEnv = { BUSINESSNEWS_DB: "turso", TURSO_URL: "https://db.example.com", TURSO_TOKEN: "test-token" };

test("mocked Turso pagination: pages are disjoint and full, total=40", async () => {
  mockRows = Array.from({ length: 40 }, (_, i) => {
    const id = i + 1;
    return id % 4 === 0 ? makeMockRow(id, { headline: `How to plan a holiday trip number ${id} with family guides` }) : makeMockRow(id);
  });
  mockScenario = { qWords: [], cats: null };
  mockCalls = [];
  await withMockTurso(async () => {
    const page = async (offset) => {
      const res = await handleDirect(new Request(`https://wordds.pages.dev/stories?limit=10&offset=${offset}&snapshot_max_id=40&with_total=1`), testEnv);
      assert.equal(res.status, 200);
      return { rows: await res.json(), headers: res.headers };
    };
    const p0 = await page(0), p1 = await page(10), p2 = await page(20);
    for (const [p, off] of [[p0, 0], [p1, 10], [p2, 20]]) {
      assert.equal(p.rows.length, 10, `offset ${off} full page`);
      assert.equal(p.headers.get("X-Total-Count"), "40");
      assert.equal(p.headers.get("X-Feed-Offset"), String(off));
      assert.equal(p.headers.get("X-Feed-Limit"), "10");
      assert.ok(Number(p.headers.get("X-Feed-Processed-Count")) >= 10);
      assert.ok(p.rows.every(r => !("content" in r)), "list payloads are slim (no article body)");
    }
    const ids = [p0, p1, p2].flatMap(p => p.rows.map(r => r.id));
    assert.equal(new Set(ids).size, 30, "pages disjoint, irrelevant rows consumed from processed prefix");
  });
});

test("mocked Turso default feed: newer stories outrank older business stories", async () => {
  mockRows = [
    makeMockRow(1, { headline: "Global investors lift markets as trade hopes improve", rss_category_slug: "world-international", published_at: "2026-12-31 12:00:00", created_at: "2026-12-31 12:00:00" }),
    makeMockRow(2, { headline: "Chipmaker unveils faster processors for data centres", rss_category_slug: "technology", published_at: "2026-12-31 11:00:00", created_at: "2026-12-31 11:00:00" }),
    makeMockRow(3, { headline: "Sensex closes higher as banking shares gain", rss_category_slug: "markets-finance", published_at: "2026-12-31 10:00:00", created_at: "2026-12-31 10:00:00" }),
    makeMockRow(4, { headline: "Retailer expands stores after revenue growth", rss_category_slug: "business-economy", published_at: "2026-12-30 12:00:00", created_at: "2026-12-30 12:00:00" }),
    makeMockRow(5, { headline: "Manufacturer raises earnings outlook for the year", rss_category_slug: "business-economy", published_at: "2026-12-29 12:00:00", created_at: "2026-12-29 12:00:00" })
  ];
  mockScenario = { qWords: [], cats: null };
  mockCalls = [];
  await withMockTurso(async () => {
    const res = await handleDirect(new Request("https://wordds.pages.dev/stories?limit=5&snapshot_max_id=5"), testEnv);
    assert.equal(res.status, 200);
    const rows = await res.json();
    assert.deepEqual(rows.map(r => r.id), [1, 2, 3, 4, 5]);
    const ranked = mockCalls.find(c => c.sql.includes("LIMIT ? OFFSET ?"));
    assert.ok(ranked.sql.includes("ORDER BY COALESCE(NULLIF(published_at,''),created_at) DESC,CASE WHEN"), ranked.sql.slice(-300));
  });
});

test("mocked Turso pagination: deep offset accumulates multiple SQL chunks", async () => {
  mockRows = Array.from({ length: 3400 }, (_, i) => {
    const id = i + 1;
    return id % 10 === 0 ? makeMockRow(id, { headline: `How to plan a holiday trip number ${id} with family guides` }) : makeMockRow(id);
  });
  mockScenario = { qWords: [], cats: null };
  mockCalls = [];
  await withMockTurso(async () => {
    const res = await handleDirect(new Request("https://wordds.pages.dev/stories?limit=40&offset=3000&snapshot_max_id=3400&with_total=1"), testEnv);
    assert.equal(res.status, 200);
    const rows = await res.json();
    assert.equal(rows.length, 40, "deep page is full after chunk accumulation");
    assert.equal(res.headers.get("X-Total-Count"), "3400");
    assert.ok(Number(res.headers.get("X-Feed-Processed-Count")) >= 3040, res.headers.get("X-Feed-Processed-Count"));
    const chunkCalls = mockCalls.filter(c => c.sql.includes("LIMIT ? OFFSET ?"));
    assert.ok(chunkCalls.length >= 2, `expected >=2 chunk queries, got ${chunkCalls.length}`);
    assert.equal(chunkCalls[1].args.at(-1), 1500, "second chunk continues at SQL offset 1500");
  });
});

test("mocked Turso q: whole-word filtering in SQL before LIMIT finds late matches", async () => {
  mockRows = Array.from({ length: 40 }, (_, i) => {
    const id = i + 1;
    return (id >= 31 && id <= 38)
      ? makeMockRow(id, { headline: `Modi addresses business leaders at summit session ${id} today` })
      : makeMockRow(id);
  });
  mockScenario = { qWords: ["modi"], cats: null };
  mockCalls = [];
  await withMockTurso(async () => {
    const res = await handleDirect(new Request("https://wordds.pages.dev/stories?q=Modi&limit=5&snapshot_max_id=40&with_total=1"), testEnv);
    assert.equal(res.status, 200);
    const rows = await res.json();
    assert.equal(rows.length, 5, "q=Modi&limit=5 no longer returns []");
    assert.ok(rows.every(r => String(r.headline).toLowerCase().includes("modi")));
    assert.equal(res.headers.get("X-Total-Count"), "8");
    assert.ok(mockCalls.some(c => c.sql.includes("coalesce(s.headline") && c.args.some(a => a === "% modi%")), "q uses padded whole-word SQL patterns");
  });
});

test("mocked Turso q=RBI: whole-word matches rank headline-first, substrings excluded", async () => {
  mockRows = [
    makeMockRow(1, { headline: "YouTube creator tube empire keeps growing fast", summary_60: "The tube empire grew again as audiences shifted to streaming platforms worldwide this week overall with creators signing bigger deals and advertisers chasing younger viewers across every major market today" }),
    makeMockRow(2, { headline: "Orbiter docks with station crew module", summary_60: "The orbiter matched with the station as crews prepared for a busy schedule of experiments aboard and flight controllers tracked every system during the long approach sequence today overall" }),
    makeMockRow(3, { headline: "RBI holds repo rate steady as inflation cools", summary_60: "The RBI kept the repo rate unchanged while inflation eased toward the target band over coming months as policymakers weighed growth momentum currency stability and food prices" }),
    makeMockRow(4, { headline: "Markets cheer rate pause decision today", summary_60: "Traders welcomed the decision as the RBI stayed its hand amid cooling inflation and steady growth momentum across banking stocks while bond yields slipped further today overall" }),
  ];
  mockScenario = { qWords: ["rbi"], cats: null };
  mockCalls = [];
  await withMockTurso(async () => {
    const res = await handleDirect(new Request("https://wordds.pages.dev/stories?q=RBI&limit=10&snapshot_max_id=4"), testEnv);
    assert.equal(res.status, 200);
    const rows = await res.json();
    assert.deepEqual(rows.map(r => r.id), [3, 4], "headline whole-word RBI first, summary whole-word second, tube/orbiter substrings excluded");
    assert.ok(mockCalls.some(c => c.sql.includes("coalesce(s.headline") && c.args.includes("% rbi%")), "handler sends padded whole-word patterns");
  });
});

test("mocked Turso /stories: X-Total-Count is opt-in (no COUNT query by default)", async () => {
  mockRows = Array.from({ length: 5 }, (_, i) => makeMockRow(i + 1));
  mockScenario = { qWords: [], cats: null };
  mockCalls = [];
  await withMockTurso(async () => {
    const res = await handleDirect(new Request("https://wordds.pages.dev/stories?limit=5&snapshot_max_id=5"), testEnv);
    assert.equal(res.status, 200);
    assert.equal(res.headers.get("X-Total-Count"), null, "no total header unless ?with_total=1");
    assert.ok(!mockCalls.some(c => c.sql.includes("COUNT(*) AS total_count")), "no full-CTE COUNT query on the hot path");
  });
});

test("mocked Turso /industries returns the Python {name, slug, story_count} shape", async () => {
  mockRows = [
    makeMockRow(1, { rss_subcategory_slug: "stocks" }),
    makeMockRow(2, { rss_subcategory_slug: "stocks" }),
    makeMockRow(3, { rss_subcategory_slug: "stocks" }),
    makeMockRow(4, { rss_subcategory_slug: "ai" }),
    makeMockRow(5, { rss_subcategory_slug: "ai" }),
    makeMockRow(6, { rss_subcategory_slug: "" })
  ];
  mockScenario = { qWords: [], cats: null };
  mockCalls = [];
  await withMockTurso(async () => {
    const res = await handleDirect(new Request("https://wordds.pages.dev/industries"), testEnv);
    assert.equal(res.status, 200);
    const rows = await res.json();
    assert.deepEqual(rows.find(r => r.slug === "stocks"), { name: "Stocks", slug: "stocks", story_count: 3 });
    assert.deepEqual(rows.find(r => r.slug === "ai"), { name: "AI", slug: "ai", story_count: 2 });
    assert.deepEqual(rows.at(-1), { name: "Uncategorized", slug: "uncategorized", story_count: 1 });
    assert.ok(rows.every(r => typeof r.name === "string" && typeof r.slug === "string" && typeof r.story_count === "number"));
  });
});

test("list column list is explicit and excludes the article body", () => {
  assert.ok(!__test.LIST_COLUMNS.split(",").includes("s.content"));
  assert.ok(__test.LIST_COLUMNS.includes("s.summary_60"));
  assert.equal(__test.escapeLike("50%_off"), "50\\%\\_off");
});

test("connections endpoint sends long-lived cache headers and filters irrelevant rows", async () => {
  mockRows = [makeMockRow(1), makeMockRow(2), makeMockRow(3, { headline: "How to plan a holiday trip with family guides" })];
  mockConnections = [2, 3].map((id, i) => ({ ...makeMockRow(id, id === 3 ? { headline: "How to plan a holiday trip with family guides" } : {}), connection_id: i + 1, why_it_matters_hook: "Causal hook " + id, shared_force: "shared force", relationship_type: "possible", hedge_level: "possible" }));
  mockScenario = { qWords: [], cats: null };
  await withMockTurso(async () => {
    const res = await handleDirect(new Request("https://wordds.pages.dev/stories/1/connections"), testEnv);
    assert.equal(res.status, 200);
    assert.match(res.headers.get("cache-control") || "", /s-maxage=600/);
    assert.match(res.headers.get("cache-control") || "", /stale-while-revalidate=86400/);
    const rows = await res.json();
    assert.equal(rows.length, 1, "irrelevant connection filtered out");
    assert.equal(rows[0].id, 2);
    const missing = await handleDirect(new Request("https://wordds.pages.dev/stories/999/connections"), testEnv);
    assert.equal(missing.status, 404);
  });
});

test("batch 2 pure helpers: sanitize, default reader name, admin token gate", () => {
  assert.equal(__test.sanitizeText("Hello <b>world</b>  again", 100), "Hello world again");
  assert.equal(__test.sanitizeText("x".repeat(50), 10).length, 10);
  assert.equal(__test.displayNameOrDefault(""), "Reader");
  assert.equal(__test.displayNameOrDefault("  Meera "), "Meera");
  const req = new Request("https://wordds.pages.dev/reports", { headers: { "x-admin-token": "s3cret" } });
  assert.equal(__test.adminAuthorized(req, {}), false);
  assert.equal(__test.adminAuthorized(req, { ADMIN_TOKEN: "wrong" }), false);
  assert.equal(__test.adminAuthorized(req, { ADMIN_TOKEN: "s3cret" }), true);
});

test("batch 2 reports: public POST sanitizes, owner list gated, resolve works", async () => {
  mockRows = [makeMockRow(1)];
  mockReports = []; mockNotes = [];
  const env = { ...testEnv, ADMIN_TOKEN: "s3cret" };
  await withMockTurso(async () => {
    const created = await handleDirect(new Request("https://wordds.pages.dev/reports", { method: "POST", headers: { "Content-Type": "application/json", "x-forwarded-for": "1.2.3.4" }, body: JSON.stringify({ message: "Broken <b>button</b>", url: "https://wordds.pages.dev/app", storyId: 1, context: { viewport: "390x844" } }) }), env);
    assert.equal(created.status, 201);
    const body = await created.json();
    assert.equal(body.status, "open");
    assert.equal(mockReports[0].message, "Broken button");
    const denied = await handleDirect(new Request("https://wordds.pages.dev/reports"), env);
    assert.equal(denied.status, 401);
    const listed = await handleDirect(new Request("https://wordds.pages.dev/reports", { headers: { "x-admin-token": "s3cret" } }), env);
    assert.equal(listed.status, 200);
    const rows = await listed.json();
    assert.equal(rows[0].message, "Broken button");
    assert.equal(rows[0].context.viewport, "390x844");
    const resolved = await handleDirect(new Request(`https://wordds.pages.dev/reports/${body.id}`, { method: "PATCH", headers: { "x-admin-token": "s3cret", "Content-Type": "application/json" }, body: JSON.stringify({ status: "resolved" }) }), env);
    assert.equal(resolved.status, 200);
    assert.equal((await resolved.json()).status, "resolved");
  });
});

test("batch 2 public notes: create, list, hide excludes from public", async () => {
  mockRows = [makeMockRow(1)];
  mockReports = []; mockNotes = [];
  const env = { ...testEnv, ADMIN_TOKEN: "s3cret" };
  await withMockTurso(async () => {
    const created = await handleDirect(new Request("https://wordds.pages.dev/stories/1/notes", { method: "POST", headers: { "Content-Type": "application/json", "x-forwarded-for": "5.6.7.8" }, body: JSON.stringify({ body: "Useful <i>context</i>", display_name: "" }) }), env);
    assert.equal(created.status, 201);
    const note = await created.json();
    assert.equal(note.display_name, "Reader");
    assert.equal(note.body, "Useful context");
    const listed = await handleDirect(new Request("https://wordds.pages.dev/stories/1/notes"), env);
    assert.equal((await listed.json()).length, 1);
    const hidden = await handleDirect(new Request(`https://wordds.pages.dev/notes/${note.id}`, { method: "PATCH", headers: { "x-admin-token": "s3cret", "Content-Type": "application/json" }, body: JSON.stringify({ status: "hidden" }) }), env);
    assert.equal(hidden.status, 200);
    const afterHide = await handleDirect(new Request("https://wordds.pages.dev/stories/1/notes"), env);
    assert.equal((await afterHide.json()).length, 0);
    const missing = await handleDirect(new Request("https://wordds.pages.dev/stories/999/notes"), env);
    assert.equal(missing.status, 404);
  });
});

test("Batch 3 taxonomy mirror has 70 subcategories across the 14 primaries",()=>{
  assert.equal(__test.AI_SUBCATEGORY_SLUGS.size,70);
  assert.equal(__test.AI_SUBCATEGORY_PARENT["stocks-markets"],"markets-finance");
  assert.equal(__test.AI_SUBCATEGORY_PARENT["sports-business"],"sports");
  assert.equal(__test.AI_SUBCATEGORY_PARENT["corporate-earnings"],"business-economy");
});
test("Batch 3 relevant() honors the AI business_impact flag",()=>{
  assert.equal(__test.relevant({headline:"Local team signs sponsorship deal",rss_category_slug:"sports",business_impact:1}),true);
  assert.equal(__test.relevant({headline:"Local team wins weekend derby match",rss_category_slug:"sports",business_impact:0}),false);
});
test("Batch 3 hydrate parses subcategory_slugs JSON",()=>{
  const s=__test.hydrate({id:9,headline:"Bank reports profit",summary_60:"word ".repeat(30),source_url:"https://example.com/a",image_url:"",tags:"[]",impact_tags:"[]",subcategory_slugs:'["banking-rbi","stocks-markets"]',business_impact:1});
  assert.deepEqual(s.subcategories,["banking-rbi","stocks-markets"]);
  assert.equal(s.business_impact,1);
});
test("Batch 3 combo filter: mode=both ANDs categories+subcategories in SQL", async ()=>{
  mockRows = Array.from({length:5},(_,i)=>makeMockRow(i+1));
  mockScenario = { qWords: [], cats: null };
  mockCalls = [];
  await withMockTurso(async ()=>{
    const res = await handleDirect(new Request("https://wordds.pages.dev/stories?categories=markets-finance&subcategories=stocks-markets,crypto-assets&mode=both&limit=5&snapshot_max_id=5"), testEnv);
    assert.equal(res.status,200);
    const ranked = mockCalls.find(c=>c.sql.includes("FROM ranked"));
    assert.ok(ranked, "ranked query issued");
    assert.ok(ranked.sql.includes("(s.rss_category_slug IN (?) AND (s.subcategory_slugs LIKE"), ranked.sql.slice(0,400));
    assert.ok(ranked.args.includes("markets-finance")&&ranked.args.includes("stocks-markets")&&ranked.args.includes("crypto-assets"));
  });
});
test("Batch 3 combo filter: mode=any ORs; unknown subcategory matches nothing", async ()=>{
  mockRows = Array.from({length:5},(_,i)=>makeMockRow(i+1));
  mockScenario = { qWords: [], cats: null };
  await withMockTurso(async ()=>{
    mockCalls = [];
    const res = await handleDirect(new Request("https://wordds.pages.dev/stories?categories=sports&subcategories=cricket&limit=5&snapshot_max_id=5"), testEnv);
    assert.equal(res.status,200);
    let ranked = mockCalls.find(c=>c.sql.includes("FROM ranked"));
    assert.ok(ranked && ranked.sql.includes("((s.rss_category_slug IN (?)) OR (s.subcategory_slugs LIKE"), ranked ? ranked.sql.slice(0,400) : "no ranked query");
    mockCalls = [];
    const res2 = await handleDirect(new Request("https://wordds.pages.dev/stories?subcategories=bogus-slug&limit=5&snapshot_max_id=5"), testEnv);
    assert.equal(res2.status,200);
    ranked = mockCalls.find(c=>c.sql.includes("FROM ranked"));
    assert.ok(ranked && ranked.sql.includes("0=1"), ranked ? ranked.sql.slice(0,400) : "no ranked query");
  });
});

/* ---------- public-read snapshot (zero database calls) ---------- */
import { handleSnapshot, filterStories, getSnapshotStory } from "../functions/_lib/snapshot.js";
import { SNAPSHOT_STORIES } from "../functions/_lib/snapshot-data.js";

const snapStory = (id, slug, headline, published) => ({
  id, headline, summary_60: "A summary with enough words to read properly here today.",
  source_name: "Reuters", source_url: `https://example.com/${id}`,
  published_at: published, created_at: published,
  rss_category_slug: slug, rss_subcategory_slug: "", subcategories: [],
});

test("snapshot filter: newest first, category and whole-word search", () => {
  const rows = [
    snapStory(900000001, "technology", "Chip demand rises", "2027-01-01 10:00:00"),
    snapStory(900000002, "business-economy", "RBI holds rates", "2027-01-01 12:00:00"),
    snapStory(900000003, "technology", "Orbiter launch delayed", "2027-01-01 11:00:00"),
  ];
  const all = filterStories(rows, new URLSearchParams(""));
  assert.deepEqual(all.map(r => r.id), [900000002, 900000003, 900000001]);
  const tech = filterStories(rows, new URLSearchParams("category=technology"));
  assert.deepEqual(tech.map(r => r.id), [900000003, 900000001]);
  const rbi = filterStories(rows, new URLSearchParams("q=RBI"));
  assert.deepEqual(rbi.map(r => r.id), [900000002]);
  const ids = filterStories(rows, new URLSearchParams("ids=900000001,42"));
  assert.deepEqual(ids.map(r => r.id), [900000001]);
});

test("snapshot handler serves public reads and falls through for writes/old ids", async () => {
  assert.ok(SNAPSHOT_STORIES.length >= 20, "committed snapshot has stories");
  const feed = handleSnapshot(new Request("https://wordds.pages.dev/stories?limit=5&offset=0"));
  assert.equal(feed.status, 200);
  assert.equal(feed.headers.get("X-Wordds-Source"), "snapshot");
  assert.ok(feed.headers.get("X-Snapshot-Generated-At"));
  const rows = await feed.json();
  assert.equal(rows.length, 5);
  for (let i = 1; i < rows.length; i++) {
    assert.ok(String(rows[i - 1].published_at) >= String(rows[i].published_at), "newest first");
  }
  const cats = await handleSnapshot(new Request("https://wordds.pages.dev/categories")).json();
  assert.ok(cats.some(c => c.slug === "business-economy" && c.story_count > 0));
  const first = SNAPSHOT_STORIES[0];
  assert.equal(getSnapshotStory(first.id).id, first.id);
  const detail = await handleSnapshot(new Request(`https://wordds.pages.dev/stories/${first.id}`)).json();
  assert.equal(detail.headline, first.headline);
  const connections = await handleSnapshot(new Request(`https://wordds.pages.dev/stories/${first.id}/connections`)).json();
  assert.deepEqual(connections, []);
  // Writes and pre-snapshot ids still belong to the database handler.
  assert.equal(handleSnapshot(new Request("https://wordds.pages.dev/reports", { method: "POST" })), null);
  assert.equal(handleSnapshot(new Request("https://wordds.pages.dev/stories/42")), null);
  assert.equal(handleSnapshot(new Request("https://wordds.pages.dev/owner/notes")), null);
});
