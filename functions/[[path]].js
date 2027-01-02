import { handleDirect, getStoryForSsr } from "./_lib/direct-turso.js";
import { handleSnapshot, getSnapshotStory, snapshotSitemapRows } from "./_lib/snapshot.js";
import { CANONICAL_ORIGIN, FALLBACK_TEMPLATE, parseStoryPath, renderSitemap, renderStoryShell } from "./_lib/story-ssr.js";
import { stripSummaryJunk } from "./_lib/summary-clean.js";

const DIRECT_PATH = path => path === "/stories" || path === "/categories" ||
  path === "/sources" || path === "/industries" || path === "/reports" || path === "/owner/notes" ||
  /^\/stories\/\d+(?:\/(?:connections|notes))?$/.test(path) || /^\/reports\/\d+$/.test(path) || /^\/notes\/\d+$/.test(path);

const CONTENT_SECURITY_POLICY = [
  "default-src 'self'",
  "script-src 'self' 'unsafe-inline' https://static.cloudflareinsights.com",
  "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
  "font-src 'self' https://fonts.gstatic.com",
  "img-src 'self' https: data:",
  "connect-src 'self' https: https://cloudflareinsights.com",
  "frame-ancestors 'self'",
  "base-uri 'self'",
  "form-action 'self'",
  "object-src 'none'"
].join("; ");

const SECURITY_HEADERS = {
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "SAMEORIGIN",
  "Strict-Transport-Security": "max-age=31536000; includeSubDomains"
};

function withSecurityHeaders(response, { csp = false } = {}) {
  const headers = new Headers(response.headers);
  for (const [name, value] of Object.entries(SECURITY_HEADERS)) headers.set(name, value);
  if (csp) headers.set("Content-Security-Policy", CONTENT_SECURITY_POLICY);
  return new Response(response.body, {
    status: response.status,
    statusText: response.statusText,
    headers
  });
}

function jsonNotFound(detail = "Not found") {
  return withSecurityHeaders(new Response(JSON.stringify({ detail }), {
    status: 404,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" }
  }));
}

function robotsResponse(origin) {
  return withSecurityHeaders(new Response(
    `User-agent: *\nAllow: /\n\nSitemap: ${origin}/sitemap.xml\n`,
    { status: 200, headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "public, max-age=86400" } }
  ));
}

function staticSitemapResponse() {
  const body = `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n  <url><loc>${CANONICAL_ORIGIN}/app</loc></url>\n  <url><loc>${CANONICAL_ORIGIN}/about</loc></url>\n</urlset>\n`;
  return withSecurityHeaders(new Response(body, {
    status: 200,
    headers: { "Content-Type": "application/xml; charset=utf-8", "Cache-Control": "public, max-age=3600" }
  }));
}

async function sitemapResponse(env) {
  try {
    const rows = snapshotSitemapRows();
    return withSecurityHeaders(new Response(renderSitemap(CANONICAL_ORIGIN, rows), {
      status: 200,
      headers: { "Content-Type": "application/xml; charset=utf-8", "Cache-Control": "public, max-age=3600, s-maxage=3600" }
    }));
  } catch (error) {
    console.error("sitemap_error", { message: String(error?.message || error).replace(/Bearer\s+\S+/ig, "Bearer [redacted]") });
    return staticSitemapResponse();
  }
}

async function fetchShellTemplate(context) {
  const assets = context.env?.ASSETS;
  if (assets && typeof assets.fetch === "function") {
    for (const p of ["/index.html", "/app"]) {
      try {
        const res = await assets.fetch(new Request(new URL(p, context.request.url).origin + p));
        if (res.ok) return await res.text();
      } catch (_) { /* try the next candidate */ }
    }
  }
  return FALLBACK_TEMPLATE;
}

