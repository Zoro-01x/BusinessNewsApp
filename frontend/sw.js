// Re-trigger production build after correcting Pages path filter.
// Wordds Pages production cutover trigger (no runtime behavior change).
/* Wordds service worker — versioned shell with network-first story data. */
const SHELL="wordds-shell-v43";
const API_CACHE="wordds-api-v1";
// Only assets the app actually imports are precached. The entity/graph/date
// modules are unit-test-only and stay out of the shell (~36 KB saved).
const SHELL_ASSETS=["/app", "/about", "/assets/styles.css?v=43", "/assets/app.js?v=43", "/assets/lib/projects-store.mjs", "/assets/lib/feed-prefs.mjs", "/assets/lib/ai-taxonomy.mjs", "/assets/lib/reader-store.mjs", "/assets/lib/search.mjs", "/assets/lib/summary-clean.mjs", "/assets/lib/measurement.js", "/assets/lib/image-url.mjs", "/assets/lib/story-route.mjs", "/assets/manifest.webmanifest", "/assets/icon.svg"];
self.addEventListener("install", event => event.waitUntil(
  // Per-asset adds: one 404 must not kill the whole SW install.
  caches.open(SHELL)
    .then(cache => Promise.allSettled(SHELL_ASSETS.map(asset => cache.add(asset))))
    .then(() => self.skipWaiting())
));
self.addEventListener("activate", event => event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== SHELL && k !== API_CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener("fetch", event => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin === self.location.origin && /^\/(stories|categories|industries|sources)/.test(url.pathname)) {
    // Network-first with a 3.5s ceiling: a hung connection falls back to
    // the last cached response instead of spinning forever.
    const ctl = new AbortController();
    const network = fetch(req, { signal: ctl.signal }).then(res => { if (res.ok) { const copy = res.clone(); caches.open(API_CACHE).then(c => c.put(new Request(req.url), copy)).catch(() => {}); } return res; });
    const ceiling = new Promise(res => setTimeout(() => { ctl.abort(); res(null); }, 3500));
    event.respondWith(Promise.race([network, ceiling]).then(res => res || caches.open(API_CACHE).then(c => c.match(req.url)).then(hit => hit || new Response(JSON.stringify({ error: "Request timed out" }), { status: 503, headers: { "Content-Type": "application/json", "X-Wordds-Timeout": "1" } }))).catch(() => caches.open(API_CACHE).then(c => c.match(req.url)).then(hit => hit || Response.error())));
    return;
  }
  // Story pages are server-rendered per-story HTML: network-first so a
    // cached page never serves stale meta/content for a different state.
  if (url.origin === self.location.origin && /^\/story\/\d/.test(url.pathname)) {
    event.respondWith(fetch(req).then(res => { const copy = res.clone(); caches.open(SHELL).then(c => c.put(req, copy)).catch(() => {}); return res; }).catch(() => caches.match(req).then(hit => hit || Response.error())));
    return;
  }
  if (url.origin === self.location.origin && req.mode === "navigate") {
    // Navigations network-first (3s ceiling) so a new shell is picked up
    // immediately instead of serving the previous version's HTML.
    const ctl = new AbortController();
    const network = fetch(req, { signal: ctl.signal }).then(res => { const copy = res.clone(); caches.open(SHELL).then(c => c.put(req, copy)).catch(() => {}); return res; });
    event.respondWith(Promise.race([network, new Promise(res => setTimeout(() => { ctl.abort(); res(null); }, 3000))]).then(async res => res || await caches.match(req) || await caches.match("/app") || Response.error()).catch(async () => await caches.match(req) || await caches.match("/app") || Response.error()));
    return;
  }
  if (url.origin === self.location.origin) {
    // Stale-while-revalidate: repeat loads paint from cache instantly,
    // fresh copy lands in the background for next time.
    event.respondWith(
      caches.match(req).then(hit => {
        const network = fetch(req).then(res => {
          const copy = res.clone();
          caches.open(SHELL).then(c => c.put(req, copy)).catch(() => {});
          return res;
        });
        if (hit) { event.waitUntil(network.catch(() => {})); return hit; }
        return network.catch(async () => {
        // Offline navigation: fall back to the cached app shell.
        if (req.mode === "navigate") {
          const shell = await caches.match("/app");
          if (shell) return shell;
        }
        return Response.error();
        });
      })
    );
  }
});
