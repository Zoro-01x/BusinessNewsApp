import { handleDirect } from "./_lib/direct-turso.js";

const DIRECT_PATH = path => path === "/stories" || path === "/categories" ||
  path === "/sources" || /^\/stories\/\d+(?:\/connections)?$/.test(path);

export async function onRequest(context) {
  const { request, env } = context;
  const url = new URL(request.url);
  if (DIRECT_PATH(url.pathname)) {
    try {
      return await handleDirect(request, env);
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
