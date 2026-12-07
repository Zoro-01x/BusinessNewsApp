// Pure date helpers — no DOM, no backend dependency.
export function fmtDateLocal(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  if (isNaN(d.getTime())) return null;
  return d;
}

export function dateKey(d) {
  if (!d) return null;
  return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
}

export function relativeTime(iso, now = new Date()) {
  const d = fmtDateLocal(iso);
  if (!d) return "";
  const diffMs = now - d;
  const diffSec = Math.floor(diffMs / 1000);
  if (diffSec < 60) return "just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return diffMin === 1 ? "1m ago" : diffMin + "m ago";
  const diffHour = Math.floor(diffMin / 60);
  if (diffHour < 24) return diffHour === 1 ? "1h ago" : diffHour + "h ago";
  const diffDay = Math.floor(diffHour / 24);
  if (diffDay < 7) return diffDay === 1 ? "1d ago" : diffDay + "d ago";
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export function readingTime(words) {
  const minutes = Math.ceil(words / 200);
  return minutes < 1 ? "1 min" : minutes + " min";
}

export function groupStoriesByDate(stories, order, now = new Date()) {
  const today = dateKey(now);
  // Yesterday from calendar fields of `now` (not now - 86400000, which breaks on DST shifts).
  const yesterday = dateKey(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1));
  const groups = [];
  const undated = [];

  for (const s of stories) {
    const d = fmtDateLocal(s.published_at || s.created_at);
    const key = dateKey(d);
    if (!key) { undated.push(s); continue; }
    let group = groups.find(g => g.key === key);
    if (!group) {
      let label;
      if (key === today) label = "Today";
      else if (key === yesterday) label = "Yesterday";
      else label = d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
      group = { key, label, date: d, stories: [] };
      groups.push(group);
    }
    group.stories.push(s);
  }

  groups.sort((a, b) => (order === "oldest" ? a.date - b.date : b.date - a.date));
  if (undated.length) groups.push({ key: "undated", label: "Undated", date: null, stories: undated });
  return groups;
}
