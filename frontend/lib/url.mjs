// Pure URL parse / serialize — no window.location, no history.
// subtopic/source are multi-select lists: in the URL they are comma-separated
// (a legacy single value parses to a one-element list).
function asList(value) {
  if (Array.isArray(value)) return value.filter(Boolean);
  return value ? [value] : [];
}

export function parseURL(search) {
  const params = new URLSearchParams(search || "");
  const state = { topic: "__ALL__", search: "", subtopic: [], source: [], unreadOnly: false, savedOnly: false, sort: "newest", dateRange: null };
  const t = params.get("topic");
  if (t) state.topic = t;
  const q = params.get("q");
  if (q) state.search = q;
  const st = params.get("subtopic");
  if (st) state.subtopic = st.split(",").map((s) => s.trim()).filter(Boolean);
  const so = params.get("source");
  if (so) state.source = so.split(",").map((s) => s.trim()).filter(Boolean);
  if (params.get("saved")) { state.savedOnly = true; state.topic = "__ALL__"; }
  else if (params.get("unread")) { state.unreadOnly = true; state.topic = "__ALL__"; }
  const s = params.get("sort");
  if (s) state.sort = s;
  const d = params.get("date");
  if (d === "today" || d === "7d" || d === "30d") state.dateRange = d;
  return state;
}

export function serializeURL(state) {
  const params = new URLSearchParams();
  if (!state.unreadOnly && !state.savedOnly && state.topic && state.topic !== "__ALL__") params.set("topic", state.topic);
  if (state.search) params.set("q", state.search);
  if (asList(state.subtopic).length) params.set("subtopic", asList(state.subtopic).join(","));
  if (asList(state.source).length) params.set("source", asList(state.source).join(","));
  if (state.savedOnly) params.set("saved", "1");
  else if (state.unreadOnly) params.set("unread", "1");
  if (state.sort && state.sort !== "newest") params.set("sort", state.sort);
  if (state.dateRange === "today" || state.dateRange === "7d" || state.dateRange === "30d") params.set("date", state.dateRange);
  return params.toString();
}

export function roundTrip(state) {
  return parseURL(serializeURL(state));
}
