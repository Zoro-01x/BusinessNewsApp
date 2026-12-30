import { handleDirect } from "./_lib/direct-turso.js";
import { stripSummaryJunk } from "./_lib/summary-clean.js";

const DIRECT_PATH = path => path === "/stories" || path === "/categories" ||
  path === "/sources" || /^\/stories\/\d+(?:\/connections)?$/.test(path);

export async function onRequest(context) {
  const { request, env } = context;
  const url = new URL(request.url);
  if (DIRECT_PATH(url.pathname)) {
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
        headers.set("X-Direct-Turso-API", "summary-clean-v2");
        return new Response(JSON.stringify(body), { status: response.status, statusText: response.statusText, headers });
      }
      return response;
    } catch (error) {
      // Never leak credentials or upstream response bodies in public errors.
      console.error("direct_turso_api_error", {
        path: url.pathname,
        message: String(error?.message || error).replace(/Bearer\s+\S+/ig, "Bearer [redacted]")
      });
      return new Response(JSON.stringify({ detail: "Database request failed" }), {
        status: 502,
        headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" }
      });
    }
  }
  // The former Vercel reverse proxy is intentionally removed. Unported API
  // routes return 404 rather than silently continuing to depend on Vercel.
  if (url.pathname.startsWith("/stories") || [
    "/categories", "/sources", "/industries", "/impact-dimensions",
    "/financial-events", "/ops/status", "/health", "/stats", "/ingest"
  ].includes(url.pathname) || url.pathname.startsWith("/api/") ||
    url.pathname.startsWith("/moderation") || url.pathname.startsWith("/summarize")) {
    return new Response("Not found", { status: 404, headers: { "Cache-Control": "no-store" } });
  }
  return context.next();
}
