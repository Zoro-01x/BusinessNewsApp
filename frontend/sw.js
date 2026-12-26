/* BusinessNews service worker.
   Network-first for API reads; cache-first for same-origin app-shell requests.
   Redirected, non-200, and non-basic responses are never cached or served from cache. */

// Cache-version migration retires bn-shell-v17 and every other obsolete bn-shell-* cache.
// Legacy precache candidates are intentionally excluded: styles.css?v=18,
// redesign.css?v=13, and app.js?v=14 are cached only after validated network loads.
const SHELL = "bn-shell-v18";
const SHELL_PREFIX = "bn-shell-";

function isRedirectedResponse(response) {
  return !!response && (response.redirected === true || response.type === "opaqueredirect");
}

function isCacheableResponse(response, requestUrl) {
  if (!response || isRedirectedResponse(response)) return false;
  if (response.status !== 200 || response.type !== "basic") return false;

  try {
    return new URL(response.url).origin === self.location.origin &&
      new URL(requestUrl).origin === self.location.origin;
  } catch {
    return false;
  }
}

async function cacheSuccessfulResponse(request, response) {
  if (!isCacheableResponse(response, request.url)) return;
  const cache = await caches.open(SHELL);
  await cache.put(request, response.clone());
}

async function fetchForServiceWorker(request) {
  const response = await fetch(request);
  // Fetch with redirect:"follow" returns the final response after following the
  // redirect. Forward that response unchanged, but never cache it. Manual-redirect
  // requests are bypassed by the fetch handler before respondWith() is installed.
  if (isRedirectedResponse(response)) return response;

  try {
    await cacheSuccessfulResponse(request, response);
  } catch {
    // A cache write failure must not turn a successful network response into a failure.
  }
  return response;
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    // No blind precache: / and /app can redirect, and every shell asset is
    // cached only after a same-origin, non-redirected HTTP 200 network response.
    caches.open(SHELL).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((key) => key.startsWith(SHELL_PREFIX) && key !== SHELL)
          .map((key) => caches.delete(key))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  // Let the browser own navigations so normal document redirects (for example / -> /app)
  // complete outside the service worker. Manual-redirect requests are also left alone.
  if (request.mode === "navigate" || request.redirect !== "follow") return;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  /* API reads: network first, then only a validated cache fallback. */
  if (/^\/(stories|categories|industries|sources|financial-events|ops)(?:\/|$)/.test(url.pathname)) {
    event.respondWith(
      fetchForServiceWorker(request).catch(async () => {
        const cached = await caches.match(request);
        return isCacheableResponse(cached, request.url) ? cached : Response.error();
      })
    );
    return;
  }

  /* App shell: cache first, but validate every cache hit before serving it. */
  event.respondWith((async () => {
    const cache = await caches.open(SHELL);
    const cached = await cache.match(request);

    if (isCacheableResponse(cached, request.url)) return cached;
    if (cached) await cache.delete(request);

    return fetchForServiceWorker(request);
  })());
});
