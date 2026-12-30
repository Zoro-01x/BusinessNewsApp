const ALLOWED_ORIGINS = new Set([
  "https://business-news-app.vercel.app",
  "https://wordds.pages.dev",
  "https://businessnews-preview.pages.dev"
]);
const ALLOWED_PAGES_HOSTS = ["wordds.pages.dev", "businessnews-preview.pages.dev"];

function isAllowedOrigin(origin) {
  if (ALLOWED_ORIGINS.has(origin)) return true;
  if (typeof origin !== "string") return false;
  try {
    const url = new URL(origin);
    if (url.protocol === "https:" && url.origin === origin) {
      const host = url.hostname.toLowerCase();
      if (ALLOWED_PAGES_HOSTS.some(base => host === base || host.endsWith("." + base))) return true;
    }
  } catch {
    return false;
  }
  if (!origin.startsWith("https://business-news-app-") ||
      !origin.endsWith(".vercel.app")) return false;
  try {
    const url = new URL(origin);
    const host = url.hostname;
    const previewName = host.slice("business-news-app-".length, -".vercel.app".length);
    return url.protocol === "https:" &&
      url.origin === origin &&
      host.startsWith("business-news-app-") &&
      host.endsWith(".vercel.app") &&
      previewName.length > 0 &&
      /^[a-z0-9-]+$/i.test(previewName);
  } catch {
    return false;
  }
}
const MAX_BODY_BYTES = 16 * 1024;
const MAX_BATCH = 50;
const MAX_EVENTS_PER_VISITOR_IST_DAY = 120;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function istDay(date = new Date()) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit"
  }).formatToParts(date);
  const part = Object.fromEntries(parts.map(({type, value}) => [type, value]));
  return `${part.year}-${part.month}-${part.day}`;
}

export function validatePayload(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) return "invalid_payload";
  if (typeof payload.visitor_id !== "string" || !UUID_RE.test(payload.visitor_id)) return "invalid_visitor_id";
  if (!Array.isArray(payload.events) || payload.events.length < 1) return "invalid_events";
  if (payload.events.length > MAX_BATCH) return "batch_limit";
  for (const event of payload.events) {
    if (!event || typeof event !== "object" || !["impression", "story_open"].includes(event.event_type)) return "invalid_event_type";
    if (!Number.isSafeInteger(event.story_id) || event.story_id <= 0) return "invalid_story_id";
  }
  return null;
}

function response(body, status, origin, extra = {}) {
  const headers = new Headers({
    "Cache-Control": "no-store",
    "Content-Type": "application/json; charset=utf-8",
    "Vary": "Origin",
    ...extra
  });
  if (origin && isAllowedOrigin(origin)) {
    headers.set("Access-Control-Allow-Origin", origin);
    headers.set("Access-Control-Allow-Methods", "POST, OPTIONS");
    headers.set("Access-Control-Allow-Headers", "Content-Type");
    headers.set("Access-Control-Max-Age", "86400");
  }
  return new Response(body, {status, headers});
}

export async function handleRequest(request, env, now = new Date()) {
  const origin = request.headers.get("Origin");
  if (!origin || !isAllowedOrigin(origin)) return response("", 403, null);
  if (request.method === "OPTIONS") return response(null, 204, origin);
  if (request.method !== "POST" || new URL(request.url).pathname !== "/events") return response("", 404, origin);

  const declaredLength = Number(request.headers.get("Content-Length") || 0);
  if (declaredLength > MAX_BODY_BYTES) return response("", 413, origin);
  let bytes;
  try { bytes = await request.arrayBuffer(); } catch { return response("", 400, origin); }
  if (bytes.byteLength > MAX_BODY_BYTES) return response("", 413, origin);

  let payload;
  try { payload = JSON.parse(new TextDecoder().decode(bytes)); } catch { return response("", 400, origin); }
  const invalid = validatePayload(payload);
  if (invalid) return response(JSON.stringify({error: invalid}), 400, origin);

  const day = istDay(now);
  const occurredAt = now.toISOString();
  try {
    const statements = payload.events.map(({event_type, story_id}) =>
      env.DB.prepare(`
        INSERT OR IGNORE INTO events (visitor_id, story_id, event_type, event_day_ist, occurred_at)
        SELECT ?, ?, ?, ?, ?
        WHERE (SELECT COUNT(*) FROM events WHERE visitor_id = ? AND event_day_ist = ?) < ?
      `).bind(
        payload.visitor_id, story_id, event_type, day, occurredAt,
        payload.visitor_id, day, MAX_EVENTS_PER_VISITOR_IST_DAY
      )
    );
    await env.DB.batch(statements);
  } catch {
    // Measurement is best-effort. Database failures and quota limits never affect Wordds.
  }
  return response(null, 204, origin);
}

export default {
  fetch(request, env) {
    return handleRequest(request, env);
  }
};
