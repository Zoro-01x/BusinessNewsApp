const API_ORIGIN = "https://business-news-app.vercel.app";

function isAllowed(path) {
  return path === "/stories" ||
    path.startsWith("/stories/") ||
    path === "/categories" ||
    path === "/sources" ||
    path === "/industries" ||
    path === "/impact-dimensions" ||
    path === "/financial-events" ||
    path === "/ops/status" ||
    path === "/health" ||
    path === "/stats" ||
    /^\/api\/stories\/[^/]+\/analysis$/.test(path);
}

function isApiLike(path) {
  return path === "/stories" || path.startsWith("/stories/") ||
    ["/categories", "/sources", "/industries", "/impact-dimensions", "/financial-events",
     "/ops/status", "/health", "/stats", "/ingest"].includes(path) ||
    path.startsWith("/api/") || path === "/moderation" ||
    path.startsWith("/moderation/") || path === "/summarize" ||
    path.startsWith("/summarize/");
}

export async function onRequest(context) {
  const { request } = context;
  const url = new URL(request.url);
  const path = url.pathname;

  if (!isAllowed(path)) {
    if (isApiLike(path)) {
      return new Response("Not found", { status: 404 });
    }
    return context.next();
  }

  if (request.method !== "GET") {
    return new Response("Method not allowed", {
      status: 405,
      headers: { "Allow": "GET", "Cache-Control": "no-store" }
    });
  }

  // Forward only explicitly safe representation/cache validators. Never forward
  // Authorization, Cookie, ADMIN_TOKEN, or arbitrary browser-supplied headers.
  const headers = new Headers();
  for (const name of ["accept", "if-none-match", "if-modified-since"]) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }

  const upstreamUrl = new URL(path + url.search, API_ORIGIN);
  const upstream = await fetch(upstreamUrl.toString(), {
    method: "GET",
    headers,
    redirect: "manual"
  });

  const responseHeaders = new Headers(upstream.headers);
  responseHeaders.delete("set-cookie");
  responseHeaders.delete("www-authenticate");
  if (path === "/financial-events" || path === "/ops/status") {
    responseHeaders.set("Cache-Control", "no-store");
  }

  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: responseHeaders
  });
}
