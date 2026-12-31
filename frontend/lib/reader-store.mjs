// Wordds reader store (Batch 2) — locally persisted saved stories and
// private notes. Pure module with an injectable storage backend (mirrors
// lib/feed-prefs.mjs / lib/projects-store.mjs patterns).
//
// Private note limits are strict and enforced here, not just in the UI:
//   - max 15 private notes per story category
//   - max 50 private notes total
// Public notes live in Turso (server-side) and are unlimited; see
// backend/routers/reports.py + functions/_lib/direct-turso.js.
export const READER_KEY = "wordds.reader.v1";
export const PRIVATE_PER_CATEGORY = 15;
export const PRIVATE_TOTAL_MAX = 50;
export const PRIVATE_TEXT_MAX = 500;
export const SAVED_MAX = 500;

let idCounter = 0;
function newNoteId() {
  idCounter += 1;
  return "pn-" + Date.now().toString(36) + "-" + idCounter.toString(36) + Math.floor(Math.random() * 1e6).toString(36);
}

function defaultStorage() {
  try { return typeof localStorage !== "undefined" ? localStorage : null; } catch { return null; }
}

export function emptyReader() {
  return { version: 1, saved: [], savedView: false, privateNotes: [] };
}

function normalizeNote(raw) {
  if (!raw || typeof raw !== "object") return null;
  const text = String(raw.text || "").trim().slice(0, PRIVATE_TEXT_MAX);
  if (!text || raw.storyId == null) return null;
  return {
    id: String(raw.id || newNoteId()),
    storyId: String(raw.storyId),
    category: String(raw.category || "uncategorized"),
    text,
    created: String(raw.created || new Date().toISOString())
  };
}

export function normalizeReader(raw) {
  const base = emptyReader();
  if (!raw || typeof raw !== "object") return base;
  const saved = [];
  const seenSaved = new Set();
  for (const id of Array.isArray(raw.saved) ? raw.saved : []) {
    const sid = String(id);
    if (sid && !seenSaved.has(sid) && saved.length < SAVED_MAX) {
      seenSaved.add(sid);
      saved.push(sid);
    }
  }
  const notes = [];
  for (const item of Array.isArray(raw.privateNotes) ? raw.privateNotes : []) {
    const note = normalizeNote(item);
    if (note) notes.push(note);
  }
  return {
    version: 1,
    saved,
    savedView: raw.savedView === true,
    privateNotes: notes.slice(0, PRIVATE_TOTAL_MAX)
  };
}

export function readReader(storage) {
  const store = storage || defaultStorage();
  if (!store) return emptyReader();
  try {
    const raw = store.getItem(READER_KEY);
    return raw ? normalizeReader(JSON.parse(raw)) : emptyReader();
  } catch { return emptyReader(); }
}

export function writeReader(reader, storage) {
  const store = storage || defaultStorage();
  const normalized = normalizeReader(reader);
  if (store) {
    try { store.setItem(READER_KEY, JSON.stringify(normalized)); } catch { /* private mode: keep in-memory state */ }
  }
  return normalized;
}

export function isSaved(reader, storyId) {
  return !!reader && Array.isArray(reader.saved) && reader.saved.includes(String(storyId));
}

export function toggleSaved(reader, storyId) {
  const current = normalizeReader(reader);
  const sid = String(storyId);
  const saved = current.saved.includes(sid)
    ? current.saved.filter(id => id !== sid)
    : [sid, ...current.saved].slice(0, SAVED_MAX);
  return { ...current, saved };
}

export function privateNotesFor(reader, storyId) {
  if (!reader || !Array.isArray(reader.privateNotes)) return [];
  const sid = String(storyId);
  return reader.privateNotes.filter(note => note.storyId === sid);
}

export function slotsLeft(reader, category) {
  const notes = reader && Array.isArray(reader.privateNotes) ? reader.privateNotes : [];
  const cat = String(category || "uncategorized");
  const categoryUsed = notes.filter(note => note.category === cat).length;
  const totalUsed = notes.length;
  return {
    categoryUsed,
    categoryLeft: Math.max(0, PRIVATE_PER_CATEGORY - categoryUsed),
    totalUsed,
    totalLeft: Math.max(0, PRIVATE_TOTAL_MAX - totalUsed)
  };
}

// Enforced private-note limits: returns ok:false with reason
// "empty" | "category" | "total" so the UI can prompt removal.
export function addPrivateNote(reader, input) {
  const current = normalizeReader(reader);
  const text = String((input && input.text) || "").trim().slice(0, PRIVATE_TEXT_MAX);
  if (!text || !input || input.storyId == null) return { ok: false, reason: "empty", reader: current, note: null };
  const category = String(input.category || "uncategorized");
  const slots = slotsLeft(current, category);
  if (slots.totalLeft <= 0) return { ok: false, reason: "total", reader: current, note: null };
  if (slots.categoryLeft <= 0) return { ok: false, reason: "category", reader: current, note: null };
  const note = normalizeNote({
    storyId: String(input.storyId),
    category,
    text,
    created: new Date().toISOString()
  });
  return { ok: true, reason: null, reader: { ...current, privateNotes: [...current.privateNotes, note] }, note };
}

export function deletePrivateNote(reader, noteId) {
  const current = normalizeReader(reader);
  return { ...current, privateNotes: current.privateNotes.filter(note => note.id !== String(noteId)) };
}
