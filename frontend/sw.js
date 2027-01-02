/* Wordds service worker v50 — KILL SWITCH / pass-through.
   Previous SWs intercepted navigations, API and assets; on some devices
   that left the feed on skeletons indefinitely. This worker intercepts
   NOTHING: no fetch handler, so every request goes straight to network.
   On activate it deletes every cache and takes control immediately.
   Offline support is intentionally sacrificed for reliability. */
const SHELL = "wordds-shell-v50";
self.addEventListener("install", () => { self.skipWaiting(); });
self.addEventListener("activate", event => event.waitUntil(
  caches.keys()
    .then(keys => Promise.all(keys.map(k => caches.delete(k))))
    .catch(() => {})
    .then(() => self.clients.claim())
    .catch(() => {})
));
/* No fetch listener on purpose. */
