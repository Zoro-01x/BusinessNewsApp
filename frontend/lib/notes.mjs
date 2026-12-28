// Private per-story notes (localStorage only; never part of the news feed).

function pad2(n) {
  return String(n).padStart(2, "0");
}

export function formatNoteDate(date) {
  const d = date instanceof Date ? date : new Date(date);
  return (
    d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()) +
    " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds())
  );
}

export const NOTE_TAGS = ["investigate", "idea", "follow-up", "watch"];

export function createNote({ storyId, text, tag = "", now = new Date(), id = null } = {}) {
  const cleanText = String(text == null ? "" : text).trim();
  const sid = Number(storyId);
  if (!cleanText || !Number.isFinite(sid)) return null;
  const cleanTag = NOTE_TAGS.includes(tag) ? tag : "";
  const noteId = id != null ? String(id) : String(now.getTime()) + "-" + Math.random().toString(36).slice(2, 8);
  return {
    id: noteId,
    story_id: sid,
    note_text: cleanText,
    created_date: formatNoteDate(now),
    tag: cleanTag,
    status: "open",
  };
}

export function sanitizeNotes(raw) {
  if (!Array.isArray(raw)) return [];
  const out = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const sid = Number(item.story_id);
    const text = String(item.note_text == null ? "" : item.note_text).trim();
    if (!Number.isFinite(sid) || !text) continue;
    out.push({
      id: item.id != null ? String(item.id) : String(sid) + "-" + out.length,
      story_id: sid,
      note_text: text,
      created_date: typeof item.created_date === "string" && item.created_date ? item.created_date : formatNoteDate(new Date(0)),
      tag: NOTE_TAGS.includes(item.tag) ? item.tag : "",
      status: item.status === "done" ? "done" : "open",
    });
  }
  return sortNotesDesc(out);
}

export function sortNotesDesc(list) {
  return [...list].sort((a, b) => {
    if (a.created_date !== b.created_date) return a.created_date < b.created_date ? 1 : -1;
    return String(b.id) < String(a.id) ? -1 : String(b.id) > String(a.id) ? 1 : 0;
  });
}

export function addNote(list, note) {
  if (!note) return [...list];
  return sortNotesDesc([note, ...list]);
}

export function notesForStory(list, storyId) {
  const sid = Number(storyId);
  return sortNotesDesc(list.filter((n) => n.story_id === sid));
}

export function hasNote(list, storyId) {
  const sid = Number(storyId);
  return list.some((n) => n.story_id === sid);
}

export function toggleNoteStatus(list, noteId) {
  const id = String(noteId);
  return list.map((n) => (String(n.id) === id ? { ...n, status: n.status === "done" ? "open" : "done" } : n));
}

export function deleteNote(list, noteId) {
  const id = String(noteId);
  return list.filter((n) => String(n.id) !== id);
}
