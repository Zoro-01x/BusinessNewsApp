// Canonical story routing (Phase 4): path-based /story/{id} URLs.
// Legacy #/story/{id} hash deep links are redirected to the path form
// client-side on boot so existing shared links never break. Project
// routes stay hash-based (local-only state, no canonical URLs).

export function parseStoryPath(pathname) {
  const m = String(pathname || "").match(/^\/story\/(\d+)(?:-[^/]*)?\/?$/);
  return m ? m[1] : null;
}

export function parseHashRoute(hash) {
  const m = String(hash || "").match(/^#\/(story|project)\/([^/]+)\/?$/);
  return m ? { kind: m[1], id: decodeURIComponent(m[2]) } : null;
}

export function storyUrl(id) {
  return "/story/" + encodeURIComponent(String(id));
}