// Canonical /story/{id} pages: server-rendered meta + story text in the
// initial HTML (crawlers/unfurlers), SPA shell hydrates over it.
async function storySsrResponse(context, storyId) {
  let story = null;
  const isHead = context.request.method === "HEAD";
  const headResponse = found => withSecurityHeaders(new Response(null, {
    status: found ? 200 : 404,
    headers: { "Cache-Control": found ? "public, max-age=300, s-maxage=3600, stale-while-revalidate=86400" : "public, max-age=60, s-maxage=60" }
  }), { csp: true });
  try {
    story = getSnapshotStory(storyId) || await getStoryForSsr(context.env, Number(storyId));
  } catch (error) {
    console.error("story_ssr_error", {
      id: String(storyId),
      message: String(error?.message || error).replace(/Bearer\s+\S+/ig, "Bearer [redacted]")
    });
    if (isHead) return headResponse(true);
    const template = await fetchShellTemplate(context);
    return withSecurityHeaders(new Response(template, {
      status: 200,
      headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" }
    }), { csp: true });
  }
  if (isHead) return headResponse(Boolean(story));
  const template = await fetchShellTemplate(context);
  const html = renderStoryShell(template, story, CANONICAL_ORIGIN);
  return withSecurityHeaders(new Response(html, {
    status: story ? 200 : 404,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": story
        ? "public, max-age=300, s-maxage=3600, stale-while-revalidate=86400"
        : "public, max-age=60, s-maxage=60"
    }
  }), { csp: true });
}

const STATIC_EXACT = new Set(["/", "/app", "/about", "/sw.js", "/robots.txt", "/sitemap.xml", "/snapshot.json"]);
const isStaticPath = path => STATIC_EXACT.has(path) || path.startsWith("/assets/");

export async function onRequest(context) {
  const { request, env } = context;
  const url = new URL(request.url);
  const path = url.pathname;

  if (path === "/robots.txt") return robotsResponse(url.origin);
  if (path === "/sitemap.xml") return sitemapResponse(env);

  if (DIRECT_PATH(path)) {
    // Public reads come from the RSS snapshot (zero database calls) so a
    // database quota can never take the feed down. Writes, admin routes and
    // pre-snapshot story ids fall through to the database handler below.
    const snapshotResponse = handleSnapshot(request);
    if (snapshotResponse) return withSecurityHeaders(snapshotResponse);
    try {
      const response = await handleDirect(request, env);
      if (response.ok && (response.headers.get("Content-Type") || "").includes("application/json")) {
        const payload = await response.json();
        const clean = story => {
          if (story && typeof story === "object" && typeof story.summary_60 === "string") {
            story.summary_60 = stripSummaryJunk(story.summary_60);
          }
          return story;
        };
        const body = Array.isArray(payload) ? payload.map(clean) : clean(payload);
        const headers = new Headers(response.headers);
        headers.set("X-Direct-Turso-API", "summary-clean-v3");
        return withSecurityHeaders(new Response(JSON.stringify(body), { status: response.status, statusText: response.statusText, headers }));
      }
      return withSecurityHeaders(response);
    } catch (error) {
      // Never leak credentials or upstream response bodies in public errors.
      console.error("direct_turso_api_error", {
        path: url.pathname,
        message: String(error?.message || error).replace(/Bearer\s+\S+/ig, "Bearer [redacted]")
      });
      return withSecurityHeaders(new Response(JSON.stringify({ detail: "Database request failed" }), {
        status: 502,
        headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" }
      }));
    }
  }
  // The former Vercel reverse proxy is intentionally removed. Unported API
  // routes return a JSON 404 rather than silently continuing to depend on
  // Vercel, and non-numeric story IDs get the same {detail} shape the
  // single-story endpoint returns (clients call .json() on every API path).
  if (path.startsWith("/stories") || [
    "/categories", "/sources", "/impact-dimensions",
    "/financial-events", "/ops/status", "/health", "/stats", "/ingest"
  ].includes(path) || path.startsWith("/api/") ||
    path.startsWith("/moderation") || path.startsWith("/summarize")) {
    if (/^\/stories\/[^/]+$/.test(path)) return jsonNotFound("Story not found");
    return jsonNotFound("Not found");
  }
  // Canonical story URLs (/story/{id}) are server-rendered before the
  // unknown-path 404 below; /stories/{id} stays the JSON API.
  const ssrStoryId = (request.method === "GET" || request.method === "HEAD") ? parseStoryPath(path) : null;
  if (ssrStoryId !== null) return storySsrResponse(context, ssrStoryId);
  // Unknown non-API paths are a real 404: only the known static shell/asset
  // paths fall through to Pages static serving, so broken links are visible
  // instead of being masked by the SPA shell.
  // Owner inbox deep link: land on the SPA route instead of a JSON 404.
  if (path === "/inbox" && request.method === "GET") {
    return withSecurityHeaders(Response.redirect(new URL("/app#/inbox", url.origin), 302));
  }
  if (!isStaticPath(path)) return jsonNotFound("Not found");

  const response = await context.next();
  const contentType = response.headers.get("Content-Type") || "";
  return withSecurityHeaders(response, { csp: contentType.includes("text/html") });
}
