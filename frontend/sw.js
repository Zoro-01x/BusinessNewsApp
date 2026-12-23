/* BusinessNews service worker — required for installability (Chrome/Edge fire
   beforeinstallprompt only with a registered SW + manifest). Cache-first for
   the app shell, network-first for API reads so stories stay fresh. */

const SHELL = "bn-shell-v15";
const SHELL_ASSETS = [
  "/app",
  "/",
  "/assets/styles.css?v=16",
  "/assets/redesign.css?v=11",
  "/assets/app.js?v=12",
  "/assets/manifest.webmanifest",
  "/assets/icon.svg",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL).then((cache) => cache.addAll(SHELL_ASSETS)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== SHELL).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);

  /* API reads: network first, fall back to cache when offline. */
  if (url.origin === self.location.origin && /^\/(stories|categories|industries|sources|financial-events|ops)/.test(url.pathname)) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone();
          caches.open(SHELL).then((c) => c.put(req, copy)).catch(() => {});
          return res;
        })
        .catch(() => caches.match(req).then((hit) => hit || Response.error()))
    );
    return;
  }

  /* App shell: cache first, update in background. */
  if (url.origin === self.location.origin) {
    event.respondWith(
      caches.match(req).then((hit) => hit || fetch(req).then((res) => {
        const copy = res.clone();
        caches.open(SHELL).then((c) => c.put(req, copy)).catch(() => {});
        return res;
      }))
    );
  }
});