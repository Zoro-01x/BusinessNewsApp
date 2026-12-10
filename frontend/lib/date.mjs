// Pure date helpers — no DOM, no backend dependency.

// The backend stores story timestamps in three shapes (see backend/ingestion.py):
//   "YYYY-MM-DD HH:MM:SS"  — zoneless, written as UTC (offset stripped after conversion)
//   ISO 8601 with Z/offset — parsed as-is
//   RFC 2822                — parsed as-is
// A zoneless string carries no offset, so `new Date("2026-12-08 09:13:00")` reads it as
// LOCAL time and shifts every "Xh ago" label and Today/Yesterday group by the machine's
// UTC offset. Treat the zoneless storage format as UTC explicitly.
const ZONELESS_UTC_RE = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/;

export function parseStoryDate(value) {
  if (!value) return null;
  const raw = String(value).trim();
  if (!raw) return null;
  if (ZONELESS_UTC_RE.test(raw)) {
    const d = new Date(raw.replace(" ", "T") + "Z");
    return isNaN(d.getTime()) ? null : d;
  }
  const d = new Date(raw);
  return isNaN(d.getTime()) ? null : d;
}

export function fmtDateLocal(iso) {
  return parseStoryDate(iso);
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

export function latestStoryLabel(stories, now = new Date()) {
  if (!Array.isArray(stories) || stories.length === 0) return null;
  let latest = null;
  for (const s of stories) {
    const d = parseStoryDate(s && (s.published_at || s.created_at));
    if (d && (!latest || d > latest)) latest = d;
  }
  if (!latest) return null;
  return "Latest story: " + relativeTime(latest.toISOString(), now);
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
