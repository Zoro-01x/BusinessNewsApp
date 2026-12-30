// Re-trigger production build after correcting Pages path filter.
// Wordds Pages production cutover trigger (no runtime behavior change).
/* Wordds service worker — versioned shell with network-first story data. */
const SHELL="wordds-shell-v23";
const SHELL_ASSETS=["/app","/assets/styles.css?v=23","/assets/app.js?v=23","/assets/lib/projects-store.mjs","/assets/lib/search.mjs","/assets/lib/entity.mjs","/assets/lib/graph.mjs","/assets/lib/date.mjs","/assets/manifest.webmanifest","/assets/icon.svg"];
self.addEventListener("install",event=>event.waitUntil(caches.open(SHELL).then(cache=>cache.addAll(SHELL_ASSETS)).then(()=>self.skipWaiting())));
self.addEventListener("activate",event=>event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k!==SHELL).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener("fetch",event=>{
 const req=event.request;if(req.method!=="GET")return;const url=new URL(req.url);
 if(url.origin===self.location.origin&&/^\/(stories|categories|industries|sources)/.test(url.pathname)){
  event.respondWith(fetch(req).then(res=>{const copy=res.clone();caches.open(SHELL).then(c=>c.put(req,copy)).catch(()=>{});return res}).catch(()=>caches.match(req).then(hit=>hit||Response.error())));return;
 }
 if(url.origin===self.location.origin)event.respondWith(caches.match(req).then(hit=>hit||fetch(req).then(res=>{const copy=res.clone();caches.open(SHELL).then(c=>c.put(req,copy)).catch(()=>{});return res})));
});
