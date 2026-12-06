// Pure URL parse / serialize — no window.location, no history.
export function parseURL(search) {
  const params = new URLSearchParams(search || "");
  const state = { topic: "__ALL__", search: "", subtopic: null, source: null, unreadOnly: false, savedOnly: false, sort: "newest" };
  const t = params.get("topic");
  if (t) state.topic = t;
  const q = params.get("q");
  if (q) state.search = q;
  const st = params.get("subtopic");
  if (st) state.subtopic = st;
  const so = params.get("source");
  if (so) state.source = so;
  if (params.get("unread")) state.unreadOnly = true;
  if (params.get("saved")) state.savedOnly = true;
  const s = params.get("sort");
  if (s) state.sort = s;
  return state;
}

export function serializeURL(state) {
  const params = new URLSearchParams();
  if (state.topic && state.topic !== "__ALL__") params.set("topic", state.topic);
  if (state.search) params.set("q", state.search);
  if (state.subtopic) params.set("subtopic", state.subtopic);
  if (state.source) params.set("source", state.source);
  if (state.unreadOnly) params.set("unread", "1");
  if (state.savedOnly) params.set("saved", "1");
  if (state.sort && state.sort !== "newest") params.set("sort", state.sort);
  return params.toString();
}

export function roundTrip(state) {
  return parseURL(serializeURL(state));
}
